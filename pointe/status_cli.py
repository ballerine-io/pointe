"""`pointe status`, after its first line: which build answers and from which folder, and the sessions on the voice by
machine. Standard library only. Reads the running Pointe's /voice/status (bin/voice-ask) on stdin.

    voice-ask cli /voice/status | status_cli.py [FOLDER]     FOLDER: the one the running Pointe started from
"""

from __future__ import annotations  # run by macOS's own python3 (3.9): no `X | None` at run time

import json
import re
import sys
import time

_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")  # never written raw to a terminal: an escape could redraw it


def _clean(text) -> str:
    return _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", str(text or ""))


def _state_of(s: dict) -> str:
    if s.get("online") is False:
        return "offline"
    if s.get("waiting"):
        return "waiting on an approval"
    return "working" if s.get("working") else ""


def lines(status, folder: str = "") -> list[str]:
    """Nothing for an answer that is not a Pointe's status. The sessions part only from a Pointe that sends them."""
    if not (isinstance(status, dict) and isinstance(status.get("version"), str)
            and isinstance(status.get("build") or "", str)):
        return []
    out = ["Pointe " + status["version"] + (status.get("build") or "") + (f" runs from {folder}" if folder else "")]
    sessions = status.get("sessions")
    if not isinstance(sessions, list):
        return out
    sessions = [s for s in sessions if isinstance(s, dict)]
    machines = [m for m in status.get("machines") or [] if isinstance(m, dict) and m.get("name")]
    here = next((m["name"] for m in machines if m.get("here")), "")
    if not sessions:
        return out + ["No sessions on the voice: /pointe:voice in a Claude Code session, or pointe join codex|opencode."]
    names = [m["name"] for m in machines] + sorted({str(s.get("machine") or here) for s in sessions} -
                                                   {m["name"] for m in machines})
    out.append("Sessions, by machine:")
    for name in names:
        machine = next((m for m in machines if m["name"] == name), {})
        on = [s for s in sessions if str(s.get("machine") or here) == name]
        about = " (this machine)" if machine.get("here") else ""
        if machine and machine.get("online") is False:
            since = machine.get("since")
            about = f" (offline since {time.strftime('%H:%M', time.localtime(since))})" \
                if isinstance(since, (int, float)) else " (offline)"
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
