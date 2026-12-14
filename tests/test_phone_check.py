"""The Mac's check of the phone's route (phone_check.py): before the page or the Mac app shows a pairing code, and in
`pointe doctor`. Every probe here goes to a listener this test starts on a free port: never the live 7443."""

import json
import re
import socket
import ssl
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import phone_check  # noqa: E402
from ports import free_port  # noqa: E402

NAME = "pointe.example.internal"


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch):
    """The words below are a Mac's unless a test says Linux: CI runs these on Linux too."""
    monkeypatch.setattr(phone_check, "ON_MAC", True, raising=False)
    monkeypatch.setattr(phone_check, "_tool", lambda name: None)  # never this Mac's own colima, docker or brew


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state dir with a certificate made by `pointe pair host`, listening on loopback."""
    from pointe import pair

    monkeypatch.setattr(pair, "STATE", tmp_path)
    pair.setup(NAME, "127.0.0.1")
    return tmp_path


class Listener:
    """A TLS server with the state dir's certificate (or another), on 127.0.0.1 and a free port."""

    def __init__(self, cert: Path, key: Path, silent: bool = False):
        self.port, self.silent = free_port(), silent
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", self.port))
        self.sock.listen(8)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.held = []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            if self.silent:  # accepts, never answers the handshake: a connector that takes the connection and stalls
                self.held.append(conn)
                continue
            try:
                with self.context.wrap_socket(conn, server_side=True) as tls:
                    tls.recv(1)
            except (OSError, ssl.SSLError):
                pass

    def close(self):
        self.sock.close()
        for c in self.held:
            c.close()


@pytest.fixture
def listener(state):
    made = []

    def start(silent=False, other=None):
        tls = (other or state) / "tls"
        one = Listener(tls / "cert.pem", tls / "key.pem", silent=silent)
        made.append(one)
        return one
    yield start
    for one in made:
        one.close()


@pytest.fixture
def other_cert(tmp_path_factory, monkeypatch):
    from pointe import pair

    elsewhere = tmp_path_factory.mktemp("other")
    monkeypatch.setattr(pair, "STATE", elsewhere)
    pair._certificate(NAME)
    return elsewhere


def resolves(monkeypatch, table: dict):
    real = phone_check._resolve
    monkeypatch.setattr(phone_check, "_resolve", lambda host: table[host] if host in table else real(host))


# ---------- how the phone reaches the Mac ----------

@pytest.mark.parametrize("host,kind", [
    ("192.168.1.20", "wifi"), ("10.0.0.7", "wifi"), ("172.20.1.4", "wifi"), ("127.0.0.1", "wifi"),
    ("100.101.102.103", "tailscale"), ("studio.tail1234.ts.net", "tailscale"), ("Studio.Tail1234.TS.net.", "tailscale"),
    ("pointe.example.internal", "name"), ("mac.corp.example", "name"), ("100.example.com", "name"),
])
def test_the_route_is_read_from_the_address_as_pointe_pair_writes_it(host, kind):
    assert phone_check.route_kind(host) == kind


# ---------- one handshake ----------

def test_the_probe_knows_this_macs_listener_by_its_certificate(state, listener):
    from pointe import pair
    port = listener().port
    assert phone_check.probe("127.0.0.1", port, pair.fingerprint()) == "ok"


def test_the_probe_tells_another_certificate_from_this_macs(state, listener, other_cert):
    from pointe import pair
    pair.STATE = state
    port = listener(other=other_cert).port
    assert phone_check.probe("127.0.0.1", port, pair.fingerprint()) == "other_certificate"


def test_the_probe_tells_nothing_listening_from_no_answer_from_no_name(state, listener, monkeypatch):
    from pointe import pair
    fp = pair.fingerprint()
    assert phone_check.probe("127.0.0.1", free_port(), fp) == "refused"
    stall = listener(silent=True).port
    assert phone_check.probe("127.0.0.1", stall, fp, timeout=0.3) == "no_answer"
    resolves(monkeypatch, {NAME: []})
    assert phone_check.probe(NAME, stall, fp) == "no_name"
    assert phone_check.probe("nowhere.invalid", stall, fp) == "no_name", "a reserved name never resolves"


