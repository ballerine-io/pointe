"""bin/voice-open opens the page where setup said it runs: the default browser when it is Chrome or another Chromium
browser, else Chrome, saying why; with no Chrome, the default browser and a line that it is not checked. The address
carries a one-time code the daemon gave for the token, never the page key: any user of the machine can read a command
line, and a browser keeps its addresses in its history.

uv run pytest -q tests/test_voice_open.py
"""

import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
URL = "http://localhost:7999/voice?code=synthetic-one-time-code"
SECRETS = ("synthetic-page-key", "synthetic-token")
# curl as voice-ask runs it: what it was asked is written down, the token must come through its --config, and the
# daemon answers FAKE_STATUS (200 with a code by default).
CURL = """#!/bin/bash
echo "curl $*" >> {argv}
cfg=""; prev=""; for a in "$@"; do [ "$prev" = --config ] && cfg="$a"; prev="$a"; done
grep -q 'Authorization: Bearer synthetic-token' "$cfg" || {{ printf 'forbidden\\n403'; exit 0; }}
case "${{FAKE_STATUS:-200}}" in
  200) printf '{{"code": "synthetic-one-time-code"}}\\n200' ;;
  *) printf '{{"detail": "Not Found"}}\\n%s' "$FAKE_STATUS" ;;
esac
"""
LS = "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"


def _open(tmp_path, system: str, default: str | None, chrome: bool, display: bool = True, args: tuple = (),
          chrome_name: str = "google-chrome") -> tuple[subprocess.CompletedProcess, list]:
    """voice-open as shipped, beside a voice-ours that finds Pointe running; `open`, `xdg-open`, Chrome and the
    default-browser lookup are fakes that record what they were asked."""
    env, bin_, log = _machine(tmp_path, system, default, chrome, display, chrome_name)
    got = subprocess.run([str(bin_ / "voice-open"), *args], env=env, capture_output=True, text=True, timeout=30)
    for _ in range(20):  # Chrome on Linux is started in the background
        if log.exists():
            break
        subprocess.run(["sleep", "0.05"])
    asked = log.read_text().splitlines() if log.exists() else []
    _no_secret_on_a_command_line(tmp_path, asked)
    return got, asked


def _no_secret_on_a_command_line(tmp_path, asked: list):
    """Neither the page key nor the token is in what the browser, the opener or curl were started with."""
    argv = (tmp_path / "curl-argv").read_text() if (tmp_path / "curl-argv").exists() else ""
    for secret in SECRETS:
        assert secret not in argv and not any(secret in line for line in asked), (secret, argv, asked)


def _machine(tmp_path, system, default, chrome, display=True, chrome_name="google-chrome"):
    """The fakes and the environment: (env, the bin folder holding voice-open, the log of what was opened)."""
    bin_, fake, state, home = tmp_path / "bin", tmp_path / "fake", tmp_path / "state", tmp_path / "home"
    for folder in (bin_, fake, state, home):
        folder.mkdir()
    for name in ("voice-open", "voice-ask", "pointe-python"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    (tmp_path / "pointe").mkdir()
    shutil.copy(ROOT / "pointe" / "skew.py", tmp_path / "pointe" / "skew.py")  # voice-ask's sentence for a refusal
    (bin_ / "voice-ours").write_text("#!/bin/bash\nexit 0\n")
    log = tmp_path / "asked"
    scripts = {"open": f'echo "open $*" >> {log}', "xdg-open": f'echo "xdg-open $*" >> {log}', "uname": f"echo {system}",
               "xdg-settings": f"echo {default or ''}"}
    for name, body in scripts.items():
        (fake / name).write_text(f"#!/bin/bash\n{body}\n")
    (fake / "curl").write_text(CURL.format(argv=tmp_path / "curl-argv"))
    if system == "Darwin":
        chrome_path = tmp_path / "Google Chrome.app"
        if default:  # LaunchServices names the default; with no https entry it is Safari
            (home / LS).parent.mkdir(parents=True)
            (home / LS).write_bytes(plistlib.dumps({"LSHandlers": [
                {"LSHandlerURLScheme": "mailto", "LSHandlerRoleAll": "com.apple.mail"},
                {"LSHandlerPreferredVersions": {"LSHandlerRoleAll": "-"}, "LSHandlerRoleAll": default,
                 "LSHandlerURLScheme": "https"}]}, fmt=plistlib.FMT_BINARY))
        if chrome:
            chrome_path.mkdir()
    else:
        chrome_path = fake / chrome_name
        if chrome:
            chrome_path.write_text(f'#!/bin/bash\necho "chrome $*" >> {log}\n')
    for f in [*bin_.iterdir(), *fake.iterdir()]:
        if f.is_file():
            f.chmod(0o755)
    (state / "page_key").write_text("synthetic-page-key")
    (state / "token").write_text("synthetic-token")
    env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(home), "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_VOICE_DAEMON_PORT": "7999", "POINTE_CHROME": str(chrome_path) if chrome else "",
           **({"DISPLAY": ":0"} if display else {})}
    return env, bin_, log


