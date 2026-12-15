"""Fully local mode: with it on, no key is read and nothing is sent to a vendor; `pointe local` sets it up and can undo it."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import conftest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]

from pointe import local  # noqa: E402
from pointe import vendors  # noqa: E402


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    for env in ("CLAUDE_VOICE_LOCAL_ONLY", "CLAUDE_VOICE_LOCAL_URL", "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_READER",
                "CLAUDE_VOICE_CHECKER", "CLAUDE_VOICE_EARS", "CLAUDE_VOICE_MOUTH"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(vendors, "_clients", {})
    return tmp_path


def no_keychain(*args, **kwargs):
    raise AssertionError(f"the Keychain was read in local-only mode: {args}")


def test_local_only_reads_no_key_from_the_environment_or_the_keychain(state, monkeypatch):
    (state / "config.json").write_text(json.dumps({"local_only": True}))
    monkeypatch.setenv("GOOGLE_API_KEY", "would-send-audio-out")
    monkeypatch.setenv("SONIOX_API_KEY", "would-send-audio-out")
    monkeypatch.setattr(subprocess, "run", no_keychain)
    assert vendors.key("gemini") is None and vendors.key("soniox") is None
    assert not vendors.has("soniox")  # so no mirror ears and no meeting ears go to Soniox
    assert vendors.has(vendors.LOCAL)


def test_local_only_from_the_environment(state, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_ONLY", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert vendors.key("openai") is None


def test_local_only_refuses_a_cloud_role_instead_of_using_it(state, monkeypatch):
    (state / "config.json").write_text(json.dumps({"local_only": True, "brain": "anthropic:claude-sonnet-5-5"}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(SystemExit, match="local"):
        vendors.pick("CLAUDE_VOICE_BRAIN", vendors.BRAIN_ORDER)


def test_the_config_written_by_pointe_local_runs_every_role_with_zero_keys(state, monkeypatch):
    monkeypatch.setattr(subprocess, "run", no_keychain)
    local.write_config()
    s = vendors.resolve()
    assert {s.brain, s.reader, s.checker} == {f"local:{local.TEXT_MODEL}"}
    assert s.ears == "local" and s.mouth.startswith("local")


def test_the_local_server_url_comes_from_the_config(state):
    local.write_config()
    assert str(vendors._local().base_url).rstrip("/") == local.url()


def test_the_environment_still_points_text_models_elsewhere(state, monkeypatch):
    local.write_config()
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_URL", "http://127.0.0.1:1234/v1")
    assert str(vendors._local().base_url).rstrip("/") == "http://127.0.0.1:1234/v1"


def test_pointe_local_keeps_other_settings_and_off_restores_the_previous_choice(state):
    before = {"brain": "gemini:gemini-3.8-flash", "approvals": "terminal"}
    (state / "config.json").write_text(json.dumps(before))
    local.write_config()
    now = json.loads((state / "config.json").read_text())
    assert now["approvals"] == "terminal" and now["local_only"] is True and now["brain"].startswith("local:")
    local.write_config()  # a second run must not overwrite the saved choice with the local one
    local.restore_config()
    assert json.loads((state / "config.json").read_text()) == before


def test_off_keeps_the_person_id_made_while_local_was_on(state):
    """agents.person_id names the person's conversations with new agents: `pointe local off` must not drop it."""
    from pointe import agents

    (state / "config.json").write_text(json.dumps({"brain": "gemini:gemini-3.8-flash"}))
    local.write_config()
    person = agents.person_id(state)
    local.restore_config()
    assert json.loads((state / "config.json").read_text()) == {"brain": "gemini:gemini-3.8-flash", "person": person}


def test_off_without_a_saved_choice_drops_only_the_local_settings(state):
    local.write_config()
    local.restore_config()
    assert json.loads((state / "config.json").read_text()) == {}


def test_status_says_what_is_missing_and_the_command_that_fixes_it(state, monkeypatch):
    monkeypatch.setattr(local.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(local.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 0)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 0)
    lines = local.status_lines()
    text = "\n".join(lines)
    assert "off" in lines[0] and "pointe local" in text
    assert local.TEXT_MODEL in text and "not downloaded" in text


@pytest.mark.parametrize("system,machine,said", [
    ("Linux", "x86_64", []), ("Linux", "aarch64", []),  # the setups list names it once, as Mac only (setups.text_table)
    ("Darwin", "x86_64", ["Fully local mode: needs an Apple-silicon Mac (docs/features/local.md)"])])
