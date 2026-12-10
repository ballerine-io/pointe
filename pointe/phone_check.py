"""Does the phone's route reach this Mac? The Mac's half of "the iPhone app can't reach the Mac" (docs/phone.md).

Run before the page or the Mac app shows a pairing code (phone_pairing.py), and by `pointe doctor` for the route paired
now. Two steps, from this Mac: Pointe's own listener answers on its listen address, then the route's name reaches that
same listener, proved by its certificate's fingerprint in a TLS handshake. No request is made and no secret is sent.

The words for each route are the iPhone app's (`RouteCopy` in apps/PointeKit/Sources/PointeUI/ConnectionProblem.swift);
tests/test_phone_check.py holds the two to the same text.
"""

import hashlib
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
from pathlib import Path

import childenv

LABELS = {"wifi": "Wi-Fi", "tailscale": "Tailscale", "name": "a name you route yourself (Twingate, a VPN or a tunnel)"}
HINTS = {
    "name": "Is your VPN app on, on both devices? Is the connector on the Mac running?",
    "tailscale": "Is Tailscale connected on both?",
    "wifi": "Both must be on the same Wi-Fi. Pointe runs no relay: away from that Wi-Fi, use Tailscale on both.",
}
# A route's further fix, for those it fits: How to fix on the iPhone (RouteCopy.nameMore) and `pointe doctor` on a Mac.
MORE = {"name": "With Docker or Colima the connector stops after a restart: run `colima start`."}
# The link's state in one or two words, first on every surface: the page, the Mac app, the iPhone and `pointe doctor`.
# The app's are LinkCopy in ConnectionProblem.swift; tests/test_phone_check.py holds the two to the same text.
STATES = {"connected": "Connected", "asleep": "Mac asleep", "wrong_network": "Wrong network",
          "needs_pairing": "Needs pairing", "stopped": "Pointe stopped", "needs_update": "Needs an update"}
ASLEEP = ("A sleeping Mac is out of the phone's reach: a closed lid sleeps it, and so does idle sleep between calls. "
          "During a call from the phone, on power, Pointe keeps it awake (docs/lid-and-home.md).")
LINUX_NAME_HINT = ("Is your VPN app on, on both devices? Is the connector on this computer running? `docker ps` "
                   "lists it; if not, run `docker start <its name>`, or `sudo systemctl start twingate-connector` "
                   "with Twingate's Linux package.")
ON_MAC = sys.platform == "darwin"
GUIDE = "https://github.com/ballerine-io/pointe/blob/main/docs/phone/"
HELP = {"wifi": GUIDE + "wifi.md#when-it-stops-working", "tailscale": GUIDE + "tailscale.md#when-it-stops-working",
        "name": GUIDE + "twingate.md#when-it-stops-working"}
START_POINTE = "Is Pointe running? /pointe:voice in a Claude Code session starts it; pointe restart starts it again."
TIMEOUT = 3.0
_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def route_kind(host: str) -> str:
    """How a phone reaches this address, the way `pointe pair` writes it: an IPv4 address is this Mac's on its Wi-Fi,
    unless it is in Tailscale's 100.64.0.0/10; a `.ts.net` name is Tailscale's; any other name is one the owner routes.
    The app reads a pairing's host the same way (`PhoneRoute`)."""
    host = host.strip().lower().rstrip(".")
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return "tailscale" if host.endswith(".ts.net") else "name"
    return "tailscale" if ip in _TAILSCALE else "wifi"


def _resolve(host: str) -> list[str]:
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        pass
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})
    except (OSError, UnicodeError):
        return []


def names_in(der: bytes) -> set[str]:
    """The names a certificate is for: its subjectAltName's DNS names and IP addresses."""
    from cryptography import x509

    try:
        alt = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (ValueError, x509.ExtensionNotFound):
        return set()
    return {n.lower() for n in alt.get_values_for_type(x509.DNSName)} | {str(a) for a in alt.get_values_for_type(x509.IPAddress)}


