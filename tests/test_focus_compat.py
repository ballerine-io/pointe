"""Old apps (0.12, 0.13) keep working with a focus of several sessions: they know two modes and read `mode` as a
string. They never see a third value: with a set chosen they show All sessions with the held badge. Their mode toggle
clears the set, and a tap on a session replaces it. A registry file from before sets loads as it did."""

import json
import sys
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import add, client_for, d  # noqa: E402,F401

from pointe.sessions import Registry, Session  # noqa: E402

# The keys a 0.12 or 0.13 app reads from /voice/status and from each session row (API.swift Status, Session): their
# names and types must not change. New keys are added beside them.
OLD_STATUS = {"active": (str, type(None)), "connected": bool, "mode": str, "held": dict, "sessions": list, "talk": list,
              "watching": int}
OLD_ROW = {"id": str, "name": str, "harness": str, "working": bool, "waiting": bool, "machine": str, "online": bool}


def _three(d):
    for sid, name in (("a", "alpha"), ("b", "beta"), ("c", "gamma")):
        add(d, sid, name)
    d.REGISTRY.set_active("a")


def test_the_old_wire_shape_holds_with_a_set(d):
    _three(d)
    d.REGISTRY.set_focus(["a", "b"])
    s = client_for(d).get("/voice/status").json()
    for key, kind in OLD_STATUS.items():
        assert isinstance(s[key], kind), (key, s[key])
    assert s["mode"] in ("orchestrator", "session") and s["mode"] == "orchestrator"
    for row in s["sessions"]:
        for key, kind in OLD_ROW.items():
            assert isinstance(row[key], kind), (key, row)
    assert s["active"] == "alpha"


def test_one_session_is_still_mode_session_on_the_wire(d):
    _three(d)
    d.REGISTRY.mode = "session"
    s = client_for(d).get("/voice/status").json()
    assert s["mode"] == "session" and s["mode_shown"] == "One session" and s["focus"] == [{"id": "a", "name": "alpha"}]


def test_an_old_apps_toggle_and_tap_still_work(d):
    _three(d)
    d.REGISTRY.set_focus(["a", "b"])
    assert client_for(d).post("/voice/mode", json={"mode": "session"}).json() == {"mode": "session"}
    assert d.REGISTRY.focus == ["a"]
    d.REGISTRY.set_focus(["a", "b"])
    assert client_for(d).post("/voice/switch", json={"name": "gamma"}).json() == {"active": "gamma"}
    assert d.REGISTRY.focus == ["c"]


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data))


def _sessions(path: Path, *ids: str) -> list[dict]:
    return [{"id": i, "name": f"s-{i}", "cwd": "/w", "harness": "opencode", "pid": 0} for i in ids]


def _alive(monkeypatch):
    monkeypatch.setattr(Session, "alive", lambda self: True)


def test_a_registry_file_from_0_12_loads_session_mode_as_a_focus_of_one(tmp_path, monkeypatch):
    _alive(monkeypatch)
    path = tmp_path / "sessions.json"
    _write(path, {"active": "b", "mode": "session", "recent": [], "sessions": _sessions(path, "a", "b")})
    r = Registry()
    r.load(path)
    assert r.mode == "session" and r.focus == ["b"]


def test_a_set_survives_a_restart_and_an_old_reader_sees_orchestrator(tmp_path, monkeypatch):
    _alive(monkeypatch)
    path = tmp_path / "sessions.json"
    _write(path, {"active": "a", "mode": "orchestrator", "recent": [], "sessions": _sessions(path, "a", "b", "c")})
    r = Registry()
    r.load(path)
    r.set_focus(["c", "a"])
    saved = json.loads(path.read_text())
    assert saved["mode"] == "orchestrator" and saved["focus"] == ["c", "a"]  # 0.12 reads "mode" only
    again = Registry()
    again.load(path)
    assert again.focus == ["c", "a"] and again.mode == "orchestrator"


def test_a_set_whose_members_did_not_come_back(tmp_path, monkeypatch):
    _alive(monkeypatch)
    path = tmp_path / "sessions.json"
    _write(path, {"active": "a", "mode": "orchestrator", "focus": ["b", "z", "y"], "recent": [],
                  "sessions": _sessions(path, "a", "b")})
    r = Registry()
    r.load(path)
    assert r.focus == ["b"] and r.mode == "session" and r.active_id == "b"  # one left: One session on it
    _write(path, {"active": "a", "mode": "orchestrator", "focus": ["z", "y"], "recent": [], "sessions": _sessions(path, "a")})
    r = Registry()
    r.load(path)
    assert r.focus == [] and r.mode == "orchestrator"


def test_a_damaged_focus_in_the_file_is_all_sessions(tmp_path, monkeypatch):
    _alive(monkeypatch)
    path = tmp_path / "sessions.json"
    _write(path, {"active": "a", "mode": "orchestrator", "focus": "a,b", "recent": [], "sessions": _sessions(path, "a", "b")})
    r = Registry()
    r.load(path)
    assert r.focus == []


def test_setting_mode_the_old_way_still_pins_and_clears(d):
    _three(d)
    d.REGISTRY.set_focus(["a", "b"])
    d.REGISTRY.mode = "session"
    assert d.REGISTRY.focus == ["a"]
    d.REGISTRY.mode = "orchestrator"
    assert d.REGISTRY.focus == []
