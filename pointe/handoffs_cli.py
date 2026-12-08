"""`pointe when <session> --tell-me`, `pointe handoffs`, `pointe handoffs cancel <session>` (docs/features/handoffs.md).
Standard library only, through a running Pointe, as `pointe inbox`.

`pointe when` asks Pointe to tell you when a session's turn ends. It is refused when its input is not a terminal (an
agent's shell tool has none), and from a terminal it is a proposal: Pointe watches only once you confirm it on a
screen (the page or the Mac app). `pointe handoffs cancel` is refused without a terminal too, and a watch it takes
away leaves an inbox item that says so. All of these are speed bumps against code running as you, not proof
(SECURITY.md).
`pointe handoffs` lists what is armed, what waits for a screen, and the outcomes not dismissed.

    pointe when <session> --tell-me
    pointe handoffs [cancel <session>]
"""

from __future__ import annotations  # run by macOS's own python3 (3.9): no `X | None` at run time

import sys
import time
from pathlib import Path

USAGE = "usage: pointe when <session> --tell-me | pointe handoffs [cancel <session>]"


def _ask(route: str, body: dict | None = None):
    from inbox_cli import _ask as ask

    return ask(route, body)


def _clean(text) -> str:
    from inbox_cli import _clean as clean

    return clean(text)


def _typed() -> bool:
    return sys.stdin.isatty()


def _clock(at) -> str:
    return time.strftime("%H:%M", time.localtime(at)) if isinstance(at, (int, float)) and at else "?"


def _refused_without_a_terminal(what: str) -> bool:
    if _typed():
        return False
    print(f"pointe {what} is refused when its input is not a terminal: a speed bump against an agent's shell tool, not "
          "proof that you typed it. Use the page, the Mac app, or your voice.", file=sys.stderr)
    return True


def when(argv: list[str]) -> int:
    if "--tell-me" not in argv or len([a for a in argv if a.startswith("--")]) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    name = " ".join(a for a in argv if a != "--tell-me").strip()
    if not name:
        print(USAGE, file=sys.stderr)
        return 2
    if _refused_without_a_terminal("when"):
        return 1
    got, why = _ask("/voice/handoffs/tell", {"session": name})
    if got is None:
        print(f"Not asked. {why}", file=sys.stderr)
        return 1
    print(_clean(got.get("say")))
    return 0


def show() -> int:
    view, why = _ask("/voice/handoffs")
    if view is None:
        print(why, file=sys.stderr)
        return 1
    out = ["Armed"]
    for h in view.get("armed") or []:
        out.append(f"  {_clean(h.get('said'))}: tell me, since {_clock(h.get('armed_at'))} ({_clean(h.get('armed_how'))}),"
                   f" until {_clock(h.get('expires_at'))}")
    if not view.get("armed"):
        out.append("  Nothing is armed.")
    if view.get("proposals"):
        out += ["", "Waiting for a screen"]
        out += [f"  {_clean(p.get('said'))}: asked from a command line at {_clock(p.get('at'))}. Confirm it on the page."
                for p in view["proposals"]]
    if view.get("outcomes"):
        out += ["", "Told"]
        out += [f"  {_clean(o.get('title'))}, {_clock(o.get('at'))}" for o in view["outcomes"]]
    if view.get("changed_outside"):
        out += ["", "The list was changed outside Pointe, so nothing in it was armed."]
    print("\n".join(out))
    return 0


def cancel(argv: list[str]) -> int:
    name = " ".join(argv).strip()
    if not name:
        print(USAGE, file=sys.stderr)
        return 2
    if _refused_without_a_terminal("handoffs cancel"):
        return 1
    got, why = _ask("/voice/handoffs/cancel", {"session": name})
    if got is None:
        print(f"Not canceled. {why}", file=sys.stderr)
        return 1
    print(_clean(got.get("say")))
    return 0


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("", [])
    if what == "when":
        return when(rest)
    if what == "handoffs" and not rest:
        return show()
    if what == "handoffs" and rest[0] == "cancel":
        return cancel(rest[1:])
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with python -I: its own folder is not on the path
    sys.exit(main(sys.argv[1:]))
