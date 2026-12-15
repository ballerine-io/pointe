"""Agents built on agent frameworks (OpenClaw, Hermes Agent, any A2A or OpenAI-compatible agent), talked to through
their own conversation surface (docs/design/agents.md). On or off by the saved setting `agents.on` (Settings, Agents);
POINTE_AGENTS=on|off overrides it.

    pointe agent add <kind> <url> [--name NAME] [--agent ID]   connect an agent; its credential is asked for, hidden
                                                               (again, same name and address: gives it a new one)
    pointe agents                                              the agents, whether each answers, and what to fix
    pointe agent remove <name>                                 take one out, with its saved credential
    pointe agent show <name> [--agents-md]                     its conversation profile, and the brief it receives
    pointe agent set <name> <field> <value>                    change one field of the profile ("default" puts it back)

<kind> is openclaw, hermes, a2a or openai.

This module holds the list ($STATE/agents.json, 0600: names, kinds, addresses, never a credential), the credential's
place in the Keychain (and an OpenClaw agent's device key, next to it), the checks an address passes, and the routes
the screens use. Each agent joins the voice as a
session of its kind's harness (pointe/harnesses/agent.py).
"""

import hashlib
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run as a script in isolated mode (-I)

FLAG = "POINTE_AGENTS"
PREF = "agents.on"
KINDS = {  # kind -> (what the screens call it, what the voice calls the agent)
    "openclaw": ("OpenClaw", "OpenClaw"),
    "hermes": ("Hermes Agent", "Hermes"),
    "a2a": ("Any A2A agent", "the agent"),
    "openai": ("Any OpenAI-compatible agent", "the agent"),
}
ITEM_PREFIX = "pointe.agent."  # the Keychain item of an agent's credential: pointe.agent.<name> (item_prefix)
DEVICE_SUFFIX = ".device"  # its device key (OpenClaw): pointe.agent.<name>.device
TOKEN_SUFFIX = ".token"  # the device token its gateway issued to that key (OpenClaw): pointe.agent.<name>.token
STATES = {"online": "online", "blocked": "connected, not allowed to send", "offline": "offline",
          "unknown": "not checked yet"}  # what `pointe agents` says for each state
NOT_FOUND = 44  # `security find-generic-password`: errSecItemNotFound
OFF = "Agents are off. Turn them on in Settings, Agents (or start Pointe with POINTE_AGENTS=on)."
NAME_MAX = 30
SECRET_MAX = 512


def forced() -> bool | None:
    """POINTE_AGENTS=on or off, which overrides the saved setting; None when it is unset or says neither."""
    value = os.environ.get(FLAG, "").strip().lower()
    return True if value in ("on", "1", "true", "yes") else False if value in ("off", "0", "false", "no") else None


