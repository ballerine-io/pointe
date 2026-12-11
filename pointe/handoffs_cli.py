"""`pointe watch <session>`, `pointe watch list`, `pointe watch stop <session>` (docs/features/handoffs.md). Standard
library only, through a running Pointe, as `pointe inbox`.

`pointe watch` asks Pointe to tell you when a session finishes, stops with an error, or gets stuck. It is refused when
its input is not a terminal (an agent's shell tool has none), and from a terminal it is a proposal: Pointe watches only
once you confirm it on Pointe's page. `pointe watch stop` is refused without a terminal too, and a
watch it takes away leaves an inbox item that says so. All of these are speed bumps against code running as you, not
proof (SECURITY.md).
`pointe watch list` (or `pointe watch`) lists what Pointe watches, what waits for a screen, and what it told you.

    pointe watch <session> | watch list | watch stop <session>
The names before `watch` still work, each saying its new name once: `pointe when <session> [--tell-me]`,
`pointe handoffs`, `pointe handoffs cancel <session>`.
"""

from __future__ import annotations  # run by macOS's own python3 (3.9): no `X | None` at run time

import sys
import time
from pathlib import Path

USAGE = "usage: pointe watch <session> | pointe watch list | pointe watch stop <session>"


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
        return False  # an agent's shell tool has no terminal on its input
    print(f"pointe {what} needs a terminal. Type it in a terminal yourself, or use the page, the Mac app or your voice.",
          file=sys.stderr)
    return True


def _renamed(old: str, new: str) -> None:
    print(f"(pointe {old} is now {new}.)", file=sys.stderr)


def watch(argv: list[str]) -> int:
    name = " ".join(argv).strip()
    if not name or any(a.startswith("--") for a in argv):
        print(USAGE, file=sys.stderr)
        return 2
    if _refused_without_a_terminal("watch"):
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
    out = ["Watching: Pointe tells you when each finishes, stops with an error, or gets stuck"]
    # `watching` (since, how); a Pointe of an older version sends the same list only as `armed` (armed_at, armed_how)
    watches = [{**h, "since": h.get("since", h.get("armed_at")), "how": h.get("how", h.get("armed_how"))}
               for h in (view["watching"] if "watching" in view else view.get("armed") or [])]
    for h in watches:
        out.append(f"  {_clean(h.get('said'))}: since {_clock(h.get('since'))} (asked by {_clean(h.get('how'))}),"
                   f" until {_clock(h.get('expires_at'))}")
    if not watches:
        out.append("  No session.")
    if view.get("proposals"):
        out += ["", "Waiting for you to confirm on Pointe's page"]
        out += [f"  {_clean(p.get('said'))}: asked {'by voice' if p.get('by') == 'voice' else 'from a command line'} at {_clock(p.get('at'))}" for p in view["proposals"]]
    if view.get("outcomes"):
        out += ["", "Told you"]
        out += [f"  {_clean(o.get('title'))}, {_clock(o.get('at'))}" for o in view["outcomes"]]
    if view.get("changed_outside"):
        out += ["", "The list was changed outside Pointe, so Pointe watches nothing in it."]
    print("\n".join(out))
    return 0


def stop(argv: list[str]) -> int:
    name = " ".join(argv).strip()
    if not name:
        print(USAGE, file=sys.stderr)
        return 2
    if _refused_without_a_terminal("watch stop"):
        return 1
    got, why = _ask("/voice/handoffs/cancel", {"session": name})
    if got is None:
        print(f"Not stopped. {why}", file=sys.stderr)
        return 1
    print(_clean(got.get("say")))
    return 0


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("", [])
    if what == "watch":
        if not rest or rest == ["list"]:
            return show()
        if rest[0] == "stop":
            return stop(rest[1:])
        return watch(rest)
    if what == "when":  # the old names: each still works, and says its new one
        session = [a for a in rest if a != "--tell-me"]
        if not session or any(a.startswith("--") for a in session):
            print(USAGE, file=sys.stderr)
            return 2
        _renamed("when", f"pointe watch {' '.join(session)}")
        return watch(session)
    if what == "handoffs" and not rest:
        _renamed("handoffs", "pointe watch list")
        return show()
    if what == "handoffs" and rest[0] == "cancel":
        _renamed("handoffs cancel", f"pointe watch stop {' '.join(rest[1:])}".rstrip())
        return stop(rest[1:])
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with python -I: its own folder is not on the path
    sys.exit(main(sys.argv[1:]))
