"""`pointe node`: pair this machine with a hub, show the link, leave. The running node is node.py.

    node_cli.py join '<invite>' [--name NAME]   pair with a hub (preflight, certificate pin, then the invite code)
    node_cli.py status                          the hub, the link, sessions here, the key fingerprint
    node_cli.py leave                           forget the hub (and take the node service out, if there is one)
    node_cli.py service install|remove|status   keep the node running (node_service.py)

`join --service` starts it as a service: again after a crash, and at login (at boot with lingering on Linux).
"""

import argparse
import asyncio
import hashlib
import hmac
import json
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import aiohttp

if not __package__:  # run as a file (python pointe/node_cli.py): the package is in the folder above this one
    import os
    import sys

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pointe import guards
from pointe.node import (DAEMON_HERE, PORT, ROOT, STATE, _daemon_here, _netloc, _os, _read_json, _version, _write_private,
                  forget, hub_routes, nodelink, pairing)
from pointe import skew  # noqa: E402
from pointe import childenv  # noqa: E402  (after node, which puts the plugin's folder on the path)

def peer_fingerprint(host: str, port: int, timeout: float = 10) -> str:
    """The SHA-256 of the certificate the listener presents, read with verification off: the pin is the check."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as raw, \
            context.wrap_socket(raw, server_hostname=host if not _is_address(host) else None) as tls:
        return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def _is_address(host: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _local(path: str, port: int, state: Path, body: dict | None = None) -> dict | None:
    """A call to the node running on this machine, or None when none answers."""
    try:
        token = (state / "token").read_text().strip()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     skew.HEADER: skew.header("cli", _version())})
        return json.loads(skew.local_open(request, timeout=5).read())  # never through a proxy
    except urllib.error.HTTPError as e:
        if e.code == skew.STATUS:  # the host running here is another version of Pointe: its sentence, not "not running"
            print(skew.sentence(e.code, e.read(1 << 16), port), file=sys.stderr)
        return None
    except (OSError, ValueError):
        return None


def can_tell_who_listens() -> bool:
    """The permission hook releases a prompt only to our own process on the port: it needs lsof, ss or /proc to know."""
    return bool(shutil.which("lsof") or shutil.which("ss") or Path("/proc/net/tcp").exists())


def join(invite: str, name: str | None, state: Path = STATE, port: int = PORT, start: bool = True,
         service: bool = False) -> None:
    if pairing(state) or (state / "node.json").exists():
        hub = (_read_json(state / "node.json").get("hub") or {}).get("name") or "a hub"
        raise SystemExit(f"this machine is paired with {hub}: leave {hub} first: pointe node leave")
    invited = nodelink.parse_invite(invite)
    if not can_tell_who_listens():
        raise SystemExit("install lsof or iproute2 (ss): the permission hook needs one to check that the answer comes "
                         "from this machine's node")
    if not shutil.which("ps"):  # how a session's process is checked (harnesses/claude_code.py): slim images lack it
        raise SystemExit("install procps (ps): the node checks that each session's process still runs")
    if start and not (shutil.which("uv") or (Path.home() / ".local/bin/uv").exists()):
        raise SystemExit("uv is missing. Install it: https://docs.astral.sh/uv/")
    if _daemon_here(port):
        raise SystemExit(DAEMON_HERE.format(port=port))
    route = _reachable(invited)
    name = name or socket.gethostname().split(".")[0].lower()
    body = {"code": invited["code"], "name": name, "os": _os(), "arch": platform.machine(), "version": _version()}
    got = _checked(asyncio.run(_pair_request({**invited, **route}, body)), name)
    name = got["name"]  # the hub's invite may have named this machine: that is the name it knows
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    hub = got["hub"]
    _write_private(state / "node_keys" / str(hub["id"]), got["node_key"])
    _write_private(state / "node.json", json.dumps({
        "id": got["node_id"], "name": name,
        "hub": {"id": hub["id"], "name": hub["name"], "host": invited["host"], "port": invited["port"],
                "fp": invited["fp"]},
        # The door's routes (door.py) beside the hub, never inside its object: the scripts' sed reads that one.
        **({"routes": invited["routes"]} if invited["routes"] else {})}) + "\n")  # one line: bin/voice-node and bin/voice-open read it with sed
    (state / nodelink.REVOKED_FILE).unlink(missing_ok=True)
    vendors = ", ".join(got.get("vendors") or []) or "none (fully local)"
    if start and service:
        from pointe import node_service

        try:
            print(node_service.install())
        except RuntimeError as e:  # no service manager here: the node runs once, as without --service
            print(f"No node service: {e}")
            subprocess.run([str(ROOT / "bin" / "voice-node"), "ensure"], check=False, env=childenv.child_env())
    elif start:
        subprocess.run([str(ROOT / "bin" / "voice-node"), "ensure"], check=False, env=childenv.child_env())
    if got.get("waiting"):
        print(f"Paired through {hub['name']}'s relay. Allow this machine on {hub['name']} (pointe link allow, the page, "
              f"or the Mac app) if it shows the words: {nodelink.words(got['node_key'])}. It links once allowed.")
    print(f"Paired with {hub['name']} as {name} (key {nodelink.fingerprint(got['node_key'])}). Sessions you join here "
          f"reach its voice: /pointe:voice in Claude Code, pointe join opencode|codex in a folder. Their transcripts "
          f"(credentials masked) go to {hub['name']} and its vendors: {vendors}.")


def _reachable(invited: dict) -> dict:
    """The first of the invite's routes that answers, the direct one first, its certificate the route's own pin. A
    certificate that is not the pin stops here, said, and is never "try the next route": it is someone else's TLS."""
    routes = [{"kind": "direct", "host": invited["host"], "port": invited["port"], "fp": invited["fp"]}, *invited["routes"]]
    first_error = None
    for route in routes:
        try:
            seen = peer_fingerprint(route["host"], route["port"], timeout=3 if len(routes) > 1 else 10)
        except OSError as e:
            first_error = first_error or e
            continue
        if not hmac.compare_digest(seen, route["fp"]):
            raise SystemExit("the hub's certificate is not the one in the invite. If the hub re-paired or rotated its "
                             "certificate (pointe pair rotate), ask for a new invite.")
        return route
    tried = f" or its {len(routes) - 1} other route{'s' if len(routes) > 2 else ''}" if len(routes) > 1 else ""
    raise SystemExit(f"cannot reach the hub at {invited['host']}:{invited['port']}{tried} ({type(first_error).__name__}). "
                     "It must be on the same private network (Tailscale, Twingate, the LAN), or have a relay on "
                     "(pointe link on there)")


