"""Add a device or a computer to this hub, from its terminal. Usage:

  pointe add phone       one QR for the Pointe iPhone or Mac app, with every route to this computer (Wi-Fi, a private
                         network, the relay); shown only in a terminal
  pointe add computer [--name NAME]
                         one line to paste on the other computer: it installs Pointe there, joins this hub, and keeps
                         the node running as a service
  pointe add fleet NAME --target NAME=HOST:PORT [--target ...] [--namespace NS] [--proxy URL] [--image IMAGE]
                   [--out FILE]
                         one Kubernetes manifest for a cluster of agents: a connector that dials out to this hub and
                         reaches only the targets listed (docs/fleets.md)
  pointe fleet list | rotate NAME [--out FILE ...] | remove NAME
                         the fleets, a new token for one (its connectors enrol again), or one taken out

Each holds a one-time code (five minutes for a phone, ten for a computer). A device that pairs through the relay
waits until you allow it: the words show here, and you are asked.
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run as a script in isolated mode (-I)

STATE = Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))
INSTALL = "curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh --join"
CODE_FILE = "phone-code.json"  # phone_pairing.PhoneLink takes it: the code's SHA-256 and when it ends, never the code


def _daemon(method: str, path: str, body: dict | None = None) -> dict:
    import hub_nodes

    return hub_nodes._daemon(method, path, body)


def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _allow_if_waiting(kind: str, match) -> None:
    """A device that paired through the relay: its words, and Allow asked here (or how, with nobody to ask)."""
    waiting = [w for w in _daemon("GET", "/voice/link").get("waiting") or [] if w["kind"] == kind and match(w)]
    if not waiting:
        return
    w = waiting[-1]
    print(f"It paired through the relay and waits for Allow. It shows the words: {w['words']}")
    if _ask("Do they match? Allow it?"):
        _daemon("POST", "/voice/link/allow", {"kind": kind, "id": w["id"]})
        print("Allowed.")
    else:
        print("Not allowed yet: pointe link allow once they match, or pointe link deny.")


def phone(wait_secs: float = 300.0, every: float = 1.0) -> None:
    if not sys.stdout.isatty():
        raise SystemExit("pointe add phone draws its code in a terminal only: the code pairs a phone with this computer, "
                         "and what is printed to a pipe can reach other programs. Run it in a terminal.")
    import hub_nodes
    import pair
    import phone_pairing
    import relay_server

    _daemon("GET", "/voice/health")  # Pointe must run to take the code: say so before a QR that cannot work
    invites = hub_nodes.Invites(time.monotonic, secs=phone_pairing.PHONE_INVITE_SECS)
    code = invites.make()
    link = pair.invite_pairing_link(code)  # SystemExit with the fix when no route is set up
    relay_server._write_private(STATE / CODE_FILE, (json.dumps(
        {"hash": invites._hash.hex(), "until": time.time() + phone_pairing.PHONE_INVITE_SECS}) + "\n").encode())
    before = {p["id"] for p in _daemon("GET", "/voice/status").get("phones", {}).get("paired") or []}
    import segno

    segno.make(link, error="m").terminal(compact=True)
    print(f"Scan it in the Pointe app (iPhone, or Mac: Machines, Add). Valid once, for {phone_pairing.PHONE_INVITE_SECS // 60} "
          f"minutes. It checks certificate {pair.fingerprint()[:16]}...")
    end = time.monotonic() + wait_secs
    while time.monotonic() < end:
        new = [p for p in _daemon("GET", "/voice/status").get("phones", {}).get("paired") or [] if p["id"] not in before]
        if new:
            print(f"Paired: {new[-1]['name']}.")
            return _allow_if_waiting("phone", lambda w: w["id"] == new[-1]["id"])
        time.sleep(every)
    (STATE / CODE_FILE).unlink(missing_ok=True)
    raise SystemExit("The code expired with no phone paired: pointe add phone again.")


def computer(name: str | None, wait_secs: float = 600.0, every: float = 1.0) -> None:
    made = _daemon("POST", "/voice/hub/invite", {"name": name} if name else {})
    line = made["link"]
    print("On the other computer (Linux or Mac), paste:\n")
    print(f"  {INSTALL} '{line}'\n")
    print(f"It installs Pointe, joins this computer and keeps running. With Pointe already there: pointe node join '{line}' "
          "--service")
    print("Valid once, for ten minutes.", flush=True)
    end = time.monotonic() + wait_secs
    while time.monotonic() < end:
        now = _daemon("GET", "/voice/hub/invite")
        if now.get("paired"):
            got = now["paired"]
            print(f"Joined: {got['name']} (key {got.get('key_fp', '?')}).")
            return _allow_if_waiting("node", lambda w: w["name"] == got["name"])
        if not now.get("code"):
            raise SystemExit("The line expired or was cancelled: pointe add computer again.")
        time.sleep(every)
    raise SystemExit("The line expired: pointe add computer again.")


def _options(argv: list[str], names: tuple[str, ...]) -> dict[str, list[str]]:
    got: dict[str, list[str]] = {n: [] for n in names}
    i = 0
    while i < len(argv):
        if argv[i] in names and i + 1 < len(argv):
            got[argv[i]].append(argv[i + 1])
            i += 2
        else:
            raise SystemExit(f"{argv[i]}: not an option here\n\n{__doc__.strip()}")
    return got


FLEET_OPTIONS = ("--target", "--namespace", "--proxy", "--image", "--out")


def _write_manifest(name: str, token: str, targets: dict, opts: dict) -> Path:
    import agent_fleet as fleet
    import nodelink
    import pair
    import relay_server
    from remote import TLS_PORT

    first = pair.invite_host()  # SystemExit with the fix when this computer has no route set up
    line = nodelink.fleet_line(first, TLS_PORT, pair.fingerprint(), token, pair.more_routes(first))
    proxy = (opts["--proxy"] or [""])[-1]
    text = fleet.manifest(name, line, {t: {"host": w["host"], "port": w["port"]} for t, w in targets.items()},
                          namespace=(opts["--namespace"] or ["agents"])[-1], image=(opts["--image"] or [""])[-1],
                          proxy=proxy)
    out = Path((opts["--out"] or [f"pointe-connector-{name}.yaml"])[-1])
    relay_server._write_private(out, text.encode())  # 0600: its Secret holds the fleet's token
    return out


def add_fleet(argv: list[str]) -> None:
    import agent_fleet as fleet

    if not argv or argv[0].startswith("-"):
        raise SystemExit("pointe add fleet NAME --target NAME=HOST:PORT ...: name the fleet first, such as prod")
    name, opts = argv[0], _options(argv[1:], FLEET_OPTIONS)
    try:
        fleet.parse_targets(opts["--target"])
    except ValueError as e:
        raise SystemExit(f"{e}. Nothing was changed.")
    made = _daemon("POST", "/voice/fleets", {"add": name, "targets": opts["--target"]})
    out = _write_manifest(name, made["token"], made["targets"], opts)
    print(f"Wrote {out} (private: its Secret holds the fleet's enrolment token). In the cluster: kubectl apply -f {out}")
    if not opts["--image"]:
        print("The connector's image: docker build -f deploy/connector/Dockerfile -t <your registry>/pointe-connector . "
              "in a clone of Pointe, push it, and give it here with --image.")
    print("Then add each agent here, once, with its own token as before:")
    for target in made["targets"]:
        print(f"  pointe agent add <openclaw|hermes|a2a|openai> fleet://{name}/{target} --name {target}")
    print("A new connector instance is a notice in pointe fleet list. pointe fleet rotate "
          f"{name} for a new token if this file is seen by someone else.")


def fleet_command(argv: list[str]) -> None:
    what = argv[0] if argv else "list"
    if what == "list":
        got = _daemon("GET", "/voice/fleets")
        if not got["fleets"]:
            return print("No fleets. Add one: pointe add fleet NAME --target NAME=HOST:PORT")
        for f in got["fleets"]:
            online = sum(i["online"] for i in f["instances"])
            print(f"{f['name']}: {online} of {len(f['instances'])} connector instance(s) linked")
            for t in f["targets"]:
                print(f"  {t['address']}  {'reached' if t['up'] else 'not reached'} (127.0.0.1:{t['local']} here)")
        for line in got.get("notices") or []:
            print(f"notice: {line}")
        return None
    if what in ("rotate", "remove") and len(argv) > 1:
        if what == "remove":
            _daemon("POST", "/voice/fleets", {"remove": argv[1]})
            return print(f"The fleet {argv[1]} is removed: its connectors are refused from now on.")
        made = _daemon("POST", "/voice/fleets", {"rotate": argv[1]})
        out = _write_manifest(argv[1], made["token"], made["targets"], _options(argv[2:], FLEET_OPTIONS))
        return print(f"New token: the old one enrols nothing more, and its connectors are unlinked. Apply {out} "
                     f"(kubectl apply -f {out}) and restart the connector.")
    raise SystemExit(__doc__.strip())


def main(argv: list[str]) -> None:
    if not argv or argv[0] in ("-h", "--help", "help"):
        return print(__doc__.strip())
    if argv[0] == "phone":
        return phone()
    if argv[0] == "computer":
        return computer(argv[argv.index("--name") + 1] if "--name" in argv[:-1] else None)
    if argv[0] == "fleet":
        return add_fleet(argv[1:])
    if argv[0] == "fleets":  # pointe fleet ...
        return fleet_command(argv[1:])
    raise SystemExit(__doc__.strip())


if __name__ == "__main__":
    main(sys.argv[1:])
