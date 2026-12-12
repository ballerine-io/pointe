"""Join every Claude Code session (docs/getting-started.md, "Every session joins by itself"): the plugin's SessionStart
hook (bin/voice-auto-join) joins each Claude Code session as it starts, and again after a resume, a /clear or a
compaction, as the same Pointe session (sessions.Registry.same_session).

The setting PREF is on by default: Pointe's rule is the lowest friction by default, with a stricter choice always
there. Off, a session joins only through /pointe:voice, Add sessions or a start. Decided in daemon._join (on a node,
node.Node.register, from that machine's own setting: the hub's does not reach it), never by the hook: the hook only
asks. A session the user took off the voice is never put back by the hook (Registry.left).

    pointe auto-join [on | off | status]
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

PREF = "sessions.auto_join"

# The words on the page (ui.html AUTO_JOIN_COPY) and in both apps (AutoJoinCopy), word for word.
COPY = {
    "setting": "Join every Claude Code session",
    "hint": "On: each Claude Code session joins Pointe as it starts, and stays the same session after a resume, a "
            "/clear or a compaction. Off: a session joins only when you run /pointe:voice in it or add it.",
}

ON = "Every Claude Code session joins by itself now, as it starts."
OFF = "New Claude Code sessions no longer join by themselves. Run /pointe:voice in one to join it."
NOT_CHANGED = "Not changed: that was not clearly your voice. Change it in Settings."

_LEAD = r"^\W*(?:(?:ok(?:ay)?|please|pointe|hey)\W+)*"
_TAIL = r"(?:\W+please)?\W*$"
_SESSIONS = r"(?:(?:every|each|all|any)\s+)?(?:(?:the|my)\s+)?(?:new\s+)?(?:claude\s+code\s+)?sessions?"
# Never "join every session" alone: that is "connect to all open sessions" (Add sessions), done once, now. The setting
# needs words that say from now on: automatically, every new one, auto-join, or the setting's own name.
_ON = re.compile(
    _LEAD + r"(?:(?:always|automatically)\s+join\s+" + _SESSIONS + r"|"
    r"join\s+(?:every|each|all)\s+new\s+(?:claude\s+code\s+)?sessions?(?:\s+(?:automatically|from\s+now\s+on))?|"
    r"join\s+" + _SESSIONS + r"\s+(?:automatically|by\s+(?:it|them)sel(?:f|ves)|from\s+now\s+on)|"
    r"turn\s+on\s+(?:the\s+)?(?:auto[- ]?join(?:ing)?|join\s+every\s+claude\s+code\s+session))" + _TAIL + r"|"
    r"^\W*(?:תצרף|לצרף|צרף)\s+(?:כל\s+סשן\s+חדש|סשנים\s+חדשים)(?:\s+אוטומטית)?\W*$", re.I)
_OFF = re.compile(
    _LEAD + r"(?:(?:stop|don'?t|do\s+not|never)\s+(?:auto[- ]?)?join(?:ing)?\s+" + _SESSIONS +
    r"\s+(?:automatically|by\s+(?:it|them)sel(?:f|ves)|on\s+(?:its|their)\s+own)|"
    r"(?:stop|don'?t|do\s+not|never)\s+(?:auto[- ]?)?join(?:ing)?\s+(?:every|each|all|any)\s+new\s+(?:claude\s+code\s+)?sessions?|"
    r"stop\s+auto[- ]?join(?:ing)?|"
    r"turn\s+off\s+(?:the\s+)?(?:auto[- ]?join(?:ing)?|join\s+every\s+claude\s+code\s+session))" + _TAIL + r"|"
    r"^\W*(?:אל\s+תצרף|לא\s+לצרף|תפסיק\s+לצרף)\s+(?:סשנים(?:\s+חדשים)?|כל\s+סשן(?:\s+חדש)?)(?:\s+אוטומטית)?\W*$", re.I)


def setting_intent(text: str) -> bool | None:
    """True: join every session from now on; False: stop (the stricter choice); None: neither."""
    text = (text or "").strip()
    if _OFF.match(text):
        return False
    if _ON.match(text):
        return True
    return None


def _state() -> Path:
    return Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")


def main(argv: list[str]) -> int:
    """`pointe auto-join on|off|status`. A running Pointe takes the change itself (its settings are in memory); a stopped
    one has its settings file changed, read at its next start."""
    what = argv[0] if argv else "status"
    if what not in ("on", "off", "status") or len(argv) > 1:
        print("usage: pointe auto-join [on | off | status]", file=sys.stderr)
        return 2
    from pointe.childenv import child_env

    bin_dir = Path(__file__).resolve().parents[1] / "bin"
    running = subprocess.run([str(bin_dir / "voice-ours")], stdin=subprocess.DEVNULL, env=child_env()).returncode == 0
    if what == "status":
        if running:
            got = subprocess.run([str(bin_dir / "voice-ask"), "cli", "/voice/prefs"], capture_output=True, text=True,
                                 env=child_env())
            if got.returncode:
                print(got.stderr.strip(), file=sys.stderr)
                return 1
            on = json.loads(got.stdout).get(PREF, True) is not False
        else:
            from pointe import prefs
            on = prefs.Prefs(_state() / "prefs.json").get(PREF)
        print(f"{COPY['setting']}: {'on' if on else 'off'}. pointe auto-join {'off' if on else 'on'} turns it {'off' if on else 'on'}.")
        return 0
    on = what == "on"
    if running:
        got = subprocess.run([str(bin_dir / "voice-ask"), "cli", "/voice/prefs", "-X", "POST",
                              "-H", "content-type: application/json", "--data-binary", "@-"],
                             input=json.dumps({PREF: on}), capture_output=True, text=True, env=child_env())
        if got.returncode:
            print(got.stderr.strip() or "Not changed.", file=sys.stderr)
            return 1
    else:
        from pointe import prefs
        prefs.Prefs(_state() / "prefs.json").update({PREF: on}, by="pointe")
    print(ON if on else OFF)
    if on:
        print("Sessions that are already open join at their next resume, /clear or compaction, or with /pointe:voice.")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run with python -I: its own folder is not on the path
    sys.exit(main(sys.argv[1:]))