async def _pair_request(invited: dict, body: dict) -> dict:
    url = f"https://{_netloc(invited['host'], invited['port'])}{nodelink.PAIR_PATH}"
    try:
        async with aiohttp.ClientSession() as http, http.post(
                url, json=body, ssl=aiohttp.Fingerprint(bytes.fromhex(invited["fp"])),
                timeout=aiohttp.ClientTimeout(total=20)) as response:
            text = await response.text()
            if response.status != 200:
                raise SystemExit(f"the hub refused: {text.strip() or response.status}")
            got = json.loads(text)
    except aiohttp.ServerFingerprintMismatch:
        raise SystemExit("the hub's certificate is not the one in the invite. If the hub re-paired or rotated its "
                         "certificate (pointe pair rotate), ask for a new invite.")
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        raise SystemExit(f"pairing failed: {type(e).__name__}")
    return got


_HEX16, _HEX64 = re.compile(r"[0-9a-f]{16}"), re.compile(r"[0-9a-f]{64}")
_HUB_NAME = re.compile(r'[^\x00-\x1f\x7f"\\{}]{1,64}')  # node.json is read with sed by bin/voice-node and bin/voice-open


def _checked(got, name: str) -> dict:
    """The hub's pairing answer, every field in the form the hub mints it (hub_nodes.NodesRegistry), before anything is
    written: the hub id names a file under node_keys/, so a hub that answers "../../.ssh/authorized_keys" must not get
    to write there."""
    if not isinstance(got, dict) or not isinstance(hub := got.get("hub"), dict):
        raise SystemExit("the hub's answer is not a pairing")
    name = got.get("name") or name
    if not (isinstance(hub.get("id"), str) and _HEX16.fullmatch(hub["id"]) and isinstance(hub.get("name"), str)
            and _HUB_NAME.fullmatch(hub["name"]) and isinstance(got.get("node_key"), str)
            and _HEX64.fullmatch(got["node_key"]) and isinstance(got.get("node_id"), str)
            and _HEX16.fullmatch(got["node_id"]) and isinstance(name, str) and guards.valid_name(name)):
        raise SystemExit("the hub's answer is not a pairing")
    return {**got, "name": name}