def probe(host: str, port: int, fingerprint: str, timeout: float = TIMEOUT, name: str | None = None) -> str:
    """One TLS handshake with whatever answers at host:port: "ok" when it is the listener with this certificate,
    "no_name" (the name does not resolve here), "refused" (nothing listens), "no_answer" (no reply in time, or the
    connection dropped), "other_certificate" (something else answers). With `name`, the certificate must also name it,
    as the iPhone app checks after the pin: "wrong_name" when it does not."""
    addresses = _resolve(host)
    if not addresses:
        return "no_name"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # the fingerprint is the check, as on the phone
    try:
        with socket.create_connection((addresses[0], port), timeout=timeout) as raw:
            raw.settimeout(timeout)
            with context.wrap_socket(raw, server_hostname=None if host == addresses[0] else host) as tls:
                der = tls.getpeercert(binary_form=True) or b""
    except ConnectionRefusedError:
        return "refused"
    except (OSError, ssl.SSLError):
        return "no_answer"
    if hashlib.sha256(der).hexdigest() != fingerprint:
        return "other_certificate"
    return "ok" if name is None or name.lower().rstrip(".") in names_in(der) else "wrong_name"


def _here() -> str:
    """This machine, as the words name it: HINTS and RouteCopy are the phone's words for a Mac."""
    return "Mac" if ON_MAC else "computer"


def at_the_machine(what: str, terminal: str) -> str:
    """Why a setting kept for the machine itself is refused from the phone or a page over the network. A Linux hub
    often has no screen of its own: `terminal` is the way to make the change there."""
    return f"{what} on the Mac itself." if ON_MAC else f"{what} on this computer itself, in a terminal there: {terminal}."


def _hint(kind: str) -> str:
    return HINTS[kind] if ON_MAC or kind != "name" else LINUX_NAME_HINT


def _result(ok, kind: str, host: str, said: str, fix: str | None, state: str | None = None) -> dict:
    """`state` (a key of STATES): what a phone on this route would be told, None when it would reach or nobody can tell."""
    return {"ok": ok, "kind": kind, "label": LABELS[kind], "host": host, "said": said, "fix": fix, "help": HELP[kind],
            "state": state, "state_label": STATES.get(state or "")}


def check(state: Path, port: int, host: str | None = None, wifi: str | None = None) -> dict | None:
    """The route `host` (else the one paired now, from remote.json), checked from this Mac. None when nothing is set up.
    `ok` is True (it reaches this Mac's Pointe), False (it does not: `said` is why, `fix` what to do) or None (this Mac
    cannot tell). `wifi`: this Mac's Wi-Fi address now, when known, for a Wi-Fi route paired at another one."""
    try:
        config = json.loads((state / "remote.json").read_text())
        fingerprint = _fingerprint(state)
    except (OSError, ValueError):
        return None
    host = (host or config.get("host") or "").strip().lower()
    if not host:
        return None
    listen = (config.get("listen") or ["127.0.0.1"])[0]
    if "@" in host or config.get("kind") == "ssh" and host == config.get("host"):
        # An SSH route (`user@host`, a tunnel): the client's tunnel ends at this machine's loopback, so only the
        # listener there can be checked from here.
        if probe("127.0.0.1", port, fingerprint) != "ok":
            return _result(False, "name", host, f"Pointe's phone listener does not answer on 127.0.0.1:{port}.", START_POINTE,
                           "stopped")
        return _result(True, "name", host, f"The SSH tunnel's end, 127.0.0.1:{port}, reaches this {_here()}'s Pointe.", None,
                       "connected")
    kind = route_kind(host)
    if kind == "wifi" and wifi and wifi != host:
        return _result(False, kind, host, f"This {_here()}'s Wi-Fi address is now {wifi}, not {host}.",
                       "Connect your phone again: Settings → Phone → Connect your phone.", "needs_pairing")
    at_listener = probe(listen, port, fingerprint)
    if at_listener != "ok":
        return _result(False, kind, host, f"Pointe's phone listener does not answer on {listen}:{port}.", START_POINTE,
                       "stopped")
    seen = probe(host, port, fingerprint, name=host) if kind == "name" or host != listen else \
        "ok" if host.lower() in _named(state) else "wrong_name"
    if seen == "ok":
        return _result(True, kind, host, f"{host} reaches this {_here()}'s Pointe.", None, "connected")
    if seen == "wrong_name":
        return _result(False, kind, host, f"{host} reaches this {_here()}'s Pointe, but its certificate does not name "
                       f"{host}, and the iPhone app checks the name.",
                       "Run pointe pair rotate on this Mac: a new certificate names every route (every phone pairs "
                       "again), then connect your phone again.", "needs_pairing")
    if seen == "no_name":
        return _result(None, kind, host, f"This {_here()} can't look up {host}, so it can't check the route.",
                       f"If your phone can't reach it either: {_hint(kind)}")
    if seen == "other_certificate":
        return _result(False, kind, host,
                       f"{host} answers with another certificate: it does not reach this {_here()}'s Pointe.",
                       f"Check where the name points: it must reach this {_here()}'s port {port}.", "needs_pairing")
    return _result(False, kind, host, f"{host} does not reach this {_here()}.", _hint(kind), "wrong_network")


