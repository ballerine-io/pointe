"""The link between a hub (the Mac with the call) and a node (another machine whose sessions it voices).

One WebSocket per node at PATH, text frames, one JSON object each: {"t": "<type>", ...}. The frame tables below are
the contract both sides build to (docs/design/multi-machine.md, "Protocol"). Unknown types and malformed frames are
dropped, so one side can move first. A node imports this module: nothing here may load Pipecat, a model or a key.
"""

import base64
import hashlib
import hmac
import json
import math
import re
import os
import secrets
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from loguru import logger

PROTOCOL = 2  # the newest this copy speaks. 2: a machine serves several people's voices (docs/design/people-and-machines.md)
INVITE_VERSION = 1  # the `pointe://hub?v=` line's format
MIN_PROTOCOL = 1  # the oldest this copy speaks. Each side says its range; no common version closes with CLOSE_TOO_OLD
# What this copy can do beyond the frames every protocol 1 side has. Each side lists its own; the link uses those both
# list, and one that is absent is unsupported (an older side lists none).
# "approve": a machine offers its prompts to the people invited to it. "start": a person starts a session there.
FEATURES = ("attach", "held", "people", "approve", "start")
PATH = "/voice/node"
PAIR_PATH = "/voice/node/pair"
# A person's voice dials a machine it was invited to (docs/design/people-and-machines.md): the machine is in the
# node's role, so it sends NODE_FRAMES and the voice HUB_FRAMES, after a handshake of its own (host.challenge,
# voice.hello, host.welcome).
HOST_PATH = "/voice/host"
HOST_PAIR_PATH = "/voice/host/pair"
# What a person may do on a machine: talk to its sessions, or only see and hear them; "mine" is the machine's own owner
# reaching it from another of their voices (docs/design/multi-machine-clients.md, 2.1).
GRANTS = ("send", "watch", "mine")

CLOSE_BAD_HELLO = 4400  # no hello in time, or not a hello: the node keeps its key and reconnects
CLOSE_UNAUTHORIZED = 4401  # wrong HMAC, or a revoked key: the node deletes its key, and only for this code
CLOSE_DEAD = 4408  # no pong for DEAD_AFTER_SECS
CLOSE_ALREADY_CONNECTED = 4409  # a second connection with a key that is already connected; the first stays
CLOSE_WAITING = 4403  # paired through the door, not allowed on the hub yet: the node keeps its key and tries again
WAIT_SECS = 600.0  # a key that paired through the door and is not allowed by then is deleted
CLOSE_TOO_OLD = 4426
CLOSE_HUB_UNREADABLE = 4503  # the hub cannot read its list of paired machines: the node keeps its key and tries again

MAX_FRAME_BYTES = 1 << 20
MAX_ENTRY_BYTES = 256 << 10  # one transcript line; a longer one is dropped with a warning, its bytes still counted
MAX_FILES = 40  # tracked file names sent for routing hints
# Both sides of a link must agree on these two. The environment changes them only for a test of several real Pointes
# on one host (tests/test_people_loopback.py), which cannot wait 12 s for every dead link.
PING_SECS = float(os.environ.get("POINTE_LINK_PING_SECS") or 2.0)
DEAD_AFTER_SECS = float(os.environ.get("POINTE_LINK_DEAD_SECS") or 12.0)
BACKOFF_MAX_SECS = 30
HOLDING_WAIT_SECS = 10.0  # the node hands a prompt back to its terminal if the hub has not said `holding` by then
SEND_TIMEOUT_SECS = 5.0
OFFLINE_GRACE_SECS = 600.0  # a node's sessions stay, offline, this long after its link drops
HOLD_GRACE_SECS = 20.0  # a prompt a node holds outlives a dropped link this long, so a restarting hub can ask it again


Check = Callable[[Any], bool]


def _str(v) -> bool:
    return isinstance(v, str)


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _count(v) -> bool:
    return _int(v) and v >= 0