def test_status_off_an_apple_silicon_mac_offers_no_local_mode(state, monkeypatch, system, machine, said):
    """The one-step local mode is Apple silicon's (local.supported): a clean install on Linux was told "turn it on:
    pointe local" and shown three models "not downloaded (pointe local)" by pointe doctor."""
    monkeypatch.setattr(local.platform, "system", lambda: system)
    monkeypatch.setattr(local.platform, "machine", lambda: machine)
    assert local.status_lines() == said


def test_status_when_on_reports_the_server(state, monkeypatch):
    local.write_config()
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 2_000_000_000)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 340_000_000)
    monkeypatch.setattr(local, "answering", lambda *a: False)
    text = "\n".join(local.status_lines())
    assert "on" in text.splitlines()[0] and "not running" in text and "2.0 GB" in text


@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_preflight_with_no_key_offers_the_local_mode_on_a_mac_only(state, monkeypatch, capsys, system):
    from pointe import doctor

    monkeypatch.setattr(vendors, "key", lambda vendor: None)
    monkeypatch.setattr(doctor.sys, "platform", system)
    assert doctor.preflight() == 0  # Pointe starts without a voice (tests/test_no_voice.py)
    assert ("pointe local" in capsys.readouterr().out) is (system == "darwin")


def test_preflight_in_local_mode_fails_in_words_when_the_server_is_down(state, monkeypatch, capsys):
    from pointe import doctor

    local.write_config()
    monkeypatch.setattr(local, "answering", lambda *a: False)
    assert doctor.preflight() == 1
    assert "pointe local" in capsys.readouterr().out


def test_preflight_in_local_mode_passes_with_zero_keys(state, monkeypatch):
    from pointe import doctor

    local.write_config()
    monkeypatch.setattr(subprocess, "run", no_keychain)
    monkeypatch.setattr(local, "answering", lambda *a: True)
    monkeypatch.setattr(local, "ours", lambda: True)  # the server that answers is the one Pointe started
    assert doctor.preflight() == 0


def test_local_ears_use_the_model_pointe_local_downloads():
    assert local.EARS_MODEL == vendors.LOCAL_EARS_MODEL


def test_the_daemon_restarts_the_server_on_the_port_pointe_local_chose(state, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_PORT", "7984")
    local.write_config()
    monkeypatch.delenv("CLAUDE_VOICE_LOCAL_PORT")
    assert local.port() == 7984


def test_doctor_in_local_mode_reports_the_measured_local_setup_not_a_key_to_buy(state, monkeypatch, capsys):
    from pointe import doctor

    local.write_config()
    monkeypatch.setattr(local, "answering", lambda *a: True)
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 1)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 1)
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    doctor.main()
    out = capsys.readouterr().out
    assert doctor.LOCAL_MEASURED in out and "Next key" not in out and "Start with one Gemini key" not in out
    assert "@@" not in doctor.LOCAL_MEASURED


def test_a_local_text_call_keeps_the_callers_length_limit(state, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    seen = {}

    async def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="yes"))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(vendors, "_clients", {vendors.LOCAL: client})
    assert asyncio.run(vendors.text("local:m", "is this what they asked?", max_tokens=16)) == "yes"
    assert seen["max_tokens"] == 16  # the gate's 5 s budget: an unbounded local answer can run past it


@pytest.mark.skipif(sys.platform != "darwin" or __import__("platform").machine() != "arm64", reason="MLX: Apple silicon only")
def test_local_ears_on_apple_silicon_need_no_faster_whisper(monkeypatch):
    """The local extra installs mlx-whisper only, there: pipecat's Whisper module imports faster-whisper first, and the
    first live call died on it."""
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails, as when it is not installed
    for name in [m for m in sys.modules if m.startswith("pipecat.services.whisper")]:
        monkeypatch.delitem(sys.modules, name)
    ears = vendors._local_ears()
    assert ears._settings.model == vendors.LOCAL_EARS_MODEL


@pytest.mark.skipif(sys.platform != "darwin" or __import__("platform").machine() != "arm64", reason="MLX: Apple silicon only")
def test_local_ears_load_from_disk_without_asking_the_hub(monkeypatch):
    huggingface_hub = pytest.importorskip("huggingface_hub", reason="needs the local extra")

    asked = []

    def snapshot_download(repo, local_files_only=False, **kwargs):
        asked.append(local_files_only)
        return "/models/whisper-turbo"

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot_download)
    assert vendors._local_ears().model_path == "/models/whisper-turbo" and asked == [True]


