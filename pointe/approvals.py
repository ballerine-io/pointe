"""The approvals record: every answer to a permission request that went through Pointe, kept in the daemon's journal and
shown on the page and in both apps (docs/features/approvals-record.md).

When an answer reaches its session, the daemon writes one journal line: MARK, then JSON with the session, the request's
id, the decision, how it was given (by voice, a tap, a notification's action), the exact request as the card showed it
(the tool, then its input; secret-looking values masked, as everywhere in the journal) and, for a spoken answer, the
voice lock's level and the score of the voice that said it. The same record goes on the request's item in the attention
store (attention.py, `answered`), whose file outlives the journal: the record is read from both, each answer once. The
journal line stays for one release, so a record from before the store still shows. An answer given in the session's
own terminal never went through Pointe and is not here.
"""

import hmac
import json
import time
from pathlib import Path

from loguru import logger

from pointe import attention
from pointe.readout import mask

# The words, on the page (ui_approvals.html) and in both apps (ApprovalsCopy), word for word.
COPY = {
    "title": "Approvals record",
    "lede": "Every answer to a request that went through Pointe on this Mac, newest first. An answer given in a session's own terminal is not here.",
    "empty": "No request has been answered through Pointe yet.",
    "allow": "Approved",
    "deny": "Denied",
    "voice": "by voice",
    "tap": "by a tap",
    "notification": "from a notification",
    "other": "by Pointe",
    "scoped": "by a scoped yes",
    "score": "Voice lock {lock}: score {score}",
    "unscored": "Voice lock {lock}: the voice was not scored",
    "lock_off": "Voice lock off: the voice was not checked",
    "cut": "The request was longer than the record keeps: this is its start.",
    "failed": "The record did not load from the Mac.",
}

MARK = "approval "
SCOPED = "scoped yes after "  # how a scoped yes approved a request again, then the id of the request the yes answered
MAX_REQUEST_CHARS = 4000  # a request longer than this is kept cut, and says so: the card showed the same cut
LIMIT = 200  # the newest this many are returned
_BY = {"tapped": "tap", "from a notification": "notification"}
_VIA = {"tap": "page", "notification": "phone"}  # anything else came by voice; a tap of the owner's names its screen
_DECISIONS = ("allow", "deny")


def by(how: str) -> str:
    """How the answer was given, from the words the daemon's own log line uses."""
    if how.startswith("user said:"):
        return "voice"
    if how.startswith(SCOPED):
        return "scoped"
    return _BY.get(how, "other")


def event(*, session: str, machine: str | None, request_id: str, decision: str, how: str, request: str, lock: str,
          score: float | None, person: str | None = None, link: str | None = None) -> str:
    """The journal line for one answer. `score`: the voice lock's score of the spoken answer; None for a tap, and for
    a voice the lock did not score. `person` and `link`: a person invited to this machine answered it from their own
    voice, and the address their link came from; absent when the owner answered."""
    shown = mask(request or "")
    record = {"session": session, "request_id": request_id, "decision": decision, "by": by(how),
              "request": shown[:MAX_REQUEST_CHARS], "lock": lock, "score": score if by(how) == "voice" else None}
    if machine:
        record["machine"] = machine
    if person:
        record["person"] = person
        if link:
            record["link"] = link
    if len(shown) > MAX_REQUEST_CHARS:
        record["cut"] = True
    if record["by"] == "scoped":
        record["first"] = how[len(SCOPED):]
    return MARK + json.dumps(record, ensure_ascii=False, sort_keys=True)


def parse(line: dict) -> dict | None:
    """One journal entry as a record, or None when it is not a whole approval line."""
    text = line.get("event")
    if not isinstance(text, str) or not text.startswith(MARK + "{"):
        return None
    try:
        r = json.loads(text[len(MARK):])
    except ValueError:
        return None
    if not isinstance(r, dict) or r.get("decision") not in _DECISIONS or not r.get("session") or not r.get("request_id"):
        return None
    score = r.get("score")
    who = {"person": str(r["person"]), **({"link": str(r["link"])} if r.get("link") else {})} if r.get("person") else {}
    return {**who, "at": str(line.get("at") or ""), "session": str(r["session"]), "machine": r.get("machine") or None,
            "request_id": str(r["request_id"]), "decision": r["decision"], "by": str(r.get("by") or "other"),
            "request": str(r.get("request") or ""), "cut": bool(r.get("cut")), "lock": str(r.get("lock") or "off"),
            "score": float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else None,
            **({"first": str(r["first"])} if r.get("first") else {})}