@pytest.mark.parametrize("default", ["com.google.chrome", "com.brave.browser", "company.thebrowser.browser"])
def test_a_mac_whose_default_is_a_chromium_browser_opens_it_and_says_nothing(tmp_path, default):
    got, asked = _open(tmp_path, "Darwin", default, chrome=True)
    assert got.returncode == 0 and asked == [f"open {URL}"] and "Chrome" not in got.stdout, (got.stdout, asked)


@pytest.mark.parametrize("default,name", [(None, "Safari"), ("org.mozilla.firefox", "Firefox")])
def test_a_mac_whose_default_is_another_browser_opens_chrome_and_says_why(tmp_path, default, name):
    got, asked = _open(tmp_path, "Darwin", default, chrome=True)
    assert got.returncode == 0 and asked == [f"open -a {tmp_path / 'Google Chrome.app'} {URL}"], asked
    assert f"Opening Pointe in Google Chrome: its page is tested there, and {name} is not checked." in got.stdout


def test_a_mac_with_no_chrome_opens_the_default_and_says_it_is_not_checked(tmp_path):
    got, asked = _open(tmp_path, "Darwin", None, chrome=False)
    assert got.returncode == 0 and asked == [f"open {URL}"]
    assert "Pointe's page is tested in Google Chrome, which is not installed: Safari is not checked." in got.stdout


def test_linux_with_a_desktop_opens_chrome_when_the_default_is_another_browser(tmp_path):
    got, asked = _open(tmp_path, "Linux", "firefox.desktop", chrome=True)
    assert got.returncode == 0 and asked == [f"chrome {URL}"], asked
    assert "Firefox is not checked" in got.stdout


def test_linux_whose_default_is_chromium_uses_it(tmp_path):
    got, asked = _open(tmp_path, "Linux", "chromium-browser.desktop", chrome=True)
    assert asked == [f"xdg-open {URL}"], asked


def test_a_linux_hub_with_no_desktop_keeps_its_opener(tmp_path):
    got, asked = _open(tmp_path, "Linux", "firefox.desktop", chrome=True, display=False)
    assert asked == [f"xdg-open {URL}"], asked


@pytest.mark.parametrize("system,default,chrome,said", [
    ("Darwin", "com.brave.browser", False, "default"),
    ("Darwin", "com.microsoft.edgemac", False, "default"),
    ("Darwin", "company.thebrowser.browser", False, "default"),
    ("Darwin", None, True, "chrome"),
    ("Darwin", None, False, "none"),
    ("Linux", "firefox.desktop", True, "chrome"),
    ("Linux", "firefox.desktop", False, "none"),
])
def test_the_browser_check_says_where_the_page_would_open_and_opens_nothing(tmp_path, system, default, chrome, said):
    got, asked = _open(tmp_path, system, default, chrome, args=("--browser",))
    assert got.stdout.strip() == said and got.returncode == (1 if said == "none" else 0) and asked == [], (got, asked)


def test_linux_with_chromium_and_another_default_opens_chromium(tmp_path):
    """Setup accepted Chromium on Linux, and the opener only looked for google-chrome: one list now, in voice-open.
    The PATH holds only fakes and wrapped core tools, so a real Chrome on the machine (CI's runner has one) is not
    found first."""
    env, bin_, log = _machine(tmp_path, "Linux", "firefox.desktop", True, chrome_name="chromium")
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ("bash", "grep", "sed", "head", "cat", "dirname", "nohup"):
        (tools / tool).write_text(f'#!/bin/sh\nexec {shutil.which(tool)} "$@"\n')
        (tools / tool).chmod(0o755)
    env.pop("POINTE_CHROME")  # found on the PATH, as on a real machine
    env["PATH"] = f"{tmp_path / 'fake'}:{tools}"
    got = subprocess.run([str(bin_ / "voice-open"), "--browser"], env=env, capture_output=True, text=True, timeout=30)
    assert got.stdout.strip() == "chrome" and got.returncode == 0, got
    got = subprocess.run([str(bin_ / "voice-open")], env=env, capture_output=True, text=True, timeout=30)
    for _ in range(20):
        if log.exists():
            break
        subprocess.run(["sleep", "0.05"])
    assert log.read_text().splitlines() == [f"chrome {URL}"], got
    assert "Opening Pointe in Chromium: its page is tested in Chrome" in got.stdout, got.stdout
    _no_secret_on_a_command_line(tmp_path, log.read_text().splitlines())