def test_the_probe_checks_the_name_as_the_phone_does(state, listener, monkeypatch):
    """The iPhone app pins the fingerprint and then checks that the certificate names the host it dialled: a route the
    certificate does not name fails on the phone, so it fails here too, not "ok"."""
    from pointe import pair
    port, fp = listener().port, pair.fingerprint()  # the certificate names NAME only
    resolves(monkeypatch, {NAME: ["127.0.0.1"], "other.example.internal": ["127.0.0.1"]})
    assert phone_check.probe(NAME, port, fp, name=NAME) == "ok"
    assert phone_check.probe("other.example.internal", port, fp, name="other.example.internal") == "wrong_name"
    assert phone_check.probe("127.0.0.1", port, fp, name="127.0.0.1") == "wrong_name", "an address must be named too"
    assert phone_check.probe("127.0.0.1", port, fp) == "ok", "the listener's own address: the fingerprint alone"


def test_a_route_the_certificate_does_not_name_says_why_and_the_fix(state, monkeypatch):
    seen = []

    def probe(host, port, fingerprint, timeout=phone_check.TIMEOUT, name=None):
        seen.append((host, name))
        return "ok" if name is None else "wrong_name"
    monkeypatch.setattr(phone_check, "probe", probe)
    found = phone_check.check(state, 7443)
    assert seen == [("127.0.0.1", None), (NAME, NAME)], "the listener by fingerprint, the route by its name as well"
    assert found["ok"] is False and found["state"] == "needs_pairing"
    assert found["said"] == f"{NAME} reaches this Mac's Pointe, but its certificate does not name {NAME}, and the iPhone app checks the name."
    assert "pointe pair rotate" in found["fix"]


# ---------- the check, and its words ----------

def scripted(monkeypatch, answers: dict):
    """What each address answers, instead of a handshake: (host) -> a probe result."""
    seen = []

    def probe(host, port, fingerprint, timeout=phone_check.TIMEOUT, name=None):
        seen.append(host)
        return answers[host]
    monkeypatch.setattr(phone_check, "probe", probe)
    return seen


def test_a_name_that_reaches_this_macs_listener_passes_end_to_end(state, listener, monkeypatch):
    port = listener().port
    resolves(monkeypatch, {NAME: ["127.0.0.1"]})
    found = phone_check.check(state, port)
    assert found["ok"] is True and found["kind"] == "name" and found["host"] == NAME
    assert found["said"] == f"{NAME} reaches this Mac's Pointe." and found["fix"] is None


@pytest.mark.parametrize("answer", ["no_answer", "refused"])
def test_a_name_whose_connector_is_down_says_so_with_the_connector_hint(state, monkeypatch, answer):
    """The owner's morning: the Twingate connector (Docker on Colima) stopped after a reboot. Pointe's listener answers
    on loopback, and the name does not reach it."""
    seen = scripted(monkeypatch, {"127.0.0.1": "ok", NAME: answer})
    found = phone_check.check(state, 7443)
    assert seen == ["127.0.0.1", NAME], "the listener first, then the route"
    assert found["ok"] is False
    assert found["said"] == f"{NAME} does not reach this Mac."
    assert found["fix"] == phone_check.HINTS["name"] and "connector" in found["fix"]
    assert "colima" not in found["fix"].lower(), "the card's line: Colima is for How to fix"
    assert found["help"].startswith("https://github.com/ballerine-io/pointe/blob/main/docs/")


def test_a_name_this_mac_cannot_look_up_is_not_called_broken(state, monkeypatch):
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_name"})
    found = phone_check.check(state, 7443)
    assert found["ok"] is None, "a Twingate name may resolve only on the phone: unknown, not failed"
    assert found["said"] == f"This Mac can't look up {NAME}, so it can't check the route."
    assert found["fix"].endswith(phone_check.HINTS["name"])