def _num(v) -> bool:
    """A finite number: json.loads takes NaN and Infinity, and a NaN skew makes every `since` filter false."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _bool(v) -> bool:
    return isinstance(v, bool)


def _dict(v) -> bool:
    return isinstance(v, dict)


def _list_of(check: Check, most: int | None = None) -> Check:
    return lambda v: isinstance(v, list) and (most is None or len(v) <= most) and all(check(x) for x in v)


def _one_of(*values: str) -> Check:
    return lambda v: v in values


def _or_none(check: Check) -> Check:
    return lambda v: v is None or check(v)


def _has(**fields: Check) -> Check:
    return lambda v: isinstance(v, dict) and all(check(v.get(k)) for k, check in fields.items())


_line = lambda v: isinstance(v, str) and v.endswith("\n")  # noqa: E731: only complete lines cross
_resume = lambda v: isinstance(v, dict) and all(  # noqa: E731
    _str(k) and _has(gen=_count, offset=_count)(at) for k, at in v.items())
_session = _has(id=_str, name=_str, cwd=_str, harness=_str)
HELLO_CHARS = 200  # each string in a hello: it comes before any proof, from anyone who can reach the listener
_short = lambda v: _str(v) and len(v) <= HELLO_CHARS  # noqa: E731
_token = lambda v: _str(v) and len(v) <= 128  # noqa: E731: an id (16 hex) or an HMAC (64 hex)

# Field name -> check. A name ending in "?" is optional. Extra fields are kept and ignored.
NODE_FRAMES: dict[str, dict[str, Check]] = {
    # `protocol` is the newest the node speaks and `protocol_min` the oldest (absent: the same, a node from before
    # ranges). An int, not a range, so a hub from before ranges still reads the hello.
    "hello": {"protocol": _int, "protocol_min?": _int, "features?": _list_of(_short, MAX_FILES), "auth": _token,
              "now": _num,
              "node": _has(id=_token, name=_short, os=_short, arch=_short, version=_short,
                           harnesses=_list_of(_short, MAX_FILES))},
    "sessions": {"sessions": _list_of(_session)},
    "session.joined": {"id": _str, "joining?": _bool},  # joining: it registered inside its own turn (/pointe:voice)
    "session.left": {"id": _str, "why": _one_of("exited", "disconnected")},
    "transcript": {"id": _str, "gen": _count, "offset": _count, "next_offset": _count, "entries": _list_of(_line)},
    "transcript.repointed": {"id": _str, "gen": _count, "history?": _bool},
    "files": {"id": _str, "names": _list_of(_str, MAX_FILES)},
    "permission.request": {"id": _str, "request_id": _str, "tool": _str, "description": _str, "preview": _str,
                           "readable": _or_none(_str), "deadline_ms": _count,
                           # From a machine with people: somebody else is asked first (`first.name`), and this voice
                           # may answer in `yours_in_ms`. The machine sends the request again, without them, when it
                           # opens. Absent: this voice may answer now.
                           "first?": _has(name=_short), "yours_in_ms?": _count,
                           # A part of it was masked before it crossed: what runs is not all shown, so only a no counts
                           # from the other side (node.recheck refuses an approve there either way).
                           "masked?": _bool,
                           # From a machine with people: names this request as offered. An answer names it back
                           # (`permission.answer`'s `digest`), and one naming another is not taken: the request id came
                           # again for another action meanwhile. Absent from older machines.
                           "digest?": _short},
    # `answered`, from a machine with people: somebody answered it there (`by`, `verdict`).
    "permission.resolved": {"id": _str, "request_id": _str, "how": _one_of("terminal", "timeout", "left", "answered"),
                            "by?": _short, "verdict?": _one_of("allow", "deny")},
    # `by`: who answered first, with `why: "answered"`.
    "permission.answered": {"request_id": _str, "ok": _bool, "why?": _str, "by?": _short},
    # `held`: Claude Code kept the message from Claude, held for approval in the terminal or refused (from pre-release 1.12.0).
    # `why`, from a machine with people: the send was refused there ("watch", "busy", "private", "consent", "prompt").
    # `busy`: {by, since}, whose request the session is working on.
    "send.result": {"req": _str, "ok": _bool, "held?": _one_of("held", "refused"), "why?": _short, "busy?": _dict},
    "artifact.result": {"req": _str, "view?": _dict},
    # Adding sessions (docs/design/attach-by-voice.md, from pre-release 1.21.0): what the node lists, and whether one joined there.
    "discovered": {"req": _str, "found": _list_of(_dict, 400)},
    "attach.result": {"req": _str, "ok": _bool, "why?": _str},
    # A person starts a session on a machine (feature "start"). `why`: "watch", "off", "folder", "harness", "busy",
    # "failed"; `detail`: the machine's own sentence for "failed".
    "start.result": {"req": _str, "ok": _bool, "id?": _str, "name?": _short, "why?": _short, "detail?": _str},
    # The machine's own list of folders a session may start in, its agents, and how its new sessions start.
    "folders.result": {"req": _str, "folders": _list_of(_has(path=_str, name=_str), 200),
                       "harnesses?": _list_of(_dict, MAX_FILES), "permissions?": _one_of("skip", "ask"),
                       "account?": _short, "why?": _short},
    "share.result": {"req": _str, "ok": _bool, "why?": _short},
    "pong": {"id": _int},
    "bye": {},
    # A machine to a person's voice that dialed it. The challenge comes before any proof, as a hub's does.
    "host.challenge": {"nonce": _str, "now": _num, "protocol": _int, "protocol_min": _int,
                       "features?": _list_of(_short, MAX_FILES),
                       "host": _has(id=_token, name=_short, os=_short, arch=_short, version=_short,
                                    harnesses=_list_of(_short, MAX_FILES))},
    "host.welcome": {"protocol": _int, "features?": _list_of(_short, MAX_FILES), "owner": _short,
                     "you": _has(id=_token, name=_short, grant=_one_of(*GRANTS))},
    "you": {"grant": _one_of(*GRANTS)},  # the machine's owner changed what this person may do
    # Another person sent this to a session this voice sees. `by` is set by the machine from the link, never taken
    # from a frame. A voice never gets its own sends back.
    "sent": {"id": _str, "by": _short, "text": _str, "at": _num},
}

HUB_FRAMES: dict[str, dict[str, Check]] = {
    # The hub says its range and version before the node proves anything, so a node too new for it can say so there.
    "challenge": {"nonce": _str, "hub": _has(id=_str, name=_str), "protocol?": _int, "protocol_min?": _int,
                  "version?": _short},
    # `protocol`: the one chosen, the newest both speak. `features`: those both listed.
    "welcome": {"protocol": _int, "features?": _list_of(_short, MAX_FILES), "call_up": _bool,
                "approvals_terminal": _bool, "vendors": _list_of(_str), "resume": _resume},
    "resume": {"resume": _resume},
    "call": {"up": _bool, "approvals_terminal": _bool},
    # `anyway`: deliver although the session is working on another person's request.
    "send": {"req": _str, "id": _str, "text": _str, "anyway?": _bool},
    # A person's voice answers a machine's host.challenge: HMAC(person's key, nonce || host id), as a node's hello.
    "voice.hello": {"auth": _token, "person": _token, "protocol": _int, "protocol_min": _int,
                    "features?": _list_of(_short, MAX_FILES), "voice": _has(name=_short, version=_short),
                    "vendors": _list_of(_short, MAX_FILES)},
    "permission.holding": {"request_id": _str},
    "permission.answer": {"id": _str, "request_id": _str, "verdict": _one_of("allow", "deny"),
                          "how": _one_of("voice", "tap", "notification"), "spoken?": _str,
                          "digest?": _short},  # the request's `digest`, when its `permission.request` had one
    "artifact.render": {"req": _str, "id": _str, "artifact_id": _str},
    "discover": {"req": _str, "since": _num, "cap": _count},
    "attach": {"req": _str, "harness": _str, "id": _str, "reopen?": _bool},
    "leave": {"id": _str},
    # A person's voice to a machine (feature "start"): start a session there, list where one may start, and keep a
    # session this person started private or share it again.
    "start": {"req": _str, "harness": _short, "folder": _str, "name?": _or_none(_short), "prompt?": _str},
    "folders": {"req": _str},
    "share": {"req": _str, "id": _str, "private": _bool},
    "unpaired": {},
    "bye": {},  # a person's voice removes a machine it dialed: the machine forgets that person's link, not the person
    "ping": {"id": _int, "rtt_ms": _or_none(_count)},
}


def _valid(frame: dict, fields: dict[str, Check]) -> bool:
    for name, check in fields.items():
        if name.endswith("?"):
            name = name[:-1]
            if name not in frame:
                continue
        if name not in frame or not check(frame[name]):
            return False
    return frame["t"] != "transcript" or frame["next_offset"] >= frame["offset"]


def encode(t: str, **fields) -> str:
    """A frame to send. Raises ValueError for one the other side would drop: that is a bug on this side."""
    schema = NODE_FRAMES[t] if t in NODE_FRAMES else HUB_FRAMES.get(t)
    frame = {"t": t, **fields}
    if schema is None or not _valid(frame, schema):
        raise ValueError(f"not a valid {t!r} frame")
    text = json.dumps(frame, ensure_ascii=False)
    if len(text.encode()) > MAX_FRAME_BYTES:
        raise ValueError(f"{t!r} frame over {MAX_FRAME_BYTES} bytes")
    return text


_unencodable_logged = False


def _encodable(value):
    """`value` with every string UTF-8 can encode. json.loads turns a "\\ud800" escape into a lone surrogate, which
    raises at the first .encode() (the entry size check, a mirror write) and took the link down with it: a lone
    surrogate becomes U+FFFD, logged once."""
    global _unencodable_logged
    if isinstance(value, str):
        try:
            value.encode()
            return value
        except UnicodeEncodeError:
            if not _unencodable_logged:
                _unencodable_logged = True
                logger.warning("a frame carried a string UTF-8 cannot encode (a lone surrogate): replaced with U+FFFD")
            return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(value, list):
        return [_encodable(v) for v in value]
    if isinstance(value, dict):
        return {_encodable(k): _encodable(v) for k, v in value.items()}
    return value


def decode(text: str, frames: dict[str, dict[str, Check]]) -> dict | None:
    """A frame received, checked against the table of what this side may receive (NODE_FRAMES on the hub,
    HUB_FRAMES on the node). None for anything else: unknown, malformed, or over the size cap."""
    if not isinstance(text, str) or len(text.encode()) > MAX_FRAME_BYTES:
        return None
    try:
        frame = _encodable(json.loads(text))
    except ValueError:
        return None
    if not isinstance(frame, dict) or not isinstance(frame.get("t"), str) or frame["t"] not in frames:
        return None
    if not _valid(frame, frames[frame["t"]]):
        logger.warning(f"dropped a malformed {frame['t']!r} frame")
        return None
    if frame["t"] == "transcript":
        kept = [e for e in frame["entries"] if len(e.encode()) <= MAX_ENTRY_BYTES]
        if len(kept) < len(frame["entries"]):
            logger.warning(f"dropped {len(frame['entries']) - len(kept)} transcript entries over {MAX_ENTRY_BYTES} bytes")
            frame["entries"] = kept
    return frame


def complete_lines(data: bytes) -> list[bytes]:
    """The complete lines in `data`, each with its b"\\n"; a partial tail is left out. Split on b"\\n" only (JSONL's
    separator), never splitlines(): a bare CR inside a line would cut it into pieces that are not entries."""
    end = data.rfind(b"\n") + 1
    return [line + b"\n" for line in data[:end].split(b"\n")[:-1]]


def transcript_frames(session_id: str, gen: int, offset: int, data: bytes) -> tuple[list[str], int]:
    """`transcript` frames for the bytes read from a session's file at `offset`, and the offset to read from next.

    Only complete lines ship: a partial tail is left for the next poll. Each frame fits MAX_FRAME_BYTES, and frames
    are contiguous (one's next_offset is the next one's offset). A line over MAX_ENTRY_BYTES is not sent, but its
    bytes are counted, so the hub's offsets still match the node's file."""
    frames: list[str] = []
    start = pos = offset
    entries: list[str] = []
    size = 0
    overhead = len(encode("transcript", id=session_id, gen=gen, offset=0, next_offset=0, entries=[]).encode()) + 40

    def flush() -> None:
        nonlocal start, entries, size
        frames.append(encode("transcript", id=session_id, gen=gen, offset=start, next_offset=pos, entries=entries))
        start, entries, size = pos, [], 0

    for raw in complete_lines(data):
        if len(raw) > MAX_ENTRY_BYTES:
            logger.warning(f"{session_id}: a transcript line of {len(raw)} bytes not shipped")
        else:
            entry = raw.decode("utf-8", "replace")
            cost = len(json.dumps(entry, ensure_ascii=False).encode()) + 2
            if entries and overhead + size + cost > MAX_FRAME_BYTES:
                flush()
            entries.append(entry)
            size += cost
        pos += len(raw)
    if pos > start:
        flush()
    return frames, pos


def parse_invite(line: str) -> dict:
    """What `pointe node join` needs from the hub's invite line: {host, port, fp, code, routes}. `routes`: the routes
    through the hub's door (door.py), each with its own fingerprint, tried after the direct one; [] when the line has
    none. ValueError for anything else, a damaged route list included."""
    url = urlparse(line.strip())
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    if url.scheme != "pointe" or url.netloc != "hub" or query.get("v") != str(INVITE_VERSION):
        raise ValueError("not a Pointe hub invite (pointe://hub?v=1&...)")
    fp, port = query.get("fp", "").lower(), query.get("port", "")
    if not (query.get("host") and query.get("code") and port.isdigit() and 0 < int(port) < 65536
            and len(fp) == 64 and all(c in "0123456789abcdef" for c in fp)):
        raise ValueError("the invite is incomplete: copy the whole line `pointe hub invite` printed")
    routes = both_routes(query)
    return {"host": query["host"], "port": int(port), "fp": fp, "code": query["code"], "routes": routes}


MAX_ROUTES = 6
# A code's other routes. `r`: a door's (door.py), a relay or a public name whose port passes TCP through, the kinds
# every client that reads `r` accepts. `d`: this machine's other direct routes (pair.py), in a key of their own, which
# a client from before it ignores (one that met a kind it does not know in `r` refused the whole code). Never ssh: that
# one is the client's own tunnel, not a name to dial.
ROUTE_KINDS = ("relay", "public")
DIRECT_KINDS = ("wifi", "tailscale", "host", "public")
_ROUTE_HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")


def both_routes(query: dict) -> list[dict]:
    """A code's other routes in the order tried: its direct ones (`d`), then its door's (`r`). ValueError for either damaged."""
    return ([*decode_routes(query["d"], DIRECT_KINDS)] if "d" in query else []) + \
        (decode_routes(query["r"]) if "r" in query else [])


def split_routes(found: list[dict]) -> dict:
    """The query fields for these routes: `d` for the direct ones, `r` for a door's, each only when there is one."""
    direct = [r for r in found if r["kind"] in DIRECT_KINDS and r["kind"] != "public"]
    door = [r for r in found if r not in direct]
    return {**({"d": encode_routes(direct)} if direct else {}), **({"r": encode_routes(door)} if door else {})}


