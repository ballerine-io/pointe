"""Several routes to one machine (docs/design/multi-machine-clients.md, 1.2): a route only says where a client opens its
TCP connection; every route ends at the same listener and certificate, so adding one keeps the pin and every pairing.
`pointe pair <method> --add` adds; without it a route replaces the others, as before."""

import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_pair import pair  # noqa: E402,F401  (a fixture)
from test_orchestrator import d  # noqa: E402,F401  (a fixture)


def remote(tmp_path) -> dict:
    return json.loads((tmp_path / "remote.json").read_text())


def test_adding_a_route_keeps_the_certificate_and_the_routes_before_it(pair, tmp_path):
    pair.setup("mac.tail1234.ts.net", "100.64.0.1", kind="tailscale")
    pin = pair.fingerprint()
    pair.setup("kite.example.internal", "127.0.0.1", kind="host", add=True)
    assert pair.fingerprint() == pin, "every pairing stays: the pin is the same certificate"
    got = remote(tmp_path)
    assert got["host"] == "mac.tail1234.ts.net" and got["kind"] == "tailscale", "the first route is still the one lines name"
    assert got["listen"] == ["100.64.0.1", "127.0.0.1"]
    assert [(r["kind"], r["host"]) for r in pair.route_list()] == [("tailscale", "mac.tail1234.ts.net"), ("host", "kite.example.internal")]
    from pointe.remote import Remote
    listener = Remote(tmp_path)
    pair.setup("kite.example.internal", "127.0.0.1", kind="host", add=True)
    assert len(pair.route_list()) == 2, "the same route again is not a second one"
    assert not listener.changed(), "nor a new file: the running listener would restart, and drop every link"


def test_adding_a_route_the_certificate_does_not_name_keeps_every_pairing_and_says_what_the_app_needs(pair, capsys):
    """Machines pin the fingerprint alone, so an added route keeps every pairing. The iPhone app also checks that the
    certificate names the host: pointe pair says so, and how to get one that names every route."""
    pair.setup("mac.tail1234.ts.net", "100.64.0.1", kind="tailscale")
    pin = pair.fingerprint()
    pair.main(["host", "kite.example.internal", "--add"])
    assert pair.fingerprint() == pin
    out = capsys.readouterr().out
    assert "does not name kite.example.internal" in out and "pointe pair rotate" in out, out
    pair.rotate()
    assert all(pair._covers(n) for n in ("mac.tail1234.ts.net", "100.64.0.1", "kite.example.internal")), \
        "rotate names every route there is"


def test_choosing_wifi_in_a_terminal_adds_no_tailscale_listener(pair, monkeypatch):
    monkeypatch.setattr(pair, "_tailscale", lambda: ("mac.tail1234.ts.net", "100.64.0.1"))
    monkeypatch.setattr(pair, "_wifi", lambda: ("192.168.7.22", "192.168.7.22"))
    pair.main(["wifi"])
    assert [r["kind"] for r in pair.route_list()] == ["wifi"], "Tailscale only with pointe pair tailscale --add"


def test_without_add_a_route_replaces_the_others_as_before(pair, tmp_path):
    pair.setup("mac.tail1234.ts.net", "100.64.0.1", kind="tailscale")
    pair.setup("kite.example.internal", "127.0.0.1", kind="host", add=True)
    pair.setup("192.168.7.22", "192.168.7.22", kind="wifi")
    assert [r["kind"] for r in pair.route_list()] == ["wifi"] and "routes" not in remote(tmp_path)


def test_a_remote_json_from_before_routes_is_one_route(pair, tmp_path):
    (tmp_path / "remote.json").write_text(json.dumps({"host": "mac.ts.net", "listen": ["100.64.0.1"]}))
    assert pair.route_list() == [{"kind": "host", "host": "mac.ts.net", "listen": ["100.64.0.1"]}]
    assert pair.route_list() and not (tmp_path / "nothing").exists()


def test_a_public_host_and_an_ssh_route(pair, tmp_path):
    pair.main(["host", "pointe.example.com", "--public"])
    assert pair.route_list()[0]["kind"] == "public"
    pair.main(["ssh", "sam@kite.example.com", "--add"])
    ssh = pair.route_list()[-1]
    assert ssh == {"kind": "ssh", "host": "sam@kite.example.com", "listen": ["127.0.0.1"]}, "the tunnel ends on this machine's loopback"
    with pytest.raises(SystemExit):
        pair.main(["ssh", "sam@kite; rm -rf /"])  # a target is a user and a host, nothing a shell would read


