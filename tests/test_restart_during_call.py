"""A restart, a key save and an update never end a live call unasked. `pointe key` restarted Pointe on the new key, and
`pointe restart` and `pointe update` stopped it, whatever call was up: a person on a call from their phone was cut off
by a command an agent ran in a terminal. Each now says which call is live and leaves Pointe running, unless told
--during-call (or --force)."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import doctor  # noqa: E402
from pointe import keys  # noqa: E402
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

ON_A_CALL = {"connected": True, "call_from": "iphone", "active": "lantern"}


@pytest.fixture
def daemon_answers(monkeypatch):
    answer = {"status": dict(ON_A_CALL)}
    monkeypatch.setattr(doctor, "running_status", lambda: answer["status"])
    return answer


@pytest.fixture
def stops(monkeypatch):
    ran = []
    monkeypatch.setattr(keys.subprocess, "run", lambda argv, *a, **k: ran.append(argv) or subprocess.CompletedProcess(argv, 0))
    return ran


def test_the_live_call_is_named(daemon_answers):
    assert keys.live_call() == "A call from the iPhone is live, on lantern"
    daemon_answers["status"] = {"connected": True, "call_from": "mac", "active": None}
    assert keys.live_call() == "A call from the Mac app is live"
    daemon_answers["status"] = {"connected": False}
    assert keys.live_call() is None
    daemon_answers["status"] = None  # nothing runs: nothing to end
    assert keys.live_call() is None


def test_a_restart_during_a_call_is_refused_and_stops_nothing(daemon_answers, stops):
    with pytest.raises(keys.CallLive) as refused:
        keys.restart()
    assert stops == []
    said = str(refused.value)
    assert said.startswith("A call from the iPhone is live, on lantern") and "--during-call" in said


def test_a_restart_told_during_call_goes_ahead(daemon_answers, stops):
    assert keys.restart(during_call=True)
    assert [Path(argv[0]).name for argv in stops] == ["voice-daemon", "voice-daemon"]


def test_a_key_saved_during_a_call_is_kept_and_pointe_is_left_running(daemon_answers, stops, monkeypatch, capsys,
                                                                      tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(keys, "on_a_mac", lambda: True)
    monkeypatch.setattr(keys, "ask", lambda *a: "a-new-key")
    monkeypatch.setattr(keys, "check", lambda *a: (True, "works"))
    monkeypatch.setattr(keys, "save", lambda *a: None)
    monkeypatch.setattr(keys, "running", lambda: True)
    assert keys.main(["gemini", "--no-open"]) == 0
    out = capsys.readouterr().out
    assert "The Google Gemini key works. It is saved" in out and "A call from the iPhone is live" in out
    assert "pointe restart" in out and stops == []


def test_the_cli_guard_says_the_call_and_fails_and_passes_when_told(daemon_answers, capsys):
    assert keys.main(["guard"]) == 3  # 3, a call: bin/pointe reads any other failure as the check failing
    assert capsys.readouterr().out.startswith("A call from the iPhone is live")
    assert keys.main(["guard", "--during-call"]) == 0 and keys.main(["guard", "--force"]) == 0
    daemon_answers["status"] = {"connected": False}
    assert keys.main(["guard"]) == 0


def test_pointe_restart_and_update_ask_the_guard_unless_told():
    """The two commands in bin/pointe that stop a running Pointe go through the guard first."""
    script = (ROOT / "bin" / "pointe").read_text()
    restart = script[script.index("  restart) #"):script.index("\n  uninstall) exec")]
    update = script[script.index("  update)  #"):script.index("\n  version|")]
    guard = script[script.index("live_call() {"):script.index("\n}\n", script.index("live_call() {"))]
    assert "keys.py\" guard" in guard, guard
    for block in (restart, update):
        assert "if live_call " in block, block[:300]


def _bin(tmp_path):
    """bin/pointe and bin/uv-sync beside a fake running voice-daemon, and a fake uv whose guard says a call is live
    unless told --during-call (the guard's own logic is tested above)."""
    import shutil

    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("pointe", "uv-sync"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    calls = tmp_path / "calls"
    (bin_ / "voice-daemon").write_text(f'#!/bin/bash\necho "daemon $*" >> {calls}\n[ "$1" = status ] && echo "running (pid 1)"\nexit 0\n')
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(f'#!/bin/bash\necho "uv $*" >> {calls}\ncase "$*" in *"keys.py guard"*--during-call*) exit 0 ;; '
                             '*"keys.py guard"*) echo "A call from the iPhone is live, on lantern: restarting ..."; exit 3 ;; '
                             'esac\nexit 0\n')
    for f in (*bin_.iterdir(), fake / "uv"):
        f.chmod(0o755)
    return bin_ / "pointe", calls, {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)}


def test_pointe_restart_during_a_call_stops_nothing_and_says_the_call(tmp_path):
    pointe, calls, env = _bin(tmp_path)
    got = subprocess.run([str(pointe), "restart"], env=env, capture_output=True, text=True)
    assert got.returncode == 3 and "A call from the iPhone is live" in got.stderr  # 3: install.sh keeps the old folder
    assert "daemon stop" not in calls.read_text()


def test_pointe_restart_during_call_ends_it_when_told(tmp_path):
    pointe, calls, env = _bin(tmp_path)
    got = subprocess.run([str(pointe), "restart", "--during-call"], env=env, capture_output=True, text=True)
    assert got.returncode == 0 and calls.read_text().splitlines()[-2:] == ["daemon stop", "daemon ensure"]


def test_the_status_says_where_the_call_is_from(d):
    assert client_for(d).get("/voice/status").json()["call_from"] is None  # no call up


def test_a_node_is_restarted_while_its_hubs_call_is_up(daemon_answers, stops):
    """A node's status says connected while the hub's call is up, and the node's restart was refused with "restarting
    Pointe now would end it": the call is the hub's, and goes on. The node's sessions come back once it is up again."""
    daemon_answers["status"] = {"node": True, "hub": "studio", "link": "up", "connected": True}
    assert keys.live_call() is None
    assert keys.restart()
    assert [Path(argv[0]).name for argv in stops] == ["voice-daemon", "voice-daemon"]


# ---------- the page's Add key and Use this setup: they end a live call only when the person said yes ----------

@pytest.fixture
def page(d, monkeypatch):
    from fastapi.testclient import TestClient

    ran = []
    monkeypatch.setattr(d, "_run_on_the_mac", lambda *commands: ran.append(commands))
    monkeypatch.setattr(d.vendors, "saved", lambda vendor: True)
    monkeypatch.setattr(d.sys, "platform", "darwin")
    return TestClient(d.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": d.PAGE_KEY}), ran


def _on_a_call(d, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(d.state, "conn", SimpleNamespace())
    monkeypatch.setattr(d.state, "phone_socket", object())  # the call is the iPhone's


@pytest.mark.parametrize("path, body", [("/voice/key", {"vendor": "gemini"}), ("/voice/setup", {"id": "two"})])
def test_a_page_change_during_a_call_the_person_did_not_confirm_is_refused_with_the_call(d, page, monkeypatch, path, body):
    c, ran = page
    _on_a_call(d, monkeypatch)
    got = c.post(path, json=body)
    assert got.status_code == 409 and ran == []
    assert got.json()["detail"].startswith("A call from the iPhone is live") and "--during-call" in got.json()["detail"]


@pytest.mark.parametrize("path, body, command", [
    ("/voice/key", {"vendor": "gemini"}, ["key", "gemini"]),
    ("/voice/setup", {"id": "two"}, ["setup", "two", "--restart"]),
])
def test_a_page_change_ends_a_call_only_when_told_during_call(d, page, monkeypatch, path, body, command):
    c, ran = page
    assert c.post(path, json=body).json() == {"ok": True}  # no call: nothing to end, and nothing said may end one
    assert ran[-1] == ([str(d.POINTE_CLI), *command],)
    _on_a_call(d, monkeypatch)
    assert c.post(path, json={**body, "during_call": True}).json() == {"ok": True}
    assert ran[-1] == ([str(d.POINTE_CLI), *command, "--during-call"],)