def encode_routes(found: list[dict]) -> str:
    """A join code's `r`: the routes as JSON, base64url without padding."""
    return base64.urlsafe_b64encode(json.dumps(found, separators=(",", ":")).encode()).decode().rstrip("=")


def decode_routes(text: str, kinds: tuple = ROUTE_KINDS) -> list[dict]:
    """`r` back to routes. One bad route refuses the whole list (ValueError), so a damaged code never half works."""
    try:
        found = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
    except (ValueError, TypeError) as e:
        raise ValueError("the code's route list cannot be read") from e
    if not isinstance(found, list) or not 0 < len(found) <= MAX_ROUTES:
        raise ValueError("the code's route list is empty or too long")
    out = []
    for r in found:
        fp = r.get("fp") if isinstance(r, dict) else None
        port = r.get("port") if isinstance(r, dict) else None
        if not (isinstance(r, dict) and r.get("kind") in kinds and isinstance(r.get("host"), str) and _ROUTE_HOST.fullmatch(r["host"])
                and isinstance(port, int) and not isinstance(port, bool) and 0 < port < 65536
                and isinstance(fp, str) and re.fullmatch(r"[0-9a-f]{64}", fp)):
            raise ValueError("a route in the code is not one Pointe makes")
        out.append({"kind": r["kind"], "host": r["host"], "port": port, "fp": fp})
    return out


