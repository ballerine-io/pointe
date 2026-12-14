"""Reach this hub from any network, through a relay you run (docs/relay.md).
Experimental: not yet tested on real networks; feedback welcome. Usage:

  pointe link on --relay '<line>' [--host ADDRESS]   use the relay whose line `pointe relay line` printed there; the
                                                    address is the relay's, if the line has none
  pointe link off                                   stop using it; routes on Wi-Fi and private networks stay as they are
  pointe link status                                the relay link and the door listener, and who waits for Allow
  pointe link allow [N] [--yes]                     let in the device or machine that paired through the relay, once
                                                    its words match the ones it shows
  pointe link deny [N] [--yes]                      turn it away (its key is deleted)

A phone or machine paired from now on gets the relay's route beside the direct ones, and tries the direct ones first.
One paired through the relay waits until you allow it here, on the page, or in the Mac app. The relay passes encrypted
bytes only: it never holds a key that opens what goes through it.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run as a script in isolated mode (-I)
from pointe import door  # noqa: E402
from pointe import nodelink  # noqa: E402
from pointe import relay_client  # noqa: E402
from pointe import relay_server  # noqa: E402

STATE = Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))


async def _check(relay: dict) -> str:
    """Dial the relay as the daemon will, and register once: the pin, the admission secret and the channel key are
    proven before anything is saved. The channel id, or SystemExit with what to fix."""
    key = relay_client.channel_key(STATE)
    try:
        reader, writer = await relay_client.dial(relay["host"], relay["port"], relay["fp"])
    except relay_client.Mismatch as e:
        raise SystemExit(f"Not linked: {e}. Nothing was changed.")
    except (OSError, asyncio.TimeoutError) as e:
        raise SystemExit(f"Not linked: the relay at {relay['host']}:{relay['port']} does not answer "
                         f"({type(e).__name__}). Check that it runs and that the port is open. Nothing was changed.")
    try:
        challenge = await relay_server._frame(reader, 10)
        if not challenge or challenge["t"] != "challenge":
            raise SystemExit("Not linked: the relay sent no challenge. Nothing was changed.")
        nonce = challenge["nonce"]
        await relay_server._send(writer, "register", pub=relay_client.public_bytes(key).hex(),
                                 sig=key.sign(relay_server.REGISTER + bytes.fromhex(nonce)).hex(),
                                 admit=relay_server.admit_mac(relay["admit"], nonce))
        answer = await relay_server._frame(reader, 10)
    finally:
        relay_server._close(writer)
    if not answer or answer["t"] != "registered":
        why = relay_client.REFUSALS.get((answer or {}).get("why"), "the relay did not register this hub")
        raise SystemExit(f"Not linked: {why}. Nothing was changed.")
    return str(answer["channel"])


def on(line: str, host: str | None) -> None:
    try:
        relay = relay_server.parse_line(line)
    except ValueError as e:
        raise SystemExit(f"{e}. Nothing was changed.")
    relay["host"] = (host or relay["host"] or "").strip().rstrip(".").lower()
    if not relay["host"]:
        raise SystemExit("The line names no address for the relay: add --host <its public address or name>. "
                         "Nothing was changed.")
    if not nodelink._ROUTE_HOST.fullmatch(relay["host"]):  # what every code must carry, and the apps can dial
        raise SystemExit(f"{relay['host']}: not a name or an IPv4 address that phones and machines can dial. "
                         "Nothing was changed.")
    channel = asyncio.run(_check(relay))
    fp = door.ensure_certificate(STATE)
    relay_server._write_private(STATE / "door" / "relay_admit", relay["admit"].encode())
    relay_server._write_private(STATE / "link.json", (json.dumps(
        {"relay": {"host": relay["host"], "port": relay["port"], "fp": relay["fp"]}}) + "\n").encode())
    print(f"Linked through the relay at {relay['host']}:{relay['port']} (channel {channel[:8]}). Pointe follows it "
          "within a few seconds if it runs, else at its next start.")
    print(f"Phones and machines you pair from now on get this route beside the direct ones (the door's certificate "
          f"{fp[:16]}...). Ones paired before keep their routes: pair one again to give it this one too.")
    print("A device that pairs through the relay waits until you allow it: pointe link allow, the page, or the Mac app.")


def off() -> None:
    for path in (STATE / "link.json", STATE / "door" / "relay_admit"):
        path.unlink(missing_ok=True)
    print("The relay is off: Pointe stops using it within a few seconds. Wi-Fi and private routes are as they were. "
          "The door's certificate is kept, so turning the relay on again needs no new pairing.")


def _daemon(method: str, path: str, body: dict | None = None) -> dict:
    from pointe import hub_nodes  # not at the top: on and off work with Pointe stopped

    return hub_nodes._daemon(method, path, body)


def _ago(when) -> str:
    secs = max(0, int(time.time() - float(when or 0)))
    return f"{secs} s" if secs < 120 else f"{secs // 60} min"


def status() -> None:
    config = door.config(STATE).get("relay")
    if not config:
        print("The relay is off. Turn it on with: pointe link on --relay '<the line pointe relay line printed>'")
    got = _daemon("GET", "/voice/link")
    relay, door_state = got.get("relay") or {}, got.get("door") or {}
    if config:
        state = relay.get("state") or "off"
        said = {"online": "online", "connecting": "connecting", "offline": "offline", "off": "off"}.get(state, state)
        print(f"Relay {config['host']}:{config['port']}: {said} for {_ago(relay.get('since'))}"
              + (f", {relay['streams']} connection{'s' if relay['streams'] != 1 else ''} through it" if relay.get("streams") else "")
              + (f". {relay['error']}" if relay.get("error") and state != "online" else ""))
        if door_state.get("problem"):
            print(f"The door listener: {door_state['problem']}")
    _waiting(got.get("waiting") or [])


def _waiting(waiting: list[dict]) -> None:
    if not waiting:
        return print("Nobody waits for Allow.")
    print("Waiting for Allow (they paired through the relay):")
    for n, w in enumerate(waiting, 1):
        print(f"  {n}. {w['what']} {w['name']!r}, words {w['words']}, {_ago(w['since'])} ago")
    print("Check that the words match the ones the device shows, then: pointe link allow <n> (or deny <n>).")


def decide(verdict: str, argv: list[str]) -> None:
    """The one chosen is named with its words before anything is sent: the list may have changed since `status`."""
    sure = "--yes" in argv
    argv = [a for a in argv if a != "--yes"]
    waiting = _daemon("GET", "/voice/link").get("waiting") or []
    if not waiting:
        raise SystemExit("Nobody waits for Allow.")
    if not argv and len(waiting) > 1:
        _waiting(waiting)
        raise SystemExit(f"Say which: pointe link {verdict} <n>.")
    n = argv[0] if argv else "1"
    if not n.isdigit() or not 1 <= int(n) <= len(waiting):
        raise SystemExit(f"No {n} in the list: pointe link status shows it.")
    chosen = waiting[int(n) - 1]
    print(f"{chosen['what'].capitalize()} {chosen['name']!r}: its words are {chosen['words']}.")
    if not sure:
        if not sys.stdin.isatty():
            raise SystemExit(f"Check that the device shows those words, then run pointe link {verdict} {n} --yes. "
                             "Nothing was changed.")
        if input(f"{verdict.capitalize()} it? [y/N] ").strip().lower() not in ("y", "yes"):
            return print("Nothing was changed.")
    _daemon("POST", f"/voice/link/{verdict}", {"kind": chosen["kind"], "id": chosen["id"]})
    print(f"{'Allowed' if verdict == 'allow' else 'Denied'}: {chosen['what']} {chosen['name']!r}.")


def main(argv: list[str]) -> None:
    if not argv or argv[0] in ("-h", "--help", "help"):
        return print(__doc__.strip())
    command, rest = argv[0], argv[1:]
    if command == "on":
        if "--relay" not in rest[:-1]:
            raise SystemExit("pointe link on --relay '<line>': the line `pointe relay line` printed on the relay.")
        host = rest[rest.index("--host") + 1] if "--host" in rest[:-1] else None
        return on(rest[rest.index("--relay") + 1], host)
    if command == "off":
        return off()
    if command == "status":
        return status()
    if command in ("allow", "deny"):
        return decide(command, rest)
    raise SystemExit(__doc__.strip())


if __name__ == "__main__":
    main(sys.argv[1:])
