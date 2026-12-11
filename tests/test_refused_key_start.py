"""A key its vendor refused never stops a start: Pointe's page, inbox, holds and alerts need no key. A key another one
stands in for is passed over; one the setup needs is said on the page and the apps, with Fix the key, before any call.
Every start says the same: the second used to let through, silently, the key the first one stopped on."""

import asyncio
import http.server
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402
import keys as pointe_keys  # noqa: E402
import setups  # noqa: E402
import vendors  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A state folder of its own, no Keychain, synthetic keys for the Soniox + OpenAI setup, and ElevenLabs."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_READER", "CLAUDE_VOICE_CHECKER", "CLAUDE_VOICE_EARS",
                "CLAUDE_VOICE_MOUTH", "CLAUDE_VOICE_LOCAL_ONLY", "CLAUDE_VOICE_VOICE_LOCAL", "CLAUDE_VOICE_SKIP_KEY_CHECK",
                "CLAUDE_VOICE_FRONT"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    for env in ("SONIOX_API_KEY", "OPENAI_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.setenv(env, "synthetic")
    setups.choose("soniox-openai")
    return tmp_path


@pytest.fixture
def refuse(monkeypatch):
    """The vendors' answers, faked: those named refuse their key, the others take it. Returns the vendors asked."""
    asked: list[str] = []

    def only(*vendors_refusing):
        def answer(vendor, *_):
            asked.append(vendor)
            return (False, vendors.refused_help(vendor)) if vendor in vendors_refusing else (True, "works")
        monkeypatch.setattr(pointe_keys, "_check", answer)
        return asked
    return only


def test_a_refused_key_is_refused_each_time_it_is_checked(home, monkeypatch):
    """The second check in one process ran on the first one's closed event loop, failed on that, and read as "could not
    be checked": so a start that rechecked a remembered refusal let the key through."""
    class Refuses(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            body = b'{"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}'
            self.send_response(401)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refuses)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before = object()  # a running call's own client: the check never takes it away
    monkeypatch.setattr(vendors, "OPENAI_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setitem(vendors._clients, "openai", before)
    try:
        assert [pointe_keys.check("openai")[0] for _ in range(3)] == [False, False, False]
        assert vendors._clients["openai"] is before
    finally:
        server.shutdown()


@pytest.mark.parametrize("refused", ["soniox", "openai"])
def test_a_refused_key_the_setup_needs_starts_pointe_and_says_so_every_time(home, refuse, capsys, refused):
    refuse(refused)
    said = []
    for _ in range(3):
        assert doctor.preflight() == 0
        said.append(capsys.readouterr().out)
    assert f"The {vendors.NAMES[refused]} key was refused" in said[0] and f"pointe key {refused}" in said[0]
    assert said[0] == said[1] == said[2]


def test_a_refused_optional_key_starts_on_the_vendor_that_stands_in(home, refuse, capsys):
    refuse("elevenlabs")
    for _ in range(2):
        assert doctor.preflight() == 0
        assert "The ElevenLabs key was refused, so Soniox is used to" in capsys.readouterr().out
        assert vendors.resolve().mouth.startswith("soniox")


def test_a_missing_optional_key_is_no_problem(home, refuse, monkeypatch, capsys):
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    refuse()
    assert doctor.preflight() == 0
    assert "ElevenLabs" not in capsys.readouterr().out


def test_a_restart_is_not_blocked_either(home, refuse):
    """The running Pointe uses the same key: refused to restart, it stayed as deaf, with the update it needed put off."""
    refuse("soniox")
    assert [doctor.preflight(restart=True) for _ in range(2)] == [0, 0]


@pytest.mark.parametrize("ask", ["text", "step"])
def test_a_vendor_that_answers_is_not_refused_any_more(home, monkeypatch, ask):
    """A start by launchd asks no vendor, so a key that works again was shown as refused before every call."""
    async def text(*_):
        return "ok"

    async def step(*_, **__):
        return vendors.Step([], None)

    monkeypatch.setitem(vendors._TEXT, "openai", text)
    monkeypatch.setitem(vendors._STEP, "openai", step)
    vendors.note_refused("openai")
    vendors.note_refused("soniox")
    asyncio.run(vendors.text("openai:m", "hello") if ask == "text" else vendors.step("openai:m", "", [], []))
    assert set(vendors.refused()) == {"soniox"}


def test_ears_that_hear_are_not_refused_any_more(home, d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "_setup", vendors.resolve())
    vendors.note_refused("soniox")
    vendors.note_refused("openai")
    d._ears_heard()
    assert set(vendors.refused()) == {"openai"}


def test_a_start_by_launchd_asks_no_vendor_and_still_remembers(home, refuse, monkeypatch):
    asked = refuse("soniox", "elevenlabs")
    vendors.note_refused("soniox")
    monkeypatch.setenv("CLAUDE_VOICE_SKIP_KEY_CHECK", "1")
    assert doctor.preflight() == 0
    assert asked == [] and set(vendors.refused()) == {"soniox"}
    serve = (ROOT / "bin" / "voice-daemon").read_text()
    assert "CLAUDE_VOICE_SKIP_KEY_CHECK=1 uv run" in serve[serve.index('if [ "$MODE" = serve ]; then\n  # No live key check'):][:700]


def _status(d):  # noqa: F811
    return d.key_refused(), d.current_problem()


def test_before_a_call_the_screens_say_the_refused_key_with_fix_the_key(home, d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    monkeypatch.setattr(d.state, "conn", None)
    monkeypatch.setattr(d.state, "lost", None)
    monkeypatch.setattr(d, "_setup", vendors.resolve())
    assert _status(d) == (None, None)
    vendors.note_refused("soniox")  # the start's own check
    assert _status(d) == ({"vendor": "soniox", "ears": True}, vendors.refused_help("soniox"))
    vendors.clear_refused("soniox")  # a new key saved
    assert _status(d) == (None, None)
    vendors.note_refused("anthropic")  # one this setup does not use
    assert _status(d) == (None, None)


def test_on_a_call_only_what_the_call_heard_says_it_cannot_hear_you(home, d, monkeypatch):  # noqa: F811
    """A remembered refusal may be old (no vendor is asked at a launchd start): a call that works is never shown as deaf."""
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    monkeypatch.setattr(d.state, "lost", None)
    monkeypatch.setattr(d, "_setup", vendors.resolve())
    monkeypatch.setattr(d.state, "conn", object())
    vendors.note_refused("soniox")
    assert _status(d) == (None, None)
    monkeypatch.setattr(d, "_refusal", (time.time(), "soniox"))
    assert _status(d)[0] == {"vendor": "soniox", "ears": True}


def test_a_key_passed_over_is_not_one_to_fix_before_talking(home, d, monkeypatch):  # noqa: F811
    vendors.note_refused("elevenlabs")
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_refusal", (0.0, ""))
    monkeypatch.setattr(d.state, "conn", None)
    monkeypatch.setattr(d.state, "lost", None)
    monkeypatch.setattr(d, "_setup", vendors.resolve())
    refused, line = _status(d)
    assert refused is None and "so Soniox is used to" in line