FLEET_VERSION = 1  # the `pointe://fleet?v=` line's format (agent_fleet.py): a connector's join line


def fleet_line(host: str, port: int, fp: str, token: str, routes: list[dict]) -> str:
    """What a fleet's connector joins with: where the hub listens, its certificate, the fleet's reusable enrolment token,
    and the hub's other routes (`r`). It is a lasting secret: it goes into the cluster's Secret, nowhere else."""
    from urllib.parse import urlencode

    return "pointe://fleet?" + urlencode({"v": FLEET_VERSION, "host": host, "port": port, "fp": fp, "t": token,
                                          **split_routes(routes)})


def parse_fleet_line(line: str) -> dict:
    """{host, port, fp, token, routes} from a fleet line; ValueError for anything else, a damaged route list included."""
    url = urlparse(line.strip())
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    if url.scheme != "pointe" or url.netloc != "fleet" or query.get("v") != str(FLEET_VERSION):
        raise ValueError("not a Pointe fleet line (pointe://fleet?v=1&...): pointe add fleet prints it into the manifest")
    fp, port, token = query.get("fp", "").lower(), query.get("port", ""), query.get("t", "")
    if not (query.get("host") and port.isdigit() and 0 < int(port) < 65536 and re.fullmatch(r"[0-9a-f]{64}", fp)
            and re.fullmatch(r"[0-9a-f]{64}", token)):
        raise ValueError("the fleet line is incomplete")
    return {"host": query["host"], "port": int(port), "fp": fp, "token": token,
            "routes": both_routes(query)}


