"""`pointe doctor` says when a newer release is out. It looked only for a newer copy on this machine, so a person on an
old build heard of a release only by running pointe update. One request, the one pointe update makes: github.com's
/releases/latest redirect, read and not followed. No test here reaches github.com: the request is faked."""

import io
import sys
import urllib.error
from email.message import Message
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
import doctor  # noqa: E402


def _redirect(location: str):
    def opened(request, timeout):
        assert request.full_url == "https://github.com/ballerine-io/pointe/releases/latest" and timeout <= 5
        headers = Message()
        headers["Location"] = location
        raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, io.BytesIO())
    return opened


def test_a_newer_release_is_said_with_the_command_that_updates(monkeypatch):
    monkeypatch.delenv("POINTE_SKIP_RELEASE_CHECK", raising=False)
    monkeypatch.setattr(doctor.skew, "version", lambda: "0.13.0")
    monkeypatch.setattr(doctor, "_open_unredirected", _redirect("https://github.com/ballerine-io/pointe/releases/tag/v0.13.1"))
    assert doctor.release_lines() == ["  newest release: 0.13.1, newer than this 0.13.0. pointe update says how to update."]


def test_the_release_here_or_an_older_one_is_only_named(monkeypatch):
    monkeypatch.delenv("POINTE_SKIP_RELEASE_CHECK", raising=False)
    monkeypatch.setattr(doctor.skew, "version", lambda: "0.13.0")
    monkeypatch.setattr(doctor, "_open_unredirected", _redirect("https://github.com/ballerine-io/pointe/releases/tag/v0.13.0"))
    assert doctor.release_lines() == ["  newest release: 0.13.0"]
    monkeypatch.setattr(doctor.skew, "version", lambda: "0.14.0")
    assert doctor.release_lines() == ["  newest release: 0.13.0"]


def test_no_answer_or_an_odd_one_says_it_is_not_known(monkeypatch):
    monkeypatch.delenv("POINTE_SKIP_RELEASE_CHECK", raising=False)

    def refused(request, timeout):
        raise urllib.error.URLError(OSError(61, "refused"))

    monkeypatch.setattr(doctor, "_open_unredirected", refused)
    assert doctor.release_lines() == ["  newest release: not known (github.com did not answer)"]
    monkeypatch.setattr(doctor, "_open_unredirected", _redirect("https://github.com/login?return_to=x"))
    assert doctor.release_lines() == ["  newest release: not known (github.com did not answer)"]


def test_the_doctor_lists_it_under_installed_and_tests_never_ask(monkeypatch, capsys):
    """conftest sets POINTE_SKIP_RELEASE_CHECK=1, as CLAUDE_VOICE_SKIP_KEY_CHECK: no doctor a test runs asks."""
    assert doctor.release_lines() == []
    monkeypatch.delenv("POINTE_SKIP_RELEASE_CHECK")
    monkeypatch.setattr(doctor.skew, "version", lambda: "0.13.0")
    monkeypatch.setattr(doctor, "_open_unredirected", _redirect("https://github.com/ballerine-io/pointe/releases/tag/v0.13.1"))
    monkeypatch.setattr(doctor, "install_lines", lambda: ["  standalone install 0.13.0 /x"])
    for quiet in ("phone_lines", "footprint_lines"):
        monkeypatch.setattr(doctor, quiet, lambda: [])
    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))  # no Keychain
    monkeypatch.setattr(doctor, "running_status", lambda: None)
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    doctor.main()
    out = capsys.readouterr().out
    installed = out.split("\nInstalled:\n", 1)[1].split("\n\n", 1)[0]
    assert installed.splitlines() == ["  standalone install 0.13.0 /x",
                                      "  newest release: 0.13.1, newer than this 0.13.0. pointe update says how to update."]


def test_the_redirect_is_read_not_followed():
    """Only the redirect's Location is read: the page it names is never fetched."""
    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302 if self.path == "/latest" else 200)
            self.send_header("Location", "/tag/v9.9.9")
            self.send_header("content-length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/latest"
        try:
            doctor._open_unredirected(urllib.request.Request(url), timeout=5)
            raised = None
        except urllib.error.HTTPError as e:
            raised = e
        assert raised is not None and raised.code == 302 and raised.headers["Location"] == "/tag/v9.9.9"
        assert hits == ["/latest"]
    finally:
        server.shutdown()
        server.server_close()


def test_the_fully_local_setup_never_asks(monkeypatch):
    monkeypatch.delenv("POINTE_SKIP_RELEASE_CHECK", raising=False)
    monkeypatch.setattr(doctor.vendors, "local_only", lambda: True)
    monkeypatch.setattr(doctor, "_open_unredirected", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert doctor.release_lines() == ["  newest release: not asked (fully local: pointe update looks)"]