def test_a_name_that_reaches_another_server_says_so(state, monkeypatch):
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "other_certificate"})
    found = phone_check.check(state, 7443)
    assert found["ok"] is False and found["said"] == f"{NAME} answers with another certificate: it does not reach this Mac's Pointe."


def test_pointes_own_listener_down_is_said_before_the_route(state, monkeypatch):
    seen = scripted(monkeypatch, {"127.0.0.1": "refused"})
    found = phone_check.check(state, 7443)
    assert seen == ["127.0.0.1"], "the route is not tried when nothing of Pointe's answers"
    assert found["ok"] is False and found["said"] == "Pointe's phone listener does not answer on 127.0.0.1:7443."
    assert found["fix"] == phone_check.START_POINTE


def test_tailscale_and_wifi_say_their_own_hint(state, monkeypatch):
    (state / "remote.json").write_text(json.dumps({"host": "studio.tail1234.ts.net", "listen": ["100.101.102.103"]}))
    scripted(monkeypatch, {"100.101.102.103": "ok", "studio.tail1234.ts.net": "no_answer"})
    found = phone_check.check(state, 7443)
    assert found["ok"] is False and found["kind"] == "tailscale" and found["fix"] == "Is Tailscale connected on both?"
    from pointe import pair
    (state / "remote.json").write_text(json.dumps({"host": "192.168.1.20", "listen": ["192.168.1.20"]}))
    seen = scripted(monkeypatch, {"192.168.1.20": "ok"})
    assert phone_check.check(state, 7443, wifi="192.168.1.20")["state"] == "needs_pairing", "the certificate names NAME only"
    pair._certificate(["192.168.1.20"])
    assert phone_check.check(state, 7443, wifi="192.168.1.20")["ok"] is True
    assert seen == ["192.168.1.20"] * 2, "on Wi-Fi the listener's address is the route: one handshake"


def test_a_wifi_route_paired_at_an_old_address_says_pair_again(state, monkeypatch):
    (state / "remote.json").write_text(json.dumps({"host": "192.168.1.20", "listen": ["192.168.1.20"]}))
    seen = scripted(monkeypatch, {})
    found = phone_check.check(state, 7443, wifi="192.168.1.31")
    assert seen == [], "nothing to try: the Mac is no longer at that address"
    assert found["ok"] is False and found["kind"] == "wifi"
    assert found["said"] == "This Mac's Wi-Fi address is now 192.168.1.31, not 192.168.1.20."
    assert "Connect your phone" in found["fix"]


def test_a_route_being_chosen_is_checked_instead_of_the_one_paired(state, monkeypatch):
    seen = scripted(monkeypatch, {"127.0.0.1": "ok", "other.example.internal": "ok"})
    assert phone_check.check(state, 7443, host="Other.Example.Internal")["host"] == "other.example.internal"
    assert seen == ["127.0.0.1", "other.example.internal"]


def test_each_problem_the_mac_finds_is_one_of_the_link_states(state, monkeypatch):
    """The state is the first word on every surface: the page, the apps and `pointe doctor` (STATES, LinkCopy)."""
    scripted(monkeypatch, {"127.0.0.1": "refused"})
    assert phone_check.check(state, 7443)["state"] == "stopped"
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_answer"})
    assert phone_check.check(state, 7443)["state"] == "wrong_network"
    for answer in ("other_certificate", "wrong_name"):  # the phone says "certificate changed": pair again, as it does
        scripted(monkeypatch, {"127.0.0.1": "ok", NAME: answer})
        assert phone_check.check(state, 7443)["state"] == "needs_pairing", answer
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_name"})
    assert phone_check.check(state, 7443)["state"] is None, "unknown is not a state"
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "ok"})
    found = phone_check.check(state, 7443)
    assert found["state"] == "connected" and found["state_label"] == "Connected", "a route that reaches says so"
    (state / "remote.json").write_text(json.dumps({"host": "192.168.1.20", "listen": ["192.168.1.20"]}))
    assert phone_check.check(state, 7443, wifi="192.168.1.31")["state"] == "needs_pairing"
    assert set(phone_check.STATES) >= {"connected", "asleep", "wrong_network", "needs_pairing"}


