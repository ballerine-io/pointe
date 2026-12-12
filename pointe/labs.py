"""Labs (Settings, Labs): meeting mode, people on a shared machine, and challenge. Each is a saved setting the daemon
enforces, so a screen that hides it and a voice or a script that asks for it agree.

A new install starts with all three off; one where this Pointe has run before keeps all three on, so an existing user never
loses a button they saw. `seed` decides once per state folder, at the daemon's start, and writes all three, so a later
first call changes nothing and the owner's own choice is never overwritten. A Prefs with no word on them (an older
prefs.json the seed has not seen yet, a test's own) leaves them on, as before Labs existed.

    ran before   first-hello (Pointe answered someone here), or journal.jsonl (its record, which any start writes)

They change from the computer's own page, the owner's apps, or `pointe labs on|off <name>`.
"""

from pathlib import Path

FEATURES = ("meeting", "people", "challenge")
KEYS = tuple(f"labs.{name}" for name in FEATURES)

# Each one's name on the switch; the page and both apps show the same (LABS_COPY in ui_labs.html, LabsCopy in
# Labs.swift; tests/test_labs.py).
TITLES = {"meeting": "Meeting mode", "people": "People on this machine", "challenge": "Challenge me"}

# What the voice, a route and a script say while one is off. Where to turn it on is said for every client that may ask,
# an app from before Labs among them: its own Settings has no switch.
_WHERE = "Settings, Labs, on your computer's Pointe page or in an updated app"
REFUSALS = {
    "meeting": f"Meeting mode is off. Turn it on in {_WHERE}.",
    "people": f"People on this machine is off. To invite a person, turn it on in {_WHERE}.",
    "challenge": f"Challenge me is off. Turn it on in {_WHERE}.",
}
USAGE = "pointe labs on|off meeting|people|challenge; pointe labs alone lists them."


def seed(prefs, state_dir: Path) -> None:
    """Once per state folder: all three on where this Pointe has run before, else off. A folder where any of them was
    written already is left as it is."""
    if any(key in prefs.values for key in KEYS):
        return
    ran_before = (state_dir / "first-hello").exists() or (state_dir / "journal.jsonl").exists()
    prefs.update(dict.fromkeys(KEYS, ran_before), by="pointe")


def on(prefs, name: str) -> bool:
    return bool(prefs.get(f"labs.{name}"))


def refusal(prefs, name: str) -> str | None:
    """None while the feature is on, else the words that say where to turn it on."""
    return None if on(prefs, name) else REFUSALS[name]


def status(prefs) -> dict:
    """What /voice/status adds: each feature on or off. A client that finds no `labs` shows everything (an older Mac)."""
    return {"labs": {name: on(prefs, name) for name in FEATURES}}


def main(argv: list[str]) -> None:
    """`pointe labs`: each one, on or off; `pointe labs on|off <name>` changes one, as the switch in Settings does."""
    from pointe.hub_nodes import _daemon

    if not argv:
        now = _daemon("GET", "/voice/status").get("labs")
        if not isinstance(now, dict):
            raise SystemExit("This Pointe has no Labs: everything is on. pointe update brings the newest.")
        for name in FEATURES:
            print(f"{name:<10} {'on ' if now.get(name) else 'off'}  {TITLES[name]}")
        print("pointe labs on|off <name> changes one.")
        return
    if len(argv) != 2 or argv[0] not in ("on", "off") or argv[1] not in FEATURES:
        raise SystemExit(USAGE)
    _daemon("POST", "/voice/prefs", {f"labs.{argv[1]}": argv[0] == "on"})
    print(f"{TITLES[argv[1]]} is {argv[0]}.")


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main(sys.argv[1:])
