"""A refused brain key is said aloud once per call, by the mouth that still works. From a live run: the user asked,
heard nothing useful, and only the page said why."""

import asyncio
import sys
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import vendors  # noqa: E402
from test_orchestrator import _brain, d  # noqa: E402,F401


class AuthenticationError(Exception):
    pass


def _refusing(monkeypatch):
    async def step(*_a):
        raise AuthenticationError("Error code: 401 - {'type': 'error', 'error': {'type': 'authentication_error', "
                                  "'message': 'invalid x-api-key'}}")

    monkeypatch.setattr(vendors, "step", step)


def test_a_refused_brain_key_is_said_once_per_call(monkeypatch):
    _refusing(monkeypatch)
    b, spoken = _brain([])
    asyncio.run(b.turn("what is lantern doing"))
    asyncio.run(b.turn("hello?"))
    assert len(spoken) == 1
    assert "Gemini key was refused" in spoken[0] and "pointe key gemini" in spoken[0]


def test_the_line_is_silent_when_the_mouth_uses_the_refused_key(d, monkeypatch):
    monkeypatch.setattr(d, "_setup", vendors.Setup(brain="gemini:b", mouth="gemini:tts"))
    assert d._key_refused_line("gemini") is None


def test_the_line_follows_the_users_language(d, monkeypatch):
    monkeypatch.setattr(d.state, "last_utterance", "מה קורה עם הסשן")
    he = d._key_refused_line("gemini")
    monkeypatch.setattr(d.state, "last_utterance", "what is going on")
    en = d._key_refused_line("gemini")
    assert "pointe key gemini" in he and any("֐" <= c <= "׿" for c in he)
    assert en.startswith("My Gemini key was refused")


def test_the_daemon_brain_uses_the_daemon_line(d, monkeypatch):
    _refusing(monkeypatch)
    monkeypatch.setattr(d, "_setup", vendors.Setup(brain="anthropic:b", mouth="anthropic:x"))
    spoken = []

    async def speak(text, request_id=None):
        spoken.append(text)

    b = d.make_brain(speak)
    asyncio.run(b.turn("hello"))
    assert spoken == []


# ---------- a refused key is remembered: no setup chosen picks around it, and every screen says "refused" ----------