def test_the_wifi_fix_says_how_to_reach_it_from_anywhere():
    hint = phone_check.HINTS["wifi"]
    assert "same Wi-Fi" in hint and "Tailscale" in hint and "no relay" not in hint, "a relay the person runs exists"
    assert "pointe pair" not in hint, "the phone shows these words, and a phone has no terminal"


def test_nothing_set_up_is_none(tmp_path):
    assert phone_check.check(tmp_path, free_port()) is None


# ---------- pointe doctor ----------

def test_doctor_prints_the_paired_route_and_the_fix(state, monkeypatch):
    from pointe import doctor

    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_answer"})
    out = "\n".join(doctor.phone_lines())
    assert out.startswith("Phone:")
    assert f"route    {NAME} · a name you route yourself (Twingate, a VPN or a tunnel)" in out
    assert f"PROBLEM  {NAME} does not reach this Mac." in out and "Fix: " + phone_check.HINTS["name"] in out
    assert "  state    Wrong network" in out, "doctor names the reach problem in the same words as the phone"
    assert "sleep" in out and "docs/lid-and-home.md" in out, "and what a sleeping Mac does to the phone"
    assert "Help: https://github.com/ballerine-io/pointe/blob/main/docs/" in out
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "ok"})
    out = "\n".join(doctor.phone_lines())
    assert f"ok       {NAME} reaches this Mac's Pointe." in out and "Fix:" not in out and "Help:" not in out
    assert "  state    Connected" in out and "docs/lid-and-home.md" not in out, "no sleep warning under a route that works"


def test_doctor_on_linux_says_this_computer_and_no_mac_or_colima(state, monkeypatch):
    """On Linux the doctor said "This Mac can't look up …" and "run `colima start`": no Mac, no Colima there."""
    from pointe import doctor

    from pointe import pair

    monkeypatch.setattr(phone_check, "ON_MAC", False, raising=False)
    monkeypatch.setattr(pair, "_bridged_connector", lambda: None)
    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    for answer in ("no_name", "no_answer", "other_certificate", "ok"):
        scripted(monkeypatch, {"127.0.0.1": "ok", NAME: answer})
        out = "\n".join(doctor.phone_lines())
        assert "Mac" not in out and "colima" not in out.lower(), (answer, out)
        assert "((" not in out and "))" not in out, out
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_name"})
    out = "\n".join(doctor.phone_lines())
    assert f"This computer can't look up {NAME}, so it can't check the route." in out
    assert "connector on this computer" in out and "docker start" in out and "systemctl start twingate-connector" in out


def test_doctor_on_a_mac_keeps_the_colima_hint(state, monkeypatch):
    from pointe import doctor

    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_name"})
    out = "\n".join(doctor.phone_lines())
    assert f"This Mac can't look up {NAME}, so it can't check the route." in out
    assert "Is the connector on the Mac running?" in out and "run `colima start`" in out
    assert f"route    {NAME} · a name you route yourself (Twingate, a VPN or a tunnel)" in out and "((" not in out


def test_doctor_on_linux_says_to_listen_on_the_bridge_when_a_twingate_connector_sits_on_it(state, monkeypatch):
    """Found live: the console's own `docker run` puts the connector on Docker's bridge, it reaches the box at
    172.17.0.1, and `ss` showed only 127.0.0.1:7443 listening."""
    from pointe import doctor
    from pointe import pair

    monkeypatch.setattr(phone_check, "ON_MAC", False)
    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    monkeypatch.setattr(pair, "_bridged_connector", lambda: "twingate-clever-cobra")
    monkeypatch.setattr(pair, "_docker_bridge", lambda: "172.17.0.1")
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "no_name"})
    out = "\n".join(doctor.phone_lines())
    assert "twingate-clever-cobra" in out and "Docker's bridge network" in out
    assert f"pointe pair host {NAME} --listen 172.17.0.1" in out


