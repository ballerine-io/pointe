"""Labs (Settings, Labs): meeting mode, people on a shared machine, and challenge. Each is a saved setting the daemon
enforces, so a screen that hides it and a voice or a script that asks for it agree.

A new state folder starts with all three off. A folder that already used one keeps it on: `seed` decides once, from
what the folder holds, and writes all three, so later evidence (the first call, a first meeting) changes nothing and the
owner's own choice is never overwritten. A Prefs with no word on them (an older prefs.json the seed has not seen yet, a
test's own) leaves them on, as before Labs existed.

    meeting    on when the consent step was accepted once, or a meeting's notes were exported (meetings/)
    people     on when people.json lists a person (a machine of the owner's own, grant "mine", is not a person)
    challenge  on when Pointe has answered someone on this Mac (first-hello): a challenge leaves nothing on disk, so
               any install that had a call keeps the button it had
"""

import json
from pathlib import Path

FEATURES = ("meeting", "people", "challenge")
KEYS = tuple(f"labs.{name}" for name in FEATURES)

# What the voice, the page and the apps say when one is off. The page and both apps show these words (LABS_COPY in
# ui_labs.html, LabsCopy in Labs.swift; tests/test_labs.py).
REFUSALS = {
    "meeting": "Meeting mode is off. Turn it on in Settings, Labs.",
    "people": "People on this machine is off. Turn it on in Settings, Labs, to invite a person.",
    "challenge": "Challenge is off. Turn it on in Settings, Labs.",
}


def seed(prefs, state_dir: Path) -> None:
    """Once per state folder: write all three from what the folder shows was used. A folder where any of them was
    written already is left as it is."""
    if any(key in prefs.values for key in KEYS):
        return
    prefs.update({"labs.meeting": _met(prefs, state_dir), "labs.people": _has_people(state_dir),
                  "labs.challenge": (state_dir / "first-hello").exists()}, by="pointe")


def _met(prefs, state_dir: Path) -> bool:
    if prefs.get("meeting.consented"):
        return True
    try:
        return any((state_dir / "meetings").iterdir())
    except OSError:
        return False


def _has_people(state_dir: Path) -> bool:
    try:
        people = json.loads((state_dir / "people.json").read_text()).get("people") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return any(isinstance(p, dict) and p.get("grant") != "mine" for p in people.values())


def on(prefs, name: str) -> bool:
    return bool(prefs.get(f"labs.{name}"))


def refusal(prefs, name: str) -> str | None:
    """None while the feature is on, else the words that say where to turn it on."""
    return None if on(prefs, name) else REFUSALS[name]


def status(prefs) -> dict:
    """What /voice/status adds: each feature on or off. A client that finds no `labs` shows everything (an older Mac)."""
    return {"labs": {name: on(prefs, name) for name in FEATURES}}