def status(state: Path = STATE, port: int = PORT) -> None:
    paired = pairing(state)
    if paired is None and (revoked := nodelink.revoked_line(state)):
        print(f"{revoked} To pair it again: pointe add computer there, then here: pointe node join '<line>' --service")
        return
    if paired is None:
        print("This machine is not paired with a hub. Pair it: pointe node join '<invite from pointe hub invite>'")
        return
    config, key = paired
    hub = config["hub"]
    live = _local("/voice/status", port, state)
    # The address the link is up on: through the hub's relay, its direct address is the one that did not answer
    via = live.get("route") if live and live.get("node") and live.get("link") == "up" else None
    door = next((r for r in hub_routes(config) if r["kind"] == via), None) if via not in (None, "direct") else None
    where = (f"through its {'relay' if door['kind'] == 'relay' else door['kind'] + ' route'} at "
             f"{_netloc(door['host'], door['port'])}" if door else f"at {_netloc(hub['host'], hub.get('port') or 7443)}")
    print(f"Node {config.get('name')}, paired with {hub['name']} {where}, key {nodelink.fingerprint(key)}")
    if live is None or not live.get("node"):
        print("The node is not running here: pointe restart (or /pointe:voice in a session) starts it.")
        return
    link = "up" if live["link"] == "up" else f"down ({live.get('link_error') or 'connecting'})"
    print(f"Link: {link}" + (f", round trip {live['rtt_ms']} ms" if live["link"] == "up" and live.get("rtt_ms") is not None else ""))
    print(f"Call on {hub['name']}: {'up' if live.get('connected') else 'not up'}. Remote taps: "
          f"{'only for requests that can be read out' if live.get('remote_taps') == 'readable_only' else 'trusted'}.")
    vendors = ", ".join(live.get("vendors") or []) or "none known yet"
    print(f"Transcripts of sessions here (credentials masked) go to {hub['name']} and its vendors: {vendors}.")
    for s in live.get("sessions") or []:
        print(f"  {s['name']} ({s['harness']}, {s['cwd']})" + ("  waiting on an approval" if s.get("pending") else ""))
    if not live.get("sessions"):
        print("  no sessions here yet: /pointe:voice in Claude Code, pointe join opencode|codex")


def leave(state: Path = STATE, port: int = PORT) -> None:
    config = _read_json(state / "node.json")
    if not config:
        print("This machine is not paired with a hub.")
        return
    hub = (config.get("hub") or {}).get("name") or "the hub"
    told = _local("/voice/node/leave", port, state, {})  # the running node says `bye`, so the hub forgets it too
    forget(state)
    from pointe import node_service

    if node_service.unit_path().exists() or node_service.agent_path().exists():  # it would start an unpaired node again
        print(node_service.remove())
    if told is not None:
        subprocess.run([str(ROOT / "bin" / "voice-node"), "stop"], check=False, capture_output=True, env=childenv.child_env())
    if told is None:
        why = "The node was not running"
    elif told.get("told_hub") is False:
        why = f"The link to {hub} was down"
    else:
        return print(f"Left {hub}.")
    print(f"Left {hub}. {why}, so {hub} still lists this machine: pointe hub revoke {config.get('name')} there.")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="pointe node",
                                     description="This machine's sessions, on another machine's voice")
    sub = parser.add_subparsers(dest="command", required=True)
    joining = sub.add_parser("join", help="pair with a hub: pointe node join '<invite>'")
    joining.add_argument("invite")
    joining.add_argument("--name")
    joining.add_argument("--no-start", action="store_true", help=argparse.SUPPRESS)
    joining.add_argument("--service", action="store_true", help="run it as a service: again after a crash and at login")
    sub.add_parser("status")
    sub.add_parser("leave")
    servicing = sub.add_parser("service", help="keep the node running: install, remove, status")
    servicing.add_argument("what", choices=["install", "remove", "status"], nargs="?", default="status")
    args = parser.parse_args(argv)
    if args.command == "service":
        from pointe import node_service

        return node_service.main([args.what])
    if args.command == "join":
        try:
            join(args.invite, args.name, start=not args.no_start, service=args.service)
        except ValueError as e:
            raise SystemExit(str(e))
    elif args.command == "status":
        status()
    else:
        leave()


if __name__ == "__main__":
    main(sys.argv[1:])
