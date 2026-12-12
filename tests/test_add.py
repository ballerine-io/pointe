"""`pointe add phone` and `pointe add computer` (pointe/add_cli.py): one code each, every route in it, and the Allow
asked right there for a device that paired through the relay. The phone's code is made in the terminal and handed to
the running Pointe as its SHA-256 only (phone_pairing.PhoneLink.take_terminal_code)."""

import json
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import add_cli  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import phone_pairing  # noqa: E402

WAITS = {"kind": "phone", "id": "p9", "name": "Dana's iPhone", "what": "phone", "words": "plum grape beach puffin", "since": 1}


class Daemon:
    """The running Pointe, as the CLI asks it: a status whose phones change after `after` polls, and Allow recorded."""

    def __init__(self, new_phone=None, after=1, invite=None):
        self.polls, self.posts, self.new_phone, self.after, self.invite = 0, [], new_phone, after, invite or []

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posts.append((path, body))
            return {"link": "pointe://hub?v=1&host=studio.example.internal&port=7443&fp=" + "ab" * 32 + "&code=ABCD-EFGH"} \
                if path == "/voice/hub/invite" else {"ok": True}
        if path == "/voice/status":
            self.polls += 1
            phones = [{"id": "old", "name": "Old iPhone"}]
            if self.new_phone and self.polls > self.after:
                phones.append(self.new_phone)
            return {"phones": {"paired": phones}}
        if path == "/voice/link":
            return {"waiting": [WAITS] if self.new_phone and self.new_phone.get("waiting") else []}
        if path == "/voice/hub/invite":
            return self.invite.pop(0) if self.invite else {"code": "ABCD-EFGH"}
        return {"ok": True}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    monkeypatch.setattr(add_cli, "STATE", tmp_path)
    pair.setup("studio.example.internal", "127.0.0.1")
    return tmp_path


def test_add_phone_draws_its_code_in_a_terminal_only(hub, monkeypatch):
    monkeypatch.setattr(add_cli.sys.stdout, "isatty", lambda: False)
    with pytest.raises(SystemExit, match="terminal only"):
        add_cli.main(["phone"])
    assert not (hub / add_cli.CODE_FILE).exists()


