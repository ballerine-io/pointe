"""pointe uninstall: remove what installing and using Pointe added to this Mac, after showing the list and asking.

    pointe uninstall                  show what is there, ask, remove
    pointe uninstall --dry-run        show it only
    pointe uninstall --yes            remove Pointe's own files, the plugin and the standalone install without asking
    pointe uninstall --delete-keys    also Pointe's keys and credentials in the Keychain (never without this or a yes to its own question)

Three groups, each with its own question: Pointe's own files, the plugin and the standalone install (~/.pointe); Pointe's keys and credentials in the Keychain (on Linux the login keyring, and the key file `pointe key --file` wrote); and things
another tool may share (the Keychain items under the plain names pre-release builds of Pointe used, and the model downloads in the
shared Hugging Face cache). uv stays: other tools use it. Standard library only, so it runs whatever state the plugin's
Python is in. The list is footprint.plan(): `pointe footprint` shows the same one, and docs/install.md, "What this does to
your Mac", says it in words.
"""
from __future__ import annotations  # macOS's own python3 (3.9) runs this: `bin/pointe uninstall` needs no uv

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the checkout
sys.path.insert(0, str(ROOT))  # run with python -I
from pointe import shell_alias  # noqa: E402  (standard library only too)
from pointe import footprint  # noqa: E402  (the list: what `pointe footprint` shows is what this removes)
from pointe.footprint import (KEY_VENDORS, LINK_MARK, MAC_APP_ID, RC_MARK, SINK_ITEMS, Item, _claude, _hf_models, _in_keychain, home,  # noqa: E402,F401
                       pointe_home, state, system_apps)


def _store() -> str:
    return "Keychain" if sys.platform == "darwin" else "login keyring and the key file"


def _without_alias(text: str) -> str:
    """The file without the two lines `pointe setup codex` added: the mark and the alias under it."""
    lines, out, skip = text.splitlines(keepends=True), [], False
    for line in lines:
        if line.startswith(RC_MARK):
            skip = True
            if out and out[-1].strip() == "":
                out.pop()  # the blank line written before the mark
            continue
        if skip and line.startswith("alias codex="):
            skip = False
            continue
        skip = False
        out.append(line)
    return "".join(out)


def plugin_left() -> bool:
    """The plugin is installed and no claude CLI can remove it here."""
    return _claude() is None and ((home() / ".claude" / "plugins" / "cache" / "pointe").exists()
                                  or "/.claude/plugins/" in str(ROOT))


PLUGIN_BY_HAND = ("The Claude Code plugin is still installed, with its five hooks and its Python: no claude command was "
                  "found. In Claude Code, run /plugin uninstall pointe@pointe, then /plugin marketplace remove pointe.")


LOGIN_ITEMS_NOTE = ("If Pointe is still listed in System Settings, General, Login Items & Extensions, remove it there: Apple "
                    "does not document whether macOS drops the login items of an app that is deleted.")


