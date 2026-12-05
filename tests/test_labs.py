"""Labs (pointe/labs.py, Settings, Labs): meeting mode, people on a shared machine and challenge are off in a new state
folder and stay on in one that used them; the daemon refuses each while it is off, by voice, by route and from the
command line; only the owner's screens switch them; and the page and both apps say the same words."""

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import labs  # noqa: E402
from prefs import Prefs  # noqa: E402
from test_guests import served, world  # noqa: E402,F401  (fixtures)
from test_meeting_daemon import FakeEars, _meeting_ready, _record  # noqa: E402
from test_orchestrator import client_for, d, fake_conn  # noqa: E402,F401  (d is a fixture)

OFF = {"meeting": False, "people": False, "challenge": False}


def _seeded(folder: Path) -> dict:
    prefs = Prefs(folder / "prefs.json")
    labs.seed(prefs, folder)
    return labs.status(Prefs(folder / "prefs.json"))["labs"]  # read again: saved, not only in memory


# ---------- a new state folder, and an old one ----------

def test_a_new_state_folder_has_all_three_off(tmp_path):
    assert _seeded(tmp_path) == OFF


def test_an_old_folder_with_meeting_notes_keeps_meeting_mode(tmp_path):
    (tmp_path / "meetings").mkdir()
    (tmp_path / "meetings" / "2026-11-30-1000-pricing.md").write_text("# Pricing review\n")
    assert _seeded(tmp_path) == {**OFF, "meeting": True}


def test_an_old_folder_whose_consent_step_was_accepted_keeps_meeting_mode(tmp_path):
    Prefs(tmp_path / "prefs.json").update({"meeting.consented": True})
    assert _seeded(tmp_path)["meeting"] is True


def test_an_old_folder_with_invited_people_keeps_people(tmp_path):
    people = {"p1": {"id": "p1", "name": "Dana", "grant": "watch"}, "p2": {"id": "p2", "name": "studio", "grant": "mine"}}
    (tmp_path / "people.json").write_text(json.dumps({"people": people, "private": []}))
    assert _seeded(tmp_path) == {**OFF, "people": True}


def test_a_machine_of_ones_own_is_not_a_person(tmp_path):
    people = {"p2": {"id": "p2", "name": "studio", "grant": "mine"}}
    (tmp_path / "people.json").write_text(json.dumps({"people": people, "private": []}))
    assert _seeded(tmp_path)["people"] is False


def test_an_unreadable_people_file_is_no_evidence(tmp_path):
    (tmp_path / "people.json").write_text("{not json")
    assert _seeded(tmp_path)["people"] is False


def test_an_install_that_had_a_call_keeps_challenge(tmp_path):
    (tmp_path / "first-hello").write_text("")
    assert _seeded(tmp_path) == {**OFF, "challenge": True}


def test_the_seed_decides_once_and_never_overrides_the_owner(tmp_path):
    assert _seeded(tmp_path) == OFF
    (tmp_path / "first-hello").write_text("")  # the first call comes later: the new install keeps challenge off
    assert _seeded(tmp_path)["challenge"] is False
    Prefs(tmp_path / "prefs.json").update({"labs.meeting": True})
    assert _seeded(tmp_path)["meeting"] is True, "turned on in Labs: kept across restarts"


def test_a_prefs_file_with_no_word_on_labs_leaves_them_on(tmp_path):
    """An older prefs.json before the seed runs, and every Prefs a test makes: as before Labs existed."""
    assert labs.status(Prefs(tmp_path / "prefs.json"))["labs"] == {"meeting": True, "people": True, "challenge": True}


def test_the_daemon_seeds_a_new_state_folder_at_its_start(tmp_path):
    """The daemon itself, started against a fresh state folder as a new install starts it (main(), the server's run
    left out). Importing it seeds nothing: a test's import is not an install."""
    (tmp_path / "token").write_text("test-token")
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "POINTE_LINK_DIR": str(tmp_path / "link"),
           "POINTE_SYSTEM_APPLICATIONS": str(tmp_path / "Applications"), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"}
    code = ("import sys, json; sys.path[:0] = ['pointe', '.', 'tests']; import uvicorn, daemon; from ports import free_port\n"
            "print(json.dumps(daemon.PREFS.values))\n"
            "uvicorn.Server.run = lambda self, sockets=None: None\n"
            "sys.argv = ['daemon', '--port', str(free_port())]; daemon.main()\n"
            "print(json.dumps(daemon.labs.status(daemon.PREFS)))")
    out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    imported, started = out.stdout.strip().splitlines()[-2:]
    assert json.loads(imported) == {}, "an import alone wrote nothing"
    assert json.loads(started) == {"labs": OFF}
    assert json.loads((tmp_path / "prefs.json").read_text()) == {f"labs.{n}": False for n in labs.FEATURES}