def common(theirs_max: int, theirs_min: int | None = None, mine_min: int | None = None,
           mine_max: int | None = None) -> int | None:
    """The protocol a link uses: the newest both sides speak, or None when there is none. A side that names no
    oldest speaks only its newest (every release before ranges)."""
    mine_min = MIN_PROTOCOL if mine_min is None else mine_min
    mine_max = PROTOCOL if mine_max is None else mine_max
    theirs_min = theirs_max if theirs_min is None else min(theirs_min, theirs_max)
    chosen = min(mine_max, theirs_max)
    return chosen if chosen >= max(mine_min, theirs_min) else None


def shared(theirs) -> list[str]:
    """The features both sides listed, in this copy's order."""
    return [f for f in FEATURES if isinstance(theirs, list) and f in theirs]


CLOSE_REASON_BYTES = 123  # RFC 6455: a close frame's reason


def too_old(update: str, need: int, have: int, how: str = "pointe update") -> str:
    """CLOSE_TOO_OLD's reason, read by `skew_sentence` on the other side: which side to update ("host", the machine
    with the sessions, or "voice", the one with the call), the protocol needed, the one offered and the command."""
    reason = json.dumps({"update": update, "need": need, "have": have, "how": how}, separators=(",", ":"))
    assert len(reason.encode()) <= CLOSE_REASON_BYTES
    return reason


