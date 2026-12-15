"""Pointe never asks macOS to store a secret where no keychain exists. `security add-generic-password` in a process
whose HOME has no ~/Library/Keychains (a bench's throwaway home) made macOS show "Keychain Not Found" with a "Reset To
Defaults" button on the owner's screen (bench/agents/direct.py, 2026-11-29: an OpenClaw agent's device key)."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import agents  # noqa: E402
from pointe import keys  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def security_calls(monkeypatch):
    """Every `security` (or any other) child process the code under test would start: recorded, never run."""
    calls: list = []

    def run(argv, *a, **k):
        calls.append(argv)
        raise AssertionError(f"a child process was started: {argv}")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(keys, "on_a_mac", lambda: True)
    return calls


def test_a_home_with_no_keychain_is_refused_before_security_runs(tmp_path, monkeypatch, security_calls):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert keys.save("pointe.agent.mika.device", "made-up-device-key") == keys.NO_KEYCHAIN
    (tmp_path / "Library" / "Keychains").mkdir(parents=True)
    assert keys.save("pointe.agent.mika.device", "made-up-device-key") == keys.NO_KEYCHAIN, "the folder alone is no keychain"
    assert security_calls == []


def test_a_keychain_file_that_does_not_exist_is_refused_before_security_runs(tmp_path, security_calls):
    assert keys.save("pointe.made-up", "made-up-key", keychain=str(tmp_path / "gone.keychain-db")) \
        == "the keychain file to save it in does not exist"
    assert security_calls == []


def test_with_a_login_keychain_the_save_goes_on(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Library" / "Keychains").mkdir(parents=True)
    (tmp_path / "Library" / "Keychains" / "login.keychain-db").write_bytes(b"")
    assert keys.no_keychain() is None


def test_an_agents_device_key_is_not_saved_where_no_keychain_exists(tmp_path, monkeypatch):
    """The path that showed the dialog: the device key is made, cannot be kept, and the agent is reached without one."""
    from pointe import vendors

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(keys, "on_a_mac", lambda: True)
    monkeypatch.setattr(vendors, "from_store", lambda item, timeout=5: None)
    monkeypatch.setattr(agents, "_absent", lambda item: True)
    started: list = []
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: started.append(argv))
    assert agents.device_key(agents.Agent(name="mika", kind="openclaw", url="http://127.0.0.1:1")) is None
    assert started == []


def test_the_bench_daemons_never_write_to_a_keychain():
    """The live benches run the real daemon with a throwaway HOME: they replace the device key and the save itself."""
    source = (ROOT / "bench" / "agents" / "voice.py").read_text()
    assert "agent_harness.DEVICE = lambda agent: None" in source and "keys.save = lambda" in source
    assert "agent_harness.DEVICE_TOKEN = lambda agent: None" in source and "KEEP_DEVICE_TOKEN = lambda" in source