def test_the_text_model_server_starts_offline(state, monkeypatch, tmp_path):
    seen = {}

    class Proc:
        pid = 1

        def poll(self):
            return None

    def popen(args, **kwargs):
        seen.update(kwargs["env"])
        return Proc()

    bin_ = tmp_path / "server"
    bin_.write_text("")
    monkeypatch.setattr(local, "server_bin", lambda: bin_)
    monkeypatch.setattr(local.subprocess, "Popen", popen)
    monkeypatch.setattr(local, "answering", lambda *a: bool(seen))
    monkeypatch.setattr(local, "_warm", lambda m: True)
    monkeypatch.setattr(local, "ours", lambda: True)  # the stand-in server holds the port
    monkeypatch.setenv("GOOGLE_API_KEY", "x")
    _pinned_cache(tmp_path, monkeypatch)
    (state / "local").mkdir()
    assert local.start(quiet=True)
    assert seen["HF_HUB_OFFLINE"] == "1" and "GOOGLE_API_KEY" not in seen


def test_a_small_mac_is_refused_the_default_model_but_may_choose_its_own(monkeypatch):
    monkeypatch.setattr(local.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(local.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(local.subprocess, "run", lambda *a, **k: __import__("types").SimpleNamespace(stdout=str(16 * 2**30)))
    assert "16 GB" in local.supported()
    assert local.supported("mlx-community/some-small-model") is None


def test_a_downloaded_model_is_counted_without_the_local_extra(tmp_path, monkeypatch):
    """After pointe local off, the daemon's sync removes huggingface_hub; the models it downloaded are still on disk."""
    import builtins

    real_import = builtins.__import__

    def no_hub(name, *a, **k):
        if name.startswith("huggingface_hub"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_hub)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    repo = tmp_path / "models--mlx-community--whisper-large-v3-turbo"
    store, snapshot = repo / "blobs" / "78", repo / "snapshots" / "rev1"
    store.mkdir(parents=True)
    snapshot.mkdir(parents=True)
    (store / "weights").write_bytes(b"x" * 1000)
    (snapshot / "model.safetensors").symlink_to(store / "weights")
    (repo / "blobs" / "weights.ee45.incomplete").write_bytes(b"x")  # left by a download that was resumed later
    assert local.cached_bytes("mlx-community/whisper-large-v3-turbo") == 1000
    assert local.cached_bytes("mlx-community/not-here") == 0


def _voice_install(monkeypatch, warm):
    import types

    monkeypatch.setattr(local, "voice_refused", lambda: None)
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 1)
    monkeypatch.setattr(local, "write_voice_config", lambda: None)
    monkeypatch.setitem(sys.modules, "pointe.kokoro_mlx", types.SimpleNamespace(warm=warm)); monkeypatch.setattr("pointe.kokoro_mlx", sys.modules["pointe.kokoro_mlx"], raising=False)
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=lambda r, **k: None))


def test_pointe_local_voice_keeps_library_noise_in_the_daemon_log(state, monkeypatch, capfd):
    import os
    import warnings

    def warm():
        warnings.warn("torch.nn.utils.weight_norm is deprecated", FutureWarning)
        print("Creating new KokoroPipeline")
        os.write(2, b"native library chatter\n")

    _voice_install(monkeypatch, warm)
    assert local.install_voice() == 0
    out = capfd.readouterr()
    shown = out.out + out.err
    assert "FutureWarning" not in shown and "KokoroPipeline" not in shown and "chatter" not in shown
    assert "is on" in shown
    log = (local.state() / "daemon.log").read_text()
    assert "FutureWarning" in log and "KokoroPipeline" in log and "chatter" in log


def test_pointe_local_voice_still_shows_a_real_failure(state, monkeypatch, capfd):
    _voice_install(monkeypatch, lambda: "RuntimeError: no Metal device")
    assert local.install_voice() == 1
    out = capfd.readouterr()
    assert "no Metal device" in out.out + out.err


def test_the_summary_for_the_page_and_the_phone_names_the_mode_and_whether_its_models_are_here(state, monkeypatch):
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 0)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 0)
    assert local.summary() == {"mode": "off", "models": None, "line": "Local mode: off"}

    local.write_config()
    assert local.summary() == {"mode": "full", "models": "missing",
                               "line": "Fully local: on · models not downloaded (pointe local)"}
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 2_000_000_000)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 340_000_000)
    assert local.summary() == {"mode": "full", "models": "ready", "line": "Fully local: on · models on this Mac"}

    local.restore_config()
    local.write_voice_config()
    assert local.summary() == {"mode": "voice", "models": "ready",
                               "line": f"{vendors.VOICE_LOCAL}: on · models on this Mac"}
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 0 if repo == local.VOICE_MODEL else 1)
    assert local.summary()["models"] == "missing"
    assert local.summary()["line"] == f"{vendors.VOICE_LOCAL}: on · models not downloaded (pointe local voice)"


