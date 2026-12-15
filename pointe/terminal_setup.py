"""pointe setup, in a terminal: the same one-question flow as /pointe:setup in Claude Code, for someone who installed
Pointe without it (install.sh), then Codex and OpenCode.

    pointe setup [--no-open]     this Mac, one question (Start with Free start?), your key, your first call; then Codex
                                 and OpenCode, if this Mac has them, and the cc shortcut for Claude Code (asked)
    pointe setup --yes           the same at a terminal, each question taking the answer in capitals ([Y/n] yes, [y/N]
                                 no), except that nothing is added to a shell's startup file. The key step still opens
                                 its window, or asks in the terminal on Linux
    pointe setup codex           Codex's shared app-server, the `codex` alias (asked; the exact line is shown first)
    pointe setup opencode        /voice in OpenCode (pointe join opencode --install-command)

--no-open runs no window and no browser: it prints the commands that would open them (tests use it). Keys go only
through the Mac window `pointe key` opens, never through this terminal.

Exit code: 0 when every step ran, even if nobody was heard on the first call (the last lines then say "Installed. First
call not checked yet."), and when --no-open left a key to save; 1 when a step did not finish, and the line above it
says which.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the checkout
sys.path.insert(0, str(ROOT))  # run with python -I
from pointe import childenv  # noqa: E402
from pointe import setups  # noqa: E402
from pointe import shell_alias  # noqa: E402

BIN = ROOT / "bin"
RC_MARK = "# Pointe: codex runs on Codex's shared app-server, so pointe join codex reaches it (pointe uninstall removes this)"
# Codex's subcommands that refuse --remote ("only supported for interactive TUI commands", codex-rs/cli main.rs at
# rust-v0.160.0) run as typed. The TUI, with or without a prompt, and resume, fork, agents, archive, unarchive, queue
# and delete go to the shared app-server. Still an alias (a function defined and run in one line): pointe uninstall
# removes the `alias codex=` line under RC_MARK.
CODEX_PLAIN = ("exec", "e", "review", "login", "logout", "mcp", "plugin", "app-server", "remote-control", "app",
               "completion", "update", "doctor", "sandbox", "debug", "execpolicy", "apply", "a", "migrate-rollouts",
               "cloud", "cloud-tasks", "responses-api-proxy", "stdio-to-uds", "exec-server", "features", "tcp-tunnel",
               "help")
CODEX_ALIAS = ("alias codex='_pointe_codex() { case \"${1-}\" in " + "|".join(CODEX_PLAIN) + ") command codex \"$@\" ;; "
               "*) command codex app-server daemon start >/dev/null 2>&1; command codex --remote unix:// -C \"$PWD\" "
               "\"$@\" ;; esac; }; _pointe_codex'")
FREE_START = ("Pointe needs its own model key: your coding agent's subscription cannot be used by other apps. The quickest "
              "start is Free start: one Google key, no card, $0 until the free quota ends. Google may review what you "
              "send on the free tier, so try it on work that is not confidential.")


def here() -> str:
    return "Mac" if platform.system() == "Darwin" else "machine"


def say(text: str = "") -> None:
    print(text, flush=True)


YES = False  # --yes: each question takes its default (no to a startup-file edit), said beside it


def ask(question: str, default: bool = False, startup_file: bool = False) -> bool:
    """startup_file: a yes edits a shell's startup file, which --yes never does unasked."""
    if YES:
        said = "no (--yes leaves your shell's startup file alone)" if startup_file else "yes (--yes)" if default else "no (--yes)"
        say(f"{question} {'[Y/n]' if default else '[y/N]'} {said}")
        return default and not startup_file
    try:
        answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except EOFError:
        return default
    return default if not answer else answer in ("y", "yes")


def run(*args: str) -> int:
    return subprocess.run([str(BIN / args[0]), *args[1:]]).returncode


def state() -> Path:
    return Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")


def missing(s: setups.Setup) -> list[str]:
    return setups._missing_keys(s)


