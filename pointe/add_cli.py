"""Add a device or a computer to this hub, from its terminal. Usage:

  pointe add phone       one QR for the Pointe iPhone or Mac app, with every route to this computer (Wi-Fi, a private
                         network, the relay); shown only in a terminal
  pointe add computer [--name NAME]
                         one line to paste on the other computer: it installs Pointe there, joins this hub, and keeps
                         the node running as a service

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


def main(argv: list[str]) -> None:
    if not argv or argv[0] in ("-h", "--help", "help"):
        return print(__doc__.strip())
    if argv[0] == "phone":
        return phone()
    if argv[0] == "computer":
        return computer(argv[argv.index("--name") + 1] if "--name" in argv[:-1] else None)
    raise SystemExit(__doc__.strip())


if __name__ == "__main__":
    main(sys.argv[1:])
