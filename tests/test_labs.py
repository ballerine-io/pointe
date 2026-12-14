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
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import guests  # noqa: E402
from pointe import labs  # noqa: E402
from pointe.hub_nodes import NO_SUCH_INVITE  # noqa: E402
from pointe.prefs import Prefs  # noqa: E402
from pointe import nodelink  # noqa: E402
from test_guests import FakeVoice, add, invite, linked, served, world  # noqa: E402,F401  (fixtures)
from test_hub_nodes import run  # noqa: E402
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


ON = {"meeting": True, "people": True, "challenge": True}


def test_an_install_that_had_a_call_keeps_all_three(tmp_path):
    (tmp_path / "first-hello").write_text("")
    assert _seeded(tmp_path) == ON


def test_a_folder_with_calls_but_no_first_hello_keeps_all_three(tmp_path):
    """An install from before the first-hello file: its journal says it had calls."""
    (tmp_path / "journal.jsonl").write_text('{"kind": "heard"}\n')
    assert _seeded(tmp_path) == ON


def test_meeting_notes_or_people_without_a_call_are_not_an_existing_user(tmp_path):
    """The rule is the call, not each feature's own trace (the integrator's decision, 2026-12-06)."""
    (tmp_path / "meetings").mkdir()
    (tmp_path / "meetings" / "2026-11-30-1000-pricing.md").write_text("# Pricing review\n")
    people = {"p1": {"id": "p1", "name": "Dana", "grant": "watch"}}
    (tmp_path / "people.json").write_text(json.dumps({"people": people, "private": []}))
    assert _seeded(tmp_path) == OFF


def test_the_seed_decides_once_and_never_overrides_the_owner(tmp_path):
    assert _seeded(tmp_path) == OFF
    (tmp_path / "first-hello").write_text("")  # the first call comes later: the new install keeps them off
    assert _seeded(tmp_path) == OFF
    Prefs(tmp_path / "prefs.json").update({"labs.meeting": True})
    assert _seeded(tmp_path)["meeting"] is True, "turned on in Labs: kept across restarts"


def test_a_prefs_file_with_no_word_on_labs_leaves_them_on(tmp_path):
    """An older prefs.json before the seed runs, and every Prefs a test makes: as before Labs existed."""
    assert labs.status(Prefs(tmp_path / "prefs.json"))["labs"] == {"meeting": True, "people": True, "challenge": True}


def _start_daemon(tmp_path) -> tuple[dict, dict]:
    """The daemon itself, started against the folder as an install starts it (main(), the server's run left out):
    what PREFS held after the import, and the labs after main()."""
    (tmp_path / "token").write_text("test-token")
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "POINTE_LINK_DIR": str(tmp_path / "link"),
           "POINTE_SYSTEM_APPLICATIONS": str(tmp_path / "Applications"), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"}
    code = ("import sys, json; sys.path[:0] = ['pointe', '.', 'tests']; import uvicorn; from pointe import daemon; from ports import free_port\n"
            "print(json.dumps(daemon.PREFS.values))\n"
            "uvicorn.Server.run = lambda self, sockets=None: None\n"
            "sys.argv = ['daemon', '--port', str(free_port())]; daemon.main()\n"
            "print(json.dumps(daemon.labs.status(daemon.PREFS)))")
    out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    imported, started = out.stdout.strip().splitlines()[-2:]
    return json.loads(imported), json.loads(started)


def test_the_daemon_seeds_a_new_state_folder_at_its_start(tmp_path):
    imported, started = _start_daemon(tmp_path)
    assert imported == {}, "an import alone wrote nothing: a test's import is not an install"
    assert started == {"labs": OFF}
    assert json.loads((tmp_path / "prefs.json").read_text()) == {f"labs.{n}": False for n in labs.FEATURES}


def test_the_daemon_keeps_all_three_for_an_old_folder_at_its_start(tmp_path):
    (tmp_path / "journal.jsonl").write_text('{"kind": "heard"}\n')
    (tmp_path / "prefs.json").write_text(json.dumps({"meeting.consented": True}))
    _, started = _start_daemon(tmp_path)
    assert started == {"labs": ON}
    assert json.loads((tmp_path / "prefs.json").read_text())["meeting.consented"] is True, "the rest of prefs kept"