def skew_sentence(reason, hub: str, version: str = "") -> str:
    """One sentence for the person at the machine with the sessions, from a CLOSE_TOO_OLD reason. A release from
    before structured reasons sent plain words: this machine is the old side then, as it always was."""
    try:
        got = json.loads(reason) if isinstance(reason, str) else None
    except ValueError:
        got = None
    got = got if isinstance(got, dict) else {}
    how = got.get("how") if isinstance(got.get("how"), str) and len(got["how"]) < 80 else "pointe update"
    if got.get("update") == "voice":
        runs = f" ({version})" if version else ""
        return f"{hub} runs an older Pointe{runs} than this machine: update it there with {how}, then this machine reconnects"
    return f"{hub} needs a newer Pointe on this machine: update it with {how}, then it reconnects"


def machine_invite(host: str, port: int, fp: str, code: str, name: str) -> str:
    """The line a machine's owner gives a person, and `pointe machine add` takes."""
    from urllib.parse import urlencode

    return "pointe://machine?" + urlencode({"v": INVITE_VERSION, "host": host, "port": port, "fp": fp, "code": code,
                                            "name": name})


def parse_machine_invite(line: str) -> dict:
    """What adding a machine needs from its owner's invite line: {host, port, fp, code, name}. ValueError, with a
    sentence for the person, for anything else."""
    url = urlparse(line.strip())
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    if url.scheme == "pointe" and url.netloc == "hub":
        raise ValueError("this line pairs a machine of your own with your voice: run it on that machine, with "
                         "pointe node join")
    if url.scheme != "pointe" or url.netloc != "machine" or query.get("v") != str(INVITE_VERSION):
        raise ValueError("not an invite to a machine (pointe://machine?v=1&...): ask its owner for the line "
                         "Invite a person shows")
    fp, port = query.get("fp", "").lower(), query.get("port", "")
    if not (query.get("host") and query.get("code") and port.isdigit() and 0 < int(port) < 65536
            and len(fp) == 64 and all(c in "0123456789abcdef" for c in fp)):
        raise ValueError("the invite is incomplete: copy the whole line")
    return {"host": query["host"], "port": int(port), "fp": fp, "code": query["code"],
            "name": " ".join(query.get("name", "").split())[:HELLO_CHARS]}


