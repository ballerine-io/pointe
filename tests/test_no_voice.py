"""A first run with no model key (docs/getting-started.md): Pointe starts, serves the page, approvals, holds and the inbox,
and refuses only a call, saying "Add a voice" with the one thing to do. A refused key or a bad setting still stops a
start in words, and a running Pointe is never replaced by a setup that cannot talk."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import doctor  # noqa: E402
from pointe import vendors  # noqa: E402

ENVS = {vendor: env for vendor, (env, _) in vendors.KEYS.items()}


@pytest.fixture
def keys(tmp_path, monkeypatch):
    """Only the keys a test gives, from the environment: the Keychain is never asked (its tool answers "not found")."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_READER", "CLAUDE_VOICE_CHECKER", "CLAUDE_VOICE_EARS",
                "CLAUDE_VOICE_MOUTH", "CLAUDE_VOICE_LOCAL_ONLY", "CLAUDE_VOICE_VOICE_LOCAL"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))

    def give(*vendor_names):
        for v in vendor_names:
            monkeypatch.setenv(ENVS[v], f"synthetic-{v}")
    return give


# ---------- which key a call lacks ----------

def test_with_no_key_the_voice_lacks_the_one_key_that_starts_it(keys):
    got = vendors.missing_voice()
    assert got == {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}
    assert got["line"].startswith("No voice yet") and "Pointe needs a Gemini key to talk." in got["line"]
    assert "Approvals, holds" in got["line"] and "alerts" not in got["line"], "an alert's question needs the reader"


def test_part_of_a_set_lacks_the_key_that_fills_the_empty_roles(keys):
    keys("anthropic")
    assert vendors.missing_voice()["vendor"] == "soniox"


def test_a_chosen_setup_lacks_its_own_key(keys, tmp_path):
    keys("gemini")
    (tmp_path / "config.json").write_text('{"setup": "two"}')
    assert vendors.missing_voice()["vendor"] in ("soniox", "anthropic")


def test_with_a_start_set_nothing_is_missing(keys):
    keys("gemini")
    assert vendors.missing_voice() is None


