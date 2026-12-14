"""pointe doctor tells what the running call sees, names a key out of quota, and knows a node. From QA runs: it said
"Pointe is ready" while the page said Cannot hear you over a refused key; an exhausted Gemini key was "ClientError" with
the fix "pointe setup"; on a node it asked for a Gemini key."""

import json
import os
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import doctor  # noqa: E402
from pointe import keys  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import vendors  # noqa: E402


class ClientError(Exception):
    pass


QUOTA = ClientError("429 RESOURCE_EXHAUSTED. You exceeded your current quota, please check your plan and billing details.")


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    (tmp_path / "token").write_text("t")
    return tmp_path


def test_a_key_out_of_quota_is_named_with_its_fix_not_client_error(monkeypatch):
    monkeypatch.setattr(vendors, "key", lambda v: "made-up")

    async def text(*_a):
        raise QUOTA

    monkeypatch.setitem(vendors._TEXT, "gemini", text)
    import asyncio
    import urllib

    ok, said = keys._check("gemini", asyncio, urllib)
    assert ok is None and said == vendors.fault_help("quota", "gemini")
    assert "ClientError" not in said and "billing" in said


def test_an_audio_vendor_answering_429_is_named_too(monkeypatch):
    import asyncio
    import urllib

    monkeypatch.setattr(vendors, "key", lambda v: "made-up")

    class Opener:  # keys._check opens through an opener that refuses redirects (the key must not follow one)
        def open(self, *_a, **_k):
            raise urllib.error.HTTPError("https://api.example.invalid", 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener())
    ok, said = keys._check("soniox", asyncio, urllib)
    assert ok is None and "Soniox" in said and "HTTP 429" not in said


def test_the_running_call_is_asked_only_when_this_state_dirs_daemon_runs(state, monkeypatch):
    asked = []
    monkeypatch.setattr(doctor.skew, "local_open", lambda *a, **k: asked.append(a) or (_ for _ in ()).throw(OSError()))
    assert doctor.running_status() is None and asked == []  # no daemon.pid: the port may be another state dir's Pointe
    (state / "daemon.pid").write_text(str(os.getpid()))
    assert doctor.running_status() is None and len(asked) == 1


def test_the_verdict_names_what_the_running_call_sees():
    status = {"needed": [], "fix": None}
    assert doctor.verdict(0, status, None, [], [("quota", "gemini")]) == [
        "Pointe is not ready: " + vendors.fault_help("quota", "gemini")]
    assert doctor.verdict(0, status, None, ["gemini"], [])[0] == "Pointe is not ready: the Gemini key was refused."
    assert doctor.verdict(0, status, None, [], [])[0].startswith("Pointe is ready")


def _node(state, live, monkeypatch):
    (state / "node.json").write_text(json.dumps({"hub": {"id": "h1", "name": "studio", "host": "studio.example.internal",
                                                         "fp": "ab" * 32}}))
    (state / "node_keys").mkdir()
    (state / "node_keys" / "h1").write_text("k")
    monkeypatch.setattr(doctor, "running_status", lambda: live)


def test_on_a_node_doctor_speaks_of_the_hub_not_a_key(state, monkeypatch, capsys):
    _node(state, {"node": True, "link": "up", "remote_taps": "readable_only"}, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    assert doctor.main() == 0
    out = capsys.readouterr().out
    assert out.startswith("Pointe is ready as a node of studio") and "key" not in out.split("\n")[0].replace("no keys", "")
    assert "can be read out" in out


def test_a_node_that_is_not_running_says_how_to_start_it(state, monkeypatch, capsys):
    _node(state, None, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    assert doctor.main() == 1
    assert "Fix: pointe restart" in capsys.readouterr().out, "a command a person can type, not a path in the release"


def test_a_node_not_yet_paired_says_how_to_pair_not_which_key_it_lacks(state, monkeypatch, capsys):
    (state / "role").write_text("node\n")  # install.sh --node
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    assert doctor.main() == 1
    out = capsys.readouterr().out
    assert out.startswith("This machine is a node, not paired with a hub yet") and "pointe node join" in out
    nodelink.note_revoked(state, "studio")
    assert doctor.main() == 1
    out = capsys.readouterr().out
    assert out.startswith("studio revoked this machine (") and "yet" not in out and "pointe add computer" in out


@pytest.mark.parametrize("ours", [True, False])
def test_the_port_says_whose_it_is(state, monkeypatch, capsys, ours):
    """The clean install's doctor said "Port 7860: in use (Pointe, or another program: pointe status tells which)" while
    it named the running Pointe a few lines below: our own daemon answering is said as such."""
    import socket

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", str(port))
    monkeypatch.setattr(vendors, "key", lambda v: None)
    monkeypatch.setattr(doctor, "running_status", lambda: {"version": "9.9.9", "no_voice": {"vendor": "gemini"}} if ours else None)
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    try:
        doctor.main()
    finally:
        listener.close()
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith(f"Port {port}:"))
    assert line == (f"Port {port}: used by Pointe (running)" if ours
                    else f"Port {port}: in use by another program (pointe status tells which)"), line


def _doctor(state, monkeypatch, capsys, live):
    import subprocess

    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_EARS", "CLAUDE_VOICE_MOUTH"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")
    monkeypatch.setattr(doctor, "running_status", lambda: live)
    monkeypatch.setattr(doctor, "install_lines", lambda: [])
    monkeypatch.setattr(doctor, "phone_lines", lambda: [])
    monkeypatch.setattr(doctor, "footprint_lines", lambda: [])
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    from pointe import setups

    setups.choose("two")
    vendors.note_refused("anthropic")
    code = doctor.main()
    return code, capsys.readouterr().out


@pytest.mark.parametrize("live", [None, {"version": "9.9.9", "key_refused": None, "problem": None}],
                         ids=["not running", "running, its line gone"])
def test_a_remembered_refusal_is_not_ready_whether_or_not_pointe_runs(state, monkeypatch, capsys, live):
    """With Pointe running, the doctor read only the live status, whose refusal line was gone after 90 s: "Pointe is
    ready" while the call could not think."""
    code, out = _doctor(state, monkeypatch, capsys, live)
    assert code == 1 and out.startswith("Pointe is not ready: the Anthropic key was refused.")
    assert any(line.split()[:2] == ["refused", "anthropic"] for line in out.splitlines()), out


def test_a_running_call_whose_refusal_names_no_vendor_is_not_ready(state, monkeypatch, capsys):
    """An older Pointe's status could carry key_refused with vendor "": the doctor skipped it and said ready while the
    call could not think. The brain is the one that refuses without naming its vendor."""
    import socket
    import subprocess

    listener = socket.socket()  # the doctor asks the running Pointe only when its port answers: this test's own port
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", str(listener.getsockname()[1]))

    for env in [*vendors.KEY_ENVS, "CLAUDE_VOICE_BRAIN", "CLAUDE_VOICE_EARS", "CLAUDE_VOICE_MOUTH"]:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 44, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic")
    monkeypatch.setenv("SONIOX_API_KEY", "synthetic-soniox")
    monkeypatch.setattr(doctor, "running_status", lambda: {"version": "9.9.9", "key_refused": {"vendor": "", "ears": False}})
    for quiet in ("install_lines", "phone_lines", "footprint_lines"):
        monkeypatch.setattr(doctor, quiet, lambda: [])
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    from pointe import setups

    setups.choose("two")
    try:
        assert doctor.main() == 1
    finally:
        listener.close()
    assert capsys.readouterr().out.startswith("Pointe is not ready: the Anthropic key was refused.")