def _named(state: Path) -> set[str]:
    return names_in(_der(state))


def _der(state: Path) -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    return x509.load_pem_x509_certificate((state / "tls" / "cert.pem").read_bytes()).public_bytes(serialization.Encoding.DER)


def _fingerprint(state: Path) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    cert = x509.load_pem_x509_certificate((state / "tls" / "cert.pem").read_bytes())
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def lines(found: dict | None) -> list[str]:
    """For `pointe doctor`: the route paired now and what the check found."""
    if found is None:
        return ["  not set up: Settings → Phone → Connect your phone on the page, or pointe pair tailscale, wifi or host <name>"]
    out = [f"  route    {found['host']} · {found['label']}"]
    if found.get("state"):
        out.append(f"  state    {STATES[found['state']]}")
    mark = {True: "ok      ", False: "PROBLEM ", None: "unknown "}[found["ok"]]
    out.append(f"  {mark} {found['said']}")
    if found["fix"]:
        out.append(f"  Fix: {found['fix']}")
        if ON_MAC and found["kind"] in MORE:
            out.append(f"       {MORE[found['kind']]}")
    if found["ok"] is not True:
        out.append(f"  Help: {found['help']}")
    if ON_MAC and found["ok"] is not True:
        out.append(f"  Note: {ASLEEP}")
    return out


def _tool(name: str) -> str | None:
    """On the PATH, or where Homebrew puts it: a doctor started from the Mac app or launchd has a short PATH."""
    return shutil.which(name) or next((p for p in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}")
                                       if os.access(p, os.X_OK)), None)


def _out(*command: str, timeout: float = 10) -> str | None:
    """What a read-only command printed, or None when it failed or did not answer in time."""
    try:
        got = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=childenv.child_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return got.stdout if got.returncode == 0 else None


def _twingate_in_docker(state: Path) -> bool:
    """A Twingate connector in Docker here: the one bin/voice-connector started (it leaves the container's name), or one
    `docker ps` lists while Docker runs."""
    if (state / "twingate-connector.name").exists():
        return True
    docker = _tool("docker")
    listed = docker and _out(docker, "ps", "--filter", "ancestor=twingate/connector:1", "--format", "{{.Names}}", timeout=5)
    return bool(listed and listed.strip())


def colima_at_login() -> bool | None:
    """Whether Homebrew starts Colima at each login: `brew services start colima` puts its launch agent in
    ~/Library/LaunchAgents, and `brew services list` names that file. None when this Mac cannot tell (no Homebrew, or a
    Colima Homebrew does not manage)."""
    brew = _tool("brew")
    listed = brew and _out(brew, "services", "list", "--json")
    try:
        rows = json.loads(listed) if listed else None
    except ValueError:
        return None
    row = next((r for r in rows if isinstance(r, dict) and r.get("name") == "colima"), None) if isinstance(rows, list) else None
    if row is None:
        return None
    return str(row.get("file") or "").startswith(str(Path.home() / "Library" / "LaunchAgents"))


def colima_lines(state: Path, host: str) -> list[str]:
    """For `pointe doctor`, on a Mac whose phone route is a name served by a Twingate connector in Docker on Colima:
    Colima does not start by itself after a restart, nor the connector with it, so the phone loses this Mac until
    someone runs `colima start`. Says whether it starts at login and the one command if not; it changes nothing."""
    if not ON_MAC or not host or route_kind(host) != "name" or not _tool("colima") or not _twingate_in_docker(state):
        return []
    at_login = colima_at_login()
    if at_login is None:
        return []
    if at_login:
        return ["  ok       Colima starts at login (brew services), so the Twingate connector comes back after a restart."]
    return ["  PROBLEM  Colima does not start at login: after a restart of this Mac the Twingate connector stays down, and "
            "the phone cannot reach it.",
            "  Fix: brew services start colima   (starts Colima now and at every login)"]