def test_fully_local_mode_never_lacks_a_key(keys, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_ONLY", "1")
    assert vendors.missing_voice() is None


def test_the_words_never_say_error():
    for vendor in vendors.KEYS:
        for line in (vendors.no_voice_line(vendor), vendors.add_voice_command(vendor)):
            assert "error" not in line.lower() and "—" not in line
    assert vendors.add_voice_command("gemini") == "Add a voice: pointe key gemini"


# ---------- the start: a step, not a failure ----------

def test_preflight_with_no_key_passes_and_says_add_a_voice(keys, capsys):
    assert doctor.preflight() == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Add a voice: pointe key gemini" in out and "without a voice" in out
    assert vendors.WHAT_YOU_NEED in out and vendors.WHY_KEYS in out
    assert "error" not in out.lower()


def test_preflight_with_part_of_a_set_passes_and_names_the_key(keys, capsys):
    keys("anthropic")
    assert doctor.preflight() == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Add a voice: pointe key soniox" in out and "Pointe cannot hear you or speak yet: add a Soniox key." in out


def test_before_a_restart_a_missing_key_still_keeps_the_running_pointe(keys, capsys, monkeypatch):
    """`pointe restart` replaces a running Pointe only once the new setup can talk: a switch to a setup whose key is
    not saved must not swap a working voice for one with none."""
    monkeypatch.setattr(sys, "argv", ["doctor.py", "--preflight", "--restart"])
    assert doctor.main() == 1
    assert "Add a voice: pointe key gemini" in capsys.readouterr().out


def test_a_setting_that_cannot_run_still_stops_the_start(keys, capsys, monkeypatch):
    keys("gemini")
    monkeypatch.setenv("CLAUDE_VOICE_BRAIN", "nosuchvendor:x")
    assert doctor.preflight() == 1
    assert "unknown vendor" in capsys.readouterr().out


def test_doctor_says_a_running_pointe_has_no_voice_yet_never_no_problem():
    voiceless = {"version": "1.2.3", "no_voice": {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}}
    assert doctor.running_line(voiceless) == "Running Pointe 1.2.3: no voice yet"
    assert doctor.running_line({"version": "1.2.3"}) == "Running Pointe 1.2.3: no problem reported"
    assert doctor.running_line({"version": "1.2.3", "problem": "skew", **voiceless}) == "Running Pointe 1.2.3: skew"


def test_the_doctor_says_add_a_voice_and_keeps_the_verdict_words_setup_reads():
    lines = doctor.verdict(0, {"needed": ["gemini"], "fix": "gemini"}, None, [])
    assert lines[0] == "Pointe is not ready to talk. Add a voice: a Gemini key."
    assert lines[1].startswith("Fix: pointe key gemini")
    assert "error" not in " ".join(lines).lower()


def test_pointe_restart_asks_the_strict_check_and_a_start_the_lenient_one():
    pointe = (ROOT / "bin" / "pointe").read_text()
    restart = pointe[pointe.index("  restart) #"):pointe.index("  uninstall) exec")]
    assert "--preflight --restart" in restart
    daemon_script = (ROOT / "bin" / "voice-daemon").read_text()
    assert "--restart" not in daemon_script and daemon_script.count("doctor.py\" --preflight") == 2


# ---------- the daemon with no key: up, and only a call waits ----------

import asyncio  # noqa: E402
import time  # noqa: E402

import httpx  # noqa: E402
from pointe import presence  # noqa: E402
from pointe import skew  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402
from test_orchestrator import add, client_for, d  # noqa: E402,F401  (d is a fixture)


@pytest.fixture
def nokey(d, keys, monkeypatch):
    """The daemon on a Mac with no model key: nothing resolved yet, the Keychain answering "not found"."""
    monkeypatch.setattr(d, "_setup", None)
    monkeypatch.setattr(d, "_keys_cache", None)
    monkeypatch.setattr(d, "PRESENCE", presence.Presence())
    return d


def test_no_setup_is_an_ordinary_exception_never_one_that_ends_the_server(nokey):
    with pytest.raises(vendors.NoVoice) as caught:
        nokey.setup()
    assert not isinstance(caught.value, SystemExit) and isinstance(caught.value, Exception)
    assert caught.value.missing == {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}


def test_the_failure_is_kept_and_the_keychain_is_not_asked_again(nokey, monkeypatch):
    asked = []
    monkeypatch.setattr(vendors, "has", lambda v, **k: asked.append(v) or False)
    for _ in range(5):
        assert nokey.no_voice()["vendor"] == "gemini"
    first = len(asked)
    assert first and all(nokey.no_voice() for _ in range(20)) and len(asked) == first


def test_the_status_says_add_a_voice_and_answers(nokey):
    s = client_for(nokey).get("/voice/status", headers={"authorization": "Bearer secret"})
    assert s.status_code == 200
    assert s.json()["no_voice"] == {"vendor": "gemini", "line": vendors.no_voice_line("gemini")}


def test_with_a_voice_the_status_says_nothing_of_it(d):
    assert client_for(d).get("/voice/status", headers={"authorization": "Bearer secret"}).json()["no_voice"] is None


def test_a_route_that_needs_the_voice_answers_409_with_the_words(nokey):
    r = client_for(nokey).post("/voice/meeting", json={"action": "vendors"}, headers={"authorization": "Bearer secret"})
    assert r.status_code == 409 and r.json()["detail"] == vendors.no_voice_line("gemini")


def test_a_call_is_refused_with_add_a_voice_and_the_server_stays_up(nokey, monkeypatch):
    links = []
    monkeypatch.setattr(nokey.calllink, "CallLink", lambda *a, **k: links.append(a))  # the call's link: never made
    c = client_for(nokey)
    with pytest.raises(WebSocketDisconnect) as closed:
        with c.websocket_connect("ws://127.0.0.1:7860/voice/call") as ws:  # a bare path would go to "testserver"
            ws.receive_text()
    assert closed.value.code == nokey.CALL_FAILED
    assert closed.value.reason == "Add a voice: Pointe needs a Gemini key to talk (pointe key gemini)"
    assert len(closed.value.reason.encode()) <= 123
    assert nokey.state.call_link is None and links == [], "refused before anything of the call starts"
    assert c.get("/voice/status", headers={"authorization": "Bearer secret"}).status_code == 200


def test_the_daemon_starts_with_no_key_and_writes_the_line_pointe_open_says(nokey, monkeypatch):
    monkeypatch.setattr(nokey, "_start_journal", lambda: None)
    monkeypatch.setattr(nokey, "_liveness", lambda: asyncio.sleep(0))
    marker = nokey.STATE_DIR / "no-voice"
    with TestClient(nokey.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": nokey.PAGE_KEY}) as c:
        assert c.get("/voice/status", headers={"authorization": "Bearer secret"}).json()["no_voice"]["vendor"] == "gemini"
        assert marker.read_text().strip() == "Add a voice: pointe key gemini"


def test_a_start_with_a_voice_takes_the_line_away(d, monkeypatch):
    monkeypatch.setattr(d, "_start_journal", lambda: None)
    monkeypatch.setattr(d, "_liveness", lambda: asyncio.sleep(0))
    monkeypatch.setattr(d.vendors, "warm", lambda roles: None)
    marker = d.STATE_DIR / "no-voice"
    marker.write_text("Add a voice: pointe key gemini\n")
    with TestClient(d.app):
        assert not marker.exists()


def _client(d, cli: bool = False) -> httpx.AsyncClient:
    headers = {"Authorization": f"Bearer {d.TOKEN}", "X-Pointe-Client": f"cli/{d.VERSION} api={skew.API}"} if cli else {}
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=d.app), base_url="http://127.0.0.1:7860",
                             cookies={"pointe_local": d.PAGE_KEY}, headers=headers)