import json  # noqa: E402
import subprocess  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture
def keyring(tmp_path, monkeypatch):
    """A state folder of its own, no Keychain, and synthetic Anthropic and OpenAI keys in the environment."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_READER", "CLAUDE_VOICE_CHECKER", "CLAUDE_VOICE_EARS",
                "CLAUDE_VOICE_MOUTH", "CLAUDE_VOICE_LOCAL_ONLY", "CLAUDE_VOICE_VOICE_LOCAL"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai")
    return tmp_path


def test_with_no_setup_chosen_a_refused_anthropic_key_gives_way_to_a_working_openai_key(keyring):
    assert vendors.pick("CLAUDE_VOICE_BRAIN", vendors.BRAIN_ORDER) == "anthropic:claude-sonnet-5-5"
    vendors.note_refused("anthropic")
    assert vendors.pick("CLAUDE_VOICE_BRAIN", vendors.BRAIN_ORDER) == "openai:gpt-6-sol"
    assert vendors.resolve().brain == "openai:gpt-6-sol"


def test_a_refused_key_with_nothing_to_stand_in_is_still_picked_so_its_refusal_is_said(keyring, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    vendors.note_refused("anthropic")
    assert vendors.pick("CLAUDE_VOICE_BRAIN", vendors.BRAIN_ORDER) == "anthropic:claude-sonnet-5-5"


def test_the_refusal_holds_no_key_and_a_save_or_a_working_check_ends_it(keyring):
    from pointe import keys

    vendors.note_refused("anthropic")
    written = (keyring / "refused.json").read_text()
    assert "synthetic" not in written and set(json.loads(written)) == {"anthropic"}
    vendors.clear_refused("anthropic")
    assert vendors.refused() == {}


def test_a_check_of_the_saved_key_remembers_a_refusal_and_forgets_it_when_it_works(keyring, monkeypatch):
    from pointe import keys

    answer = [(False, vendors.refused_help("anthropic"))]
    monkeypatch.setattr(keys, "_check", lambda *a: answer[0])
    assert keys.check("anthropic")[0] is False and "anthropic" in vendors.refused()
    answer[0] = (None, "The anthropic key could not be checked: no connection to anthropic.")
    keys.check("anthropic")
    assert "anthropic" in vendors.refused(), "offline says nothing about the key"
    answer[0] = (True, "The anthropic key works.")
    keys.check("anthropic")
    assert vendors.refused() == {}


def test_a_refused_key_pasted_in_the_window_is_not_the_saved_key(keyring, monkeypatch):
    from pointe import keys

    monkeypatch.setattr(keys, "_check", lambda *a: (False, vendors.refused_help("anthropic")))
    keys.check("anthropic", "a-candidate-not-saved-yet")
    assert vendors.refused() == {}


def test_saving_a_key_ends_its_refusal(keyring, monkeypatch):
    from pointe import keys

    vendors.note_refused("anthropic")
    monkeypatch.setattr(keys, "on_a_mac", lambda: True)  # on Linux with no terminal it stops before asking
    monkeypatch.setattr(keys, "ask", lambda *a: "a-new-key")
    monkeypatch.setattr(keys, "check", lambda *a: (True, "works"))
    monkeypatch.setattr(keys, "save", lambda *a: None)
    monkeypatch.setattr(keys, "running", lambda: False)
    assert keys.main(["anthropic", "--no-open"]) == 0
    assert vendors.refused() == {}


def test_the_daemon_remembers_a_refusal_it_hears_and_the_keys_rows_say_refused(d, monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in vendors.KEY_ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-gemini")
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_keys_cache", None)
    d._note_problem(SimpleNamespace(record={"message": "GeminiSTTService#1 exception: API key not valid."}))
    assert "gemini" in vendors.refused()
    assert d._keys_status()["keys"]["gemini"] == "refused"


def test_a_setup_whose_key_was_refused_is_not_switched_to(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in vendors.KEY_ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")
    assert d._setup_refused("two") is None
    vendors.note_refused("anthropic")
    why = d._setup_refused("two")
    assert why.startswith("Not switched") and "Anthropic" in why and "refused" in why and "Fix the key" in why


def test_the_key_status_says_refused(keyring):
    vendors.note_refused("anthropic")
    s = vendors.key_status({"anthropic", "openai"}, refused=set(vendors.refused()))
    assert s["keys"]["anthropic"] == "refused" and s["roles"]["brain"] == "openai"


def test_the_setups_list_offers_soniox_and_openai_first_when_anthropic_was_refused(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in vendors.KEY_ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")
    monkeypatch.setattr(d, "_keys_cache", None)
    assert d._keys_status()["setups"][0]["id"] == "two"  # both keys work: their own setup
    vendors.note_refused("anthropic")
    monkeypatch.setattr(d, "_keys_cache", None)
    got = d._keys_status()
    assert got["setups"][0]["id"] == "soniox-openai" and got["recommended"] == "soniox-openai"
    assert sorted(r["id"] for r in got["setups"]) == sorted(setups_ids())


def setups_ids():
    from pointe import setups

    return list(setups.BY_ID)


# ---------- each vendor's own words for a refused key, as they reach the log ----------
# From the vendors' public error references and the pipecat 1.15 services that log them (the line is pipecat's
# "<service> error: <message>"). A wording a vendor's docs do not give is marked as taken from the library or a report.

@pytest.mark.parametrize("line, vendor", [
    # Soniox ears and voice: error_code 401 "Incorrect API key provided..." (docs.soniox.com, errors); with no key at all,
    # "Missing API key."
    ("SonioxSTTService#0 error: Error: 401 (_receive_messages) - Incorrect API key provided. You can get an API key at "
     "https://console.soniox.com", "soniox"),
    ("SonioxSTTService#0 error: Error: 401 (_receive_messages) - Missing API key.", "soniox"),
    # OpenAI ears: refused at the WebSocket handshake, before any error event (pipecat openai/stt.py)
    ("OpenAIRealtimeSTTService#0 error: Error connecting to OpenAI Realtime STT: server rejected WebSocket connection: "
     "HTTP 401", "openai"),
    ("OpenAIRealtimeSTTService#0 error: OpenAI Realtime STT error [invalid_api_key]: Incorrect API key provided: sk-ab***",
     "openai"),
    # ElevenLabs ears: refused at the handshake (pipecat elevenlabs/stt.py)
    ("ElevenLabsRealtimeSTTService#0 error: Unable to connect to ElevenLabs Realtime STT: server rejected WebSocket "
     "connection: HTTP 401", "elevenlabs"),
    # Gemini: an expired key, and a key Google found published (ai.google.dev troubleshooting)
    ("GeminiTTSService#0 error: Gemini GenAI TTS generation error: 400 INVALID_ARGUMENT. {'error': {'message': 'API key "
     "expired. Please renew the API key.'}}", "gemini"),
    ("GeminiTTSService#0 error: Gemini GenAI TTS generation error: 403 PERMISSION_DENIED. {'error': {'message': 'Your API "
     "key was reported as leaked. Please use another API key.'}}", "gemini"),
    # Deepgram voice: {"err_code":"INVALID_AUTH","err_msg":"Invalid credentials."} (developers.deepgram.com, errors)
    ('DeepgramHttpTTSService#0 error: Error getting audio: HTTP 401: {"err_code":"INVALID_AUTH","err_msg":"Invalid '
     'credentials.","request_id":"r1"}', "deepgram"),
    # Cartesia voice: its 401 body is not documented; pipecat's own prefix for it is the reliable part
    ('CartesiaHttpTTSService#0 error: Cartesia API error (status 401): {"error_code":"x","title":"y"}', "cartesia"),
], ids=["soniox", "soniox-missing", "openai-handshake", "openai-event", "elevenlabs-handshake", "gemini-expired",
        "gemini-leaked", "deepgram", "cartesia"])
def test_each_vendors_refusal_is_known_as_a_refused_key(line, vendor):
    assert vendors.refused_key(line) == vendor


@pytest.mark.parametrize("line", [
    "dialing studio failed: server rejected WebSocket connection: HTTP 401",  # Pointe's own link to another machine
    "OpenAIRealtimeSTTService#0 error: server rejected WebSocket connection: HTTP 503",
    'DeepgramHttpTTSService#0 error: Error getting audio: HTTP 429: {"err_code":"TOO_MANY_REQUESTS"}',
    "CartesiaHttpTTSService#0 error: Cartesia API error (status 500): internal",
])
def test_other_failures_are_not_a_refused_key(line):
    assert vendors.refused_key(line) is None


# ---------- a brain refusal during a call is remembered, and named: the usual case under launchd, whose start skips the
# key check. The brain's SDK error names no vendor ("Error code: 401 ... invalid x-api-key"). ----------

BRAIN_401 = ("brain failed: AuthenticationError: Error code: 401 - {'type': 'error', 'error': {'type': "
             "'authentication_error', 'message': 'invalid x-api-key'}}")


def test_a_brain_refusal_that_names_no_vendor_is_the_brains_vendors(d, monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_setup", vendors.Setup(brain="anthropic:b", reader="anthropic:r", checker="anthropic:c",
                                                   ears="soniox", mouth="elevenlabs:m"))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d._note_problem(SimpleNamespace(record={"message": BRAIN_401, "name": "brain"}))
    assert set(vendors.refused()) == {"anthropic"}, "the next start passes over it"
    assert d.key_refused() == {"vendor": "anthropic", "ears": False}
    assert "pointe key anthropic" in d.current_problem()


def test_the_status_never_names_an_empty_vendor_as_refused(d, monkeypatch, tmp_path):
    """A refusal Pointe cannot pin to a vendor has no key to fix: Fix the key with no vendor led nowhere."""
    from types import SimpleNamespace

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d._note_problem(SimpleNamespace(record={"message": "LLMService#0 error: invalid api key", "name": "pipecat.services.llm"}))
    assert d.key_refused() is None and vendors.refused() == {}


# ---------- only a vendor's own answer marks a key refused: it is remembered, so a misread lasts ----------

@pytest.mark.parametrize("line, name", [
    ('channel openai-gateway/send -> 401: {"error": "Invalid API key"}', "daemon"),  # a session's own channel
    ("inbox post to anthropic-billing failed: 401 invalid_auth", "sessions"),
    ("dialing openai-box failed: server rejected WebSocket connection: HTTP 401", "machines"),  # a link to another machine
    ("Codex message to gemini-notes failed: RuntimeError: invalid api key", "harnesses.codex"),
    ("tool send_to_claude_code failed: ValueError: openai said: Incorrect API key provided", "brain"),
])
def test_pointes_own_failures_never_mark_a_working_key_refused(d, monkeypatch, tmp_path, line, name):
    from types import SimpleNamespace

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d._note_problem(SimpleNamespace(record={"message": line, "name": name}))
    assert vendors.refused() == {} and d.key_refused() is None


def test_a_readers_refusal_said_by_vendors_own_line_is_remembered(d, monkeypatch, tmp_path):
    """The reader and the checker log only the error's type; vendors._say_if_refused says which key, in its own line."""
    from types import SimpleNamespace

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d._note_problem(SimpleNamespace(record={"message": vendors.refused_help("gemini"), "name": "vendors"}))
    assert set(vendors.refused()) == {"gemini"} and d.key_refused()["vendor"] == "gemini"


