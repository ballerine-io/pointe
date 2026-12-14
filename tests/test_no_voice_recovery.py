"""After a start with no voice (tests/test_no_voice.py): only a missing key is a step; a bad setting still stops the
start in its own words; a Keychain that will not answer is said as that, never as "no key", and is asked again on a
call or a Try again; and a key added by any route reaches the running Pointe without a restart. The Keychain's tool is never run: its answers are
given (44 is "not found")."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import doctor  # noqa: E402
from pointe import vendors  # noqa: E402
from test_no_voice import ENVS, keys, nokey  # noqa: E402,F401  (fixtures)
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)


@pytest.fixture(autouse=True)
def no_child_process(monkeypatch):
    """No test here starts a process: the Keychain's tool least of all. A test gives its answers (keychain, keys)."""
    def refuse(*a, **k):
        raise AssertionError(f"a child process was started: {a[:1]}")
    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


def keychain(monkeypatch, code: int | None, value: str = "", seen: list | None = None):
    """The Keychain's tool answers `code` (None: it does not answer in time) on a Mac."""
    monkeypatch.setattr(sys, "platform", "darwin")
    vendors._found.clear()

    def run(cmd, **kw):
        if seen is not None:
            seen.append(kw.get("timeout"))
        if code is None:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return subprocess.CompletedProcess(cmd, code, value, "")
    monkeypatch.setattr(subprocess, "run", run)


# ---------- only a missing key is a step ----------

def test_a_missing_key_is_its_own_kind_of_exit_and_a_bad_setting_is_not(keys, monkeypatch):
    with pytest.raises(vendors.MissingKey):
        vendors.resolve()
    assert issubclass(vendors.MissingKey, SystemExit), "everything that caught resolve's exit still does"
    keys("gemini")
    monkeypatch.setenv("CLAUDE_VOICE_READER", "gemni")
    with pytest.raises(SystemExit) as caught:
        vendors.resolve()
    assert not isinstance(caught.value, vendors.MissingKey) and "unknown vendor" in str(caught.value)


@pytest.mark.parametrize("role", ["CLAUDE_VOICE_READER", "CLAUDE_VOICE_EARS"])
def test_a_typo_with_no_key_stops_the_start_in_its_own_words(keys, monkeypatch, capsys, role):
    """The reader is picked first and the ears last: a typo anywhere is said before any missing key."""
    monkeypatch.setenv(role, "gemni")
    assert doctor.preflight() == 1
    out = capsys.readouterr().out
    assert f"{role}=gemni: unknown vendor" in out and "Add a voice" not in out


