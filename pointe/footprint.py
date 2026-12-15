"""pointe footprint: what Pointe placed on this computer outside its own folder, the hooks it runs inside Claude Code,
and every host the daemon reached since it started.

    pointe footprint

The list of files is the one `pointe uninstall` removes (uninstall.py builds its plan from `plan()` here) and the one
`pointe doctor` shows. tests/test_footprint.py fails when Pointe writes a file outside its folder that this list does
not name. docs/security/footprint.md says how each part is found and what it cannot see.

Standard library only, and Python 3.9: macOS's own python3 runs it, as it runs uninstall.py.
"""
from __future__ import annotations

import atexit
import hashlib
import ipaddress
import json
import os
import plistlib
import pwd
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the checkout
sys.path.insert(0, str(ROOT))  # run with python -I
from pointe import shell_alias  # noqa: E402  (standard library only too)

LINK_MARK = "# Written by Pointe (bin/link-pointe)"
RC_MARK = "# Pointe: codex runs on Codex's shared app-server"  # terminal_setup.RC_MARK starts so (tests/test_install.py)
KEY_VENDORS = ("gemini", "openai", "anthropic", "soniox", "elevenlabs", "cartesia", "deepgram")  # vendors.KEYS (tests/test_uninstall.py)
SINK_ITEMS = ("pointe.sink.ntfy-token", "pointe.sink.telegram-token", "pointe.sink.webhook-url",
              "pointe.sink.webhook-secret")  # sinks.ITEMS (tests/test_sinks.py)
SINK_LABELS = dict(zip(SINK_ITEMS, ("the ntfy server's access token", "the Telegram bot's token", "the webhook's URL",
                                     "the webhook's signing secret")))
NTFY_SERVER = "https://ntfy.sh"  # sinks.NTFY_SERVER: the ntfy sink's default
TELEGRAM_HOST = "api.telegram.org"  # sinks.TELEGRAM_API's host
MAC_APP_ID = "io.ballerine.pointe.mac"  # apps/macos/tools/make_project.py, PRODUCT_BUNDLE_IDENTIFIER (tests/test_uninstall.py)
# What macOS itself makes for an app the first time it runs, under ~/Library, named by its bundle ID.
MAC_APP_FOLDERS = ("Caches/{id}", "HTTPStorages/{id}", "HTTPStorages/{id}.binarycookies", "WebKit/{id}",
                   "Saved Application State/{id}.savedState", "Application Support/{id}", "Containers/{id}", "Logs/{id}")
AGENT_ITEM = "pointe.agent."  # agents.ITEM_PREFIX: an agent's credential; its device key and token add a suffix
DEVICE_SUFFIX = ".device"  # agents.DEVICE_SUFFIX (tests/test_footprint.py checks these three)
TOKEN_SUFFIX = ".token"  # agents.TOKEN_SUFFIX: the device token its gateway issued
CONNECTOR_IMAGE = "twingate/connector:1"  # bin/voice-connector runs it; the container's name is in $STATE/twingate-connector.name
PLUGIN_STEP = "In Claude Code: /plugin uninstall pointe@pointe, then /plugin marketplace remove pointe."
LAUNCH_AGENT = "io.ballerine.pointe.daemon"  # KeepRunning.label: the Mac app's Keep Pointe running
UNREGISTER_FLAG = "--unregister-login-items"  # KeepRunning.unregisterFlag: the app unregisters both its login items
HOSTS_FILE = "hosts.json"  # in the state folder: written by the daemon, read here
BALLERINE_DOMAINS = ("ballerine.com", "ballerine.io", "ballerine.ai")  # the domains Ballerine runs hosts under


@dataclass
class Item:
    what: str
    path: Path | None = None  # a file or folder to delete
    keychain: str = ""  # a Keychain item to delete
    command: tuple = ()  # a command to run
    rc: Path | None = None  # a shell startup file to take Pointe's codex alias and cc shortcut out of
    by_hand: str = ""  # nothing here can remove it: how a person does
    shown: bool = True  # False: how something listed is removed (a claude command), not a thing on disk
    last: bool = False  # holds the code that runs uninstall: removed after everything else
    inside: tuple = ()  # another program's files that hold lines for Pointe (Claude Code's records of the plugin)
    env: tuple = ()  # (name, value) set for the command; value None: unset
    account: str | None = None  # with keychain: the item's account, when several items share that service name
    timeout: float = 120  # seconds the command may take
    tell: bool = False  # the command's last line is shown beside "done": what it did is the person's next step


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def state() -> Path:
    return Path(os.environ.get("CLAUDE_VOICE_STATE") or home() / ".claude-voice")


KEY_WINDOW = "key-window.pid"  # in state(): the `pointe key` window waiting for a key, by its process; uninstall closes it


def pointe_home() -> Path:
    return Path(os.environ.get("POINTE_HOME") or home() / ".pointe")


def claude_dirs() -> list[Path]:
    """Claude Code's folders for this account: $CLAUDE_CONFIG_DIR when set, and ~/.claude (bin/pointe-installs)."""
    dirs = [Path(os.environ["CLAUDE_CONFIG_DIR"])] if os.environ.get("CLAUDE_CONFIG_DIR") else []
    return [d for i, d in enumerate(dirs + [home() / ".claude"]) if d not in dirs[:i]]


def _size(path: Path) -> str:
    total = 0
    for p in [path, *path.rglob("*")] if path.is_dir() else [path]:
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            pass
    return f"{total / 1e9:.1f} GB" if total >= 1e9 else f"{total / 1e6:.0f} MB" if total >= 1e6 else f"{total / 1e3:.0f} KB"