def claim(store: attention.Store, session, request_id: str, decision: str, how: str, via: str | None = None,
          digest: str | None = None, person: str | None = None, strict: bool = False) -> "attention.Answer | bool":
    """Before the verdict is delivered: claims the request's item for this answer, and returns the claim (True when
    there was nothing to claim). False only when a client named a digest and no waiting item has it (it showed another
    action, or one this store never held): then nothing may be delivered. Any other trouble with the store is logged
    and the answer goes on. `via`: the screen of the owner's tap; else it follows from `how`. The caller releases its
    claim however the delivery ends (a no-op once committed). `strict`: False also when the store refuses the claim
    (another answer to it is on its way)."""
    item = store.find(attention.permission_key(session.id, request_id))
    if item is None or not item.waiting():
        return digest is None
    kind = by(how)
    principal = f"person:{person}" if person else "pointe" if kind in ("other", "scoped") else "owner"
    try:
        return store.claim(item.id, digest=item.action_digest if digest is None else digest, decision=decision,
                           principal=principal, via=via or _VIA.get(kind, "voice"))
    except attention.Refused as e:
        if strict or (digest is not None and not hmac.compare_digest(str(digest).encode(), item.action_digest.encode())):
            return False
        logger.warning(f"attention: {session.name}/{request_id} not claimed: {e}")
    except Exception as e:
        logger.warning(f"attention: {session.name}/{request_id} not claimed: {type(e).__name__}: {e}")
    return True


def recorded(store: attention.Store, session, request_id: str) -> bool:
    """The store holds this request's item, waiting, with the action digest of what an allow lets run. False when it
    could not open one (a disk error): then nothing says what a tap approves, and an Approve is refused."""
    try:
        item = store.find(attention.permission_key(session.id, request_id))
        return item is not None and item.waiting() and bool(item.action_digest)
    except Exception as e:
        logger.warning(f"attention: {session.name}/{request_id} not read: {type(e).__name__}: {e}")
        return False


def shows_another_action(store: attention.Store, session, request_id: str, digest) -> bool:
    """A client named a digest (the one its card showed) and this request has no item with it."""
    item = store.find(attention.permission_key(session.id, request_id))
    return digest is not None and (item is None or not hmac.compare_digest(str(digest).encode(),
                                                                           item.action_digest.encode()))


def release(store: attention.Store, session, request_id: str, claimed=None) -> None:
    """The verdict did not arrive (or it did, and was committed: then nothing is claimed): the item waits again.
    `claimed`: what `claim` returned: only that claim is given up, never one another answer made since it."""
    if claimed is True or claimed is False:  # nothing was claimed by this answer
        return
    try:
        if (item := store.find(attention.permission_key(session.id, request_id))) is not None:
            store.release(item.id, claimed if isinstance(claimed, attention.Answer) else None)
    except Exception as e:
        logger.warning(f"attention: {session.name}/{request_id} not released: {type(e).__name__}: {e}")


def answered(store: attention.Store, session, request_id: str, line: str) -> None:
    """The verdict arrived: the claimed item is answered, with the record in this journal line. A request that opened
    no item (one pending from before a restart) gets none: the journal line still records it."""
    try:
        record = parse({"at": "", "event": line})
        item = store.find(attention.permission_key(session.id, request_id))
        if record is None or item is None or not store.claimed(item.id):
            return
        del record["at"]
        store.commit(item.id, record)
    except Exception as e:
        logger.warning(f"attention: {session.name}/{request_id} not recorded: {type(e).__name__}: {e}")


def read(paths: list[Path], limit: int = LIMIT, state: Path | None = None) -> list[dict]:
    """Every approval in these journal files (oldest file first) and, with `state`, in the attention store's files in
    that folder, newest first, at most `limit`."""
    found = _journal(paths)
    if state is not None:
        stored = [{"at": _at(e["answer"]["at"]), **e["answer"]["record"]} for e in attention.read(state)
                  if e["type"] == "answered" and isinstance(e.get("answer"), dict)
                  and isinstance(e["answer"].get("record"), dict) and isinstance(e["answer"].get("at"), (int, float))]
        kept = {(r.get("session"), r.get("request_id")) for r in stored}
        found = sorted([r for r in found if (r["session"], r["request_id"]) not in kept] + stored,
                       key=lambda r: r["at"])
    return found[::-1][:limit]


def _at(when: float) -> str:
    """The journal's own time format, so records from both sort as one."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)) + f".{int(when % 1 * 1000):03d}"


def _journal(paths: list[Path]) -> list[dict]:
    found: list[dict] = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for raw in f:
                    if MARK not in raw:
                        continue
                    try:
                        record = parse(json.loads(raw))
                    except ValueError:
                        continue
                    if record is not None:
                        found.append(record)
        except OSError:
            continue
    return found