def test_the_refused_line_names_the_check_that_forgets_it():
    assert "pointe key check openai" in vendors.refused_help("openai")


def _recheck(keyring, monkeypatch, works: bool):
    from pointe import doctor
    from pointe import keys

    monkeypatch.delenv("CLAUDE_VOICE_SKIP_KEY_CHECK", raising=False)
    checked = []

    def real_check(vendor, secret=None):  # keys.check's own memory, with the vendor's answer faked
        monkeypatch.setattr(keys, "_check", lambda *a: (True, "works") if works else (False, vendors.refused_help(vendor)))
        checked.append(vendor)
        return orig(vendor, secret)

    orig = keys.check
    monkeypatch.setattr(keys, "check", real_check)
    return doctor, checked


def test_a_refusal_of_a_key_not_in_use_is_checked_again_at_restart(keyring, monkeypatch):
    """Anthropic was passed over for OpenAI, so no start checked it again: a misread refusal lasted for ever."""
    doctor, checked = _recheck(keyring, monkeypatch, works=True)
    vendors.note_refused("anthropic")
    monkeypatch.setattr(doctor, "check_keys", lambda resolved: 0)
    assert doctor.preflight(restart=True) == 0
    assert checked == ["anthropic"] and vendors.refused() == {}
    assert vendors.resolve().brain.startswith("anthropic:"), "the working key is used again"