def test_doctor_says_nothing_of_the_bridge_without_a_bridged_connector_on_linux(state, monkeypatch):
    from pointe import doctor
    from pointe import pair

    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    monkeypatch.setattr(pair, "_docker_bridge", lambda: "172.17.0.1")
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "ok"})
    asked = []
    monkeypatch.setattr(pair, "_bridged_connector", lambda: asked.append(1) or "twingate-clever-cobra")
    assert "--listen" not in "\n".join(doctor.phone_lines()) and not asked, "a Mac's connector reaches 127.0.0.1"
    monkeypatch.setattr(phone_check, "ON_MAC", False)
    monkeypatch.setattr(pair, "_bridged_connector", lambda: None)
    assert "--listen" not in "\n".join(doctor.phone_lines()), "no connector on a bridge"
    monkeypatch.setattr(pair, "_bridged_connector", lambda: "twingate-clever-cobra")
    remote = json.loads((state / "remote.json").read_text())
    (state / "remote.json").write_text(json.dumps({**remote, "listen": ["127.0.0.1", "172.17.0.1"]}))
    assert "--listen" not in "\n".join(doctor.phone_lines()), "already listening on the bridge"


def test_doctor_with_no_phone_route_says_how_to_set_one_up(tmp_path, monkeypatch):
    from pointe import doctor

    monkeypatch.setattr(doctor, "state_dir", lambda: tmp_path)
    out = "\n".join(doctor.phone_lines())
    assert "not set up" in out and "Connect your phone" in out


def test_doctor_shows_the_phone_section_in_its_details(state, monkeypatch, capsys):
    from pointe import doctor

    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    monkeypatch.setattr(doctor, "phone_lines", lambda: ["Phone:", "  route    sentinel.example.internal (x)"])
    monkeypatch.setattr(sys, "argv", ["doctor.py"])
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", str(free_port()))  # never the live daemon's 7860
    doctor.main()
    assert "sentinel.example.internal" in capsys.readouterr().out


# ---------- the same words on the phone ----------

def _swift(name: str) -> dict:
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "ConnectionProblem.swift").read_text()
    block = swift[swift.index(f"enum {name}"):]
    block = block[:block.index("\n}\n")]
    return dict(re.findall(r'static let (\w+) = "((?:[^"\\]|\\.)*)"', block))


def test_the_phone_and_the_mac_say_each_routes_hint_and_name_in_the_same_words():
    app = _swift("RouteCopy")
    for kind in ("wifi", "tailscale", "name"):
        assert app[f"{kind}Hint"] == phone_check.HINTS[kind], kind
        assert app[f"{kind}Label"] == phone_check.LABELS[kind], kind
        assert app[f"{kind}Help"] == phone_check.HELP[kind], kind


def test_the_colima_line_is_how_to_fixs_not_the_cards_in_the_same_words_on_both_sides():
    """The pairing problem card told everyone on a name route "With Docker or Colima it stops after a restart: run
    `colima start`", a line only for those who run the connector that way. The card and the pairing check say the
    hint; How to fix (the iPhone's sheet) and `pointe doctor` on a Mac add the Colima line."""
    app = _swift("RouteCopy")
    assert "colima" not in phone_check.HINTS["name"].lower() and "colima" not in app["nameHint"].lower()
    assert phone_check.MORE == {"name": "With Docker or Colima the connector stops after a restart: run `colima start`."}
    assert app["nameMore"] == phone_check.MORE["name"]