# ---------- the daemon refuses each while it is off ----------

def test_status_says_which_are_on(d):
    d.PREFS.update({"labs.meeting": False, "labs.people": True, "labs.challenge": False})
    assert client_for(d).get("/voice/status").json()["labs"] == {"meeting": False, "people": True, "challenge": False}


def test_meeting_mode_off_refuses_the_button_before_recording_consent(d, monkeypatch):
    _meeting_ready(d, monkeypatch)
    d.PREFS.update({"labs.meeting": False, "meeting.consented": False})
    r = client_for(d).post("/voice/meeting", json={"action": "start", "mode": "listening", "consent": True})
    assert r.status_code == 409 and r.json()["detail"] == labs.REFUSALS["meeting"]
    assert d.state.meeting is None and d.PREFS.get("meeting.consented") is False
    d.PREFS.update({"labs.meeting": True})
    assert client_for(d).post("/voice/meeting", json={"action": "start", "mode": "listening", "consent": True}).status_code == 200


def test_meeting_mode_off_says_where_to_turn_it_on_when_asked_by_voice(d, monkeypatch):
    _meeting_ready(d, monkeypatch)
    d.PREFS.update({"labs.meeting": False, "meeting.consented": True})
    said = []
    monkeypatch.setattr(d, "_say_exactly", lambda text, tag: _record(said, text))
    asyncio.run(d._start_meeting_by_voice("Meeting mode, listening.", "listening"))
    assert d.state.meeting is None and said == [labs.REFUSALS["meeting"]] and not FakeEars.instances


def test_challenge_off_refuses_the_button_and_the_voice(d, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "PREFS", d.Prefs(tmp_path / "prefs.json"))
    monkeypatch.setattr(d, "FRONT", "brain")
    d.state.conn = fake_conn()
    d.PREFS.update({"labs.challenge": False})
    r = client_for(d).post("/voice/challenge", json={"action": "start"})
    assert r.status_code == 409 and r.json()["detail"] == labs.REFUSALS["challenge"] and d.state.challenge is None
    assert asyncio.run(d.start_challenge("challenge this")) == labs.REFUSALS["challenge"]
    d.PREFS.update({"labs.challenge": True})
    assert asyncio.run(d.start_challenge("challenge this")) is None and d.state.challenge is not None
    asyncio.run(d.end_challenge(verdict=False))


def test_the_daemon_ties_inviting_a_person_to_the_setting(d):
    d.PREFS.update({"labs.people": False})
    assert d.PEOPLE.labs_refusal() == labs.REFUSALS["people"]
    d.PREFS.update({"labs.people": True})
    assert d.PEOPLE.labs_refusal() is None


def test_people_off_refuses_a_person_and_never_a_machine_of_ones_own(served):
    served.host.labs_refusal = lambda: labs.REFUSALS["people"]
    for grant in ("send", "watch"):
        r = served.local.post("/voice/people/invite", json={"name": "Dana", "grant": grant})
        assert r.status_code == 409 and r.text == labs.REFUSALS["people"]
    assert served.host.invite_status() is None, "no code was made"
    assert served.local.post("/voice/people/invite", json={"name": "studio", "grant": "mine"}).status_code == 200


def test_only_the_owners_screens_switch_labs(d, monkeypatch):
    before = d.PREFS.get("labs.people")
    monkeypatch.setattr(d, "_shows_invite", lambda request: False)  # a page opened over the private network
    r = client_for(d).post("/voice/prefs", json={"labs.people": not before})
    assert r.status_code == 403 and d.PREFS.get("labs.people") is before
    monkeypatch.setattr(d, "_shows_invite", lambda request: True)  # this Mac's page, or the owner's app
    assert client_for(d).post("/voice/prefs", json={"labs.people": not before}).status_code == 200
    assert d.PREFS.get("labs.people") is (not before)


# ---------- the same words everywhere ----------

def _swift(file: str, enum: str) -> dict:
    text = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / file).read_text()
    block = text[text.index(f"enum {enum}"):]
    block = block[:block.index("\n}\n")]
    return dict(re.findall(r'static let (\w+) = "((?:[^"\\]|\\.)*)"', block))


def _page(name: str) -> dict:
    text = (ROOT / "pointe" / "ui_labs.html").read_text()
    block = text[text.index(f"const {name} = {{"):]
    block = block[:block.index("};")]
    return {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block)}


def test_the_page_and_the_apps_say_the_same_words():
    page, app = _page("LABS_COPY"), _swift("Labs.swift", "LabsCopy")
    assert page == app, "ui_labs.html LABS_COPY and Labs.swift LabsCopy"
    for name in labs.FEATURES:
        assert page[f"{name}Off"] == labs.REFUSALS[name]
    assert not [w for w in page.values() if "—" in w], "no em-dash in what a person reads"
