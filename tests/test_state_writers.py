"""phones.json, nodes.json and people.json have two writers: the daemon, which saves from memory, and `pointe pair
rotate` or `off` in a terminal, which signs everyone out. The daemon re-reads a file that changed before each use,
but a save that came between that check and its write put back a phone, machine or person just signed out. Both now
write under one lock on the state folder, and the daemon writes only over the file it last read."""

import contextlib
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import guests  # noqa: E402
from pointe import hub_nodes  # noqa: E402
from pointe import pair  # noqa: E402
from pointe import phone_pairing  # noqa: E402
from pointe import statefile  # noqa: E402


def _phones(tmp_path):
    phones = phone_pairing.Phones(tmp_path)
    phones.mint("iPhone", "device-1", "10.0.0.2")
    assert phones.status()["paired"]
    return phones


def test_a_phone_signed_out_in_a_terminal_is_not_saved_back(tmp_path):
    phones = _phones(tmp_path)
    (tmp_path / "phones.json").unlink()  # pointe pair rotate, between the daemon's check and its save
    phones._save()
    assert not (tmp_path / "phones.json").exists() or not json.loads((tmp_path / "phones.json").read_text())["paired"]
    assert not phones.status()["paired"]


def test_a_machine_signed_out_in_a_terminal_is_not_saved_back(tmp_path):
    nodes = hub_nodes.NodesRegistry(tmp_path / "nodes.json")
    nodes.add("devbox", "linux")
    hub_id = nodes.hub_id
    statefile.write_private(tmp_path / "nodes.json", json.dumps({"hub_id": hub_id, "nodes": []}))
    nodes.save()
    assert json.loads((tmp_path / "nodes.json").read_text())["nodes"] == []
    assert nodes.by_name("devbox") is None and nodes.hub_id == hub_id


def test_a_person_signed_out_in_a_terminal_is_not_saved_back(tmp_path):
    people = guests.People(tmp_path / "people.json")
    people.add("Dana", "send", "10.0.0.3", [], time.time())
    statefile.write_private(tmp_path / "people.json", json.dumps({"people": {}, "private": []}))
    people.save()
    assert json.loads((tmp_path / "people.json").read_text())["people"] == {}
    people.refresh()
    assert people.people == {}


def test_the_terminals_sign_out_waits_for_the_daemons_write(tmp_path, monkeypatch):
    monkeypatch.setattr(pair, "STATE", tmp_path)
    _phones(tmp_path)
    done = []
    with statefile.locked(tmp_path):
        signing_out = threading.Thread(target=lambda: done.append(pair._sign_everyone_out()))
        signing_out.start()
        time.sleep(0.3)
        assert not done and (tmp_path / "phones.json").exists(), "it waited for the lock"
    signing_out.join(5)
    assert done and not (tmp_path / "phones.json").exists()


def test_the_lock_file_is_private(tmp_path):
    with statefile.locked(tmp_path):
        pass
    assert oct((tmp_path / ".state.lock").stat().st_mode)[-3:] == "600"


def test_a_write_over_a_file_that_changed_since_it_was_read_is_refused(tmp_path):
    path = tmp_path / "x.json"
    statefile.write_private(path, "one")
    seen = statefile.signature(path)
    assert statefile.write_if_unchanged(path, "two", seen) and path.read_text() == "two"
    assert statefile.write_if_unchanged(path, "three", seen) is None and path.read_text() == "two"
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    assert statefile.write_if_unchanged(path, "four", None) and path.read_text() == "four"


def test_a_sign_out_while_people_json_is_read_is_not_saved_over(tmp_path, monkeypatch):
    """The file's identity is taken before it is read: one replaced in between is read again before any save."""
    path = tmp_path / "people.json"
    people = guests.People(path)
    dana = people.add("Dana", "send", "10.0.0.3", [], time.time())
    statefile.write_private(path, json.dumps({"people": {dana["id"]: dana}, "private": ["s0"]}))  # changed: read again
    real = guests.People._load

    def load(self):
        real(self)
        statefile.write_private(path, json.dumps({"people": {}, "private": []}))  # pointe pair rotate, mid-read

    monkeypatch.setattr(guests.People, "_load", load)
    people.refresh()
    monkeypatch.undo()
    people.save()
    assert json.loads(path.read_text())["people"] == {}


def test_the_lock_makes_a_state_folder_that_is_not_there_yet(tmp_path):
    with statefile.locked(tmp_path / "never-set-up"):
        pass
    assert oct((tmp_path / "never-set-up").stat().st_mode)[-3:] == "700"


def test_settings_changed_after_a_sign_out_in_a_terminal_are_kept(tmp_path):
    path = tmp_path / "people.json"
    people = guests.People(path)
    people.add("Dana", "send", "10.0.0.3", [], time.time())
    statefile.write_private(path, json.dumps({"people": {}, "private": []}))  # pointe pair rotate
    host = type("Host", (), {"people": people, "settings": property(lambda self: guests.settings_of(self.people.settings)),
                             "record": lambda self, line: None})()
    assert guests.HostSide.set_settings(host, {"approve": "off"})["approve"] == "off"
    assert json.loads(path.read_text())["settings"] == {"approve": "off"}
