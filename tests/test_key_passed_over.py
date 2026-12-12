"""A refused key passed over at start is said on the call screen, not only in the log, the doctor and Settings: the
start chose another vendor in its place, and the person sees Listening with no word of why the voice changed.

One line, from the daemon's `problem`, which the page, the Mac app and the iPhone app all show under the call's state."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import setups  # noqa: E402
from pointe import vendors  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401


@pytest.fixture
def keys(tmp_path, monkeypatch):
    """A state folder of its own, no Keychain, and synthetic keys in the environment."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_READER", "CLAUDE_VOICE_CHECKER", "CLAUDE_VOICE_EARS",
                "CLAUDE_VOICE_MOUTH", "CLAUDE_VOICE_LOCAL_ONLY", "CLAUDE_VOICE_VOICE_LOCAL"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai")
    return tmp_path


def test_no_key_passed_over_says_nothing(keys):
    assert vendors.resolve().passed == {}
    assert vendors.passed_over_line(vendors.resolve()) is None


def test_a_refused_key_passed_over_names_the_vendor_what_runs_instead_and_the_fix(keys):
    vendors.note_refused("anthropic")
    s = vendors.resolve()
    assert s.brain.startswith("openai:") and s.passed.get("brain") == "anthropic"
    line = vendors.passed_over_line(s)
    assert line.startswith("The Anthropic key was refused, so OpenAI is used to think")
    assert "Settings, Model keys" in line and "pointe key anthropic" in line
    assert "—" not in line and line.count("Anthropic") == 1, "one line, however many roles it stood in for"


def test_the_line_ends_when_the_refusal_does(keys):
    vendors.note_refused("anthropic")
    s = vendors.resolve()
    vendors.clear_refused("anthropic")  # a new key saved, or pointe key check found it works
    assert vendors.passed_over_line(s) is None


def test_a_refused_optional_key_that_gave_way_inside_its_setup_is_said_too(keys, monkeypatch):
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic-elevenlabs")
    setups.choose("soniox-openai")
    vendors.note_refused("elevenlabs")
    s = vendors.resolve()
    assert s.passed.get("mouth") == "elevenlabs"
    assert vendors.passed_over_line(s).startswith("The ElevenLabs key was refused, so Soniox is used to speak")


def test_a_refused_key_with_nothing_in_its_place_is_not_passed_over(keys, monkeypatch):
    """Its refusal is said where it fails (key_refused), with Fix the key: not as a choice that was made."""
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")  # hears and speaks; no stand-in for the text models
    vendors.note_refused("anthropic")
    assert vendors.resolve().brain.startswith("anthropic:") and vendors.resolve().passed == {}


def test_the_daemon_shows_it_on_the_call_screen_under_a_working_call(d, keys, monkeypatch):
    vendors.note_refused("anthropic")
    s = vendors.resolve()
    monkeypatch.setattr(d, "_setup", s)
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    assert d.current_problem() == vendors.passed_over_line(s)
    assert d.key_refused() is None, "the call works: the title stays Listening, never Cannot answer you"


def test_a_problem_of_the_call_itself_is_said_over_it(d, keys, monkeypatch):
    import time

    vendors.note_refused("anthropic")
    monkeypatch.setattr(d, "_setup", vendors.resolve())
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    monkeypatch.setattr(d, "_problem", (time.time(), "OpenAI is out of quota."))
    assert d.current_problem() == "OpenAI is out of quota."


def test_no_setup_yet_shows_no_line(d, keys, monkeypatch):
    monkeypatch.setattr(d, "_setup", None)
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    assert d.current_problem() is None, "the status must not resolve the setup (a Keychain read) to say it"


def test_the_page_and_both_apps_show_the_daemons_line_as_it_is():
    """Parity: one sentence, written once in vendors.py. The page puts status.problem under the state; the Mac app and
    the iPhone app share CallView, which shows status.problem as the Mac's line on each of its two screens, and on the
    iPhone's inbox home (its line and the action beside it)."""
    page = (ROOT / "pointe" / "ui.html").read_text()
    assert re.search(r"text\('problem',[^;]*s\.problem", page)
    call = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "CallView.swift").read_text()
    assert len(re.findall(r"shownProblem\(screen: problem, call: [^)]*mac: status\?\.problem\)", call)) == 4
    api = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "API.swift").read_text()
    assert re.search(r"var problem: String\?", api)