async def _until(condition, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        await asyncio.sleep(0.02)
    return False


def test_with_no_key_a_request_is_held_for_a_screen_listed_in_the_inbox_and_answered(nokey):
    """Hold without a call (docs/features/inbox.md) and `pointe approve`, on a Mac with no key: nothing in that path
    needs a model."""
    s = add(nokey, "s1", "billing")
    s.harness_data["entrypoint"] = "cli"
    nokey.PRESENCE.report("page", True)

    async def go():
        task = asyncio.create_task(nokey._harness_permission(s, "Bash", {"command": "rm -rf build"}, None))
        assert await _until(lambda: bool(s.permission_id))
        async with _client(nokey) as page, _client(nokey, cli=True) as cli:
            status = (await page.get("/voice/status")).json()
            assert status["no_voice"] and any(a["kind"] == "permission" for a in status["attention"])
            [row] = (await cli.get("/voice/inbox")).json()["needs_you"]
            assert row["can_approve"] and "rm -rf build" in row["request"]
            r = await cli.post("/voice/approve", json={"session": "billing", "request_id": s.permission_id,
                                                       "decision": "allow", "action_digest": row["action_digest"]})
            assert r.status_code == 200
        assert await task == "allow"

    asyncio.run(go())


def test_with_no_key_the_alerts_read_what_waits_and_their_settings_answer(nokey):
    s = add(nokey, "s1", "billing")
    s.permission_id, s.permission_since = "r1", time.time()
    assert [a["kind"] for a in nokey._attention()] == ["permission"]
    r = client_for(nokey).get("/voice/sinks", headers={"authorization": "Bearer secret"})
    assert r.status_code == 200


# ---------- pointe open says it too ----------

def _voice_open(tmp_path, no_voice: str | None, opener: str = "works", args: tuple = ()) -> subprocess.CompletedProcess:
    """bin/voice-open as shipped, beside a voice-ours that finds Pointe running, with a browser opener that records."""
    import shutil

    bin_, fake, state = tmp_path / "bin", tmp_path / "fake", tmp_path / "state"
    for folder in (bin_, fake, state):
        folder.mkdir()
    for name in ("voice-open", "voice-ask", "pointe-python"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    (bin_ / "voice-ours").write_text("#!/bin/bash\nexit 0\n")
    (fake / "curl").write_text(f"#!/bin/bash\necho x >> {tmp_path / 'minted'}\n"  # the daemon's code, and how many
                               "printf '{\"code\": \"synthetic-one-time-code\"}\\n200'\n")
    (fake / "curl").chmod(0o755)
    for name in ("open", "xdg-open") if opener == "works" else ():
        (fake / name).write_text(f'#!/bin/bash\necho "$@" >> {tmp_path / "opened"}\n')
        (fake / name).chmod(0o755)
    path = f"{fake}:/usr/bin:/bin"
    if opener in ("failing", "missing"):  # a Linux hub with no desktop: xdg-open fails there, or is not installed
        (fake / "uname").write_text("#!/bin/bash\necho Linux\n")
        (fake / "uname").chmod(0o755)
    if opener == "failing":
        (fake / "xdg-open").write_text('#!/bin/bash\necho "xdg-open: no method available" >&2\nexit 3\n')
        (fake / "xdg-open").chmod(0o755)
    if opener == "missing":  # only the tools voice-open uses, so no system xdg-open is found
        for tool in ("bash", "env", "grep", "sed", "head", "cat", "dirname"):
            (fake / tool).symlink_to(shutil.which(tool, path="/usr/bin:/bin"))
        path = str(fake)
    for f in (bin_ / "voice-open", bin_ / "voice-ours"):
        f.chmod(0o755)
    (state / "page_key").write_text("synthetic-page-key")
    (state / "token").write_text("synthetic-token")
    if no_voice is not None:
        (state / "no-voice").write_text(no_voice + "\n")
    import plistlib  # a user whose default browser is Chrome: which browser opens it is tests/test_voice_open.py's

    ls = tmp_path / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    ls.parent.mkdir(parents=True)
    ls.write_bytes(plistlib.dumps({"LSHandlers": [{"LSHandlerURLScheme": "https", "LSHandlerRoleAll": "com.google.chrome"}]}))
    env = {"PATH": path, "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_VOICE_DAEMON_PORT": "7999", "POINTE_CHROME": ""}
    return subprocess.run([str(bin_ / "voice-open"), *args], env=env, capture_output=True, text=True, timeout=30)


def test_pointe_open_says_add_a_voice_while_pointe_has_none(tmp_path):
    got = _voice_open(tmp_path, vendors.add_voice_command("gemini"))
    assert got.returncode == 0 and (tmp_path / "opened").exists(), got.stderr
    assert "Add a voice: pointe key gemini" in got.stdout and "Approvals, holds" in got.stdout and "alerts" not in got.stdout


@pytest.mark.parametrize("opener", ["failing", "missing"])
def test_a_hub_with_no_browser_says_add_a_voice_and_the_page_address_and_is_not_an_error(tmp_path, opener):
    """A Linux hub with no desktop (xdg-open fails there, or is not installed) is not a failed start: Pointe runs, and
    pointe open says where the page is with a one-time code: the page key itself would stay in the scrollback, in a log
    and in the browser's history. One code is asked for, the one the opener would have had."""
    got = _voice_open(tmp_path, vendors.add_voice_command("gemini"), opener=opener)
    assert got.returncode == 0 and "Add a voice: pointe key gemini" in got.stdout, got.stdout + got.stderr
    assert "http://localhost:7999/voice?code=synthetic-one-time-code" in got.stdout and "within a minute" in got.stdout
    assert "?key=" not in got.stdout and "page_key" not in got.stdout, got.stdout
    assert (tmp_path / "minted").read_text().count("x") == 1
    assert "pointe pair link" in got.stdout and "synthetic-page-key" not in got.stdout + got.stderr
    assert "voice-open:" not in got.stdout + got.stderr


def test_pointe_open_says_the_keychain_line_as_it_is(tmp_path):
    line = vendors.unreadable_voice(_unreadable("gemini"))["line"]
    got = _voice_open(tmp_path, line)
    assert got.stdout.startswith(f"Pointe has no voice yet. {line} Approvals, holds"), got.stdout
    assert "/pointe:setup" not in got.stdout and "Add a voice" not in got.stdout


def _unreadable(vendor):
    e = vendors.KeyUnreadable("pointe.gemini-api-key", "locked")
    e.vendor = vendor
    return e


def test_pointe_open_says_nothing_of_it_with_a_voice(tmp_path):
    got = _voice_open(tmp_path, None)
    assert got.returncode == 0 and got.stdout == "", got.stdout + got.stderr


def test_the_page_opens_at_an_anchor_a_screen_names(tmp_path):
    """The Mac app's "Memory paused" opens the page at its Memory section: `voice-open memory`. An older page without
    that anchor shows its top, as any browser does for an anchor it does not have."""
    got = _voice_open(tmp_path, None, args=("memory",))
    assert got.returncode == 0, got.stderr
    assert (tmp_path / "opened").read_text().strip() == "http://localhost:7999/voice?code=synthetic-one-time-code#memory"


@pytest.mark.parametrize("anchor", ["Memory", "#memory", "memory;open -a Calculator", "a b", "x" * 40, ""])
def test_anything_but_a_plain_anchor_opens_the_page_at_its_top(tmp_path, anchor):
    got = _voice_open(tmp_path, None, args=(anchor,))
    assert got.returncode == 0, got.stderr
    assert (tmp_path / "opened").read_text().strip() == "http://localhost:7999/voice?code=synthetic-one-time-code"


def test_a_call_that_fails_later_for_no_voice_gives_the_same_reason(nokey):
    assert nokey._call_failed(vendors.NoVoice("no key", vendors.missing_voice())) == nokey._no_voice_reason(vendors.missing_voice())
