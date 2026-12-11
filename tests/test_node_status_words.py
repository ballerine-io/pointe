"""`pointe node status` and the doctor say why the hub is unreachable in words, and give no round trip for a link that
is down. QA round 2: "Link: down (cannot reach studio at ...: ClientConnectorError), round trip 1 ms"."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import aiohttp

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import node  # noqa: E402
import node_cli  # noqa: E402


def test_unreachable_is_said_in_words():
    refused = aiohttp.ClientConnectorError(SimpleNamespace(ssl=None, host="h", port=1), OSError(61, "refused"))
    assert "ClientConnectorError" not in node._unreachable(refused) and "nothing answers" in node._unreachable(refused)
    assert node._unreachable(asyncio.TimeoutError()) == "it did not answer in time"
    assert node._unreachable(ValueError("x")) == "the connection failed"


def test_a_link_that_is_down_shows_no_round_trip(tmp_path, monkeypatch, capsys):
    hub = {"id": "h1", "name": "studio", "host": "studio.example.internal", "port": 7443}
    monkeypatch.setattr(node_cli, "pairing", lambda state: ({"name": "devbox", "hub": hub}, "ab" * 32))
    monkeypatch.setattr(node_cli.nodelink, "fingerprint", lambda key: "fp")
    monkeypatch.setattr(node_cli, "_local", lambda *a: {"node": True, "link": "down", "link_error": "cannot reach studio",
                                                        "rtt_ms": 1, "connected": False})
    node_cli.status(tmp_path, 1)
    out = capsys.readouterr().out
    assert "Link: down (cannot reach studio)" in out and "round trip" not in out


def test_a_revoked_machine_says_who_revoked_it_until_it_is_paired_again(tmp_path, monkeypatch, capsys):
    """It said "not paired with a hub", as on a machine that never was: nothing told the person why the node stopped."""
    node_cli.nodelink.note_revoked(tmp_path, "studio")
    node_cli.status(tmp_path, 1)
    out = capsys.readouterr().out
    assert out.startswith("studio revoked this machine (") and "pointe add computer" in out and "pointe node join" in out
    hub = {"id": "0" * 16, "name": "studio"}
    monkeypatch.setattr(node_cli, "_daemon_here", lambda port: False)
    monkeypatch.setattr(node_cli.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    monkeypatch.setattr(node_cli, "_reachable", lambda invited: {})

    async def paired(invited, body):
        return {"node_id": "1" * 16, "node_key": "ab" * 32, "hub": hub, "name": "devbox", "vendors": []}

    monkeypatch.setattr(node_cli, "_pair_request", paired)
    line = f"pointe://hub?v={node_cli.nodelink.INVITE_VERSION}&host=studio.example.internal&port=7443&fp={'ab' * 32}&code=K7PQ-2MXD"
    node_cli.join(line, None, state=tmp_path, port=1, start=False)
    assert node_cli.nodelink.revoked_line(tmp_path) is None


def test_a_link_up_through_the_relay_names_the_relay_not_the_direct_address(tmp_path, monkeypatch, capsys):
    """Multi-machine run: with the direct address refused and the link up through the relay, status said "paired with
    studio at studio.example.internal:7443", the address it could not reach."""
    hub = {"id": "h1", "name": "studio", "host": "studio.example.internal", "port": 7443, "fp": "ab" * 32}
    relay = {"kind": "relay", "host": "relay.example.org", "port": 443, "fp": "cd" * 32}
    config = {"name": "devbox", "hub": hub, "routes": [relay]}
    monkeypatch.setattr(node_cli, "pairing", lambda state: (config, "ab" * 32))
    monkeypatch.setattr(node_cli.nodelink, "fingerprint", lambda key: "fp")
    live = {"node": True, "link": "up", "route": "relay", "rtt_ms": 40, "connected": True, "sessions": []}
    monkeypatch.setattr(node_cli, "_local", lambda *a: live)
    node_cli.status(tmp_path, 1)
    out = capsys.readouterr().out
    assert "relay.example.org:443" in out and "through its relay" in out, out
    assert "studio.example.internal" not in out.splitlines()[0], out
    live["route"] = "direct"
    node_cli.status(tmp_path, 1)
    out = capsys.readouterr().out
    assert "at studio.example.internal:7443" in out.splitlines()[0] and "relay" not in out, out


def test_an_ipv6_address_is_written_with_brackets(tmp_path, monkeypatch, capsys):
    hub = {"id": "h1", "name": "studio", "host": "fd7a:115c:a1e0::1", "port": 7443}
    monkeypatch.setattr(node_cli, "pairing", lambda state: ({"name": "devbox", "hub": hub}, "ab" * 32))
    monkeypatch.setattr(node_cli.nodelink, "fingerprint", lambda key: "fp")
    monkeypatch.setattr(node_cli, "_local", lambda *a: None)
    node_cli.status(tmp_path, 1)
    assert "at [fd7a:115c:a1e0::1]:7443," in capsys.readouterr().out
