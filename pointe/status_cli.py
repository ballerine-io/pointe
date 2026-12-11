"""`pointe status`, after its first line: which build answers and from which folder, and the sessions on the voice by
machine. Standard library only. Reads the running Pointe's /voice/status (bin/voice-ask) on stdin.

    voice-ask cli /voice/status | status_cli.py [FOLDER]     FOLDER: the one the running Pointe started from
"""

from __future__ import annotations  # run by macOS's own python3 (3.9): no `X | None` at run time

import json
import re
import sys
import time

# Never written raw to a terminal: an escape could redraw it, a newline forge a line, a direction mark reorder one
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _clean(text) -> str:
    return _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", str(text or ""))


def _state_of(s: dict) -> str:
    if s.get("online") is False:
        return "offline"
    if s.get("waiting"):
        return "waiting on an approval"
    return "working" if s.get("working") else ""


def _clock(at) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(at)) if isinstance(at, (int, float)) and not isinstance(at, bool) else ""
    except (OverflowError, ValueError, OSError):
        return ""


def lines(status, folder: str = "") -> list[str]:
    """Nothing for an answer that is not a Pointe's status. The sessions part only from a Pointe that sends them."""
    if not (isinstance(status, dict) and isinstance(status.get("version"), str)
            and isinstance(status.get("build") or "", str)):
        return []
    out = [_clean("Pointe " + status["version"] + (status.get("build") or "") + (f" runs from {folder}" if folder else ""))]
    sessions = status.get("sessions")
    if not isinstance(sessions, list):
        return out
    sessions = [s for s in sessions if isinstance(s, dict)]
    machines = status.get("machines") if isinstance(status.get("machines"), list) else []
    first: dict = {}  # one row per name, the first one given
    for m in machines:
        if isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"]:
            first.setdefault(m["name"], m)
    machines = list(first.values())
    here = next((m["name"] for m in machines if m.get("here")), "this machine")
    if not sessions:
        return out + ["No sessions on the voice: /pointe:voice in a Claude Code session, or pointe join codex|opencode."]

    def where(s: dict) -> str:
        return s["machine"] if isinstance(s.get("machine"), str) and s["machine"] else here

    names = [m["name"] for m in machines] + sorted({where(s) for s in sessions} - {m["name"] for m in machines})
    out.append("Sessions, by machine:")
    for name in names:
        machine = next((m for m in machines if m["name"] == name), {})
        on = [s for s in sessions if where(s) == name]
        about = " (this machine)" if machine.get("here") else ""
        if machine.get("online") is False:
            at = _clock(machine.get("since"))
            about = f" (offline since {at})" if at else " (offline)"
        out.append(f"  {_clean(name)}{about}" + ("" if on else ": no sessions"))
        for s in on:
            said = _state_of(s)
            out.append(f"    {_clean(s.get('name'))}" + (f"  {said}" if said else ""))
    return out


def main(argv: list[str]) -> int:
    try:
        status = json.load(sys.stdin)
    except ValueError:
        return 0
    if said := lines(status, argv[0] if argv else ""):
        print("\n".join(said))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