def _saved_in_file() -> bool:
    """The saved setting, read from the state folder: before the daemon has its own prefs, and in other processes."""
    from pointe.prefs import Prefs

    return bool(Prefs(Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice")) / "prefs.json").get(PREF))


saved = _saved_in_file  # the daemon puts its own prefs here (daemon.PREFS)


def enabled() -> bool:
    on = forced()
    return saved() if on is None else on


def item_prefix() -> str:
    """Where this state folder's agents' Keychain items start. The default folder (~/.claude-voice) keeps the names
    existing installs have, pointe.agent.<name>; any other folder (a second Pointe on the same Mac: a demo, a test)
    gets pointe.<id>.agent.<name>, <id> from the folder's real path, so it never reads, overwrites or deletes the first
    one's agent of the same name. A hex id is never "agent": no default name can be another folder's. A folder that
    moves loses its agents' credentials (they are asked for again)."""
    default = Path.home() / ".claude-voice"
    real = os.path.realpath(os.path.expanduser(os.environ.get("CLAUDE_VOICE_STATE") or default))
    if real == os.path.realpath(default):
        return ITEM_PREFIX
    return f"pointe.{hashlib.sha256(real.encode()).hexdigest()[:12]}.agent."


@dataclass
class Agent:
    name: str
    kind: str
    url: str
    agent: str = ""  # the agent inside the framework (OpenClaw: an agent id; openai: the model name); "" for its default
    added: float = field(default_factory=time.time)
    profile: dict = field(default_factory=dict)  # its conversation profile (agent_profile.py), only what was changed
    # OpenClaw: the end of its conversation key, pointe-<first 12 hex of the person id> (person_id), set when it is added.
    # "" for one added before, which keeps pointe-<its name> and so its history (OpenClaw.key).
    conversation: str = ""

    @property
    def item(self) -> str:
        return item_prefix() + self.name

    @property
    def device_item(self) -> str:
        return self.item + DEVICE_SUFFIX

    @property
    def token_item(self) -> str:
        return self.item + TOKEN_SUFFIX

    @property
    def session_id(self) -> str:
        return "agent-" + re.sub(r"[^\w-]+", "-", self.name.lower()).strip("-")

    def public(self) -> dict:
        return {"name": self.name, "kind": self.kind, "url": self.url, "agent": self.agent, "title": KINDS[self.kind][0],
                "session_id": self.session_id}


class Store:
    """$STATE/agents.json. A damaged file or entry is skipped, never fatal. `removed`: the conversation of each OpenClaw
    agent taken out, by name and address, so adding it again goes on with it."""

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / "agents.json"
        self.agents: dict[str, Agent] = {}
        self.removed: dict[tuple[str, str], str] = {}
        self.load()

    def load(self) -> None:
        self.agents, self.removed = {}, {}
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        for raw in data.get("agents", []) if isinstance(data, dict) else []:
            try:
                a = Agent(**{k: raw[k] for k in ("name", "kind", "url", "agent", "added") if k in raw},
                          conversation=raw["conversation"] if isinstance(raw.get("conversation"), str) else "")
            except (TypeError, KeyError):
                continue
            if isinstance(raw.get("profile"), dict):
                a.profile = raw["profile"]
            if a.kind in KINDS and not name_problem(a.name) and not url_problem(a.url, fleets=False):
                self.agents[a.name.lower()] = a
        gone = data.get("removed") if isinstance(data, dict) else None
        for raw in gone if isinstance(gone, list) else []:
            if isinstance(raw, dict) and all(isinstance(raw.get(k), str) for k in ("name", "url", "conversation")):
                self.removed[raw["name"].lower(), raw["url"].rstrip("/")] = raw["conversation"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        # an agent whose profile was never changed keeps none; one added before conversation keys keeps none either
        tmp.write_text(json.dumps({"agents": [{k: v for k, v in asdict(a).items() if k not in ("profile", "conversation") or v}
                                              for a in self.agents.values()],
                                   **({"removed": [{"name": n, "url": u, "conversation": c}
                                                   for (n, u), c in self.removed.items()]} if self.removed else {})},
                                  indent=1, ensure_ascii=False))
        tmp.chmod(0o600)
        tmp.replace(self.path)

    def get(self, name: str) -> Agent | None:
        return self.agents.get(str(name).strip().lower())

    def by_session(self, session_id: str) -> Agent | None:
        return next((a for a in self.agents.values() if a.session_id == session_id), None)

    def put(self, agent: Agent) -> None:
        self.agents[agent.name.lower()] = agent
        self.removed.pop((agent.name.lower(), agent.url.rstrip("/")), None)
        self.save()

    def remove(self, name: str) -> Agent | None:
        gone = self.agents.pop(str(name).strip().lower(), None)
        if gone:
            if gone.kind == "openclaw":
                self.removed[gone.name.lower(), gone.url.rstrip("/")] = gone.conversation
            self.save()
        return gone

    def past_conversation(self, agent: Agent) -> str | None:
        """What `conversation` was when an agent of this name and address was taken out ("": the one named after it);
        None when there was none."""
        return self.removed.get((agent.name.lower(), agent.url.rstrip("/"))) if agent.kind == "openclaw" else None


def name_problem(name) -> str | None:
    """Why an agent cannot be called `name`, in words for the user, or None. The session rules (speakable, no yes or no
    word, no clash) are checked again by the registry when it joins."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][\w -]{0,%d}" % (NAME_MAX - 1), name.strip()):
        return f"A name is 1 to {NAME_MAX} letters, digits, spaces or dashes, starting with a letter."
    return None


def _private(host: str) -> bool:
    """A name or address no one on the internet can reach: this machine, the LAN, a Twingate alias (`.internal`), a
    Tailscale MagicDNS name (`.ts.net`, a short name) or address (100.64.0.0/10, fd7a:115c:a1e0::/48)."""
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]+", host):  # an address written as one number: 134744072 is dialled as 8.8.8.8
        return False
    if host in ("localhost",) or host.endswith((".local", ".internal", ".ts.net")) or re.fullmatch(r"[a-z0-9-]+", host):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")  # CGNAT: Tailscale, Twingate


def normalized(url) -> str:
    """An address typed without a scheme ("127.0.0.1:18789") is http: what a local gateway serves. fleet://<fleet>/
    <target> stays as it is: dialled at that target's loopback port on this hub (harnesses/agent.py dial_url)."""
    url = str(url or "").strip()
    return url if "://" in url or not url else "http://" + url


def url_problem(url, fleets: bool = True) -> str | None:
    """Why `url` cannot be an agent's address, or None. https anywhere; http only to this machine or a private network:
    the credential goes with every request, and over plain http on the internet anyone on the path could read it."""
    if not isinstance(url, str) or len(url) > 300:
        return "The address must be an http or https URL."
    if url.startswith("fleet://"):  # kept as typed: dialled at that target's port on this hub (harnesses/agent.py)
        if not fleets:  # an agent already added stays listed when its fleet goes: offline, never dropped unseen
            return None
        from pointe import agent_fleet as fleet

        try:
            fleet.resolve(url, Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice"))
        except ValueError as e:
            return str(e)
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "The address must be an http or https URL."
    if parsed.username or parsed.password:
        return "Put the credential in its own field, not in the address."
    if parsed.scheme == "http" and not _private(parsed.hostname.lower()):
        return "Plain http only to this machine or a private network: use https for an agent on the internet."
    return None


def secret_problem(secret) -> str | None:
    if not isinstance(secret, str) or not secret.strip():
        return "The agent's token, key or password is needed."
    if len(secret) > SECRET_MAX or not (secret.isascii() and secret.strip().isprintable()):
        return "That does not look like a token: it has a line break or a character outside plain ASCII."
    return None


def read_secret(agent: Agent) -> str | None:
    """The agent's credential from the Keychain (the Secret Service on Linux), or None. Never cached on disk."""
    from pointe import vendors

    try:
        return vendors.from_store(agent.item)
    except (OSError, Exception):  # a locked keyring, a timeout: the turn says the credential could not be read
        return None


def save_secret(agent: Agent, secret: str) -> str | None:
    """Into the Keychain as pointe.agent.<name> (item_prefix); None when saved and read back, else why not (no part of the secret)."""
    from pointe import keys

    return keys.save(agent.item, secret.strip())


_device_lock = threading.Lock()


def device_key(agent: Agent) -> str | None:
    """The agent's device key (harnesses/openclaw_device.py) from the Keychain as pointe.agent.<name>.device, made and
    saved there the first time; None when it can be neither read nor saved (the agent is then reached without one).
    Never replaced while it may exist: a locked or slow Keychain is not an absent key, and a new key would undo the
    approval its gateway gave the old one."""
    from pointe import keys
    from pointe import vendors
    from pointe.harnesses.openclaw_device import new_key

    with _device_lock:
        try:
            if saved := vendors.from_store(agent.device_item):
                return saved
            if not _absent(agent.device_item):
                return None
            made = new_key()
            return made if keys.save(agent.device_item, made) is None else None
        except Exception:  # a timeout, a missing tool: connect without a device identity this time
            return None


def _absent(item: str) -> bool:
    """The store says there is no such item (not: it did not answer)."""
    from pointe import childenv

    if sys.platform != "darwin":
        return True  # secret-tool cannot tell; saving fails anyway while the keyring is locked
    got = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", item], capture_output=True, timeout=10,
                         env=childenv.child_env())
    return got.returncode == NOT_FOUND


def device_token(agent: Agent) -> dict | None:
    """The device token its OpenClaw gateway issued (hello-ok.auth.deviceToken), as kept by keep_device_token: {token,
    role, scopes, url, device}. None when there is none, or it is damaged. Raises when the store did not answer
    (vendors.KeyUnreadable, a timeout): one that is there but unread is not none, and the shared token must not go out
    in its place. A Linux keyring that is locked reads as empty, and then the shared token is unread too."""
    from pointe import vendors

    saved = vendors.from_store(agent.token_item)
    try:
        record = json.loads(saved or "null")
    except ValueError:
        return None
    return record if isinstance(record, dict) and isinstance(record.get("token"), str) and record["token"] else None


def keep_device_token(agent: Agent, record: dict | None) -> str | None:
    """Into the Keychain as pointe.agent.<name>.token, next to its credential, then read back; None deletes it. None
    when done, else why not (no part of the token)."""
    from pointe import keys

    if record is None:
        return None if _delete(agent.token_item) else "the Keychain did not delete it"
    return keys.save(agent.token_item, json.dumps(record, separators=(",", ":"), sort_keys=True))


def _delete(item: str) -> bool:
    """The item is gone: deleted, or never there."""
    from pointe import childenv

    command = (["/usr/bin/security", "delete-generic-password", "-s", item] if sys.platform == "darwin"
               else ["secret-tool", "clear", "service", item])
    try:
        return subprocess.run(command, capture_output=True, timeout=10, env=childenv.child_env()).returncode in (0, NOT_FOUND)
    except (OSError, subprocess.TimeoutExpired):
        return False


def delete_secret(agent: Agent) -> None:
    """Its credential, its device key and its device token."""
    for item in (agent.item, agent.device_item, agent.token_item):
        _delete(item)


def _config(state_dir: Path) -> dict:
    try:
        loaded = json.loads((Path(state_dir) / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def owner(state_dir: Path) -> str:
    """The name the owner gave (config.json "owner"), as agents and people's voices read it; "" when none was given."""
    name = _config(state_dir).get("owner")
    return " ".join(name.split()) if isinstance(name, str) else ""


def person_id(state_dir: Path) -> str:
    """The id of the person this Pointe belongs to: config.json "person", 32 random hex digits, made once. Not a secret
    (it names a conversation and opens nothing), so not in the Keychain. A new OpenClaw agent's conversation is named
    after it, not after this Mac, so the person's other devices can share that conversation."""
    current = _config(state_dir)
    if isinstance(current.get("person"), str) and re.fullmatch(r"[0-9a-f]{32}", current["person"]):
        return current["person"]
    current["person"] = secrets.token_hex(16)
    path = Path(state_dir) / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2) + "\n")
    return current["person"]


def save_owner(state_dir: Path, name: str) -> None:
    """Keeps the owner's name, "" for none: asked once (`pointe agent add`), so "" still counts as answered."""
    current = _config(state_dir)
    current["owner"] = " ".join(name.split())[:40]
    path = Path(state_dir) / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2) + "\n")


def vendors_line(names: list[str], agent: str) -> str:
    """What `pointe agent add` and the screens say once: where the agent's words go."""
    if not names:
        return f"What {agent} says stays on this Mac: your setup is fully local."
    return (f"What {agent} says is transcribed into your call like a session's: it reaches "
            f"{', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]}, the services your voice uses.")


# ---------- the command line: pointe agent ... ----------

def _ask_secret(kind: str) -> str | None:
    """Hidden typing: a Mac dialog, as `pointe key` asks; the terminal's own hidden prompt elsewhere."""
    import getpass

    from pointe import childenv

    what = {"openclaw": "the gateway token (or password)", "hermes": "the API server key (API_SERVER_KEY)",
            "a2a": "the bearer token this agent gave you", "openai": "the API key"}[kind]
    if sys.platform != "darwin":
        if not sys.stdin.isatty():
            return None
        try:
            return getpass.getpass(f"Paste {what} (the typing is hidden), then press Enter: ").strip() or None
        except (EOFError, KeyboardInterrupt):
            return None
    script = (f'display dialog "Paste {what}. It goes to your Mac\'s Keychain, nowhere else." default answer "" '
              f'with hidden answer with title "Pointe: connect {KINDS[kind][0]}" buttons {{"Cancel", "Save"}} '
              f'default button "Save"\ntext returned of result')
    got = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, env=childenv.child_env())
    return got.stdout.strip() if got.returncode == 0 and got.stdout.strip() else None