@pytest.mark.skipif(sys.platform.startswith("linux"), reason="with no key on the machine /voice/status still raises "
                    "SystemExit somewhere on Linux: https://github.com/ballerine-io/pointe/issues/31")
def test_status_carries_the_local_summary_without_reading_the_disk_on_every_poll(tmp_path, monkeypatch):
    (tmp_path / "token").write_text("secret")
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    from pointe import daemon
    from fastapi.testclient import TestClient

    calls = []
    monkeypatch.setattr(daemon.local, "summary", lambda: calls.append(1) or {"mode": "off", "models": None, "line": "Local mode: off"})
    monkeypatch.setattr(daemon, "_local_cache", (0.0, None))
    client = TestClient(daemon.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": daemon.PAGE_KEY})
    for _ in range(3):
        assert client.get("/voice/status").json()["local"] == {"mode": "off", "models": None, "line": "Local mode: off"}
    assert len(calls) == 1


def _pinned_cache(tmp_path, monkeypatch, repo=local.TEXT_MODEL):
    """A Hugging Face cache as `assets.snapshot` leaves it on a fresh Mac: the pinned commit's folder and no refs/main."""
    from pointe import assets

    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    snapshot = tmp_path / "hub" / f"models--{repo.replace('/', '--')}" / "snapshots" / assets.revision(repo)
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    return snapshot


def _fake_server(monkeypatch, tmp_path, seen, *, warm):
    class Proc:
        pid = 1

        def poll(self):
            return None

    def popen(args, **kwargs):
        seen.update(args=args, cwd=kwargs.get("cwd"))
        return Proc()

    bin_ = tmp_path / "server"
    bin_.write_text("")
    monkeypatch.setattr(local, "server_bin", lambda: bin_)
    monkeypatch.setattr(local.subprocess, "Popen", popen)
    monkeypatch.setattr(local, "answering", lambda *a: bool(seen))
    monkeypatch.setattr(local, "ours", lambda: True)  # the stand-in server is the one start() launched
    monkeypatch.setattr(local, "_warm", warm)
    conftest.no_sleep(monkeypatch, local)
    stopped = []
    monkeypatch.setattr(local, "stop", lambda: stopped.append(True))
    return stopped


def test_the_server_loads_the_pinned_download_on_a_fresh_cache_with_no_refs_main(state, monkeypatch, tmp_path):
    """mlx-lm reads a model name that is not a path at `main`; offline, with no refs/main, it cannot load it at all. The
    server runs where the model's name is a path to the pinned snapshot, for its --model and each request's name."""
    snapshot = _pinned_cache(tmp_path, monkeypatch)
    seen = {}
    _fake_server(monkeypatch, tmp_path, seen, warm=lambda m: True)
    (state / "local").mkdir()
    assert local.start(quiet=True)
    model = seen["args"][seen["args"].index("--model") + 1]
    assert model == local.TEXT_MODEL
    assert (Path(seen["cwd"]) / model).resolve() == snapshot.resolve()


def test_a_server_that_answers_but_cannot_load_the_model_fails_at_once_not_after_ten_minutes(state, monkeypatch, tmp_path,
                                                                                            capsys):
    _pinned_cache(tmp_path, monkeypatch)
    seen, warmed = {}, []
    stopped = _fake_server(monkeypatch, tmp_path, seen, warm=lambda m: warmed.append(m) or False)
    (state / "local").mkdir()
    assert not local.start(quiet=True)
    assert len(warmed) == local.WARM_TRIES and stopped
    assert "could not load" in capsys.readouterr().err


def test_a_failed_start_leaves_the_previous_setup_in_place(state, monkeypatch, tmp_path):
    import types

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.ModuleType("huggingface_hub"))
    (state / "config.json").write_text(json.dumps({"setup": "free"}))
    monkeypatch.setattr(local, "supported", lambda m: None)
    monkeypatch.setattr(local, "cached_bytes", lambda repo: 1)
    monkeypatch.setattr(local, "kokoro_bytes", lambda: 1)
    monkeypatch.setattr(local, "server_bin", lambda: tmp_path)
    monkeypatch.setattr(local, "start", lambda m: False)
    assert local.install() == 1
    assert json.loads((state / "config.json").read_text()) == {"setup": "free"} and not local.on()