@pytest.mark.parametrize("people_on", [False, True], ids=["People off", "People on"])
def test_people_invited_before_people_was_off_are_signed_out_at_the_start(tmp_path, people_on):
    """A machine where People was off before turning it off signed anyone out: the people invited then are signed out
    at the next start, as the switch signs them out now. A machine of one's own stays, and so does anybody while People
    is on."""
    (tmp_path / "journal.jsonl").write_text('{"kind": "heard"}\n')
    (tmp_path / "prefs.json").write_text(json.dumps({**{f"labs.{n}": True for n in labs.FEATURES}, "labs.people": people_on}))
    people = guests.People(tmp_path / "people.json")
    for name, grant in (("Dana", "send"), ("Sam", "watch"), ("studio", "mine")):
        people.add(name, grant, "10.0.0.9", [], 0.0)
    _start_daemon(tmp_path)
    left = sorted(p["name"] for p in json.loads((tmp_path / "people.json").read_text())["people"].values())
    assert left == (["Dana", "Sam", "studio"] if people_on else ["studio"])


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
    d.state.conn = fake_conn()
    d.PREFS.update({"labs.challenge": False})
    r = client_for(d).post("/voice/challenge", json={"action": "start"})
    assert r.status_code == 409 and r.json()["detail"] == labs.REFUSALS["challenge"] and d.state.challenge is None
    assert asyncio.run(d.start_challenge("challenge this")) == labs.REFUSALS["challenge"]
    d.PREFS.update({"labs.challenge": True})
    assert asyncio.run(d.start_challenge("challenge this")) is None and d.state.challenge is not None
    asyncio.run(d.end_challenge(verdict=False))


def test_challenge_off_is_said_word_for_word_when_asked_by_voice(d, monkeypatch, tmp_path):
    """As meeting mode's: the refusal says where to turn it on, so the brain does not paraphrase it."""
    monkeypatch.setattr(d, "PREFS", d.Prefs(tmp_path / "prefs.json"))
    d.PREFS.update({"labs.challenge": False})
    said, told = [], []
    monkeypatch.setattr(d, "_say_exactly", lambda text, tag: _record(said, text))
    monkeypatch.setattr(d, "say", lambda text, *a, **k: _record(told, text))
    assert asyncio.run(d._challenge_words("challenge this")) is True
    assert said == [labs.REFUSALS["challenge"]] and told == [] and d.state.challenge is None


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


def test_a_code_made_before_people_went_off_is_not_redeemed(world):
    """The invitee gets what any dead code gets: the owner's Settings are not theirs to read or act on."""
    made = invite(world, "Dana", "send")
    world.host.labs_refusal = lambda: labs.REFUSALS["people"]
    assert world.host.pair({"code": made["code"]}, "10.0.0.9") == (403, NO_SUCH_INVITE)
    assert world.host.people.people == {} and world.host.invite_status() is None, "nobody added, the code ended"


def test_a_machine_of_ones_own_and_a_second_voice_still_pair_while_people_is_off(world):
    mine = invite(world, "studio", "mine")
    world.host.labs_refusal = lambda: labs.REFUSALS["people"]
    assert world.host.pair({"code": mine["code"]}, "10.0.0.8")[0] == 200
    world.host.labs_refusal = lambda: None
    dana = world.host.pair({"code": invite(world, "Dana")["code"]}, "10.0.0.9")[1]["person"]
    world.host.labs_refusal = lambda: labs.REFUSALS["people"]
    again = world.host.invite("Dana", "send", lambda code, here: "pointe://machine?code=" + code, of=dana["id"])
    assert world.host.pair({"code": again["code"]}, "10.0.0.10")[0] == 200, "Dana's laptop: one person already invited"


def test_turning_people_off_signs_out_everyone_invited_and_keeps_ones_own_machines(world):
    """Each person's key goes and their link closes, as a removal closes one; a code out for another voice of theirs
    ends too. Turning it on again brings nobody back: each is invited again."""

    async def go():
        dana, sam = await linked(world, "Dana"), await linked(world, "Sam", "watch")
        studio = await linked(world, "studio", "mine")
        world.host.invite("Dana", "send", lambda code, here: "pointe://machine?code=" + code, of=dana.person["id"])
        await world.host.people_off()
        for voice in (dana, sam):
            assert await voice.recv("unpaired") is not None and await voice.recv() is None
            assert voice.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED
        assert [p["name"] for p in world.host.people.people.values()] == ["studio"]
        assert world.host.invite_status() is None, "the code for Dana's other voice ended"
        assert await studio.quiet("unpaired") and studio.person["id"] in world.host.live
        again = FakeVoice(world.host, dana.person, dana.key)  # People on again: the old key opens nothing
        assert await again.connect() is None and again.pipe.closed[0] == nodelink.CLOSE_UNAUTHORIZED
        await studio.drop()

    run(go())


