"""The realtime voice fronts (Gemini Live, OpenAI Realtime) are gone: the brain, ears and mouth are the one voice.
CLAUDE_VOICE_FRONT set to anything but `brain` stops a start with one line and no traceback, at the doctor's preflight
(what `pointe start` runs first) and at the daemon's own start (a daemon started by hand, or by a rig)."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
import doctor  # noqa: E402
import vendors  # noqa: E402


@pytest.mark.parametrize("front", ["gemini", "openai"])
def test_the_daemon_stops_its_start_with_one_line(tmp_path, front):
    (tmp_path / "token").write_text("synthetic-token")
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "CLAUDE_VOICE_FRONT": front}
    got = subprocess.run([sys.executable, str(ROOT / "pointe" / "daemon.py"), "--port", "7897"], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=90)
    assert got.returncode == 1 and got.stdout == "" and "Traceback" not in got.stderr
    plain = re.sub(r"\x1b\[[0-9;]*m", "", got.stderr)  # the log may be coloured
    said = [line for line in plain.strip().splitlines() if "| pipecat:<module>" not in line]  # its import banner
    assert said == [vendors.front_refused(front)]


@pytest.mark.parametrize("front", ["gemini", "openai", "native"])
def test_the_preflight_stops_the_start_with_the_same_line(tmp_path, monkeypatch, capsys, front):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_VOICE_FRONT", front)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))  # no Keychain
    assert doctor.preflight() == 1
    assert capsys.readouterr().out.splitlines()[0] == vendors.front_refused(front)


@pytest.mark.parametrize("front", ["brain", ""])
def test_the_brain_or_no_front_is_not_refused(front):
    vendors.refuse_front(front)


def test_the_line_names_the_setting_and_the_fix_in_one_line():
    line = vendors.front_refused("gemini")
    assert "CLAUDE_VOICE_FRONT=gemini" in line and "Unset CLAUDE_VOICE_FRONT" in line
    assert "\n" not in line and "—" not in line