class _Impostor:
    """Another program answering an OpenAI-shaped /v1/models on the text-model port, in this test's own process."""

    def __init__(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data": [{"id": "anything"}]}')

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def impostor(state, monkeypatch):
    fake = _Impostor()
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_PORT", str(fake.port))
    (state / "local").mkdir()
    monkeypatch.setattr(local, "server_bin", lambda: state / "no-server-here")  # no real server is ever started
    yield fake
    fake.close()


def test_start_refuses_a_program_on_the_port_that_is_not_its_server(impostor, state, capsys):
    """With no server.pid, whatever answers is not Pointe's: it would get every transcript and write the gate's verdicts."""
    assert local.start(quiet=True) is False
    assert "not the text-model server Pointe started" in capsys.readouterr().err


def test_start_refuses_it_when_server_pid_names_another_process(impostor, state, capsys):
    other = subprocess.Popen(["sleep", "30"])  # alive, and not the listener
    try:
        (state / "local" / "server.pid").write_text(str(other.pid))
        assert local.start(quiet=True) is False
    finally:
        other.kill()
        other.wait()
    assert "not the text-model server Pointe started" in capsys.readouterr().err


def test_start_accepts_its_own_server_already_running(impostor, state):
    import os

    (state / "local" / "server.pid").write_text(str(os.getpid()))  # this process holds the listener
    assert local.start(quiet=True) is True


def test_preflight_refuses_local_mode_when_a_stranger_answers_on_the_port(impostor, state, capsys):
    from pointe import doctor

    local.write_config()
    assert doctor.preflight() == 1
    assert "not the text-model server Pointe started" in capsys.readouterr().out


def test_a_text_model_server_that_is_no_longer_pointes_gets_no_transcript_until_it_is_again(state, monkeypatch):
    """The preflight checks who serves the text model once, at start. The server can exit mid-run and another account
    take its port: the daemon checks again each liveness round (local.recheck), and local text calls are refused while
    the program on the port is not the server Pointe started."""
    import ast
    import asyncio
    from types import SimpleNamespace

    local.write_config()
    sent = []

    async def create(**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="yes"))])

    monkeypatch.setattr(vendors, "_clients", {vendors.LOCAL: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)))})
    monkeypatch.setattr(vendors, "_local_refused", None)
    monkeypatch.setattr(local, "ours", lambda: False)
    local.recheck()
    with pytest.raises(ConnectionError):
        asyncio.run(vendors.text("local:m", "a transcript"))
    assert sent == []
    monkeypatch.setattr(local, "ours", lambda: True)  # Pointe's own server is back on the port
    local.recheck()
    assert asyncio.run(vendors.text("local:m", "a transcript")) == "yes"
    daemon = ast.parse((Path(local.__file__).parent / "daemon.py").read_text())
    steps = {f.name: ast.unparse(f) for f in ast.walk(daemon) if isinstance(f, ast.AsyncFunctionDef)}
    assert "local.recheck" in steps["_recheck_local"] and "_recheck_local" in steps["_liveness_round"], \
        "the daemon's 5-second round checks it again"


def test_a_server_the_user_points_local_url_at_is_theirs_and_not_rechecked(state, monkeypatch):
    local.write_config()
    config = json.loads((state / "config.json").read_text())
    (state / "config.json").write_text(json.dumps({**config, "local_url": "http://localhost:11434/v1"}))  # Ollama, set up by the user
    monkeypatch.setattr(vendors, "_local_refused", None)
    monkeypatch.setattr(local, "ours", lambda: (_ for _ in ()).throw(AssertionError("not asked")))
    local.recheck()
    assert vendors._local_refused is None


def test_status_answers_when_no_setup_can_be_resolved(tmp_path, monkeypatch):
    """With no key at all (a fresh Mac, CI), vendors.resolve raises SystemExit for the daemon's start. Inside a request it
    ended the server's event loop and /voice/status never answered: the status says the keys are missing instead."""
    from pointe import daemon
    from pointe import vendors

    def no_setup():
        raise vendors.MissingKey("CLAUDE_VOICE_READER: no key found")
    monkeypatch.setattr(vendors, "resolve", no_setup)
    monkeypatch.setattr(vendors, "local_only", lambda: False)
    monkeypatch.setattr(daemon, "_setup", None)
    monkeypatch.setattr(daemon, "_keys_cache", None)
    got = daemon._keys_status()
    assert set(got["uses"]) == set(vendors.KEYS) and not any(got["uses"].values()) and got["line"]