def chrome() -> bool:
    """A browser the page opens in: Chrome or Chromium, or a default browser that is another Chromium browser (Brave,
    Edge, Arc). bin/voice-open's own check, so setup never refuses a browser the opener uses, nor accepts one it skips."""
    try:
        return subprocess.run([str(BIN / "voice-open"), "--browser"], capture_output=True, text=True, timeout=30,
                              env=childenv.child_env()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def desktop() -> bool:
    """A screen to open the page on: always on a Mac; on Linux only in a desktop session (not over SSH)."""
    return platform.system() == "Darwin" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def pick_setup() -> setups.Setup | None:
    """Step 2: the setup in use when its keys are there, else one the saved keys fill, else the one question."""
    try:
        current = setups.chosen(json.loads((state() / "config.json").read_text()))
    except (OSError, ValueError):
        current = None
    if current and (current.local or not missing(current)):
        say(f"Using your {current.name} setup.")
        return current
    filled = [s for s in setups.SETUPS if s.keys and not s.local and not missing(s)]
    if filled:
        s = max(filled, key=lambda s: len(s.keys))
        names = " and ".join(setups.NAMES[k] for k in s.keys)
        say(f"Your {names} {'keys fill' if len(s.keys) > 1 else 'key fills'} the {s.name} setup. Using it.")
        return s
    say(FREE_START)
    if ask("Start with Free start?", default=True):
        return setups.BY_ID[setups.DEFAULT]
    say(f"\n{setups.text_table()}\n\n{setups.BUSY_HOUR}\n")
    while True:
        try:
            choice = input(f"Which setup? ({', '.join(setups.BY_ID)}, or Enter to stop) ").strip()
        except EOFError:
            choice = ""
        if not choice:
            return None
        if choice in setups.BY_ID:
            return setups.BY_ID[choice]


def first_setup(no_open: bool) -> int:
    mac = platform.system() == "Darwin"
    say(f"Step 1 of 4: this {'Mac' if mac else 'machine'}.")
    if mac and not chrome():
        say("Pointe's page needs Google Chrome, or another Chromium browser (Brave, Edge, Arc) as the default browser. "
            "Install Chrome from google.com/chrome, then run pointe setup again.")
        return 1
    if mac:
        say("ok       macOS, a Chromium browser for the page")
    elif chrome() and desktop():
        say("ok       Linux, Chrome (a hub: docs/linux.md)")
    else:
        say("ok       Linux (a hub: docs/linux.md). No Chrome or no desktop here: you will talk from your phone or "
            "another machine's Chrome (pointe pair tailscale, wifi or host <name>, then pointe pair link).")

    say("\nStep 2 of 4: your setup.")
    chosen = pick_setup()
    if chosen is None:
        say("Nothing chosen. pointe setup asks again.")
        return 1
    if chosen.local:  # the two local setups download their models through `pointe local`
        if run("pointe", "setup", chosen.id):
            return 1
    else:
        setups.choose(chosen.id)
        say(f"Setup: {chosen.name}.")

    say("\nStep 3 of 4: your key.")
    voiceless = (state() / "no-voice").exists()  # Pointe runs without a voice: the key saved below needs a fresh start
    for vendor in missing(chosen):
        name = setups.NAMES[vendor]
        if no_open:
            say(f"Save the {name} key: pointe key {vendor} (opens its page and a Mac window; the key goes to your Keychain)."
                if mac else f"Save the {name} key: pointe key {vendor} (asks with hidden typing; the key goes to your "
                "login keyring).")
            continue
        if mac:
            say(f"Opening {name}'s key page in your browser, and a small Mac window. Create a key there, copy it, paste "
                "it in the window and press Save. It goes straight into your Mac's Keychain, never into a file or this "
                "terminal.")
        else:
            say(f"Create a {name} key on its page, then paste it below (the typing is hidden). It goes to your login "
                "keyring through secret-tool, never into a file.")
        run("pointe", "key", vendor, "--no-restart")
        if vendor in missing(chosen):
            say(f"No {name} key was saved. pointe key {vendor} opens the window again; then pointe setup.")
            return 1
    if missing(chosen):  # --no-open: the windows were not opened, so there is no call to start yet
        say("Then run pointe setup again: it starts your first call.")
        return 0
    say("ok       keys saved" if chosen.keys else "ok       no key needed")
    if chosen.id == "free":
        say("On the free tier: when replies start to fail, the free quota is used up. Turn on billing for the same key.")

    say("\nStep 4 of 4: your first call.")
    say("Starting Pointe (the first start takes up to a minute)...")
    if voiceless:  # `ensure` leaves a running Pointe as it is, and this one started before its key
        run("voice-daemon", "stop")
    if run("voice-daemon", "ensure"):
        say("Pointe did not start: pointe doctor says why.")
        return 1
    heard = False
    if no_open:
        say("The page: pointe open. Then press Connect and say hello.")
    elif not desktop():
        say("No desktop here to open the page on. Talk from your phone or another machine: make this machine reachable "
            "(pointe pair tailscale, pointe pair wifi, or pointe pair host <name>), then pointe pair link prints the "
            "address to open there once. docs/linux.md says more.")
    else:
        if run("voice-open"):  # it said why; an address with the page key typed in would stay in the browser's history
            say("The page did not open by itself: the line above says why. Once that is fixed, pointe open opens it.")
        say("Put on headphones, allow the microphone, press Connect, and say hello.")
        heard = not run("claude-voice-attach", "heard", "180")  # 0 only when Pointe answered the first words just now
    if heard:
        state().mkdir(parents=True, exist_ok=True)
        (state() / "setup-done").touch()
        say(f"\nDone. Setup: {chosen.name}. pointe doctor shows what runs; pointe stop ends the call; pointe open opens the "
            "page.")
    else:
        say(f"\nInstalled. First call not checked yet. Setup: {chosen.name}. To try it: pointe open, press Connect, and "
            "say hello. If Pointe does not answer, pointe doctor says why.")
    for harness, there in (("codex", shutil.which("codex")), ("opencode", shutil.which("opencode"))):
        if there and ask(f"\n{'Codex' if harness == 'codex' else 'OpenCode'} is on this {here()}. Set it up for the voice?",
                         default=True):
            (codex if harness == "codex" else opencode)()
    if not shutil.which("claude"):
        say("\nClaude Code sessions join with /pointe:voice once the Claude Code plugin is installed (docs/install.md).")
    else:
        offer_shortcut()
    return 0


def offer_shortcut() -> bool:
    """`pointe alias install`, asked once: True when it ran. Not asked when the shortcut is there already."""
    rc = shell_alias.rc_file()
    try:
        there = shell_alias.installed(rc.read_text()) if rc and rc.exists() else None
    except OSError:
        there = None
    if there is not None or not ask("\nEvery Claude Code session joins Pointe by itself. Add a cc shortcut that starts "
                                    "Claude Code?", default=True, startup_file=True):
        return False
    shell_alias.install(ask=input)  # says what it added, and asks cc or cl when cc is the C compiler here
    return True


def codex() -> int:
    if not shutil.which("codex"):
        say(f"Codex is not on this {here()}. Install it (github.com/openai/codex), then pointe setup codex.")
        return 1
    say("Pointe joins a Codex session through Codex's shared app-server: a codex started with --remote unix:// uses it, "
        "and Pointe can then see and send to the same thread you type in.")
    say("Starting Codex's shared app-server: codex app-server daemon start")
    if subprocess.run(["codex", "app-server", "daemon", "start"]).returncode:
        say("It did not start: run codex app-server daemon start and read what it says.")
        return 1
    rc = shell_alias.rc_file()
    say(f"\nSo every codex uses it, this line makes codex start it and connect (it also starts it after a restart); "
        f"Codex's other commands, such as codex exec and codex login, run as typed:\n\n  {CODEX_ALIAS}\n")
    text = rc.read_text() if rc is not None and rc.exists() else ""
    lines = text.splitlines(keepends=True)
    at = next((i for i, line in enumerate(lines) if line.startswith(RC_MARK)), None)
    if rc is None:
        say("Add it to your shell's startup file yourself.")
    elif at is not None and at + 1 < len(lines) and lines[at + 1].startswith("alias codex=") \
            and lines[at + 1].rstrip("\n") != CODEX_ALIAS:
        say(f"{rc} has an older codex line, which sends every codex command, codex exec and codex login among them, to "
            "the app-server, where Codex refuses them.")
        if ask("Replace it with the line above?", default=True, startup_file=True):
            lines[at + 1] = CODEX_ALIAS + "\n"
            rc.write_text("".join(lines))
            say(f"ok       replaced in {rc}. Open a new terminal for it to take effect.")
        else:
            say("Not replaced.")
    elif at is not None:
        say(f"ok       {rc} has it already")
    elif ask(f"Add it to {rc}?", startup_file=True):
        with rc.open("a") as f:
            f.write(f"\n{RC_MARK}\n{CODEX_ALIAS}\n")
        say(f"ok       added to {rc}. Open a new terminal for it to take effect.")
    else:
        say("Not added. Without it, start Codex as: codex --remote unix:// -C \"$PWD\"")
    say("\nThen, for each Codex session: start codex in the project's folder, and in that folder, in another terminal:"
        "\n\n  pointe join codex\n")
    return 0


def opencode() -> int:
    if not shutil.which("opencode"):
        say(f"OpenCode is not on this {here()}. Install it (opencode.ai), then pointe setup opencode.")
        return 1
    if run("pointe", "join", "opencode", "--install-command"):
        return 1
    say("Then, in an OpenCode session: /voice joins it. Or, in the session's folder: pointe join opencode")
    return 0


def main(argv: list[str]) -> int:
    global YES
    YES = "--yes" in argv
    argv = [a for a in argv if a != "--yes"]
    if argv[:1] == ["codex"]:
        return codex()
    if argv[:1] == ["opencode"]:
        return opencode()
    if set(argv) - {"--no-open"}:
        say(__doc__)
        return 2
    return first_setup("--no-open" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