def test_a_pointe_too_old_to_give_a_code_opens_nothing_and_says_to_restart_it(tmp_path):
    """Falling back to the key would put it back on the command line; the newer Pointe gives codes once restarted."""
    env, bin_, log = _machine(tmp_path, "Darwin", "com.google.chrome", True)
    got = subprocess.run([str(bin_ / "voice-open")], env={**env, "FAKE_STATUS": "404"}, capture_output=True, text=True,
                         timeout=30)
    assert got.returncode != 0 and not log.exists(), (got, log.read_text() if log.exists() else "")
    assert "pointe restart" in got.stderr, got.stderr
    _no_secret_on_a_command_line(tmp_path, [])
    assert "synthetic-page-key" not in got.stdout + got.stderr


def test_the_code_voice_open_gets_from_a_real_guard_opens_the_page_once_with_the_page_key(tmp_path):
    """End to end, with no fakes between them: voice-open, voice-ask and the real curl ask the daemon's LocalAuth for a
    code with the token, and the address the browser got opens the page once."""
    import socket
    import sys
    import threading
    import time
    from http.cookies import SimpleCookie

    import uvicorn
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    sys.path.insert(0, str(ROOT))
    from pointe.guards import LOCAL_COOKIE, LocalAuth, OpenCodes, page_host

    env, bin_, log = _machine(tmp_path, "Darwin", "com.google.chrome", True)
    (tmp_path / "fake" / "curl").unlink()
    (tmp_path / "fake" / "curl").write_text(f'#!/bin/bash\necho "curl $*" >> {tmp_path / "curl-argv"}\n'
                                            f'exec {shutil.which("curl")} "$@"\n')
    (tmp_path / "fake" / "curl").chmod(0o755)
    codes = OpenCodes()  # one store for the served app and the browser's TestClient below
    app = FastAPI()
    app.get("/voice")(lambda: {"ok": True})
    app.add_middleware(LocalAuth, token="synthetic-token", page_key="synthetic-page-key", codes=codes)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        got = subprocess.run([str(bin_ / "voice-open")], env={**env, "CLAUDE_VOICE_DAEMON_PORT": str(port)},
                             capture_output=True, text=True, timeout=30)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    asked = log.read_text().splitlines() if log.exists() else []
    _no_secret_on_a_command_line(tmp_path, asked)
    assert got.returncode == 0 and len(asked) == 1 and asked[0].startswith(f"open http://localhost:{port}/voice?code="), (got, asked)
    code = asked[0].split("?code=", 1)[1]
    browser = TestClient(app, base_url=f"http://{page_host('synthetic-page-key')}:{port}", follow_redirects=False)
    r = browser.get(f"/voice?code={code}")
    assert r.status_code == 200 and SimpleCookie(r.headers["set-cookie"])[LOCAL_COOKIE].value == "synthetic-page-key"
    assert browser.get(f"/voice?code={code}").status_code == 403


@pytest.mark.parametrize("default,chrome,ready", [("com.brave.browser", False, True), (None, True, True),
                                                  (None, False, False)])
def test_pointe_setup_asks_the_opener_whether_this_mac_has_a_browser_for_the_page(tmp_path, monkeypatch, default, chrome,
                                                                                   ready):
    """pointe setup refused a Mac whose default is Brave, Edge or Arc with no Chrome, which voice-open opens the page
    in: setup now asks voice-open itself."""
    import sys

    sys.path.insert(0, str(ROOT))
    from pointe import terminal_setup

    env, bin_, _ = _machine(tmp_path, "Darwin", default, chrome)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(terminal_setup, "BIN", bin_)
    assert terminal_setup.chrome() is ready


def test_the_plugin_setup_asks_the_opener_too():
    """/pointe:setup looked for Google Chrome.app under /Applications: it refused Brave, Edge and Arc the opener uses."""
    text = (ROOT / "plugin" / "commands" / "setup.md").read_text()
    allowed = text.split("allowed-tools:", 1)[1].split("\n", 1)[0]
    assert "Bash(${CLAUDE_PLUGIN_ROOT}/bin/voice-open --browser)" in allowed
    step = " ".join(text.split("**Step 1 of 4: this Mac.**", 1)[1].split("**Step 2 of 4", 1)[0].split())
    assert "`${CLAUDE_PLUGIN_ROOT}/bin/voice-open --browser`" in step and '"google chrome"' not in step