def _in_keychain(name: str) -> bool:
    """Asked by name only: no secret is printed. On Linux, the login keyring through the Secret Service (secret-tool
    has no lookup by name that leaves the value out: it is read into this process and dropped)."""
    command = (["security", "find-generic-password", "-s", name] if sys.platform == "darwin"
               else ["secret-tool", "lookup", "service", name])
    try:
        return subprocess.run(command, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# PairingStore.service: the Mac app's pairings with other machines (MacShell.swift, when it redeems an invite), one item
# per machine, its account the machine
APP_PAIRING = "io.ballerine.pointe.pairing"
# Pointe's own item names; another name starting with "pointe." may be another tool's, and is only listed
OWN_ITEMS = (rf"pointe\.(?:{'|'.join(KEY_VENDORS)})-api-key", r"pointe\.agent\..+", r"pointe\.[0-9a-f]{12}\..+",
             r"pointe\.sink\..+", r"io\.ballerine\.pointe\..+")


def keychain_entries() -> list[tuple[str, str | None]]:
    """(service, account) of every Keychain item whose service name starts with "pointe." or "io.ballerine.pointe."
    (the Mac app's). On a Mac `security dump-keychain` without -d prints each item's attributes and never its secret.
    On Linux the login keyring is searched for the items keys.save_linux marked application=pointe; secret-tool has no
    search that leaves the values out, so it hands them to this process, which keeps only the names."""
    if sys.platform == "darwin":
        command = ["security", "dump-keychain"]
    else:
        command = ["secret-tool", "search", "--all", "application", "pointe"]
    try:
        got = subprocess.run(command, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return entries(got.stdout.decode("utf-8", "replace")) if got.returncode == 0 else []


def entries(text: str) -> list[tuple[str, str | None]]:
    """The (service, account) pairs in `security dump-keychain` or `secret-tool search` output whose service starts
    with "pointe." or "io.ballerine.pointe.". No account (<NULL>, or none given): None."""
    found = set()
    for block in re.split(r'^(?=keychain: |\[/)', text, flags=re.M):
        service = re.search(r'^\s*"svce"<blob>="([^"\n]+)"\s*$|^attribute\.service = (\S[^\n]*?)\s*$', block, re.M)
        account = re.search(r'^\s*"acct"<blob>="([^"\n]*)"\s*$|^attribute\.account = (\S[^\n]*?)\s*$', block, re.M)
        name = service and (service.group(1) or service.group(2))
        if name and name.startswith(("pointe.", "io.ballerine.pointe.")):
            found.add((name, (account.group(1) or account.group(2)) if account else None))
    return sorted(found, key=lambda e: (e[0], e[1] or ""))


def is_pointes(name: str) -> bool:
    return any(re.fullmatch(shape, name) for shape in OWN_ITEMS)


def agent_prefix() -> str:
    """agents.item_prefix(): pointe.agent. for the default state folder, pointe.<12 hex of its real path>.agent. for any
    other, so a second Pointe on this Mac never shares an item with the first."""
    real = os.path.realpath(os.path.expanduser(str(state())))
    if real == os.path.realpath(str(home() / ".claude-voice")):
        return AGENT_ITEM
    return f"pointe.{hashlib.sha256(real.encode()).hexdigest()[:12]}.agent."


def saved_agents() -> list[str]:
    """The names of the agents saved in this state folder (agents.json holds names, never a credential)."""
    try:
        data = json.loads((state() / "agents.json").read_text())
    except (OSError, ValueError):
        return []
    agents = data.get("agents") if isinstance(data, dict) else None
    return [a["name"] for a in agents or [] if isinstance(a, dict) and isinstance(a.get("name"), str)]


def _key_label(name: str, account: str | None = None) -> str:
    """What a Keychain item of Pointe's holds, from its name (and a pairing's account, the machine)."""
    if name == APP_PAIRING:
        machine = f"the machine {account}" if account else "a machine (saved before the app named each)"
        return (f"the Mac app's pairing with {machine}: it opens a microphone into that machine's sessions; macOS may "
                f"ask for your password to delete it")
    if name.startswith("io.ballerine.pointe."):
        return "saved by the Mac app"
    if name in SINK_LABELS:
        return SINK_LABELS[name]
    vendor = re.fullmatch(r"pointe\.([a-z]+)-api-key", name)
    if vendor:
        return f"the {vendor.group(1)} API key"
    agent = re.fullmatch(r"pointe\.(?:([0-9a-f]{12})\.)?agent\.(.+?)(\.device|\.token)?", name)
    if agent:
        what = {".device": "device key", ".token": "device token"}.get(agent.group(3) or "", "credential")
        other = agent.group(1) and not name.startswith(agent_prefix())
        return f"the {what} of the agent {agent.group(2)}" + (" (saved by a Pointe with another state folder)" if other else "")
    return "saved by Pointe"


def key_items(in_keychain) -> tuple[list[Item], list[Item]]:
    """Pointe's items in the Keychain, and the other names starting with "pointe." found there. Pointe's: the vendor
    keys, this folder's agents' credentials, device keys and device tokens (agents.json names them), and every item whose name has one
    of OWN_ITEMS' shapes (an agent removed by hand, a second state folder's agents, the Mac app's pairings with other machines), found
    by name, so none is left once agents.json has gone with the state folder. The others may be another tool's: listed,
    with how to remove one, and never deleted here."""
    store = "Keychain item" if sys.platform == "darwin" else "Keyring item"
    names = [f"pointe.{v}-api-key" for v in KEY_VENDORS]
    names += list(SINK_ITEMS)
    names += [agent_prefix() + a + suffix for a in saved_agents() for suffix in ("", DEVICE_SUFFIX, TOKEN_SUFFIX)]
    found = [(n, None) for n in dict.fromkeys(names) if in_keychain(n)]
    scanned = keychain_entries()
    accounts: dict[str, set] = {}
    for n, a in scanned:
        accounts.setdefault(n, set()).add(a)
    # An item found by its name needs no account: deleting by name takes it. A name under several accounts does, as
    # `security delete-generic-password -s` takes only the first; the pairings always name their machine.
    each = {n for n, accs in accounts.items() if n == APP_PAIRING or len(accs) > 1}
    found = [(n, a) for n, a in found if n not in each]
    found += [(n, a if n in each else None) for n, a in scanned if is_pointes(n)]
    found = list(dict.fromkeys(found))
    found.sort(key=lambda e: (e[0] != APP_PAIRING, e[0] if e[0] == APP_PAIRING else "", e[1] is None))  # accounts first
    own = [Item(f"{store} {n} ({_key_label(n, a)}{', for ' + a if a and n != APP_PAIRING else ''})", keychain=n, account=a)
           for n, a in found]
    if sys.platform == "darwin":
        how = 'security delete-generic-password -s "{}", if it is Pointe\'s'
    else:
        how = 'secret-tool clear service "{}", if it is Pointe\'s'
    other = [Item(f"{store} {n} (its name starts with pointe., but no item of Pointe's is named so: another tool's?)",
                  by_hand=how.format(n)) for n in dict.fromkeys(n for n, _ in scanned if not is_pointes(n))]
    return own, other


def _hf_models() -> list[str]:
    text = (ROOT / "pointe" / "assets.py").read_text()
    block = text[text.index("HF_MODELS = {"):]
    return re.findall(r'^\s+"([^"]+/[^"]+)":', block[:block.index("\n}")], re.M)


def _claude() -> str | None:
    """The claude CLI: on the PATH, else where bin/pointe-claude-plugin looks for it (Claude Code's installers, npm,
    Volta, Bun, nvm; Homebrew and /usr/local for this account's own HOME only). A desktop-app install or a shell alias
    has none on the PATH, and the plugin was then never listed, yet "Pointe is removed" was said."""
    found = shutil.which("claude")
    if found:
        return found
    nvm = sorted(home().glob(".nvm/versions/node/*/bin/claude"), reverse=True,
                 key=lambda p: [int(n) for n in re.findall(r"\d+", p.parts[-3])])
    places = [home() / ".local" / "bin" / "claude", home() / ".claude" / "local" / "claude",
              home() / ".npm-global" / "bin" / "claude", home() / ".volta" / "bin" / "claude", home() / ".bun" / "bin" / "claude",
              *nvm, *([Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")] if _real_home() else [])]
    for path in places:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def _real_home() -> bool:
    """HOME is this account's own: a test's throwaway HOME never reaches /Applications or this account's launchd."""
    return home() == Path(pwd.getpwuid(os.getuid()).pw_dir)


def system_apps() -> Path | None:
    """Where the disk image's Pointe.app is dragged: /Applications, outside the home folder, so only for this account's
    real home (a test's throwaway HOME never reaches it). POINTE_SYSTEM_APPLICATIONS names another folder (tests)."""
    if os.environ.get("POINTE_SYSTEM_APPLICATIONS"):
        return Path(os.environ["POINTE_SYSTEM_APPLICATIONS"])
    return Path("/Applications") if _real_home() else None


def _ours(app: Path) -> bool:
    """A Pointe.app in /Applications is removed only when it is this one: another app may have the same name."""
    try:
        return plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleIdentifier") == MAC_APP_ID
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def _executable(app: Path) -> Path | None:
    try:
        name = plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleExecutable")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    path = app / "Contents" / "MacOS" / str(name)
    return path if name and os.access(path, os.X_OK) else None


def launch_agent_loaded() -> bool:
    """launchd holds the Mac app's launch agent now (Keep Pointe running): for this account's own HOME only."""
    launchctl = shutil.which("launchctl")
    if sys.platform != "darwin" or launchctl is None or not _real_home():
        return False
    try:
        return subprocess.run([launchctl, "print", f"gui/{os.getuid()}/{LAUNCH_AGENT}"], capture_output=True,
                              timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def supports_unregister(app: Path) -> bool:
    """The app handles UNREGISTER_FLAG: its code holds the flag's text. PointeMacKit is linked into the executable, or,
    in an Xcode Debug build, into <name>.debug.dylib beside it, so every file in Contents/MacOS is read
    (.github/workflows/apps.yml checks a fresh build). Released apps, 0.12.6 and before, do not: started with it they
    open their window, and may register Keep Pointe running again, which would start Pointe after its folder is deleted."""
    if _executable(app) is None:
        return False
    try:
        return any(UNREGISTER_FLAG.encode() in f.read_bytes() for f in (app / "Contents" / "MacOS").iterdir() if f.is_file())
    except OSError:
        return False


LOGIN_ITEMS_STEP = ("in Pointe, Settings, This Mac, turn off Open at login and Keep Pointe running, before deleting the "
                    "app; or, after, in System Settings, General, Login Items & Extensions, turn Pointe off")


def node_service_items() -> list[Item]:
    """`pointe node service install` (node_service.py): a systemd user unit on Linux, a launch agent on a Mac. Each is
    stopped, then its file deleted, in one command: a service left running would start the node again."""
    items = []
    unit = home() / ".config" / "systemd" / "user" / "pointe-node.service"
    if unit.exists():
        items.append(Item(f"{unit} (the node service: keeps this machine's node running)", command=(
            "/bin/sh", "-c", 'systemctl --user disable --now pointe-node.service 2>/dev/null; rm -f "$1"; '
            'systemctl --user daemon-reload 2>/dev/null; ! [ -e "$1" ]', "sh", str(unit)), timeout=30))
    agent = home() / "Library" / "LaunchAgents" / "io.ballerine.pointe.node.plist"
    if agent.exists():
        items.append(Item(f"{agent} (the node's launch agent: keeps this machine's node running)", command=(
            "/bin/sh", "-c", 'launchctl bootout "$2" 2>/dev/null; rm -f "$1"; ! [ -e "$1" ]', "sh", str(agent),
            f"gui/{os.getuid()}/io.ballerine.pointe.node"), timeout=30))
    return items


def login_items(apps: list[Path]) -> list[Item]:
    """What the Mac app registers with macOS when you turn it on (Settings, This Mac): Open at login
    (SMAppService.mainApp) and Keep Pointe running (the launch agent io.ballerine.pointe.daemon, SMAppService.agent).
    An app that handles UNREGISTER_FLAG unregisters both, before it is deleted; with any other, or with the app gone
    but used here (macOS kept its settings), they are a step by hand. A loaded launch agent is booted out either way."""
    items = []
    named = (f"login items, when turned on: Open at login, and Keep Pointe running (the launch agent {LAUNCH_AGENT}); "
             f"System Settings lists them under General, Login Items & Extensions")
    found = [a for a in apps if _executable(a)]  # each copy registers its own Open at login
    for app in found:
        if supports_unregister(app):
            items.append(Item(f"{app}'s {named}", command=(str(_executable(app)), UNREGISTER_FLAG), timeout=10))
        else:
            items.append(Item(f"{app}'s {named}. This version of the app cannot remove them itself", by_hand=LOGIN_ITEMS_STEP))
    if not found and _mac_app_used():
        items.append(Item(f"The Mac app's {named}. The app is gone; macOS may keep them",
                          by_hand=LOGIN_ITEMS_STEP.split("; or, after, ")[1]))
    if launch_agent_loaded():
        job = f"gui/{os.getuid()}/{LAUNCH_AGENT}"
        items.append(Item(f"The launch agent {LAUNCH_AGENT}, loaded in launchd now (Keep Pointe running)",
                          command=("/bin/sh", "-c", 'launchctl bootout "$1" 2>/dev/null; ! launchctl print "$1" >/dev/null 2>&1',
                                   "sh", job), timeout=30))
    return items


def service_items() -> list[Item]:
    """The systemd user unit `pointe service install` wrote (service.py), with the link systemd made to enable it.
    Removed by `pointe service uninstall`: it stops Pointe through systemd and deletes both."""
    from pointe import service

    unit, wants = service.unit_path(), service.wants_link()
    if not service.ours(unit):
        return []
    return [Item(f"{unit} (pointe service: systemd keeps Pointe running for this user)", path=unit, inside=(wants,),
                 command=(sys.executable, "-I", str(ROOT / "pointe" / "service.py"), "uninstall"), timeout=120)]


def key_file_items() -> list[Item]:
    """The key file (keyfile.py, `pointe key <vendor> --file`), named by the variables it holds, never their values;
    its folder with it when nothing else is there."""
    from pointe import keyfile

    file = keyfile.path()
    if not (file.exists() or file.is_symlink()):
        return []
    held = ", ".join(keyfile.names(file)) or "no key Pointe reads"
    alone = {p.name for p in file.parent.iterdir()} == {keyfile.NAME}
    return [Item(f"{file} (Pointe's key file: {held})", path=file.parent if alone else file)]


def _mac_app_used() -> bool:
    """The Mac app ran on this account: macOS keeps its settings, or a folder it made, after the app is deleted."""
    library = home() / "Library"
    return (library / "Preferences" / f"{MAC_APP_ID}.plist").exists() or any(
        (library / folder.format(id=MAC_APP_ID)).exists() for folder in MAC_APP_FOLDERS)


def _rc_files() -> list[tuple[Path, list[str]]]:
    """The shell startup files with Pointe's lines in them, and which: the codex alias, the cc shortcut (pointe alias)."""
    found, seen = [], set()
    zdot = Path(os.environ.get("ZDOTDIR") or home())
    for rc in (zdot / ".zshrc", home() / ".zshrc", home() / ".bash_profile", home() / ".bashrc"):
        try:
            text = rc.read_text(errors="replace")
        except OSError:
            continue
        what = (["the codex alias (pointe setup codex)"] if RC_MARK in text else []) + \
               ([f"the {name} shortcut (pointe alias)"] if (name := shell_alias.installed(text)) else [])
        if what and rc.resolve() not in seen:
            seen.add(rc.resolve())
            found.append((rc, what))
    return found


def hooks_file() -> Path | None:
    """The hooks.json of the plugin copy Claude Code runs: the one it recorded, else this copy when it is the plugin."""
    for config in claude_dirs():
        try:
            text = (config / "plugins" / "installed_plugins.json").read_text()
            entry = json.loads(text).get("plugins", {}).get("pointe@pointe") or []
            path = Path(entry[0]["installPath"]) / "hooks" / "hooks.json" if entry else None
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            path = None
        if path and path.is_file():
            return path
    return ROOT / "hooks" / "hooks.json" if "/plugins/cache/" in str(ROOT) else None


def hook_count(path: Path | None = None) -> int:
    path = path or ROOT / "hooks" / "hooks.json"
    return sum(len(group["hooks"]) for groups in json.loads(path.read_text())["hooks"].values() for group in groups)


def _plugin_items() -> list[Item]:
    """The Claude Code plugin, in each of Claude Code's folders for this account: its folders there, and its lines in
    Claude Code's records, looked for whether or not the folders are still there. Removed through the claude command,
    run once per folder that has any of it (CLAUDE_CONFIG_DIR set to that folder), which also takes the lines out.
    Without a claude command, a person removes it in Claude Code."""
    items, claude, found_in = [], _claude(), []
    for config in claude_dirs():
        plugins, before = config / "plugins", len(items)
        cache, market, data = plugins / "cache" / "pointe", plugins / "marketplaces" / "pointe", plugins / "data" / "pointe-pointe"
        if cache.exists():
            versions = sorted(p.name for p in (cache / "pointe").glob("*") if p.is_dir())
            items.append(Item(f"{cache} ({_size(cache)}: the Claude Code plugin pointe@pointe, with its "
                              f"{hook_count(hooks_file())} hooks and its Python; {len(versions)} "
                              f"version{'s' if len(versions) != 1 else ''} kept by Claude Code"
                              f"{': ' + ', '.join(versions) if versions else ''})", path=cache, last=True))
        if market.exists():
            items.append(Item(f"{market} ({_size(market)}: the plugin's marketplace, pointe, a git clone Claude Code made)",
                              path=market, last=True))
        if data.exists():
            items.append(Item(f"{data} (the plugin's data folder, made by Claude Code; Pointe keeps nothing there)",
                              path=data, last=True))
        records = [f for f in (plugins / "installed_plugins.json", plugins / "known_marketplaces.json", config / "settings.json")
                   if "pointe@pointe" in _read(f) or re.search(r'"pointe"\s*:', _read(f))]
        if records:
            items.append(Item(f"The lines for pointe@pointe in {', '.join(str(f) for f in records)} (Claude Code's "
                              f"records of the plugin)", inside=tuple(records)))
        if len(items) > before:
            found_in.append(config)
    if claude:
        # claude plugin uninstall and marketplace remove take Claude Code's records out and delete what they own;
        # a folder they leave (an older version Claude Code kept) goes after them. Nothing found: run once anyway, for
        # Claude Code's own folder, as the plugin may sit where no folder here was looked for.
        commands = []
        for config in found_in or [None]:
            # ~/.claude is Claude Code's folder with CLAUDE_CONFIG_DIR unset; set, it would read another ~/.claude.json
            env = (("CLAUDE_CONFIG_DIR", None if config in (None, home() / ".claude") else str(config)),)
            where = f" in {config}" if config is not None and len(found_in) > 1 else ""
            commands += [Item(f"The Claude Code plugin pointe@pointe{where}, with its hooks and its Python (claude plugin uninstall)",
                              command=(claude, "plugin", "uninstall", "pointe@pointe"), env=env, shown=False, last=True),
                         Item(f"The plugin's marketplace, pointe{where} (claude plugin marketplace remove)",
                              command=(claude, "plugin", "marketplace", "remove", "pointe"), env=env, shown=False, last=True)]
        return commands + items
    return [Item(i.what, by_hand=PLUGIN_STEP) for i in items]  # nothing to run here: uninstall.PLUGIN_BY_HAND says so


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def _runs_pointe_mcp(command, args=()) -> bool:
    """An MCP server entry whose command is `pointe mcp`: the command named pointe (any path), its first argument mcp."""
    words = list(command) if isinstance(command, list) else str(command or "").split()
    words += list(args) if isinstance(args, list) else []
    return len(words) >= 2 and Path(str(words[0])).name == "pointe" and words[1] == "mcp"


def _json_file(path: Path) -> dict:
    """A JSON settings file, also JSONC: whole-line // comments and trailing commas are dropped first."""
    text = re.sub(r",(\s*[}\]])", r"\1", "\n".join(l for l in _read(path).splitlines() if not l.strip().startswith("//")))
    try:
        got = json.loads(text) if text.strip() else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _servers(table) -> list[str]:
    return [name for name, s in (table.items() if isinstance(table, dict) else ())
            if isinstance(s, dict) and _runs_pointe_mcp(s.get("command"), s.get("args") or [])]


def mcp_entries() -> list[Item]:
    """`pointe mcp` added to an agent (docs/harnesses.md, "Any agent: pointe mcp"). Pointe never writes these: you
    did, or the agent's own `mcp add` did. Once pointe is gone each entry is a server that fails at the agent's start,
    so each is listed with how to remove it. Looked for in each agent's own user-level file; a project's .mcp.json,
    .cursor/mcp.json or opencode.json is not."""
    items = []
    configs = [home() / ".claude.json"]  # Claude Code's own file; with CLAUDE_CONFIG_DIR set, the one in that folder
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        configs.append(Path(os.environ["CLAUDE_CONFIG_DIR"]) / ".claude.json")
    for path in dict.fromkeys(configs):
        claude = _json_file(path)
        for name in _servers(claude.get("mcpServers")):
            items.append(Item(f"The MCP server {name} in {path} (Claude Code runs pointe mcp from it)",
                              by_hand=f"claude mcp remove --scope user {name}"))
        for project, entry in (claude.get("projects") or {}).items() if isinstance(claude.get("projects"), dict) else ():
            for name in _servers((entry or {}).get("mcpServers") if isinstance(entry, dict) else None):
                items.append(Item(f"The MCP server {name} in {path}, for {project} (Claude Code runs pointe mcp from it)",
                                  by_hand=f"in {project}: claude mcp remove --scope local {name}"))
    codex = Path(os.environ.get("CODEX_HOME") or home() / ".codex") / "config.toml"
    for _, name, body in re.findall(r'(?ms)^\[mcp_servers\.("?)([^\]".]+)\1\]\s*$(.*?)(?=^\[|\Z)', _read(codex)):
        command = re.search(r'(?m)^\s*command\s*=\s*"([^"]*)"', body)
        args = re.findall(r'"([^"]*)"', (re.search(r'(?m)^\s*args\s*=\s*\[([^\]]*)\]', body) or [None, ""])[1])
        if command and _runs_pointe_mcp(command.group(1), args):
            items.append(Item(f"The MCP server {name} in {codex} (Codex runs pointe mcp from it)",
                              by_hand=f"codex mcp remove {name}"))
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "opencode"
    for path in (config / "opencode.json", config / "opencode.jsonc"):
        mcp = _json_file(path).get("mcp")
        tables = [mcp.get("servers"), mcp] if isinstance(mcp, dict) else []  # OpenCode's shape, and its older one
        for name in dict.fromkeys(n for t in tables for n in _servers(t)):
            items.append(Item(f"The MCP server {name} in {path} (OpenCode runs pointe mcp from it)",
                              by_hand=f"delete the {name} entry under \"mcp\" in {path}"))
    desktop = home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    for app, path in (("Cursor", home() / ".cursor" / "mcp.json"), ("Claude Desktop", desktop)):
        for name in _servers(_json_file(path).get("mcpServers")):
            items.append(Item(f"The MCP server {name} in {path} ({app} runs pointe mcp from it)",
                              by_hand=f"delete the {name} entry under \"mcpServers\" in {path}"))
    return items


def _docker(*args: str) -> subprocess.CompletedProcess | None:
    docker = shutil.which("docker")
    if docker is None:
        return None
    try:
        return subprocess.run([docker, *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None


CONNECTOR_LABEL = "io.ballerine.pointe=voice-connector"  # bin/voice-connector labels its container so
# Removes the container by its label and name, in the context named, found again at the time it runs
_RM_LABELLED = ('ids="$("$1" --context "$2" ps -aq --filter "label=$4" --filter "name=^/$3$")"; '
                '[ -n "$ids" ] && "$1" --context "$2" rm -f $ids')


def connector_items() -> tuple[list[Item], list[Item]]:
    """The Twingate connector `voice-connector` started for phone access: a Docker container that Docker starts again
    after every restart until it is removed (--restart=unless-stopped), and its image. Its name is in the state folder,
    so it is removed before the folder goes. Docker is asked only when that name is there, in the context
    voice-connector saved beside it (else the current one, said), as a Mac may have several (Docker Desktop, Colima);
    the container is removed only if it carries CONNECTOR_LABEL. One without it (started before the label) is probably
    Pointe's: a step by hand."""
    try:
        name = (state() / "twingate-connector.name").read_text().strip()
    except OSError:
        return [], []
    if not re.fullmatch(r"[\w.-]+", name):
        return [], []
    try:
        context, current = (state() / "twingate-connector.context").read_text().strip(), ""
    except OSError:  # started by a voice-connector that did not save it: the current one, said
        shown = _docker("context", "show")
        context = shown.stdout.strip() if shown is not None and shown.returncode == 0 else ""
        current = ", the current one (voice-connector did not save the context it was started in)"
    if not re.fullmatch(r"[\w.+-]+", context):
        context = ""
    key, value = CONNECTOR_LABEL.split("=", 1)
    got = _docker("--context", context, "container", "inspect", "--format",
                  f'{{{{index .Config.Labels "{key}"}}}} {{{{.Config.Image}}}}', name) if context else None
    what = (f"The Docker container {name} in the Docker context {context}{current} (the Twingate connector voice-connector "
            f"started; Docker starts it again until it is removed)")
    if got is None or (got.returncode and "no such" not in (got.stderr + got.stdout).lower()):
        return [Item(f"The Docker container {name} (the Twingate connector voice-connector started)",
                     by_hand=f"Docker did not answer here: when it runs, docker rm -f {name}")], []
    docker = shutil.which("docker") or "docker"
    own = []
    if got.returncode == 0:
        label, _, image = got.stdout.rstrip("\n").partition(" ")
        if label == value:
            own = [Item(what, command=("/bin/sh", "-c", _RM_LABELLED, "sh", docker, context, name, CONNECTOR_LABEL))]
        elif image == CONNECTOR_IMAGE:
            own = [Item(f"{what}. It has no label of Pointe's, so it is probably Pointe's",
                        by_hand=f"docker --context {context} rm -f {name}")]
    found = _docker("--context", context, "image", "inspect", "--format", "{{.Id}}", CONNECTOR_IMAGE)
    shared = [Item(f"The Docker image {CONNECTOR_IMAGE} in the Docker context {context} (pulled for the connector; another "
                   f"container may use it)", command=(docker, "--context", context, "rmi", CONNECTOR_IMAGE))
              ] if found is not None and found.returncode == 0 else []
    return own, shared


def plan(keys: bool = True) -> dict[str, list[Item]]:
    """What Pointe placed outside its folder, as `pointe uninstall` removes it: Pointe's own (with its folder and the
    plugin), its keys, what another tool may share, and what is kept (uv). keys=False never asks the Keychain."""
    in_keychain = _in_keychain if keys else (lambda name: False)
    own: list[Item] = service_items()  # first: its stop runs the pointe command below
    link = Path(os.environ.get("POINTE_LINK_DIR") or home() / ".local" / "bin") / "pointe"  # bin/link-pointe's DIR
    if LINK_MARK in _read(link):
        own.append(Item(f"{link} (the pointe command)", path=link))
    container, image = connector_items()
    own += container  # before the folder that names it
    own += node_service_items()  # stopped before the folders it runs from
    if state().is_symlink():  # a dotfiles setup: the link goes; the folder it points to is never deleted from here
        target = Path(os.path.realpath(state()))
        own.append(Item(f"{state()} (a link to {target})", path=state()))
        if target.exists():
            own.append(Item(f"{target} ({_size(target)}: Pointe's settings, call journal, each call's text record, phone pairings, voiceprint, logs, "
                            f"what the alert sinks sent, "
                            f"reached through the link)", by_hand=f"pointe uninstall removes the link only: rm -r {target}"))
    elif state().exists():
        own.append(Item(f"{state()} ({_size(state())}: settings, call journal, each call's text record, phone pairings, voiceprint, logs, "
                        f"what the alert sinks sent)",
                        path=state()))
    apps = [a for a in (home() / "Applications" / "Pointe.app", system_apps() / "Pointe.app" if system_apps() else None)
            if a is not None and _ours(a)]  # another app may have the same name
    own += login_items(apps)  # while the app that can unregister them is there
    for app in apps:
        own.append(Item(f"{app} (the Mac app{', from Pointe.dmg' if app.parent != home() / 'Applications' else ''})", path=app))
    prefs = home() / "Library" / "Preferences" / f"{MAC_APP_ID}.plist"
    if prefs.exists() and shutil.which("defaults"):  # through defaults: macOS caches a domain, and a deleted file comes back
        own.append(Item(f"{prefs} (the Mac app's settings)", path=prefs,
                        command=(shutil.which("defaults"), "delete", MAC_APP_ID)))
    for folder in MAC_APP_FOLDERS:
        path = home() / "Library" / folder.format(id=MAC_APP_ID)
        if path.exists():
            own.append(Item(f"{path} ({_size(path)}: made by macOS for the Mac app)", path=path))
    opencode = home() / ".config" / "opencode" / "plugins" / "pointe-voice.ts"
    if opencode.exists():
        own.append(Item(f"{opencode} (/voice in OpenCode)", path=opencode))
    for rc, what in _rc_files():
        said = ", ".join(what[:-1]) + " and " + what[-1] if len(what) > 1 else what[0]
        own.append(Item(f"{said[:1].upper()}{said[1:]} in {rc}", rc=rc))
    own += mcp_entries()
    own += _plugin_items()  # before ~/.pointe: Claude Code reads the plugin through its .claude-marketplace link
    if pointe_home().is_symlink():  # as the state folder: the link goes, what it points at is said
        target = pointe_home().resolve()
        own.append(Item(f"{pointe_home()} (the standalone install, a link to {target}: pointe uninstall removes the link "
                        f"only; {target} is kept (rm -r {target}))", path=pointe_home(), last=True))
    elif pointe_home().exists():
        own.append(Item(f"{pointe_home()} ({_size(pointe_home())}: the standalone install: each version, its Python in "
                        f".venvs/<version>, and .claude-marketplace, the link Claude Code reads the plugin through)",
                        path=pointe_home(), last=True))
    keys, other_keys = key_items(in_keychain) if keys else ([], [])
    keys += key_file_items()
    shared = [Item(f"Keychain item {v}-api-key (the name pre-release builds of Pointe used; another tool may use the same name)",
                   keychain=f"{v}-api-key") for v in KEY_VENDORS
              if sys.platform == "darwin" and in_keychain(f"{v}-api-key")]  # no pre-release build ran on Linux
    shared += other_keys + image
    kokoro = home() / ".cache" / "pipecat" / "kokoro-onnx"
    if kokoro.exists():
        shared.append(Item(f"{kokoro} ({_size(kokoro)}: the local voice, in Pipecat's own folder; another Pipecat app may "
                           f"use it)", path=kokoro))
    chosen = chosen_models()
    found = False
    for repo in dict.fromkeys(_hf_models() + chosen):
        name = f"models--{repo.replace('/', '--')}"
        folder, locks = hf_hub() / name, hf_hub() / ".locks" / name
        if folder.exists():
            found = True
            how = "chosen with pointe local --model" if repo not in _hf_models() else "Pointe downloaded"
            shared.append(Item(f"{folder} ({_size(folder)}: a model {how}; another app may use it)", path=folder))
        if locks.exists():
            shared.append(Item(f"{locks} (huggingface_hub's lock files for that model's download)", path=locks))
    xet = hf_xet()
    if found and xet.exists():
        shared.append(Item(f"{xet} ({_size(xet)}: hf-xet's cache of downloaded pieces, for every Hugging Face download "
                           f"on this computer, Pointe's among them)", path=xet))
    shared += profiles()
    return {"own": own, "keys": keys, "shared": shared, "kept": kept()}


def _hf_home() -> Path:
    """huggingface_hub's constants.HF_HOME: $HF_HOME, else $XDG_CACHE_HOME/huggingface, else ~/.cache/huggingface."""
    return Path(os.environ.get("HF_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or home() / ".cache") / "huggingface")


def hf_hub() -> Path:
    return Path(os.environ.get("HF_HUB_CACHE") or _hf_home() / "hub")


def hf_xet() -> Path:
    """huggingface_hub's constants.HF_XET_CACHE: where hf-xet keeps the pieces of what it downloaded."""
    return Path(os.environ.get("HF_XET_CACHE") or _hf_home() / "xet")


def chosen_models() -> list[str]:
    """Text models `pointe local --model` set in config.json (local.write_config): "local:<repo>" per role."""
    try:
        config = json.loads((state() / "config.json").read_text())
    except (OSError, ValueError):
        return []
    roles = [config.get(role) for role in ("brain", "reader", "checker")] if isinstance(config, dict) else []
    return list(dict.fromkeys(r.split(":", 1)[1] for r in roles if isinstance(r, str) and r.startswith("local:") and "/" in r))


APP_ID_BASE = "io.ballerine.pointe"  # apps.BASE_ID: every bundle ID of Pointe's apps starts with it


def profiles() -> list[Item]:
    """Provisioning profiles Xcode made for Pointe's apps when pointe apps signed one for your team
    (-allowProvisioningUpdates): Xcode's files, found by the bundle ID inside them."""
    items = []
    for folder in (home() / "Library/Developer/Xcode/UserData/Provisioning Profiles", home() / "Library/MobileDevice/Provisioning Profiles"):
        for path in sorted(folder.glob("*.*provision*")) if folder.is_dir() else []:
            try:
                if f".{APP_ID_BASE}".encode() in path.read_bytes():
                    items.append(Item(f"{path} (a provisioning profile Xcode made for Pointe's app, for pointe apps)", path=path))
            except OSError:
                continue
    return items


UV_LINES = ('. "$HOME/.local/bin/env"', 'source "$HOME/.local/bin/env.fish"')  # what uv's installer adds to a startup file


def uv_lines() -> tuple[str, ...]:
    """What uv adds to a startup file to put ~/.local/bin on the PATH: its installer's lines, and `uv tool
    update-shell`'s, which name the folder in full (bin/install-uv runs it when a new terminal lacks the folder)."""
    folder = home() / ".local" / "bin"
    return (*UV_LINES, f'export PATH="{folder}:$PATH"', f'fish_add_path "{folder}"')


def kept() -> list[Item]:
    """uv, which Pointe installs when it is missing (bin/install-uv) and every other uv project shares: listed, never
    removed. uv also puts ~/.local/bin on the PATH: its installer with ~/.local/bin/env (and env.fish), sourced from a
    line in each shell startup file it found or made (uv 0.12.21's install.sh: .profile, .bashrc, .bash_profile,
    .bash_login, .zshrc or .zshenv under $ZDOTDIR, and fish's conf.d/uv.env.fish), and `uv tool update-shell`, which
    bin/install-uv runs when a new terminal lacks the folder (.zshenv; .bashrc and .bash_profile; fish's config.fish).
    Those lines serve whatever lives in ~/.local/bin, claude among others, so they stay too."""
    items = []
    for name in ("uv", "uvx"):
        path = home() / ".local" / "bin" / name
        if path.exists():
            items.append(Item(f"{path} (uv; Pointe installs it only when it is missing)", path=path))
    for env in (home() / ".local" / "bin" / "env", home() / ".local" / "bin" / "env.fish"):
        if ".local/bin" in _read(env):
            items.append(Item(f"{env} (uv's installer wrote it: it puts ~/.local/bin on the PATH)", path=env))
    zdot = Path(os.environ.get("ZDOTDIR") or home())
    startup = [home() / name for name in (".profile", ".bashrc", ".bash_profile", ".bash_login")]
    startup += [zdot / ".zshrc", zdot / ".zshenv", home() / ".config" / "fish" / "conf.d" / "uv.env.fish",
                home() / ".config" / "fish" / "config.fish"]
    for rc in dict.fromkeys(startup):
        line = next((line for line in uv_lines() if line in _read(rc)), None)
        if line:
            items.append(Item(f"The line {line} in {rc} (uv's: it puts ~/.local/bin, where uv, pointe and other "
                              f"tools are, on the PATH)", rc=rc))
    for path, what in ((home() / ".local" / "share" / "uv", "the Pythons uv installed"),
                       (Path(os.environ.get("UV_CACHE_DIR") or home() / ".cache" / "uv"), "uv's download cache, Pointe's packages among others")):
        if path.exists():
            items.append(Item(f"{path} ({what})", path=path))
    return items


# ---------- hooks ----------

WHEN = {"PermissionRequest": "each permission prompt", "PreToolUse": "each tool call, before it runs",
        "PostToolUse": "each tool call, after it runs", "SessionStart": "each session start, resume, /clear, compaction"}
DOES = {  # each script's own header says the same (bin/)
    "bin/voice-permission-hook": "holds the prompt for a spoken answer when Pointe runs and this session joined it; "
                                 "else exits at once and the prompt stays in the terminal",
    "bin/voice-stop-hook": "ends the turn when you said stop to the voice; else one file check and exit",
    "bin/voice-first-run": "suggests /pointe:setup until setup has run once; else one file check and exit",
    "bin/voice-auto-join": "joins the session to a running Pointe (Join every Claude Code session); never starts it",
}


def hook_script(command: str) -> str:
    """The script a hook's command runs, as bin/<name>; the command itself when it runs no script of Pointe's. The stop
    hook's command first checks in the shell Claude Code starts whether a stop waits (docs/security/footprint.md)."""
    found = re.search(r'"?\$\{CLAUDE_PLUGIN_ROOT\}"?/(bin/[\w.-]+)', command)
    return found.group(1) if found else command


def hook_lines(path: Path | None) -> list[str]:
    if path is None:
        return ["  None: the Claude Code plugin is not installed. Only the plugin adds hooks."]
    try:
        events = json.loads(path.read_text())["hooks"]
    except (OSError, ValueError, KeyError):
        return [f"  {path} cannot be read."]
    rows = []
    for event, groups in events.items():
        for group in groups:
            when = WHEN.get(event, event) if not group.get("matcher") else f"{event} matching {group['matcher']}"
            for hook in group["hooks"]:
                script = hook_script(hook.get("command", ""))
                rows.append(f"  {event:18} {script:28} on {when}; timeout {hook.get('timeout', 60)} s")
                if script in DOES:
                    rows.append(f"  {'':18} {DOES[script]}")
    return rows


# ---------- hosts: recorded inside the daemon (or the node), read here ----------

def record_hosts(folder: Path | None = None, every: float = 2.0, who: str = "daemon") -> None:
    """From now on, every address this process connects to or sends a datagram to, with every name it was looked up
    by, written to <state>/hosts.json now, every `every` seconds while something changed, and at exit. A Python audit
    hook sees each socket.connect and socket.sendto, whatever library makes it; the names come from socket.getaddrinfo,
    wrapped to remember its answers. Called once, by the daemon or the node, once its port is bound: a start that fails
    to bind leaves the last run's record alone."""
    folder = folder or state()
    path, lock, names = folder / HOSTS_FILE, threading.Lock(), {}
    record = {"pid": os.getpid(), "who": who, "started": time.time(), "updated": time.time(), "addresses": {}}
    dirty = threading.Event()
    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        got = real_getaddrinfo(host, *args, **kwargs)
        if isinstance(host, (bytes, bytearray)):
            host = host.decode("ascii", "replace")
        if isinstance(host, str) and not _is_address(host):
            for *_, sockaddr in got:
                known = names.setdefault(sockaddr[0], [])
                if _norm(host) not in known and (len(known) < 16 or run_by_ballerine(host)):  # Ballerine's: past the cap too
                    known.append(_norm(host))
        return got

    def hook(event, args):
        if event != "socket.connect" and event != "socket.sendto":
            return
        try:  # an exception here would fail the connection itself
            address = args[1] if len(args) > 1 else None
            if not isinstance(address, tuple) or len(address) < 2:
                return  # a Unix socket: a file, not a host
            ip, port = str(address[0]), address[1]
            with lock:
                seen = record["addresses"].setdefault(ip, {"names": [], "ports": [], "first": time.time(), "count": 0})
                seen["count"] += 1
                seen["last"] = time.time()
                seen["names"] += [n for n in names.get(ip, ()) if n not in seen["names"]]
                if port not in seen["ports"] and len(seen["ports"]) < 32:  # a call's audio reaches many ports of one host
                    seen["ports"].append(port)
            dirty.set()
        except Exception:
            pass

    def write():
        with lock:
            record["updated"] = time.time()
            text = json.dumps(record, indent=1)
        try:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(text)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except OSError:
            pass

    def flush():
        while True:
            dirty.wait()
            time.sleep(every)
            dirty.clear()
            write()

    folder.mkdir(parents=True, exist_ok=True)
    write()  # this run's record from here: the last run's is replaced
    socket.getaddrinfo = getaddrinfo
    sys.addaudithook(hook)
    atexit.register(write)  # what the last seconds reached
    threading.Thread(target=flush, name="footprint-hosts", daemon=True).start()


def _norm(name: str) -> str:
    """A host name as DNS compares it: no case, no root dot."""
    return name.strip().rstrip(".").lower()


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        return False


TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))  # Tailscale, Twingate


def where(address: str) -> str:
    """Where an address is, as far as the address itself says: this computer, a tailnet or VPN of yours, your own
    network, or the internet. A name says nothing of the kind: it is placed by the address it was reached at."""
    if not _is_address(address):
        return "this computer" if _norm(address) == "localhost" or _norm(address).endswith(".localhost") else "internet"
    ip = ipaddress.ip_address(address.split("%")[0])
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "this computer"
    if any(ip in net for net in TAILNET if net.version == ip.version):
        return "tailnet or VPN"  # a machine or a phone of yours, through Tailscale or Twingate
    if ip.is_private or ip.is_link_local:
        return "your network"  # a phone on the Wi-Fi
    return "internet"


def run_by_ballerine(host: str) -> bool:
    host = _norm(host)
    return any(host == d or host.endswith("." + d) for d in BALLERINE_DOMAINS)


def allowlisted(host: str) -> bool | None:
    """Whether docs/security/egress-allowlist.txt names the host; None when the file is not in this copy."""
    try:
        lines = (ROOT / "docs" / "security" / "egress-allowlist.txt").read_text().splitlines()
    except OSError:
        return None
    host = _norm(host)
    for line in lines:
        words = line.split()
        if not words or words[0].startswith("#") or words[0] == "link":
            continue
        pattern = _norm(words[0])
        if host == pattern or (pattern.startswith("*.") and host.endswith(pattern[1:])):
            return True
    return False


def read_hosts(folder: Path | None = None) -> dict | None:
    try:
        got = json.loads(((folder or state()) / HOSTS_FILE).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or not isinstance(got.get("addresses"), dict):
        return None
    got["running"] = _pointe_runs(got.get("pid"))
    return got


def _pointe_runs(pid) -> bool:
    """The process is Pointe's daemon or node: after a restart its old pid may be any other program's."""
    try:
        pid = int(pid or 0)
        if pid <= 0:
            return False
        os.kill(pid, 0)
        command = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return bool(re.search(r"pointe/(?:daemon|node)\.py", command))


def _who(record: dict) -> str:
    return "node" if record.get("who") == "node" else "daemon"


def host_lines(record: dict | None) -> list[str]:
    if record is None:
        return ["  No record: Pointe has not started since it began keeping one (pointe restart starts it)."]
    started = time.strftime("%Y-%m-%d %H:%M", time.localtime(record.get("started") or 0))
    lines = [f"  {'Since' if record['running'] else 'Pointe is not running. Its last run, from'} {started} "
             f"(the {_who(record)}, pid {record.get('pid')}):"]
    order = {"internet": 0, "tailnet or VPN": 1, "your network": 2, "this computer": 3}
    rows = sorted(record["addresses"].items(), key=lambda kv: (order[where(kv[0])], (kv[1].get("names") or [kv[0]])[0]))
    if not rows:
        lines.append("  none")
    for address, seen in rows:
        names = seen.get("names") or []
        ports = ",".join(str(p) for p in sorted(seen.get("ports") or [])[:4]) + ("..." if len(seen.get("ports") or []) > 4 else "")
        place = where(address)
        note = ""
        if place == "internet" and names and not any(allowlisted(n) for n in names) and allowlisted(names[0]) is not None:
            note = "  (not in docs/security/egress-allowlist.txt: an address you set, or a host to report)"
        count = seen.get("count", 0)
        label = f"{', '.join(names)} ({address})" if names else address
        lines.append(f"  {label:48} {place:14} port {ports:12} {count} time{'s' if count != 1 else ''}{note}")
    return lines + ["", f"  {ballerine_line(record)}"] + ([f"  {INSTALL_NOTE}"] if pointe_home().exists() else [])


INSTALL_NOTE = ("Not counted there: install.sh, which installed Pointe in ~/.pointe, was downloaded from eng.ballerine.com, "
                "which Ballerine runs (docs/install.md).")


def ballerine_line(record: dict) -> str:
    """"0 hosts run by Ballerine" only when it is true: no name of any address reached is under BALLERINE_DOMAINS, and
    no internet address was reached without a name, which would say nothing of who runs it."""
    public = {a: s.get("names") or [] for a, s in record["addresses"].items() if where(a) == "internet"}
    ours = sorted({n for names in public.values() for n in names if run_by_ballerine(n)})
    unnamed = [a for a, names in public.items() if not names]
    who = f"The {_who(record)} reached"
    if ours:
        return f"{who} {len(ours)} host{'s' if len(ours) != 1 else ''} run by Ballerine: {', '.join(ours)}."
    if unnamed:
        return (f"{who} {len(unnamed)} internet address{'es' if len(unnamed) != 1 else ''} with no name looked up: an "
                "address alone does not say who runs it, so this cannot say how many hosts Ballerine runs among them.")
    return f"{who} 0 hosts run by Ballerine (no host under {', '.join(BALLERINE_DOMAINS)})."


# ---------- alert sinks: from prefs.json, never a secret ----------

def sink_lines() -> list[str]:
    """The hosts the alert sinks (sinks.py) would contact now, each only while it is on. Read from prefs.json, which
    holds no secret; a webhook's URL is a Keychain item, so its host is not named here (the daemon's record above shows
    it once a message went)."""
    try:
        prefs = json.loads((state() / "prefs.json").read_text())
    except (OSError, ValueError):
        prefs = {}
    prefs = prefs if isinstance(prefs, dict) else {}
    lines = []
    if prefs.get("sinks.ntfy") and prefs.get("sinks.ntfy_topic"):
        server = str(prefs.get("sinks.ntfy_server") or NTFY_SERVER)
        host = re.sub(r"^[a-z]+://", "", server).split("/")[0].split("@")[-1] or server
        lines.append(f"  ntfy: on, posts to {host} (one message per item that needs you, while you are away)")
    # as sinks.targets(): Telegram and the webhook contact nothing without their secret (whether it is there; never read)
    if prefs.get("sinks.telegram") and prefs.get("sinks.telegram_chat"):
        lines.append(f"  Telegram: on, posts to {TELEGRAM_HOST} (your bot's chat)" if _in_keychain(SINK_ITEMS[1]) else
                     "  Telegram: on, but its bot token is not in the Keychain: it contacts nothing")
    if prefs.get("sinks.webhook"):
        lines.append("  Webhook: on, posts to the host of its URL, which is a secret in the Keychain and not read here"
                     if _in_keychain(SINK_ITEMS[2]) else "  Webhook: on, but its URL is not in the Keychain: it contacts nothing")
    return lines or ["  No alert sink is on: none contacts a host."]


# ---------- the report ----------

ELSEWHERE = (
    "Codex's shared app-server, if pointe setup codex started it: a process of Codex's, which other Codex sessions use; "
    "Pointe never stops it.",
    "On an iPhone: the Pointe app, and its pairing, which the iPhone keeps in its Keychain after the app is deleted "
    "(useless once this computer's state folder is gone). If you installed ~/.claude-voice/tls/pointe-ca.crt for remote "
    "access, its profile too: Settings, General, VPN & Device Management.",
    "In the iPhone Simulator, if pointe apps ios --sim installed the app there: remove it there, like any app.",
)


def _tilde(text: str) -> str:
    return text.replace(str(home()) + "/", "~/")


def _shown(item: Item) -> str:
    return _tilde(item.what) + (f"  [remove by hand: {item.by_hand}]" if item.by_hand else "")


def report(keys: bool = True) -> list[str]:
    """`pointe footprint`. keys=False leaves the Keychain unasked (pointe doctor lists the keys itself)."""
    groups = plan(keys)
    outside = [i for i in groups["own"] if i.shown and i.path != state()]
    link = f", a link to {os.path.realpath(state())}" if state().is_symlink() else ""
    out = [f"Pointe's own folder: {_tilde(str(state()) + '/')}{link}" + (f" ({_size(state())})" if state().exists() else " (not made yet)")]
    calls = sorted((state() / "calls").glob("*.jsonl")) if (state() / "calls").is_dir() else []
    if calls:  # session content, so said by name: callrecord.py
        out.append(f"  calls/: {len(calls)} call record{'s' if len(calls) != 1 else ''} ({_size(state() / 'calls')}): what "
                   f"you and Pointe said in each call, each send and each answer to a permission")
    if (state() / "memory.json").exists():  # your own words, so said by name: memory.py
        out.append("  memory.json, memory-history.jsonl: the lines you asked Pointe to remember, in your words, and what "
                   "changed in the last 30 days (pointe memory shows them)")
    out.append("")
    out.append(f"Outside it, {len(outside)} item{'s' if len(outside) != 1 else ''} (pointe uninstall removes these, after asking):")
    out += [f"  {_shown(i)}" for i in outside] or ["  none"]
    if keys:
        values = ("values never read here" if sys.platform == "darwin" else
                  "secret-tool hands over each value with its name: read into this process, not shown or kept")
        out += ["", f"Keys and credentials ({len(groups['keys'])}; pointe uninstall deletes them only on their own yes; "
                    f"{values}):"]
        out += [f"  {_shown(i)}" for i in groups["keys"]] or ["  none"]
    out += ["", "Shared with other tools (pointe uninstall asks separately, and keeps them unless you say yes):"]
    out += [f"  {_shown(i)}" for i in groups["shared"] if keys or not i.keychain] or ["  none"]
    out += ["", "Kept by pointe uninstall: uv, and the lines uv added to put ~/.local/bin on the PATH (its installer, or uv tool update-shell); other tools use them:"]
    out += [f"  {_shown(i)}" for i in groups["kept"]] or ["  none"]
    hooks = hooks_file()
    out += ["", f"Claude Code hooks{f' ({hook_count(hooks)}, from {_tilde(str(hooks))})' if hooks else ''}:"] + hook_lines(hooks)
    out += ["", "Hosts the daemon reached (recorded inside it, or inside the node on a machine that is one: every "
            "connection and datagram its Python code made):"]
    out += host_lines(read_hosts())
    out += ["", "Alert sinks (Settings, Alerts; inside the daemon, so what they reached is in the record above):"] + sink_lines()
    out += ["", "Not recorded here: the iPhone and Mac apps, the installers (uv, install.sh, pointe update), and the "
            "processes the daemon starts (the local text model's server; claude -p, for a side question; git). "
            "docs/security/egress-allowlist.txt lists every host any part can reach."]
    out += ["", "Elsewhere, and left by pointe uninstall (the steps are yours):"] + [f"  {line}" for line in ELSEWHERE]
    from pointe import skew  # standard library only too

    out += ["", f"This copy: Pointe {skew.version()}{skew.build()}, in {ROOT}"]  # the build: a release and main share a version
    return out


def summary() -> list[str]:
    """`pointe doctor`'s part: the same list outside the folder, then the hooks and the hosts in one line each. The
    Keychain is not asked here: doctor lists the keys itself."""
    lines = report(keys=False)
    outside = lines[lines.index(next(line for line in lines if line.startswith("Outside it"))):]
    outside = outside[:outside.index("")]
    outside[0] = outside[0].replace("Outside it", f"Outside {_tilde(str(state()) + '/')}", 1)
    hooks = hooks_file()
    record = read_hosts()
    hosts = f"{len(record['addresses'])} addresses. {ballerine_line(record)}" if record else host_lines(None)[0].strip()
    return ([f"  {line}" for line in outside] +
            [f"  Claude Code hooks: {hook_count(hooks) if hooks else 'none (the plugin is not installed)'}.",
             f"  Hosts: {hosts}",
             "  The whole list, with each hook and host: pointe footprint"])


def main(argv: list[str]) -> int:
    if argv:
        print("usage: pointe footprint")
        return 2
    print("\n".join(report()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
