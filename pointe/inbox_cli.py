"""`pointe inbox`, `pointe approve <n>`, `pointe deny <n>` (docs/features/inbox.md). Standard library only.

`pointe inbox` prints what needs you, which sessions are working and which finished, in words, from the running
Pointe (`GET /voice/inbox`), and keeps the numbered list it showed in `inbox-shown.json` in the state folder (0600).
`pointe approve <n>` answers item n of that list through the daemon's own answer path (`POST /voice/approve`, the
same checks as a tap), naming the request id and the action digest that list showed: a request that changed
meanwhile is refused and nothing is delivered. Only a request Pointe holds can be approved or denied here; anything
an agent only told Pointe about is answered in its session or on a call.

    pointe inbox [--since HH:MM]
    pointe approve <n>
    pointe deny <n>
    pointe since          Since you were last here: what you sent and approved, and what your sessions did
                          (GET /voice/since, since.py)
"""

from __future__ import annotations  # run by macOS's own python3 (3.9): no `X | None` at run time

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SHOWN = "inbox-shown.json"
DONE_SECS = 8 * 3600  # "Done since" with no time given: the last eight hours
USAGE = "usage: pointe inbox [--since HH:MM] | pointe approve <n> | pointe deny <n> | pointe since"
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")  # never written raw to a terminal: an escape could redraw it


def _state() -> Path:
    return Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")


def _clean(text) -> str:
    return _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", str(text or ""))


def _ask(route: str, body: dict | None = None) -> tuple[dict | None, str]:
    """One call to the running Pointe through bin/voice-ask (its token, never on a command line). (reply, why not)."""
    from pointe.childenv import child_env

    ask = Path(__file__).resolve().parents[1] / "bin" / "voice-ask"
    args = [str(ask), "cli", route]
    if body is not None:
        args += ["-X", "POST", "-H", "content-type: application/json", "--data-binary", "@-"]
    got = subprocess.run(args, input=json.dumps(body) if body is not None else "", capture_output=True, text=True,
                         env=child_env())
    if got.returncode:
        return None, got.stderr.strip() or "Pointe did not answer."
    try:
        return json.loads(got.stdout), ""
    except ValueError:
        return None, "Pointe's answer could not be read."


def _clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def _since(arg: str, now: float) -> float | None:
    """HH:MM today (yesterday when that is still to come)."""
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", arg)
    if not m:
        return None
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, int(m[1]), int(m[2]), 0, 0, 0, -1))
    return at - 86400 if at > now else at


def render(view: dict) -> str:
    """The three groups in words (inbox.COPY, the page's and the Mac's words). A held request says what runs and how to
    answer it; nothing else says approve."""
    from pointe.inbox import COPY

    out = [COPY["needs_you"]]
    needs = view.get("needs_you") or []
    for row in needs:
        n, session = row["n"], _clean(row.get("session")) or "Pointe"
        if row.get("trust") == "held":
            out.append(f"  {n}. {session} asks to run this:")
            out += [f"     {_clean(line)}" for line in str(row.get("request") or "").split("\n") if line]
            if row.get("note"):
                out.append(f"     Its note: {_clean(row['note'])}")
            if row.get("can_approve"):
                out.append(f"     Answer: pointe approve {n}, or pointe deny {n}")
            elif row.get("can_deny"):
                out.append(f"     {_clean(row.get('why'))} Deny: pointe deny {n}")
            else:
                out.append(f"     {_clean(row.get('why'))}")
        elif "question" in row:  # an agent through pointe mcp: no session to answer it in
            out.append(f"  {n}. {_clean(row.get('title')) or session}")
            out.append(f"     \"{_clean(row['question'])}\" (its own words)")
            if not row.get("notice"):
                out.append("     Answer it on Pointe's page (pointe open), or by voice on a call.")
        else:
            out.append(f"  {n}. {_clean(row.get('title')) or session}")
            if row.get("words"):
                out.append(f"     {_clean(row['words'])}")
            if row.get("kind") != "terminal":
                out.append("     Answer it in its session, or on a call.")
    if not needs:
        out.append(f"  {COPY['nothing_needs']}")
    working = view.get("working") or []
    out += ["", COPY["working"]]
    out += [f"  {_clean(w['session'])}" for w in working] or [f"  {COPY['nothing_working']}"]
    out += ["", f"{COPY['done_since']} {_clock(view.get('since') or time.time())}"]
    failed = view.get("failed") or []
    for d in [*failed, *(view.get("done") or [])]:
        name = _clean(d.get("session")) or "A session"
        if d.get("machine"):
            name += f" on {_clean(d['machine'])}"
        when = (f"{COPY['stopped_at']} {_clock(d['last_at'])}" if d in failed else
                f"{COPY['finished_at']} {_clock(d['last_at'])}" if d.get("turns") == 1 else
                f"{d.get('turns')} {COPY['turns_last']} {_clock(d['last_at'])}")
        out.append(f"  {name}: {when}")
    if not failed and not view.get("done"):
        out.append(f"  {COPY['nothing_done']}")
    return "\n".join(out)