def key_window_item() -> Item | None:
    """A `pointe key` window still waiting for a key (the page's Add a voice opens one on a Mac): closed first, or its
    dialog and process outlive the install it ran from."""
    try:
        pid = int((footprint.state() / footprint.KEY_WINDOW).read_text().strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return None
    return Item("Close the key window that is still open (pointe key)",
                command=(sys.executable, "-I", "-c", "import os, signal, sys; os.kill(int(sys.argv[1]), signal.SIGTERM)", str(pid)))


def node_leave_item() -> Item | None:
    """A node paired with a hub tells the hub it leaves, while the node still runs to say it: uninstalled without
    that, the hub lists this machine for ever."""
    try:
        hub = json.loads((footprint.state() / "node.json").read_text())["hub"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return Item(f"Leave the hub {hub}, so it stops listing this machine (pointe node leave)", tell=True,
                command=(str(ROOT / "bin" / "pointe"), "node", "leave"))


STOP_WHAT = "Stop Pointe (the voice daemon and, in fully local mode, its text model)"


def plan() -> dict[str, list[Item]]:
    """footprint.plan(), with Pointe stopped first (a node leaves its hub before that). What only a person can remove
    (the plugin, with no claude command) is said once, in PLUGIN_BY_HAND; uv is listed as kept, never removed."""
    groups = footprint.plan()
    stop = Item(STOP_WHAT, command=(str(ROOT / "bin" / "voice-daemon"), "stop"))
    own = [i for i in groups["own"] if (i.path or i.command or i.rc) and not i.by_hand]
    by_hand = [i for i in groups["own"] + groups["shared"] if i.by_hand and i.by_hand != footprint.PLUGIN_STEP]  # the plugin's: PLUGIN_BY_HAND
    shared = [i for i in groups["shared"] if not i.by_hand]
    first = [i for i in (key_window_item(), node_leave_item()) if i]
    return {"own": first + [stop] + own, "keys": groups["keys"], "shared": shared, "by_hand": by_hand}


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


SEC_NOT_FOUND = 44  # errSecItemNotFound: `security delete-generic-password`'s exit when there is no such item


def remove(item: Item) -> str:
    try:
        if item.command:
            env = dict(os.environ)
            for name, value in item.env:
                env.pop(name, None) if value is None else env.__setitem__(name, value)
            got = subprocess.run(list(item.command), capture_output=True, text=True, timeout=item.timeout, env=env)
            if got.returncode != 0:
                return f"failed: {(got.stderr or got.stdout).strip()[:200]}"
            said = got.stdout.strip().splitlines()[-1:] if item.tell else []
            return f"done: {said[0][:300]}" if said else "done"
        if item.rc:
            text = _without_alias(item.rc.read_text())
            shell_alias._write(item.rc, shell_alias.without_block(text) if shell_alias.installed(text) else text)
            return "done"
        if item.keychain:
            command = (["security", "delete-generic-password", "-s", item.keychain] + (["-a", item.account] if item.account else [])
                       if sys.platform == "darwin" else ["secret-tool", "clear", "service", item.keychain])
            got = subprocess.run(command, capture_output=True, text=True, timeout=item.timeout)  # a password dialog may wait
            if got.returncode == 0:
                return "done"
            if sys.platform == "darwin" and got.returncode == SEC_NOT_FOUND:
                return "not found"
            return f"failed: {(got.stderr or got.stdout).strip()[:200] or f'exit {got.returncode}'}"
        if not item.path.exists() and not item.path.is_symlink():
            return "done"  # gone already: claude plugin uninstall deletes the folders it owns
        if item.path.is_dir() and not item.path.is_symlink():
            shutil.rmtree(item.path)
        else:
            item.path.unlink()
        return "done"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"failed: {type(e).__name__}"


def main(argv: list[str]) -> int:
    known = {"--dry-run", "--yes", "--delete-keys"}
    if not set(argv) <= known:
        print("usage: pointe uninstall [--dry-run] [--yes] [--delete-keys]")
        return 2
    groups = plan()
    titles = {"own": "Pointe's own files, the plugin and the standalone install", "keys": f"Pointe's keys and credentials in the {_store()}",
              "shared": "Things another tool may share (asked separately; kept unless you say yes)",
              "by_hand": "Nothing here can remove these: how to do it yourself"}
    print(f"Pointe added these to this {'Mac' if sys.platform == 'darwin' else 'computer'}:\n")
    for name, items in groups.items():
        if items:
            print(f"{titles[name]}:")
            print("\n".join(f"  - {i.what}" + (f": {i.by_hand}" if i.by_hand else "") for i in items) + "\n")
    if plugin_left():
        print(f"{PLUGIN_BY_HAND}\n")
    print("Kept: uv, which other tools use (remove it with: uv cache clean, then rm -r ~/.local/bin/uv ~/.local/bin/uvx "
          "~/.local/share/uv), and the lines uv added to put ~/.local/bin on the PATH (its installer, or uv tool update-shell; pointe footprint lists "
          "them).\n")
    if "--dry-run" in argv:
        print("Dry run: nothing removed.")
        return 0
    interactive = sys.stdin.isatty()
    if not interactive and "--yes" not in argv:
        print("Nothing removed: run pointe uninstall in a terminal to answer, or pass --yes.")
        return 1
    own = bool(groups["own"]) and ("--yes" in argv or _ask("Remove Pointe's own files, the plugin and the standalone install?"))
    keys = bool(groups["keys"]) and ("--delete-keys" in argv or (interactive and _ask(f"Delete Pointe's keys and credentials from the {_store()}?")))
    shared = bool(groups["shared"]) and interactive and _ask("Also remove the shared items listed above?")
    # Pointe stopped first (what goes before the stop with it); then the keys, while the state folder still names its
    # agents; then the rest
    cut = next((n + 1 for n, i in enumerate(groups["own"]) if i.what == STOP_WHAT), 1)
    chosen = (groups["own"][:cut] if own else []) + (groups["keys"] if keys else []) + (groups["own"][cut:] if own else [])
    chosen += groups["shared"] if shared else []
    if not chosen:
        print("Nothing removed.")
        return 0
    # last: the plugin and the standalone install hold the code running this
    plugin = [i for i in chosen if i.last]
    failed, running = 0, False
    for item in [i for i in chosen if i not in plugin] + plugin:
        if running and item.path == pointe_home():  # its Python in .venvs is what a running Pointe runs on
            failed += 1
            print(f"  {'kept':9} {item.what}: Pointe still runs from it (it did not stop). After pointe stop, run pointe "
                  f"uninstall again")
            continue
        result = remove(item)
        failed += result.startswith("failed")
        running = running or (item.what == STOP_WHAT and result.startswith("failed"))
        shown, said = ("done", result[6:]) if result.startswith("done: ") else (result, "")
        print(f"  {shown:9} {item.what}" + (f": {said}" if said else ""))
    if sys.platform == "darwin" and any(i.path and i.path.name == "Pointe.app" for i in chosen):
        print(f"\n{LOGIN_ITEMS_NOTE}")
    if failed:
        print("\nSome items were not removed: see above.")
    elif plugin_left():
        print(f"\nRemoved what you chose. {PLUGIN_BY_HAND}")
    elif groups["by_hand"]:
        print("\nRemoved what you chose. What nothing here can remove is listed above, with how to do it.")
    elif groups["own"] and not set(map(id, groups["own"])) <= set(map(id, chosen)):
        print("\nRemoved what you chose. Pointe itself is still installed: pointe uninstall again removes it.")
    else:
        print("\nPointe is removed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