def test_a_person_whose_link_takes_nothing_holds_up_nobody_else_when_people_goes_off(world, monkeypatch):
    """Every key goes at once; a link that reads nothing neither keeps another person in nor holds the switch."""
    monkeypatch.setattr(guests, "PEOPLE_OFF_WAIT_SECS", 0.2)

    async def go():
        voices = [await linked(world, name) for name in ("Ann", "Bob", "Cat")]
        stuck = asyncio.Event()

        async def never(text):
            await stuck.wait()
        voices[1].pipe.send_text = never
        await asyncio.wait_for(world.host.people_off(), 2)
        assert world.host.people.people == {}, "every key is gone, the stuck one's too"
        for voice in (voices[0], voices[2]):
            assert await voice.recv("unpaired") is not None and await voice.recv() is None
        stuck.set()

    run(go())


def test_a_removal_that_fails_fails_the_switch(world, monkeypatch):
    """A key that could not be deleted is said, never answered as done."""
    async def go():
        await linked(world, "Ann")
        monkeypatch.setattr(world.host.people, "save", lambda: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            await world.host.people_off()

    run(go())


def test_switching_people_off_ends_the_invite_out_and_signs_out_the_people_invited(d):
    d.PEOPLE.invites.make(name="Dana")
    assert d.PEOPLE.invites.outstanding
    d.PEOPLE.people.add("Dana", "send", "10.0.0.9", [], 0.0)
    d.PEOPLE.people.add("studio", "mine", "10.0.0.8", [], 0.0)
    d.PREFS.update({"labs.people": True})
    assert client_for(d).post("/voice/prefs", json={"labs.people": False}).status_code == 200
    assert not d.PEOPLE.invites.outstanding, "a code shown before stops working"
    assert d.PEOPLE.people.names() == ["studio"], "Dana is signed out; a machine of one's own stays"
    assert client_for(d).post("/voice/prefs", json={"labs.people": True}).status_code == 200
    assert d.PEOPLE.people.names() == ["studio"], "turning it on again brings nobody back"


def test_only_the_owners_screens_switch_labs(d, monkeypatch):
    before = d.PREFS.get("labs.people")
    monkeypatch.setattr(d, "_shows_invite", lambda request: False)  # a page opened over the private network
    r = client_for(d).post("/voice/prefs", json={"labs.people": not before})
    assert r.status_code == 403 and d.PREFS.get("labs.people") is before
    monkeypatch.setattr(d, "_shows_invite", lambda request: True)  # this Mac's page, or the owner's app
    assert client_for(d).post("/voice/prefs", json={"labs.people": not before}).status_code == 200
    assert d.PREFS.get("labs.people") is (not before)


# ---------- pointe labs: where an owner with no screen of their own turns them on ----------

def _cli(monkeypatch, capsys, argv, status=None):
    from pointe import hub_nodes
    calls = []

    def daemon(method, path, body=None, timeout=5):
        calls.append((method, path, body))
        return {"labs": status} if path == "/voice/status" else {}
    monkeypatch.setattr(hub_nodes, "_daemon", daemon)
    labs.main(argv)
    return calls, capsys.readouterr().out


def test_pointe_labs_lists_each_with_its_name_to_type(monkeypatch, capsys):
    calls, out = _cli(monkeypatch, capsys, [], {"meeting": True, "people": False, "challenge": False})
    assert calls == [("GET", "/voice/status", None)]
    assert out.splitlines() == ["meeting    on   Meeting mode", "people     off  People on this machine",
                                "challenge  off  Challenge me", "pointe labs on|off <name> changes one."]


def test_pointe_labs_on_saves_it_on_the_computer(monkeypatch, capsys):
    calls, out = _cli(monkeypatch, capsys, ["on", "meeting"])
    assert calls == [("POST", "/voice/prefs", {"labs.meeting": True})] and out.strip() == "Meeting mode is on."
    calls, out = _cli(monkeypatch, capsys, ["off", "people"])
    assert calls == [("POST", "/voice/prefs", {"labs.people": False})] and out.strip() == "People on this machine is off."


@pytest.mark.parametrize("argv", [["on"], ["on", "agents"], ["maybe", "meeting"], ["on", "meeting", "now"]])
def test_pointe_labs_says_how_when_the_words_are_wrong(monkeypatch, capsys, argv):
    with pytest.raises(SystemExit) as e:
        _cli(monkeypatch, capsys, argv)
    assert "pointe labs on|off meeting|people|challenge" in str(e.value)


def test_an_older_pointe_with_no_labs_says_so(monkeypatch, capsys):
    with pytest.raises(SystemExit) as e:
        _cli(monkeypatch, capsys, [], None)
    assert "no Labs" in str(e.value)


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
        assert page[f"{name}Off"] == labs.REFUSALS[name] and page[name] == labs.TITLES[name]
        assert labs.REFUSALS[name].startswith(labs.TITLES[name] + " is off."), "the refusal names the switch"
    assert not [w for w in page.values() if "—" in w], "no em-dash in what a person reads"