def test_a_key_still_refused_stays_remembered_after_the_check(keyring, monkeypatch):
    doctor, checked = _recheck(keyring, monkeypatch, works=False)
    vendors.note_refused("anthropic")
    monkeypatch.setattr(doctor, "check_keys", lambda resolved: 0)
    doctor.preflight(restart=True)
    assert checked == ["anthropic"] and set(vendors.refused()) == {"anthropic"}


def test_the_doctor_checks_a_remembered_refusal_again(keyring, monkeypatch, capsys):
    import socket

    doctor, checked = _recheck(keyring, monkeypatch, works=True)
    vendors.note_refused("anthropic")
    with socket.socket() as free:  # a port nothing listens on: no running Pointe, whatever runs on this machine
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", str(port))
    monkeypatch.setattr(doctor, "running_status", lambda: None)
    for quiet in ("install_lines", "phone_lines", "footprint_lines"):
        monkeypatch.setattr(doctor, quiet, lambda: [])
    monkeypatch.setattr(doctor, "_refused", lambda v: False)  # the not-running start check: not this test's
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    doctor.main()
    out = capsys.readouterr().out
    assert "anthropic" in checked and vendors.refused() == {}
    assert not any(line.split()[:2] == ["refused", "anthropic"] for line in out.splitlines()), out