# Four of these name a key (`words`): shown on the hub and on the device that paired through the door, so the owner can
# see that the one asking is the one in their hand before Allow. 256 words, so four carry 32 bits of the key's hash.
WORDS = ("acorn", "alder", "alpha", "amber", "anchor", "angle", "apple", "apron", "arch", "arrow", "aspen", "atlas",
         "attic", "autumn", "badge", "baker", "balmy", "bamboo", "banjo", "barley", "basil", "basin", "beach",
         "beacon", "bean", "bear", "beaver", "bell", "berry", "bison", "blade", "blanket", "bloom", "board",
         "bonfire", "border", "bottle", "bramble", "branch", "bread", "breeze", "brick", "bridge", "brook", "broom",
         "bubble", "bucket", "buffalo", "bugle", "cabin", "cactus", "camel", "candle", "canoe", "canyon", "carpet",
         "carrot", "castle", "cedar", "cello", "chalk", "cherry", "chess", "cider", "circle", "clay", "cliff",
         "clover", "cobalt", "cocoa", "comet", "copper", "coral", "cotton", "cougar", "cradle", "crane", "crater",
         "crayon", "cricket", "crystal", "dahlia", "daisy", "dancer", "delta", "desert", "dolphin", "dove", "dragon",
         "drift", "drum", "dune", "eagle", "easel", "echo", "elbow", "ember", "emerald", "falcon", "feather", "fern",
         "ferry", "fiddle", "field", "fig", "flame", "flint", "flute", "forest", "fossil", "fountain", "fox",
         "garden", "garnet", "geyser", "ginger", "glacier", "globe", "goose", "granite", "grape", "gravel", "guitar",
         "hammock", "harbor", "harp", "hazel", "heron", "hickory", "honey", "horizon", "island", "ivory", "jasmine",
         "jacket", "jungle", "kayak", "kettle", "kiwi", "koala", "ladder", "lagoon", "lantern", "larch", "lemon",
         "lily", "linen", "lizard", "locket", "lotus", "magnet", "mango", "maple", "marble", "meadow", "melon",
         "mint", "mirror", "mitten", "moose", "mosaic", "moss", "mountain", "nectar", "needle", "nest", "nutmeg",
         "oasis", "ocean", "olive", "onion", "orbit", "orchid", "otter", "owl", "paddle", "panda", "paper", "parrot",
         "peach", "pebble", "pepper", "piano", "pillow", "pine", "planet", "plum", "pocket", "pond", "poppy",
         "prairie", "puffin", "pumpkin", "quail", "quartz", "quill", "rabbit", "radish", "raft", "rain", "raven",
         "reef", "ribbon", "river", "robin", "rocket", "rose", "saddle", "saffron", "salmon", "satin", "scarf",
         "shell", "shore", "silver", "sketch", "sled", "slate", "sparrow", "spice", "spruce", "squash", "star",
         "stone", "storm", "sugar", "summit", "sunset", "swan", "teapot", "thistle", "thunder", "tiger", "timber",
         "toast", "topaz", "torch", "tulip", "tunnel", "turtle", "valley", "velvet", "violet", "violin", "walnut",
         "walrus", "wave", "whale", "willow", "window", "winter", "wolf", "wren", "yarn", "zebra", "zinnia")


def words(key: str) -> str:
    """Four words from the SHA-256 of a key: the same on both screens, and nothing of the key itself."""
    return words_of(hashlib.sha256(key.encode()).hexdigest())