def test_the_phone_the_page_and_doctor_name_each_link_state_in_the_same_words():
    app = _swift("LinkCopy")
    camel = {k: re.sub(r"_(\w)", lambda m: m[1].upper(), k) for k in phone_check.STATES}
    assert {camel[k]: v for k, v in phone_check.STATES.items()} == app


def test_a_linux_hub_is_a_computer_in_the_phones_words_as_on_the_page():
    """The page (ui.html onHub) and the apps (HubKind) name a Linux hub a computer with the same changes. On the page,
    served by the hub, "this Mac" is the hub; in the apps it is the Mac app's own device, so their pattern leaves "this"
    out. The apps' asleep state on Linux is STATES' Mac form with the hub named a computer."""
    page = (ROOT / "pointe" / "ui.html").read_text()
    on_hub = page[page.index("const onHub"):]
    on_hub = on_hub[:on_hub.index(";\n")]
    page_pairs = re.findall(r"\.replace\('([^']*)', '([^']*)'\)", on_hub)
    page_pattern = re.search(r"\.replace\(/(.+?)/g, '\$1 computer'\)", on_hub)[1]
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "ConnectionProblem.swift").read_text()
    block = swift[swift.index("enum HubKind"):]
    block = block[:block.index("\n}\n")]
    app_pairs = re.findall(r'\("((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\)', block)
    app_pattern = re.search(r'#"(.+?)"#, with: "\$1 computer"', block)[1]
    assert len(page_pairs) == 2 and set(page_pairs) <= set(app_pairs), (page_pairs, app_pairs)
    assert app_pattern == page_pattern.replace("this|", ""), (app_pattern, page_pattern)
    assert (phone_check.STATES["asleep"], "Computer asleep") in app_pairs


def test_on_a_linux_hub_how_to_fix_says_what_doctor_says_there():
    """With a Linux hub the phone's How to fix said the Mac's name hint and "run `colima start`", which `pointe doctor`
    on Linux leaves out. The app's Linux hint is doctor's, naming the hub "the computer" where doctor, on it, says "this
    computer"; the Colima line is a Mac's only."""
    app = _swift("RouteCopy")
    assert app["linuxNameHint"] == phone_check.LINUX_NAME_HINT.replace("on this computer", "on the computer")
    assert "Mac" not in app["linuxNameHint"] and "colima" not in app["linuxNameHint"].lower()
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "ConnectionProblem.swift").read_text()
    assert "func more(_ hub: HubKind) -> String? { hub == .computer ? nil : more }" in swift


def test_each_routes_guide_link_is_a_page_and_a_section_in_the_repository():
    for kind, link in phone_check.HELP.items():
        path, anchor = link.removeprefix("https://github.com/ballerine-io/pointe/blob/main/").split("#")
        text = (ROOT / path).read_text()
        headings = {re.sub(r"[^a-z0-9 -]", "", h.strip().lower()).replace(" ", "-")
                    for h in re.findall(r"^#+ (.+)$", text, re.M)}
        assert anchor in headings, (kind, link, sorted(headings))


# ---------- Colima at login (pointe doctor, a Mac with a Twingate connector in Docker) ----------

def colima(monkeypatch, tmp_path, *, tools=("colima", "brew", "docker"), services=None, docker_ps="", file=True):
    """A Mac with these tools; `brew services list --json` answers `services`, `docker ps` answers `docker_ps`; `file`:
    bin/voice-connector's name file is in the state folder. Returns the state folder and the commands asked."""
    state = tmp_path / "state"
    state.mkdir(parents=True)
    if file:
        (state / "twingate-connector.name").write_text("twingate-clever-cobra\n")
    asked = []
    monkeypatch.setattr(phone_check, "_tool", lambda name: f"/opt/homebrew/bin/{name}" if name in tools else None)

    def out(*command, timeout=10):
        asked.append(command)
        if command[1:3] == ("services", "list"):
            return None if services is None else json.dumps(services)
        if command[1] == "ps":
            return docker_ps
        raise AssertionError(command)

    monkeypatch.setattr(phone_check, "_out", out)
    return state, asked