def test_settings_stop_saying_refused_once_a_check_in_another_process_forgets_it(d, monkeypatch, tmp_path):
    """pointe key check runs in its own process: the daemon's Settings rows kept "refused" until a restart."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in vendors.KEY_ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setattr(d, "_keys_cache", None)
    vendors.note_refused("anthropic")
    assert d._keys_status()["keys"]["anthropic"] == "refused"
    vendors.clear_refused("anthropic")
    assert d._keys_status()["keys"]["anthropic"] != "refused"
    vendors.note_refused("anthropic")
    assert d._keys_status()["keys"]["anthropic"] == "refused"


def test_a_chosen_setup_leads_the_list_not_the_recommended_one(d, monkeypatch, tmp_path):
    """The recommendation led the page's and the apps' list even when a setup was chosen, above the one in use."""
    from pointe import setups

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in vendors.KEY_ENVS:
        monkeypatch.delenv(env, raising=False)
    for env in ("SONIOX_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(env, "synthetic")
    setups.choose("soniox-openai")
    monkeypatch.setattr(d, "_keys_cache", None)
    got = d._keys_status()
    assert got["setups"][0]["id"] == "soniox-openai" and got["recommended"] == "two"


# ---------- a text model out of quota hands over to the next one with a working key ----------

def test_the_quota_stand_in_passes_over_a_refused_key(keyring, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-gemini")
    assert vendors._stand_in("gemini:gemini-3.5-flash-lite") == "anthropic:claude-haiku-5-5"
    vendors.note_refused("anthropic")
    assert vendors._stand_in("gemini:gemini-3.5-flash-lite") == "openai:gpt-5.6-luna"


def test_a_vendor_out_of_quota_is_skipped_for_ten_minutes_then_asked_again(keyring, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-gemini")
    asked = []

    def answering(vendor):
        async def text(model, *_a):
            asked.append(vendor)
            return vendor
        return text

    for vendor in ("gemini", "anthropic", "openai"):
        monkeypatch.setitem(vendors._TEXT, vendor, answering(vendor))
    monkeypatch.setitem(vendors._EXHAUSTED, "gemini", vendors.time.time())
    assert asyncio.run(vendors.text("gemini:gemini-3.5-flash-lite", "ok?")) == "anthropic"
    monkeypatch.setitem(vendors._EXHAUSTED, "gemini", vendors.time.time() - vendors.EXHAUSTED_SECS - 1)
    assert asyncio.run(vendors.text("gemini:gemini-3.5-flash-lite", "ok?")) == "gemini"
    assert asked == ["anthropic", "gemini"]


def test_several_remembered_refusals_checked_at_once_are_each_forgotten_when_they_work(keyring, monkeypatch):
    """The checks run side by side, and each one read and wrote the remembered refusals: one check's write could put
    back a refusal another had just forgotten."""
    import time as clock

    from pointe import doctor
    from pointe import keys

    monkeypatch.delenv("CLAUDE_VOICE_SKIP_KEY_CHECK", raising=False)
    for env in ("GOOGLE_API_KEY", "SONIOX_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.setenv(env, "synthetic")
    read = vendors.refused

    def slow_read():  # the checks' reads and writes interleave, as on a busy machine
        got = read()
        clock.sleep(0.02)
        return got

    monkeypatch.setattr(vendors, "refused", slow_read)
    monkeypatch.setattr(keys, "_check", lambda *a: (True, "works"))
    for _ in range(5):
        for vendor in ("anthropic", "openai", "gemini", "soniox", "elevenlabs"):
            vendors.note_refused(vendor)
        doctor.recheck_refused()
        assert read() == {}