def test_a_typo_never_passes_for_no_voice_in_the_daemon(nokey, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_EARS", "gemni")
    with pytest.raises(SystemExit) as caught:
        nokey.setup()
    assert not isinstance(caught.value, vendors.MissingKey)
    assert not isinstance(nokey._setup, vendors.NoVoice), "a setting is not a missing key"


def test_each_of_the_three_no_key_answers_is_a_missing_key(keys, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_READER", "openai")  # chosen by hand, and its key is not there
    with pytest.raises(vendors.MissingKey):
        vendors.pick("CLAUDE_VOICE_READER", vendors.READER_ORDER)
    monkeypatch.delenv("CLAUDE_VOICE_READER")
    (tmp_path / "config.json").write_text('{"setup": "two"}')
    with pytest.raises(vendors.MissingKey):
        vendors.pick("CLAUDE_VOICE_READER", vendors.READER_ORDER)
    (tmp_path / "config.json").write_text("{}")
    vendors._CONFIG = None
    with pytest.raises(vendors.MissingKey):
        vendors.pick("CLAUDE_VOICE_READER", vendors.READER_ORDER)


# ---------- a Keychain that does not answer is not "no key" ----------

def test_only_not_found_is_no_key(monkeypatch):
    keychain(monkeypatch, 44)
    assert vendors.from_keychain("pointe.gemini-api-key") is None
    keychain(monkeypatch, 0, "synthetic\n")
    assert vendors.from_keychain("pointe.gemini-api-key") == "synthetic"
    for code in (51, 36, 128):  # 51: denied; 36: locked; anything else: not a "not found"
        keychain(monkeypatch, code)
        with pytest.raises(vendors.KeyUnreadable):
            vendors.from_keychain("pointe.gemini-api-key")
    keychain(monkeypatch, None)
    with pytest.raises(vendors.KeyUnreadable):
        vendors.from_keychain("pointe.gemini-api-key")


def test_a_read_from_the_loop_waits_seconds_and_only_a_recheck_waits_a_minute(nokey, monkeypatch):
    """The status, the Voices sheet and a meeting read keys on the daemon's loop: a minute there freezes approvals and
    holds. Only a recheck (off the loop) and a key save wait for the owner to allow the read."""
    seen = []
    keychain(monkeypatch, 44, seen=seen)
    assert not vendors.has("gemini")
    assert seen and set(seen) == {vendors.READ_SECS.get()} and vendors.READ_SECS.get() == 5
    assert nokey.no_voice()["vendor"] == "gemini" and set(seen) == {5}, "the start and the status: on the loop"
    seen.clear()
    assert asyncio.run(nokey.recheck_voice())["vendor"] == "gemini"
    assert seen and set(seen) == {vendors.KEY_READ_SECS} and vendors.KEY_READ_SECS == 60
    seen.clear()
    assert not vendors.has("gemini"), "the minute stays inside the recheck's thread"
    assert set(seen) == {5}


def test_an_unreadable_keychain_says_so_with_the_one_thing_to_do(keys, monkeypatch, capsys):
    keychain(monkeypatch, 51)
    assert vendors.has("gemini") is False, "a screen asking whether a key is there gets an answer"
    with pytest.raises(vendors.KeyUnreadable) as caught, vendors.strict_reads():
        vendors.has("gemini")
    got = vendors.unreadable_voice(caught.value)
    assert got["vendor"] == "gemini" and got["keychain"] is True
    assert got["line"].startswith("Pointe could not read its Gemini key from the Keychain")
    assert "unlock" in got["line"].lower() and "Always Allow" in got["line"]
    assert doctor.preflight() == 0, "Pointe starts, and asks the Keychain again later"
    out = capsys.readouterr().out
    assert "Pointe could not read its" in out and "key from the Keychain" in out and "Add a voice" not in out


def test_what_hides_keys_from_the_log_never_fails_on_a_locked_keychain(keys, monkeypatch):
    keychain(monkeypatch, 51)
    assert vendors.known_keys() == [] and vendors.saved("gemini") is False


# ---------- a key added by any route reaches the running Pointe ----------

from fastapi.testclient import TestClient  # noqa: E402

BEARER = {"authorization": "Bearer secret"}


def test_a_key_saved_while_pointe_runs_without_a_voice_is_found_on_a_recheck(nokey, monkeypatch):
    assert nokey.no_voice()["vendor"] == "gemini"
    monkeypatch.setenv(ENVS["gemini"], "synthetic-gemini")  # `pointe key gemini --no-restart`, or any other route
    assert nokey.no_voice()["vendor"] == "gemini", "kept between rechecks: the status asks twice a second"
    assert asyncio.run(nokey.recheck_voice()) is None
    assert nokey.no_voice() is None and isinstance(nokey._setup, vendors.Setup)


def test_the_page_and_the_mac_app_recheck_on_focus(nokey, monkeypatch):
    c = client_for(nokey)
    assert c.post("/voice/recheck", json={}, headers=BEARER).json() == {"no_voice": nokey.no_voice()}
    monkeypatch.setenv(ENVS["gemini"], "synthetic-gemini")
    assert c.post("/voice/recheck", json={}, headers=BEARER).json() == {"no_voice": None}
    assert c.get("/voice/status", headers=BEARER).json()["no_voice"] is None


def test_a_recheck_with_a_voice_changes_nothing(d):
    before = d.setup()
    assert asyncio.run(d.recheck_voice()) is None and d.setup() is before


def test_a_call_asks_once_more_before_it_refuses(nokey, monkeypatch):
    links = []

    def link(*a, **k):
        links.append(a)
        raise RuntimeError("stop here: the call got past the voice check")
    monkeypatch.setattr(nokey.calllink, "CallLink", link)
    assert nokey.no_voice()["vendor"] == "gemini"
    monkeypatch.setenv(ENVS["gemini"], "synthetic-gemini")
    with pytest.raises(RuntimeError, match="got past the voice check"):
        with client_for(nokey).websocket_connect("ws://127.0.0.1:7860/voice/call") as ws:
            ws.receive_text()
    assert links, "the key saved after the start was found by the call itself"


def test_a_locked_keychain_is_said_and_asked_again_never_kept_as_no_key(nokey, monkeypatch):
    keychain(monkeypatch, 51)
    got = nokey.no_voice()
    assert got["keychain"] is True and "could not read its" in got["line"]
    s = client_for(nokey).get("/voice/status", headers=BEARER).json()["no_voice"]
    assert s == got
    keychain(monkeypatch, 0, "synthetic-key")  # unlocked, or Always Allow chosen, then Try again
    assert client_for(nokey).post("/voice/recheck", json={}, headers=BEARER).json() == {"no_voice": None}
    assert nokey.no_voice() is None


def test_a_refused_keychain_is_not_asked_again_by_itself(nokey, monkeypatch):
    """A prompt that comes back every 30 s nags whoever said Deny: the next ask is a call start or a Try again."""
    assert not hasattr(nokey, "_keychain_retries") and not hasattr(nokey, "retry_keychain")


def test_a_keychain_refusal_at_the_start_leaves_its_own_line_for_pointe_open(nokey, monkeypatch, tmp_path):
    keychain(monkeypatch, 51)
    monkeypatch.setattr(nokey, "NO_VOICE_FILE", tmp_path / "no-voice")
    assert nokey._say_no_voice() is None
    line = (tmp_path / "no-voice").read_text().strip()
    assert line == nokey.no_voice()["line"] and "Add a voice" not in line and "could not read its" in line


def test_a_recheck_is_refused_off_the_mac(nokey, monkeypatch):
    monkeypatch.setattr(nokey, "_off_the_mac", lambda request: True)
    asked = []
    monkeypatch.setattr(nokey, "recheck_voice", lambda: asked.append(1))
    assert client_for(nokey).post("/voice/recheck", json={}, headers=BEARER).status_code == 403 and not asked


# ---------- the terminal's setup, pointe restart, and the line pointe open says ----------

from pointe import keys as key_cli  # noqa: E402
from pointe import setups  # noqa: E402
from pointe import terminal_setup  # noqa: E402


def _setup_run(tmp_path, monkeypatch, voiceless: bool) -> list[tuple]:
    """`pointe setup` on a Mac whose Pointe runs (with or without a voice) and lacks the Gemini key: every command it
    runs is recorded, none is run."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    if voiceless:
        (tmp_path / "no-voice").write_text("Add a voice: pointe key gemini\n")
    calls, saved = [], []
    monkeypatch.setattr(terminal_setup, "run", lambda *a: calls.append(a) or (saved.append(a[2]) if a[:2] == ("pointe", "key") else None) or 0)
    monkeypatch.setattr(terminal_setup.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(terminal_setup, "chrome", lambda: True)
    monkeypatch.setattr(terminal_setup, "desktop", lambda: True)
    free = next(s for s in setups.SETUPS if s.id == "free")
    monkeypatch.setattr(terminal_setup, "pick_setup", lambda: free)
    monkeypatch.setattr(terminal_setup.setups, "choose", lambda _id: None)
    monkeypatch.setattr(terminal_setup, "missing", lambda s: [v for v in s.keys if v not in saved])
    monkeypatch.setattr(terminal_setup.shutil, "which", lambda name: None)
    assert terminal_setup.first_setup(no_open=False) == 0
    return calls


def test_setup_restarts_a_pointe_that_runs_without_a_voice_once_the_key_is_saved(tmp_path, monkeypatch):
    calls = _setup_run(tmp_path, monkeypatch, voiceless=True)
    assert ("pointe", "key", "gemini", "--no-restart") in calls
    assert calls.index(("voice-daemon", "stop")) < calls.index(("voice-daemon", "ensure")), calls


def test_setup_leaves_a_pointe_with_a_voice_running(tmp_path, monkeypatch):
    assert ("voice-daemon", "stop") not in _setup_run(tmp_path, monkeypatch, voiceless=False)


def test_a_saved_key_takes_the_add_a_voice_line_away(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    (tmp_path / "no-voice").write_text("Add a voice: pointe key gemini\n")
    monkeypatch.setattr(key_cli, "open_page", lambda vendor: None)
    monkeypatch.setattr(key_cli, "ask", lambda vendor, refused: "synthetic-gemini")
    monkeypatch.setattr(key_cli, "check", lambda vendor, secret=None: (True, "ok"))
    monkeypatch.setattr(key_cli, "save", lambda item, secret, keychain=None: None)  # the Keychain is never written
    monkeypatch.setattr(key_cli, "on_a_mac", lambda: True)
    assert key_cli.main(["gemini", "--no-open", "--no-restart"]) == 0
    assert not (tmp_path / "no-voice").exists()


def test_every_start_takes_a_stale_line_away():
    script = (ROOT / "bin" / "voice-daemon").read_text()
    token = script.index('mv -f "$STATE/token.new" "$STATE/token"')
    assert 'rm -f "$STATE/no-voice"' in script[token:script.index('nohup uv run')], "after the preflight, before either start"
    assert script.index('rm -f "$STATE/no-voice"') < script.index('if [ "$MODE" = serve ]; then  # launchd\'s child')


def test_pointe_restart_is_strict_only_over_a_running_pointe_that_has_a_voice():
    pointe = (ROOT / "bin" / "pointe").read_text()
    restart = pointe[pointe.index("  restart) #"):pointe.index("  uninstall) exec")]
    guard = restart[:restart.index("--preflight --restart")]
    assert "grep -q '^running'" in guard and '! -e "$STATE/no-voice"' in guard, guard
    assert 'STATE="${CLAUDE_VOICE_STATE:-$HOME/.claude-voice}"' in restart


# ---------- what reads with a model, with no voice: said once, not an error a turn ----------

from loguru import logger  # noqa: E402
from test_orchestrator import add  # noqa: E402


def test_a_report_with_no_voice_is_logged_once_a_session_at_info(nokey, monkeypatch):
    monkeypatch.setattr(nokey, "_NO_VOICE_REPORTS", set())
    lines = []
    sink = logger.add(lambda m: lines.append((m.record["level"].name, m.record["message"])), level="DEBUG")
    try:
        api, web = add(nokey, "s1", "api"), add(nokey, "s2", "web")
        for _ in range(3):
            asyncio.run(nokey._digest_quietly(api, "done: tests pass"))
        asyncio.run(nokey._digest_quietly(web, "done"))
    finally:
        logger.remove(sink)
    said = [(level, m) for level, m in lines if "report" in m]
    assert not [m for level, m in said if level in ("ERROR", "WARNING")], said
    assert [m for _, m in said if "api" in m] and len([m for _, m in said if "api" in m]) == 1, said
    assert len([m for _, m in said if "web" in m]) == 1, said


# ---------- an agent's question (pointe mcp) with no voice: it waits where the user looks, and is answered ----------

def test_an_agents_question_waits_and_is_answered_with_no_voice(nokey, monkeypatch, tmp_path):
    from pointe import attention
    from pointe import inbox
    from test_asks import AUTH, open_ask

    store = attention.Store(tmp_path / "asks")
    monkeypatch.setattr(nokey, "ATTENTION", store)
    nokey.ASKS.asks.clear()
    try:
        c = client_for(nokey)
        assert nokey.no_voice()["vendor"] == "gemini"
        ask_id = open_ask(c)
        rows = inbox.needs(nokey._attention(), [], working=lambda s: False, online=lambda s: True,
                           asked_first=lambda s: None)["needs_you"]
        assert [r["item"] for r in rows] == [ask_id], "listed under Needs you though no call can start"
        ask = nokey.ASKS.get(ask_id)
        got = c.post("/voice/ask/answer", headers=AUTH, json={"id": ask_id, "action_digest": ask.digest, "text": "postgres"})
        assert got.status_code == 200 and got.json()["state"] == "answered", got.text
        assert c.get(f"/voice/ask/{ask_id}", headers=AUTH).json()["text"] == "postgres"
        assert nokey.no_voice()["vendor"] == "gemini", "answering it asks nothing of the missing voice"
    finally:
        store.close()
        nokey.ASKS.asks.clear()