AT_LOGIN = [{"name": "colima", "status": "started", "user": "dana",
             "file": str(Path.home() / "Library" / "LaunchAgents" / "homebrew.mxcl.colima.plist")}]
NOT_AT_LOGIN = [{"name": "colima", "status": "none", "user": None, "file": None}]


def test_colima_that_does_not_start_at_login_gets_the_one_command(monkeypatch, tmp_path):
    state, asked = colima(monkeypatch, tmp_path, services=NOT_AT_LOGIN)
    out = "\n".join(phone_check.colima_lines(state, NAME))
    assert "PROBLEM  Colima does not start at login" in out and "Fix: brew services start colima" in out
    assert all(c[1:3] in (("services", "list"), ("ps", "--filter")) for c in asked)  # reads only, changes nothing


def test_colima_that_starts_at_login_is_ok(monkeypatch, tmp_path):
    state, _ = colima(monkeypatch, tmp_path, services=AT_LOGIN)
    assert phone_check.colima_lines(state, NAME) == [
        "  ok       Colima starts at login (brew services), so the Twingate connector comes back after a restart."]


def test_a_connector_docker_lists_counts_as_much_as_the_helpers(monkeypatch, tmp_path):
    state, _ = colima(monkeypatch, tmp_path, services=NOT_AT_LOGIN, file=False, docker_ps="twingate-clever-cobra\n")
    assert "PROBLEM" in "\n".join(phone_check.colima_lines(state, NAME))
    state2, _ = colima(monkeypatch, tmp_path / "b", services=NOT_AT_LOGIN, file=False, docker_ps="")
    assert phone_check.colima_lines(state2, NAME) == []  # no Twingate connector in Docker: Colima is not the route's


def test_colima_is_said_only_where_it_carries_the_route(monkeypatch, tmp_path):
    state, _ = colima(monkeypatch, tmp_path, services=NOT_AT_LOGIN)
    assert phone_check.colima_lines(state, "192.168.1.20") == []  # Wi-Fi
    assert phone_check.colima_lines(state, "studio.tail1234.ts.net") == []  # Tailscale
    assert phone_check.colima_lines(state, "") == []
    monkeypatch.setattr(phone_check, "ON_MAC", False)
    assert phone_check.colima_lines(state, NAME) == []  # Linux: Docker Engine starts with the system


def test_without_colima_or_an_answer_from_homebrew_it_says_nothing(monkeypatch, tmp_path):
    state, _ = colima(monkeypatch, tmp_path, tools=("brew", "docker"), services=NOT_AT_LOGIN)
    assert phone_check.colima_lines(state, NAME) == []  # Docker Desktop, say
    state, _ = colima(monkeypatch, tmp_path / "b", services=None)
    assert phone_check.colima_lines(state, NAME) == []  # brew failed
    state, _ = colima(monkeypatch, tmp_path / "c", services=[{"name": "postgresql@16", "file": None}])
    assert phone_check.colima_lines(state, NAME) == []  # a Colima Homebrew does not manage: its fix would be wrong


def test_doctor_shows_the_colima_line_under_the_route(state, monkeypatch, tmp_path):
    from pointe import doctor

    (state / "twingate-connector.name").write_text("twingate-clever-cobra\n")
    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    monkeypatch.setattr(phone_check, "_tool", lambda name: f"/opt/homebrew/bin/{name}")
    monkeypatch.setattr(phone_check, "_out", lambda *c, timeout=10: json.dumps(NOT_AT_LOGIN) if c[1] == "services" else "")
    scripted(monkeypatch, {"127.0.0.1": "ok", NAME: "ok"})
    out = doctor.phone_lines()
    assert out.index(f"  ok       {NAME} reaches this Mac's Pointe.") < out.index(
        "  Fix: brew services start colima   (starts Colima now and at every login)")
