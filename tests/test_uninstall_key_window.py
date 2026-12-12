"""`pointe uninstall` closes a `pointe key` window still open. The page's Add a voice opens one on a Mac; the clean-install
job saw its process outlive the uninstall of the install it ran from."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.keychain  # uninstall.py and keys.py can run the keychain tool; these tests never reach it

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import keys  # noqa: E402
from pointe import uninstall  # noqa: E402


def test_an_open_key_window_is_an_item_that_closes_it(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    window = subprocess.Popen(["sleep", "120"])
    (tmp_path / keys.WINDOW).write_text(str(window.pid))
    try:
        item = uninstall.key_window_item()
        assert item is not None and "key window" in item.what
        assert uninstall.remove(item) == "done"
        assert window.wait(timeout=10) is not None, "the window is closed"
    finally:
        window.kill()


def test_no_window_open_is_no_item(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    assert uninstall.key_window_item() is None
    gone = subprocess.Popen(["true"])
    gone.wait()
    (tmp_path / keys.WINDOW).write_text(str(gone.pid))  # a window that closed without taking its file away
    assert uninstall.key_window_item() is None


def test_the_window_writes_its_process_while_it_waits_and_takes_it_away(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(keys, "on_a_mac", lambda: True)
    seen = []

    class Dialog:
        def __init__(self, *a, **k):
            self.pid, self.returncode = 4242, 1

        def communicate(self, timeout=None):
            seen.append((tmp_path / keys.WINDOW).read_text())
            return "", ""

    monkeypatch.setattr(keys.subprocess, "Popen", Dialog)
    assert keys.ask("gemini") is None  # closed with nothing typed
    assert seen == ["4242"] and not (tmp_path / keys.WINDOW).exists()