def _ask_owner(state_dir: Path) -> None:
    """Once, at the first agent: the name the owner's agents read on each spoken request (sessions.speaker_prefix)."""
    from pointe.sessions import OWNER_FALLBACK

    if "owner" in _config(state_dir) or not sys.stdin.isatty():
        return
    try:
        name = input(f"Your agents see what you say as \"<your name>, by voice through Pointe\". Your name (Enter for "
                     f"\"{OWNER_FALLBACK}\"): ").strip()
    except (EOFError, KeyboardInterrupt):
        return
    save_owner(state_dir, name)


def main(argv: list[str]) -> None:
    from pointe.hub_nodes import _daemon

    command = argv[0] if argv else "list"
    if command in ("list", "ls"):
        listed = _daemon("GET", "/voice/agents")
        if not listed.get("enabled"):
            return print(OFF)
        if not listed["agents"]:
            return print("No agents yet. Connect one: pointe agent add openclaw|hermes|a2a|openai <url>")
        for a in listed["agents"]:
            print(f"{a['name']}  {a['title']}  {a['url']}  {STATES.get(a['state'], a['state'])}" +
                  (f": {a['why']}" if a.get("why") else ""))
        return
    if command == "add" and len(argv) >= 3 and argv[1] in KINDS:
        kind, url, rest = argv[1], normalized(argv[2]), argv[3:]
        name = rest[rest.index("--name") + 1] if "--name" in rest[:-1] else kind
        agent = rest[rest.index("--agent") + 1] if "--agent" in rest[:-1] else ""
        if problem := name_problem(name) or url_problem(url):
            raise SystemExit(problem)
        secret = _ask_secret(kind)
        if not secret:
            raise SystemExit("Not added: no credential was given.")
        added = _daemon("POST", "/voice/agents", {"kind": kind, "url": url, "name": name, "agent": agent, "secret": secret},
                        timeout=40)
        secret = None
        if added.get("token_replaced"):
            print(f"{added['name']} has the new token; its conversation is kept.")
            return print(f"Before {added['name']} takes a message: {added['needs']}") if added.get("needs") else None
        print(f"Added {added['name']}: {added['title']} at {added['url']}. Say \"talk to {added['name']}\", or "
              f"\"ask {added['name']} to ...\".")
        if added.get("needs"):
            print(f"Before {added['name']} takes a message: {added['needs']}")
        print(added.get("vendors_line", ""))
        _daemon("POST", "/voice/agents/seen", {"name": added["name"]})  # said here: not again on a screen
        _ask_owner(Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice")))
        return
    if command == "show" and len(argv) in (2, 3):
        seen = _daemon("GET", f"/voice/agents/{quote(argv[1], safe='')}/profile")
        if "--agents-md" in argv:  # the brief as text for the agent's own instructions file; Pointe never edits it
            return print(seen["agents_md"])
        for key, label in seen["fields"].items():
            value = seen["profile"][key]
            shown = "default" if value in ("", None, {}) else " ".join(f"{k}={v}" for k, v in value.items()) \
                if isinstance(value, dict) else ("on" if value is True else "off" if value is False else value)
            print(f"{key:15} {shown}   ({label}{', sent' if key in seen['sent'] else ''})")
        print(f"\nThe brief {argv[1]} receives. {seen['how']}\n\n{seen['brief']}")
        if seen.get("adherence"):
            print(f"\n{seen['adherence']}.")
        return
    if command == "set" and len(argv) >= 3:
        seen = _daemon("POST", f"/voice/agents/{quote(argv[1], safe='')}/profile", {argv[2]: " ".join(argv[3:])})
        print(f"{argv[1]}: {seen['fields'][seen['changed'][0]]} is now {seen['profile'][seen['changed'][0]] or 'default'}.")
        if seen["changed"][0] in seen["sent"]:
            print(f"{argv[1]} gets the new brief (#{seen['hash']}) with your next message.")
        return
    if command in ("remove", "rm") and len(argv) > 1:
        name = " ".join(argv[1:])
        _daemon("DELETE", f"/voice/agents/{quote(name, safe='')}")
        print(f"{name} is no longer in your voice; its saved credential is deleted.")
        return
    print(__doc__.split("\n\n")[1].rstrip())


if __name__ == "__main__":
    main(sys.argv[1:])