def test_the_status_lists_the_routes_and_a_client_line_names_an_ssh_target(pair, tmp_path):
    pair.setup("pointe.example.com", "127.0.0.1", kind="public")
    pair.setup("sam@kite.example.com", "127.0.0.1", kind="ssh", add=True)
    assert pair.routes_status() == [{"kind": "public", "host": "pointe.example.com", "port": pair.TLS_PORT},
                                    {"kind": "ssh", "host": "sam@kite.example.com", "port": pair.TLS_PORT}]
    q = parse_qs(urlparse(pair.invite_pairing_link("ABCD-EFGH")).query)
    assert q["via"] == ["public"] and q["host"] == ["pointe.example.com"]


def test_the_listener_answers_every_route_name_and_no_other(pair, tmp_path):
    from pointe.remote import Remote
    pair.setup("mac.tail1234.ts.net", "100.64.0.1", kind="tailscale")
    pair.setup("kite.example.internal", "127.0.0.1", kind="host", add=True)
    r = Remote(tmp_path)
    assert r._own_host({"host": "mac.tail1234.ts.net:7443"}) and r._own_host({"host": "kite.example.internal:7443"})
    assert not r._own_host({"host": "evil.example:7443"}) and not r._own_host({"host": "127.0.0.1:7443"})
    port = pair.TLS_PORT  # a browser on the second route: its POSTs and the call's WebSocket carry that origin
    assert r._own_origin(f"https://kite.example.internal:{port}") and r._own_origin(f"https://mac.tail1234.ts.net:{port}")
    assert not r._own_origin(f"https://evil.example:{port}")
    pair.setup("sam@kite.example.com", "127.0.0.1", kind="ssh", add=True)
    assert Remote(tmp_path)._own_host({"host": "127.0.0.1:17443"}), "through a tunnel the name is this machine's loopback"


def test_the_daemons_status_lists_this_machines_routes(d):
    """The status's `routes` (shown to the phone and the page on the machine) come from this state's remote.json."""
    (d.STATE_DIR / "remote.json").write_text(json.dumps({"host": "mac.ts.net", "listen": ["100.64.0.1"], "kind": "tailscale"}))
    try:
        [route] = d._routes()
        # `fp` is there once the listener has a certificate (tests/test_door.py checks it is that certificate's)
        assert {k: v for k, v in route.items() if k != "fp"} == {"kind": "tailscale", "host": "mac.ts.net",
                                                                "port": d.remote.TLS_PORT}
    finally:
        (d.STATE_DIR / "remote.json").unlink()
    assert d._routes() == []


def test_a_line_for_an_ssh_route_points_at_the_tunnels_end_and_names_its_target(pair, tmp_path):
    pair.main(["ssh", "sam@kite.example.com"])
    q = parse_qs(urlparse(pair.invite_pairing_link("ABCD-EFGH")).query)
    assert q["host"] == ["127.0.0.1"] and q["ssh"] == ["sam@kite.example.com"] and q["via"] == ["ssh"]


def test_an_invite_and_the_route_check_never_take_an_ssh_target_for_a_host_name(pair, tmp_path, monkeypatch):
    """`user@host` is where a client runs ssh to: an invite naming it sent the other machine to a name that cannot
    exist, and `pointe doctor` looked it up as one."""
    from pointe import guests
    from pointe import phone_check

    pair.setup("sam@kite.example.com", "127.0.0.1", kind="ssh")
    with pytest.raises(SystemExit, match="SSH route"):
        pair.invite_link("ABCD-EFGH")
    pair.setup("kite.example.internal", "127.0.0.1", kind="host", add=True)
    assert parse_qs(urlparse(pair.invite_link("ABCD-EFGH")).query)["host"] == ["kite.example.internal"]
    assert "kite.example.internal" in guests.invite_line("ABCD-EFGH", "studio")
    looked_up = []
    monkeypatch.setattr(phone_check, "probe", lambda host, *a, **k: looked_up.append(host) or "ok")
    found = phone_check.check(tmp_path, pair.TLS_PORT)
    assert found["ok"] is True and looked_up == ["127.0.0.1"] and found["host"] == "sam@kite.example.com"


def test_a_public_name_is_never_added_under_a_certificate_that_names_this_macs_own_addresses(pair):
    """The certificate is read before pairing: added beside a Wi-Fi or Tailscale route, it would show the LAN address and
    the Tailscale name to the internet. Refused, with the way that keeps them off it."""
    pair.setup("mac.tail1234.ts.net", "100.64.0.1", kind="tailscale")
    with pytest.raises(SystemExit) as refused:
        pair.main(["host", "pointe.example.com", "--public", "--add"])
    said = str(refused.value)
    assert "pointe pair host pointe.example.com --public" in said and "--add" not in said.split("pointe pair host")[1], said
    assert [r["kind"] for r in pair.route_list()] == ["tailscale"]
    pair.main(["host", "kite.example.internal", "--add"])  # a name you route yourself stays allowed beside it
    assert [r["kind"] for r in pair.route_list()] == ["tailscale", "host"]