def test_add_phone_hands_the_running_pointe_a_code_it_can_redeem_and_asks_allow_for_one_through_the_relay(hub, monkeypatch, capsys):
    from pointe import pair

    daemon = Daemon(new_phone={"id": "p9", "name": "Dana's iPhone", "waiting": True})
    monkeypatch.setattr(add_cli, "_daemon", daemon)
    monkeypatch.setattr(add_cli.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(add_cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    links = []
    real = pair.invite_pairing_link
    monkeypatch.setattr(pair, "invite_pairing_link", lambda code: links.append(real(code)) or links[-1])
    add_cli.phone(wait_secs=5, every=0)
    handed = {"file": json.loads((hub / add_cli.CODE_FILE).read_text())}  # a running Pointe would have taken it
    out = capsys.readouterr().out
    assert "Paired: Dana's iPhone." in out and WAITS["words"] in out
    assert daemon.posts == [("/voice/link/allow", {"kind": "phone", "id": "p9"})]
    code = dict(parse_qsl(urlsplit(links[0]).query))["code"]
    assert code not in json.dumps(handed["file"]), "the file holds the code's hash, never the code"
    (hub / add_cli.CODE_FILE).write_text(json.dumps(handed["file"]))
    link = phone_pairing.PhoneLink(hub, phone_pairing.Phones(hub))
    link.take_terminal_code()
    assert not (hub / add_cli.CODE_FILE).exists(), "taken once"
    assert link.redeem({"code": code, "device": "Dana's iPhone"}, "127.0.0.1")[0] == 200


def test_add_phone_and_computer_work_on_direct_routes_with_no_relay(hub, monkeypatch, capsys):
    from pointe import pair

    daemon = Daemon(new_phone={"id": "p9", "name": "Dana's iPhone"},
                    invite=[{"code": "ABCD-EFGH"}, {"paired": {"name": "devbox", "key_fp": "1234"}}])
    monkeypatch.setattr(add_cli, "_daemon", daemon)
    monkeypatch.setattr(add_cli.sys.stdout, "isatty", lambda: True)
    links = []
    real = pair.invite_pairing_link
    monkeypatch.setattr(pair, "invite_pairing_link", lambda code: links.append(real(code)) or links[-1])
    add_cli.phone(wait_secs=5, every=0)
    q = dict(parse_qsl(urlsplit(links[0]).query))
    assert q["host"] == "studio.example.internal" and "r" not in q, "no relay is linked: direct routes only"
    add_cli.computer("devbox", wait_secs=5, every=0)
    out = capsys.readouterr().out
    assert "Paired: Dana's iPhone." in out and "Joined: devbox" in out
    assert not [path for path, _ in daemon.posts if path.startswith("/voice/link/")], "nothing waits for Allow"


def test_a_terminal_code_that_ended_or_is_damaged_is_dropped(hub):
    link = phone_pairing.PhoneLink(hub, phone_pairing.Phones(hub))
    for written in ({"hash": "ab" * 32, "until": time.time() - 1}, {"hash": "zz", "until": time.time() + 60}, "not json"):
        (hub / add_cli.CODE_FILE).write_text(written if isinstance(written, str) else json.dumps(written))
        link.take_terminal_code()
        assert not link.invites.outstanding and not (hub / add_cli.CODE_FILE).exists()


def test_add_computer_prints_one_line_that_installs_joins_and_keeps_it_running(hub, monkeypatch, capsys):
    daemon = Daemon(invite=[{"code": "ABCD-EFGH"}, {"paired": {"name": "devbox", "key_fp": "1234"}}])
    monkeypatch.setattr(add_cli, "_daemon", daemon)
    add_cli.computer("devbox", wait_secs=5, every=0)
    out = capsys.readouterr().out
    assert 'cd "$(mktemp -d)" && curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh --join \'pointe://hub?' in out
    assert "| sh" not in out and "| bash" not in out, "a download is never piped into a shell"
    assert "--service" in out and "Joined: devbox" in out
    assert daemon.posts == [("/voice/hub/invite", {"name": "devbox"})]


def test_a_computer_that_joined_through_the_relay_is_allowed_only_when_the_owner_says_so(hub, monkeypatch, capsys):
    node = {"kind": "node", "id": "n1", "name": "devbox", "what": "machine", "words": "acorn alder alpha amber", "since": 1}
    daemon = Daemon(invite=[{"paired": {"name": "devbox", "waiting": True}}])
    daemon_get = daemon.__call__
    monkeypatch.setattr(add_cli, "_daemon", lambda m, p, b=None: {"waiting": [node]} if p == "/voice/link" else daemon_get(m, p, b))
    monkeypatch.setattr(add_cli.sys.stdin, "isatty", lambda: False)
    add_cli.computer(None, wait_secs=5, every=0)
    out = capsys.readouterr().out
    assert node["words"] in out and "pointe link allow" in out
    assert not [p for p in daemon.posts if p[0] == "/voice/link/allow"], "with nobody to ask, nothing is allowed"


def test_the_codes_route_list_decodes_with_the_one_parser(hub):
    from pointe import pair

    q = dict(parse_qsl(urlsplit(pair.invite_pairing_link("K7PQ-2MXD")).query))
    assert "r" not in q or nodelink.decode_routes(q["r"])


def test_the_phones_pairing_route_takes_the_terminals_code(hub):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from pointe import hub_nodes

    link = phone_pairing.PhoneLink(hub, phone_pairing.Phones(hub))
    app = FastAPI()
    phone_pairing.install(app, link, page_key="p", listener=None)
    made = hub_nodes.Invites(time.monotonic, secs=phone_pairing.PHONE_INVITE_SECS)
    code = made.make()
    (hub / add_cli.CODE_FILE).write_text(json.dumps({"hash": made._hash.hex(), "until": time.time() + 60}))
    got = TestClient(app).post("/voice/phone/pair", json={"code": code, "device": "Dana's iPhone"})
    assert got.status_code == 200 and len(got.json()["key"]) >= 32


def test_add_fleet_writes_a_private_manifest_whose_line_and_targets_are_the_hubs(hub, monkeypatch, capsys, tmp_path):
    import yaml

    from pointe import agent_fleet as fleet

    calls = []

    def daemon(method, path, body=None):
        calls.append((method, path, body))
        targets = {"ace": {"host": "openclaw-ace.agents.svc", "port": 18789, "local": 40001}}
        return {"name": "prod", "token": "cd" * 32, "targets": targets}

    monkeypatch.setattr(add_cli, "_daemon", daemon)
    out = tmp_path / "out.yaml"
    add_cli.main(["fleet", "prod", "--target", "ace=openclaw-ace.agents.svc:18789", "--out", str(out),
                  "--proxy", "http://proxy.example.com:3128"])
    assert calls == [("POST", "/voice/fleets", {"add": "prod", "targets": ["ace=openclaw-ace.agents.svc:18789"],
                                                "options": {"namespace": "agents", "image": "", "proxy": "http://proxy.example.com:3128"},
                                                "strict": False})]
    assert oct(out.stat().st_mode)[-3:] == "600"
    secret, config, deployment, _ = yaml.safe_load_all(out.read_text())
    line = nodelink.parse_fleet_line(secret["stringData"]["POINTE_JOIN"])
    from pointe import pair

    assert line["host"] == "studio.example.internal" and line["fp"] == pair.fingerprint() and line["token"] == "cd" * 32
    assert fleet.parse_targets(config["data"]["targets"].splitlines()) == {"ace": {"host": "openclaw-ace.agents.svc", "port": 18789}}
    printed = capsys.readouterr().out
    assert f"kubectl apply -f {out}" in printed and "fleet://prod/ace" in printed and "deploy/connector/Dockerfile" in printed


def test_add_fleet_refuses_a_bad_target_before_it_asks_the_hub(hub, monkeypatch):
    monkeypatch.setattr(add_cli, "_daemon", lambda *a, **k: pytest.fail("the hub was asked"))
    with pytest.raises(SystemExit, match="name=host:port"):
        add_cli.main(["fleet", "prod", "--target", "ace"])


def test_fleet_rotate_writes_a_new_manifest_with_the_new_token(hub, monkeypatch, tmp_path):
    import yaml

    monkeypatch.setattr(add_cli, "_daemon", lambda m, p, b=None: {
        "name": "prod", "token": "ef" * 32, "targets": {"ace": {"host": "a.svc", "port": 1, "local": 2}}})
    out = tmp_path / "rotated.yaml"
    add_cli.main(["fleets", "rotate", "prod", "--out", str(out)])
    secret = next(yaml.safe_load_all(out.read_text()))
    assert nodelink.parse_fleet_line(secret["stringData"]["POINTE_JOIN"])["token"] == "ef" * 32



def test_a_relative_manifest_path_is_where_the_command_was_run(hub, monkeypatch, tmp_path):
    monkeypatch.setenv("POINTE_CALLER_DIR", str(tmp_path))
    assert add_cli._out("prod", {"--out": []}) == tmp_path / "pointe-connector-prod.yaml"
    assert add_cli._out("prod", {"--out": ["/abs/x.yaml"]}) == Path("/abs/x.yaml")


def test_rotate_keeps_the_fleets_options_and_checks_everything_before_the_hub_changes(hub, monkeypatch, tmp_path):
    import yaml

    stored = {"namespace": "agents-prod", "image": "registry.example.com/c:1", "proxy": "http://proxy.example.com:3128"}
    monkeypatch.setattr(add_cli, "_daemon", lambda m, p, b=None: {
        "name": "prod", "token": "ef" * 32, "targets": {"ace": {"host": "a.svc", "port": 1, "local": 2}}, "options": stored})
    out = tmp_path / "rotated.yaml"
    add_cli.main(["fleets", "rotate", "prod", "--out", str(out)])
    _, _, deployment, _ = yaml.safe_load_all(out.read_text())
    assert deployment["metadata"]["namespace"] == "agents-prod"
    assert deployment["spec"]["template"]["spec"]["containers"][0]["image"] == "registry.example.com/c:1"
    monkeypatch.setattr(add_cli, "_daemon", lambda *a, **k: pytest.fail("the hub was changed"))
    with pytest.raises(SystemExit, match="http://"):
        add_cli.main(["fleet", "prod", "--target", "ace=a.svc:1", "--proxy", "https://proxy.example.com"])


def test_rotate_checks_its_options_and_its_output_before_it_cuts_the_connectors_off(hub, monkeypatch, tmp_path):
    monkeypatch.setattr(add_cli, "_daemon", lambda *a, **k: pytest.fail("the fleet was rotated"))
    with pytest.raises(SystemExit, match="http://"):
        add_cli.main(["fleets", "rotate", "prod", "--proxy", "https://proxy.example.com"])
    with pytest.raises(SystemExit, match="cannot write"):
        add_cli.main(["fleets", "rotate", "prod", "--out", str(tmp_path / "no-such-folder" / "x.yaml")])


def test_add_fleet_can_ask_for_an_allow_for_each_instance_and_fleet_strict_turns_it_on_and_off(hub, monkeypatch, tmp_path):
    calls = []

    def daemon(method, path, body=None):
        calls.append(body)
        return {"name": "prod", "token": "cd" * 32, "targets": {"ace": {"host": "a.svc", "port": 1, "local": 2}},
                "ok": True, "strict": bool(body.get("on"))}

    monkeypatch.setattr(add_cli, "_daemon", daemon)
    add_cli.main(["fleet", "prod", "--target", "ace=a.svc:1", "--allow-each-instance", "--out", str(tmp_path / "m.yaml")])
    assert calls[-1]["strict"] is True
    add_cli.main(["fleets", "strict", "prod", "on"])
    assert calls[-1] == {"strict": "prod", "on": True}
    add_cli.main(["fleets", "strict", "prod", "off"])
    assert calls[-1] == {"strict": "prod", "on": False}
    with pytest.raises(SystemExit):
        add_cli.main(["fleets", "strict", "prod", "maybe"])