def _keep(inbox: dict) -> None:
    """What `approve <n>` answers: the list as shown, with each request id and digest."""
    rows = [{k: row.get(k) for k in ("n", "kind", "trust", "session", "request_id", "action_digest", "can_approve",
                                     "can_deny", "why")} for row in inbox.get("needs_you") or []]
    path = _state() / SHOWN
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"shown_at": time.time(), "items": rows}, f)
    os.replace(tmp, path)


def show(argv: list[str]) -> int:
    since = time.time() - DONE_SECS
    if argv:
        if len(argv) != 2 or argv[0] != "--since" or (since := _since(argv[1], time.time())) is None:
            print(USAGE, file=sys.stderr)
            return 2
    inbox, why = _ask(f"/voice/inbox?since={since:.0f}")
    if inbox is None:
        print(why, file=sys.stderr)
        return 1
    print(render(inbox))
    try:
        _keep(inbox)
    except OSError as e:
        print(f"The list was not kept ({e.strerror}): pointe approve needs it.", file=sys.stderr)
    return 0


def _typed() -> bool:
    return sys.stdin.isatty()


def answer(decision: str, argv: list[str]) -> int:
    word = "approve" if decision == "allow" else "deny"
    if len(argv) != 1 or not argv[0].isdigit():
        print(f"usage: pointe {word} <n>, a number from pointe inbox", file=sys.stderr)
        return 2
    if decision == "allow" and not _typed():
        # An agent's shell tool has no terminal on its input: one easy command must not let it approve its own
        # request. A deny takes nothing away, so it needs none. Code running as you can still approve (SECURITY.md).
        print("pointe approve needs a terminal. Type it in a terminal yourself, or approve on the page, in the app, or "
              "in the agent's own prompt.", file=sys.stderr)
        return 1
    n = int(argv[0])
    try:
        shown = json.loads((_state() / SHOWN).read_text())
        row = next(r for r in shown["items"] if r.get("n") == n)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        print(f"No item {n} in the inbox you last saw. Run pointe inbox, then pointe {word} with its number.",
              file=sys.stderr)
        return 1
    session = _clean(row.get("session")) or "Pointe"
    if row.get("trust") != "held":
        print(f"Item {n} is not a request Pointe holds: {session} told Pointe about it. Answer it in its session, "
              f"or on a call.", file=sys.stderr)
        return 1
    if not row.get("can_approve" if decision == "allow" else "can_deny"):
        print(f"Item {n}: {_clean(row.get('why')) or 'it cannot be answered here.'}", file=sys.stderr)
        return 1
    got, why = _ask("/voice/approve", {"session": row["session"], "request_id": row["request_id"],
                                       "decision": decision, "action_digest": row["action_digest"]})
    if got is None:
        print(f"Not {'approved' if decision == 'allow' else 'denied'}. {why}", file=sys.stderr)
        return 1
    print(f"{'Approved' if decision == 'allow' else 'Denied'}: {session}'s request.")
    return 0


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("inbox", [])
    if what == "inbox":
        return show(rest)
    if what in ("approve", "deny"):
        return answer("allow" if what == "approve" else "deny", rest)
    if what == "since" and rest and _since(rest[0], time.time()) is not None:  # a time: the inbox takes one
        print(f"pointe since takes no time: it starts when you were last here. For what finished since {rest[0]}: "
              f"pointe inbox --since {rest[0]}", file=sys.stderr)
        return 2
    if what == "since" and not rest:
        got, why = _ask("/voice/since")
        if got is None:
            print(why, file=sys.stderr)
            return 1
        print(_clean(got.get("text")))
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run with python -I: its own folder is not on the path
    sys.exit(main(sys.argv[1:]))