def words_of(digest: str) -> str:
    """The same four words from the key's SHA-256 in hex, as phones.json keeps it."""
    return " ".join(WORDS[b] for b in bytes.fromhex(digest)[:4])


def new_nonce() -> str:
    return secrets.token_hex(32)


def new_key() -> str:
    """A node key: 256 bits, hex. Held by the node (node_keys/<hub id>) and the hub (nodes.json), both 0600."""
    return secrets.token_hex(32)


def new_id() -> str:
    """A request id (`req`, `request_id`): random, so a verdict for one request can never match another."""
    return secrets.token_hex(8)


def answer(key: str, nonce: str, hub_id: str) -> str:
    """The node's `hello.auth`: HMAC-SHA256(node key, nonce || hub id). The key itself never crosses the link."""
    return hmac.new(bytes.fromhex(key), bytes.fromhex(nonce) + hub_id.encode(), hashlib.sha256).hexdigest()


def check(key: str, nonce: str, hub_id: str, offered) -> bool:
    """The hub's check of `hello.auth`. False, never an error, for anything malformed."""
    if not isinstance(offered, str):
        return False
    try:
        expected = answer(key, nonce, hub_id)
    except ValueError:
        return False
    return hmac.compare_digest(expected.encode(), offered.encode())


def fingerprint(key: str) -> str:
    """What both sides show, so the owner can see the machine that paired is the one they typed the code on."""
    return hashlib.sha256(bytes.fromhex(key)).hexdigest()[:16]


def hub_session_id(node_id: str, session_id: str) -> str:
    """The id a node's session has on the hub: unique across machines, even for a cloned VM's identical ids."""
    return f"{node_id[:6]}-{session_id}"


def backoff(attempt: int) -> float:
    """Seconds before reconnect number `attempt` (from 0): 1, 2, 4 ... 30."""
    return min(BACKOFF_MAX_SECS, 2 ** attempt)


class Links:
    """One live connection per node key: a cloned VM or a stale process cannot shadow the real node."""

    def __init__(self) -> None:
        self._live: dict[str, object] = {}

    def claim(self, node_id: str, connection: object) -> bool:
        if node_id in self._live:
            return False
        self._live[node_id] = connection
        return True

    def release(self, node_id: str, connection: object) -> None:
        if self._live.get(node_id) is connection:  # a refused second connection closing must not free the slot
            del self._live[node_id]


class Heartbeat:
    """The hub's pings to a node. Like phone.Heartbeat, but a node that never answers is dead too: every node speaks
    this protocol from its first version, so silence from the start is a dead link, not an old client."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.sent: dict[int, float] = {}
        self.next_id = 0
        self.rtt_ms: int | None = None
        self.last_heard = clock()

    def ping(self) -> str:
        self.next_id += 1
        self.sent[self.next_id] = self._clock()
        for old in [i for i in self.sent if i < self.next_id - 10]:
            del self.sent[old]
        return encode("ping", id=self.next_id, rtt_ms=self.rtt_ms)

    def pong(self, ping_id: int) -> None:
        sent = self.sent.pop(ping_id, None)
        if sent is None:
            return
        self.rtt_ms = round((self._clock() - sent) * 1000)
        self.last_heard = self._clock()

    def heard(self) -> None:
        """Any frame from the node: a link streaming a backlog over a slow uplink is alive while its pongs queue behind."""
        self.last_heard = self._clock()

    def dead(self) -> bool:
        return self._clock() - self.last_heard > DEAD_AFTER_SECS


# ---------- a machine its hub revoked ----------

REVOKED_FILE = "node-revoked.json"


def note_revoked(state: Path, hub: str) -> None:
    """Kept after the pairing is deleted, until the next one: a machine that stops must say why when it is asked."""
    (state / REVOKED_FILE).write_text(json.dumps({"hub": hub, "at": time.time()}) + "\n")


def revoked_line(state: Path) -> str | None:
    """Why this machine is not paired any more, in one sentence, or None when no hub revoked it."""
    try:
        got = json.loads((state / REVOKED_FILE).read_text())
        return f"{got['hub']} revoked this machine ({time.strftime('%b %d, %H:%M', time.localtime(got['at']))}): its key here is deleted."
    except (OSError, ValueError, KeyError, TypeError):
        return None
