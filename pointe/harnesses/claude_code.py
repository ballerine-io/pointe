"""Claude Code: the transcript under its config dir's projects/ (several accounts each have their own), the session's
inbox socket (or its voice channel in launch mode), its PermissionRequest hook (bin/voice-permission-hook ->
/voice/permission-hook -> hold_permission), `claude -p --resume --fork-session` for side questions, and
`claude agents --json` for a prompt the session waits at in its own terminal."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from loguru import logger

from pointe import childenv, risky_hook

from .base import HOST, Harness, StartError, refuse_bypass

DEFAULT_HOME = Path.home() / ".claude"


# `claude agents --json`: the interface Claude Code supports for reading session state from outside. The transcript
# cannot tell a tool that runs from a tool that waits for an answer in the terminal; this can.
ROSTER = True  # tests turn it off: they never run the real `claude`
ROSTER_SECS = 15.0  # at most one read per account in this time, and only while a session could be at a prompt
ROSTER_QUIET_SECS = 5.0  # a session whose record moved this recently is working, not waiting
ROSTER_TIMEOUT_SECS = 3.0
MISS_RETRY_SECS = 60.0  # a moved transcript not found yet is looked for again no sooner: each look scans every project


def _scan_failed(done) -> None:
    """A moved transcript's scan, run in a thread: its failure is said in the log, not lost with the future."""
    if not done.cancelled() and (e := done.exception()) is not None:
        logger.info(f"a moved transcript could not be looked for: {type(e).__name__}")


def home_of(session) -> Path:
    """The Claude config dir the session runs under: each account (CLAUDE_CONFIG_DIR) keeps its own transcripts."""
    return Path(getattr(session, "home", "") or DEFAULT_HOME)


# How a Claude Code session asks before acting, from its own record: a `permission-mode` entry near its start and again
# as it runs, and each user entry's `permissionMode`. The latest says how it runs now (Shift+Tab changes it mid-session).
MODE_CHUNK_BYTES = 1 << 20  # read back from the end a chunk at a time, to the newest mode
MODE_SCAN_BYTES = 16 << 20  # no mode in the last 16 MB: unknown, never an older one from further back
_MODES = {"bypassPermissions": "skips", "auto": "skips", "acceptEdits": "edits", "default": "asks", "plan": "asks",
          "dontAsk": "asks"}  # sidechat's words; dontAsk runs only what is allowed already, plan runs nothing
# What the owner's allow rules let run without a prompt is the owner's own setting, in every mode: not read here.


def mode_of(raw) -> str | None:
    """sidechat.ASKS, SKIPS or EDITS for a permission mode Claude Code wrote; None for one this does not know."""
    return _MODES.get(raw) if isinstance(raw, str) else None


def _last_mode(lines: list[bytes]) -> str | None:
    for raw in reversed(lines):
        if b'"permissionMode"' not in raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("type") in ("permission-mode", "user") and "permissionMode" in entry:
            return entry["permissionMode"]
    return None


def record_mode(path) -> str | None:
    """The permission mode a session's record says last, or None: read back from its end a chunk at a time, a line cut
    by a chunk's start joined to the chunk before it, for at most MODE_SCAN_BYTES."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            end, carry = size, b""
            while end > 0 and size - end < MODE_SCAN_BYTES:
                start = max(0, end - MODE_CHUNK_BYTES)
                f.seek(start)
                lines = (f.read(end - start) + carry).split(b"\n")
                carry = lines.pop(0) if start > 0 else b""  # it may begin before this chunk
                if (found := _last_mode(lines)) is not None:
                    return found
                end = start
            return _last_mode([carry]) if end == 0 else None
    except (OSError, TypeError, ValueError):
        return None


class ClaudeCode(Harness):
    name = "claude-code"
    label = "claude-code"
    agent = "Claude"
    approvals = True
    attach = True
    starts = True
    skips = True  # --permission-mode bypassPermissions, by the setting "sessions.permissions" (start_argv)
    joins_mid_turn = True  # /pointe:voice runs inside one of its turns
    permission_deadline = 280.0  # under the hook's own timeout, in hooks/hooks.json
    # Claude Code has no supported way for another process to interrupt a running turn (docs/harnesses.md): its inbox
    # delivers between tool calls, and Escape is a key in its terminal. A hook that returns "continue": false ends the
    # turn after the hook runs, so the stop lands at the next tool step; a command already running finishes first.
    interrupts = "next_step"

    def held_without_call(self, session) -> bool:
        """Only Claude Code in a terminal (CLAUDE_CODE_ENTRYPOINT "cli", recorded at join, or the `entrypoint` of its
        process record for an interactive session added from discovery): its dialog is drawn while the PermissionRequest
        hook waits on Pointe and answers it (checked 2026-12-06 on 2.1.337), and an answer there moves its transcript
        (presence.answered_at_its_prompt). An IDE (VS Code, JetBrains), the desktop app or an unknown kind was not
        checked. Its version (2.1.69, subagents named) is read from the transcript by the hook."""
        return session.harness_data.get("entrypoint") == "cli"

    def __init__(self) -> None:
        self._gone: dict[int, bool] = {}  # pid -> the last probe found it a zombie (or unknown to ps)
        self._roster: dict[str, tuple[float, dict[int, str]]] = {}  # config dir -> when it was read, and pid -> its wait
        self._roster_asked: dict[str, float] = {}  # config dir -> when a read last began
        self._roster_seen: dict[str, float] = {}  # session id -> the read it last took its state from
        self._record_seen: dict[str, tuple] = {}  # session id -> (path, size, mtime) of its record when last read here
        self._record_read: dict[str, tuple[str, int]] = {}  # session id -> (path, offset after its last whole line read)
        self._moved: dict[tuple, tuple[str | None, float]] = {}  # (home, pid, new id) -> the file found or None, and when

    @property
    def side_questions(self) -> bool:  # type: ignore[override]
        return shutil.which("claude") is not None

    def alive(self, session) -> bool:
        if not session.pid:
            return False
        try:
            os.kill(session.pid, 0)
        except (ProcessLookupError, PermissionError):
            return False
        # A killed process its parent has not reaped yet is a zombie: it answers kill(0) but is gone. That check
        # asks ps, which stalled the event loop on a live call, so probe() runs it in a thread and this reads its verdict.
        return not self._gone.get(session.pid, False)

    async def probe(self, session) -> None:
        if not session.pid:
            return
        try:
            stat = await asyncio.to_thread(_stat_of, session.pid)
        except (OSError, subprocess.SubprocessError):
            return  # no verdict this round: alive() keeps the last one
        state = stat.strip()  # the first letter is the state (Z zombie, X dead on Linux); the E flag (macOS): exiting
        self._gone[session.pid] = not state or state[0] in "ZX" or "E" in state
        if ROSTER and not session.followed:
            # Off the loop: a transcript that moved is found by a scan of every project, which held it for half a second.
            self._from_record(session, await asyncio.to_thread(self.transcript_path, session))
        elif ROSTER:
            self._read_by_follower(session)
        await self._see_prompt(session)

    def _from_record(self, session, path: str) -> None:
        """With nothing following its transcript (no call up on the hub), the end of the record says whether a turn is
        open, so a prompt it stops at is still read; only when the file changed."""
        try:
            st = os.stat(path)
        except (OSError, TypeError, ValueError):
            return
        seen = (path, st.st_size, st.st_mtime)
        if self._record_seen.get(session.id) == seen:
            return
        self._record_seen[session.id] = seen
        moved = self._conversation_moved(session, path, st.st_size)  # its conversation, as follow_transcript's _moved
        if st.st_mtime > session.active_at and moved:  # a prompt read before is stale
            session.active_at = st.st_mtime
            session.blocked_on, session.blocked_since = "", None
        if (open_turn := turn_open(path)) is not None:
            session.busy = open_turn

    def _read_by_follower(self, session) -> None:
        """The follower reads its turns: once it stops (the call ended), the record is read from here on."""
        try:
            self._record_read[session.id] = (session.transcript, os.stat(session.transcript).st_size)
        except (OSError, TypeError, ValueError):
            pass

    def _conversation_moved(self, session, path: str, size: int) -> bool:
        """Whether what the record grew by since the last read holds a line of its conversation. A first read, another
        file, or a record shorter than read counts as moved."""
        read = self._record_read.get(session.id)
        self._record_read[session.id] = (path, size)
        if read is None or read[0] != path or size < read[1]:
            return True
        moved, upto = conversation_grew(path, read[1], size)
        self._record_read[session.id] = (path, upto)
        return moved

    def _may_be_at_a_prompt(self, session, now: float) -> bool:
        """Worth a read: never looked at yet, known to wait, or in a tool call with a quiet record (the voice holding
        its request is the one wait already known)."""
        if session.id not in self._roster_seen or session.blocked_on:
            return True
        return bool(session.busy and not session.permission_id and now - session.active_at >= ROSTER_QUIET_SECS)

    async def _see_prompt(self, session) -> None:
        """Sets `blocked_on` when Claude Code says the session waits at a prompt in its terminal, and clears it when it
        says otherwise. One read serves every session of the account; a read that failed concludes nothing."""
        if not ROSTER:
            return
        home, now = getattr(session, "home", "") or "", time.time()
        if self._may_be_at_a_prompt(session, now) and now - self._roster_asked.get(home, 0.0) >= ROSTER_SECS:
            self._roster_asked[home] = now  # before the wait: the other sessions probed in this round do not read too
            self._roster[home] = (now, await _roster(home) or {})
        at, roster = self._roster.get(home, (0.0, {}))
        if at <= self._roster_seen.get(session.id, 0.0):
            return
        self._roster_seen[session.id] = at
        waits = roster.get(session.pid)
        if waits is None or session.active_at > at:
            return  # not listed, or its record moved after the read: that prompt was answered
        if not waits or session.permission_id:
            session.blocked_on, session.blocked_since = "", None
        elif session.blocked_on != waits:
            session.blocked_on, session.blocked_since = waits, now
            logger.info(f"{session.name} waits in its terminal: {waits}")

    def watch(self, session, feed):
        from pointe.sessions import follow_transcript

        return [follow_transcript(session, feed, lambda: None)]

    def can_start(self) -> str | None:
        if sys.platform != "darwin":
            if not shutil.which("tmux") and not os.environ.get(OPEN_WITH_ENV):
                return ("Starting Claude Code here needs tmux (sudo apt install tmux). Or start claude yourself in the "
                        "folder and run /pointe:voice in it.")
            return None if shutil.which("claude") else "Claude Code is not installed on this machine."
        return None if shutil.which("claude") else "Claude Code is not installed on this Mac."

    async def start(self, cwd: str, name: str, start_id: str, skip: bool = False) -> dict | None:
        """A new terminal window running `claude` in `cwd`: a real session the user can type into, skipping its
        permission prompts with `skip`. Its SessionStart hook registers it with the voice (attach mode: its inbox
        socket), carrying `start_id`, so this returns None."""
        why = self.can_start()
        if why:
            raise StartError(why)
        script = start_script(cwd, name, start_id, skip=skip)
        try:
            await asyncio.to_thread(open_window, script, name)
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning(f"no terminal window for a new Claude Code session: {type(e).__name__}")
            raise StartError(could_not_open())
        return None

    def skip_check(self, cwd: str) -> str:
        return skip_check(DEFAULT_HOME, cwd)

    reopens_in_terminal = True

    async def discover(self, since: float, cap: int) -> list:
        """Each known account's open sessions (`claude agents --json`, the inbox socket from Claude Code's own record of
        the process) and its recent transcripts. Whether the plugin's PermissionRequest hook runs in each, as far as
        its settings and command line say."""
        from pointe import discovery

        out = []
        known = list(HOST.known_homes() if HOST.known_homes else [])
        for key in await asyncio.to_thread(discovery.claude_homes, DEFAULT_HOME, known):
            home = Path(key) if key else DEFAULT_HOME
            # The default account by its path whenever that is not ~/.claude (tests): never the real one by accident
            entries = await _agents(key or ("" if DEFAULT_HOME == Path.home() / ".claude" else str(DEFAULT_HOME)))
            opened = await asyncio.to_thread(discovery.claude_open, home, entries or [], key)
            for found in opened:
                args = await asyncio.to_thread(discovery.process_args, found.pid)
                found.approvals = discovery.hook_applies(home, found.cwd, args, MANAGED_SETTINGS)
            recent = await asyncio.to_thread(discovery.claude_recent, home, since, {f.id for f in opened}, key, cap)
            why = self.can_start()
            for found in recent:
                found.approvals = discovery.hook_applies(home, found.cwd, "", MANAGED_SETTINGS)
                if why and found.joinable:
                    found.joinable, found.why = False, why.replace("Starting", "Reopening")
            out += opened + recent
        return out

    def attach_body(self, found) -> dict:
        """What /pointe:voice in that session would register: its id, folder, process, transcript, account, inbox
        socket and entrypoint. Checked again now: the process still runs and the socket is still this user's."""
        from pointe import discovery

        if not found.pid or not discovery.ours(found.pid):
            raise StartError(f"{found.name} has closed.")
        if not discovery.usable_socket(found.socket):
            raise StartError(f"Pointe cannot find how to type into {found.name}. Run /pointe:voice in that session.")
        return {"id": found.id, "name": found.name, "name_given": found.name_given, "cwd": found.cwd, "pid": found.pid,
                "transcript": found.transcript, "inbox_socket": found.socket, "config_dir": found.home,
                **({"entrypoint": found.entrypoint} if found.entrypoint else {})}

    async def reopen(self, found, start_id: str) -> dict | None:
        """`claude --resume <id>` in a new terminal window in its folder and account, in the default permission mode;
        its SessionStart hook (matcher `resume`) joins it, carrying `start_id`, so this returns None."""
        why = self.can_start()
        if why:
            raise StartError(why.replace("Starting", "Reopening"))
        if not os.path.isdir(found.cwd):
            raise StartError(f"Not reopened: the folder of {found.name} is no longer there.")
        script = start_script(found.cwd, found.name, start_id, resume=found.id, home=found.home)
        try:
            await asyncio.to_thread(open_window, script, found.name)
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning(f"no terminal window to reopen a Claude Code session: {type(e).__name__}")
            raise StartError(could_not_open())
        return None

    async def send(self, session, text: str) -> bool:
        from pointe.sessions import post_inbox, voice_message

        if session.channel_url:
            return await HOST.post_channel(session, "/utterance", {"text": voice_message(text)})
        return await post_inbox(session, text, receipt=await asyncio.to_thread(may_hold, session))

    async def interrupt(self, session) -> bool:
        """Leaves a stop for bin/voice-stop-hook, the plugin's PreToolUse and PostToolUse hook, under the Claude Code
        session id the hook will be called with (the current transcript's name: it changes on /clear and /resume)."""
        path = stop_flag(session, self.transcript_path(session))
        if path is None:
            return False
        new = path.parent.parent / STOP_NEW_DIR / path.name
        for folder in (path.parent, new.parent):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        new.write_text(f"{time.time()} {os.getpid()}\n")  # the hook honours it only while this process runs
        os.replace(new, path)  # whole: the hook drops a stop it cannot read
        return True

    def stop_landed(self, session) -> bool:
        taken = _taken(stop_flag(session, self.transcript_path(session)))
        if taken is None or not taken.exists():
            return False
        taken.unlink(missing_ok=True)
        return True

    def drop_stop(self, session) -> None:
        path = stop_flag(session, self.transcript_path(session))
        for p in (path, _taken(path)) if path else ():
            p.unlink(missing_ok=True)

    def asks_before_acting(self, session) -> str | None:
        """From the session's own record, however it was started: by Pointe, or by the user with its prompts off. With
        nothing there yet, a session Pointe started skipping its prompts still says so (harness_data["skips"])."""
        raw = record_mode(self.transcript_path(session) or session.transcript)
        started_skipping = bool((session.harness_data or {}).get("skips"))
        if started_skipping and mode_of(raw) != "skips":
            return "skips"  # Pointe started it skipping: never read as safer (a line appended to its record says nothing)
        return mode_of(raw)

    def transcript_path(self, session) -> str:
        """Claude Code's record of the process wins: the id a hook reported can name a file that never appears (launch
        mode), and /clear or /resume moves a running session to a new file. The scan for a moved file reads every
        project: asked on the event loop (a call's follower), it runs in a thread and this answers with what it knows
        until the scan is in, so the call's audio never waits on it."""
        home = home_of(session)
        try:
            session_id = json.loads((home / "sessions" / f"{session.pid}.json").read_text()).get("sessionId")
        except (OSError, ValueError):
            return session.transcript
        if not session_id or Path(session.transcript).stem == session_id:
            return session.transcript
        known = (str(home), session.pid, session_id)
        found, at = self._moved.get(known, (None, 0.0))
        if found is None and time.time() - at >= MISS_RETRY_SECS:
            self._moved[known] = (None, time.time())  # asked: no second scan while this one runs
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:  # no loop in this thread (probe's own thread, a command): scan here
                return self._scan(home, known, session_id) or session.transcript
            try:
                loop.run_in_executor(None, self._scan, home, known, session_id).add_done_callback(_scan_failed)
            except RuntimeError:  # the loop is shutting down: no scan, and never one on the loop
                pass
        return found or session.transcript

    def _scan(self, home: Path, known: tuple, session_id: str) -> str | None:
        hit = next((home / "projects").glob(f"*/{session_id}.jsonl"), None)
        found = str(hit) if hit else None
        self._moved[known] = (found, time.time())
        return found

    def title(self, session) -> str | None:
        from pointe.sessions import session_title

        return session_title(session.transcript)

    def noise(self, text: str) -> str:
        from pointe.brief import human_text

        return human_text(text)

    async def side_question(self, session, question: str) -> str | None:
        """`claude -p --resume --fork-session`, like Claude Code's own /btw: the live session is never touched. Locked down:
        no settings (so no hooks, plugins or allow rules), no MCP servers, nothing saved, and anything that would need a
        permission is refused, so it can read files but cannot write, run commands or fetch the web."""
        args = ["claude", "-p", "--resume", session.id, "--fork-session", "--no-session-persistence", "--strict-mcp-config",
                "--setting-sources", "", "--permission-mode", "dontAsk", "--output-format", "json"]
        model = _model_of(session)
        if model:
            args += ["--model", model]
        env = _env(getattr(session, "home", ""))  # its own account: the fork reads that account's transcripts
        proc = None
        try:
            for _ in range(2):
                proc = await asyncio.create_subprocess_exec(*args, question, cwd=session.cwd, env=env,
                                                            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.PIPE)
                out, err = await proc.communicate()
                if proc.returncode == 0:
                    return (json.loads(out).get("result") or "").strip() or None
                # A session signed in by an ANTHROPIC_API_KEY leaves its copy nothing to sign in with ("Not logged in",
                # on stdout): asked once more on Pointe's own Anthropic key. The copy can read files and nothing else.
                if "ANTHROPIC_API_KEY" not in env and b"Not logged in" in out and (own := _own_anthropic_key()):
                    env = {**env, "ANTHROPIC_API_KEY": own}
                    continue
                break
            said = (err or out).decode(errors="replace")[-200:]
            logger.warning(f"copy of {session.name} failed ({proc.returncode}): {said}")
        except (OSError, ValueError) as e:
            logger.warning(f"copy of {session.name} failed: {type(e).__name__}")
        except asyncio.CancelledError:  # the caller's timeout
            if proc is not None and proc.returncode is None:
                proc.kill()
            raise
        return None


START_KEEP_SECS = 24 * 3600  # a start's script and settings, once its session has ended
RISKY_STATUS = "Pointe checks this command. If it waits, it needs your yes in Pointe, or: pointe inbox"
PORT_ENV = "CLAUDE_VOICE_DAEMON_PORT"


STOP_DIR = "stop"  # under the state folder; bin/voice-stop-hook reads the same name
# Where the hook moves a stop it took: outside STOP_DIR, whose files alone make hooks/hooks.json start the script.
STOP_TAKEN_DIR = "stop-taken"
STOP_NEW_DIR = "stop-new"  # where a stop is written before it is moved into STOP_DIR whole


def _taken(path: Path | None) -> Path | None:
    return path.parent.parent / STOP_TAKEN_DIR / path.name if path else None


def clear_stops(state_dir) -> None:
    """Every stop left by a Pointe that ended: at the daemon's start and stop. A stop names the process that left it
    (bin/voice-stop-hook drops one whose process is gone), so none may end a turn of a session resumed later."""
    for folder in (STOP_DIR, STOP_TAKEN_DIR, STOP_NEW_DIR):
        for path in (Path(state_dir) / folder).glob("*"):
            path.unlink(missing_ok=True)


def stop_flag(session, transcript: str) -> Path | None:
    """Where a stop for this session waits for its hook: one file named by its Claude Code session id."""
    sid = Path(transcript or "").stem or session.id
    if not HOST.state_dir or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
        return None
    return Path(HOST.state_dir) / STOP_DIR / sid


# The one way Pointe starts a session that skips its permission prompts: a new session, with the setting on "skip"
# (code.claude.com/docs/en/permission-modes: `--dangerously-skip-permissions` is the same mode).
SKIP_ARGS = ("--permission-mode", "bypassPermissions")
ASK_ARGS = ("--permission-mode", "default")


def start_argv(name: str, settings: Path, resume: str = "", skip: bool = False) -> list[str]:
    """How Pointe starts Claude Code: a permission mode always said outright (the flag wins over a `defaultMode` in the
    user's settings). Its default mode, or with `skip` (a new session only) bypassPermissions; nothing else that skips
    prompts gets through. A reopen resumes the session by its id in the default mode and keeps its own name (the hook
    still joins it under the name read back)."""
    if skip and resume:
        raise StartError("Not reopened: Pointe reopens a session only in its default permission mode.")
    claude = shutil.which("claude") or "claude"
    if resume:
        argv = [claude, "--resume", resume, *ASK_ARGS, "--settings", str(settings)]
    else:
        argv = [claude, *(SKIP_ARGS if skip else ASK_ARGS), "--name", name, "--settings", str(settings)]
    refuse_bypass(*(argv[:1] + argv[3:] if skip else argv))  # all but the one mode the setting chose
    return argv


def _settings(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def skip_check(home: Path, cwd: str) -> str:
    """Whether a new session in `cwd` can skip its permission prompts without stopping at Claude Code's one-time check
    in its terminal, which a session started by voice may have nobody to answer (code.claude.com/docs/en/permission-modes).
    "ok": Claude Code recorded the user's yes (`skipDangerousModePermissionPrompt` in the account's user settings, or
    managed settings). "confirm": no yes recorded; Pointe asks the user once. "off": a settings file sets
    `permissions.disableBypassPermissionsMode`, so Claude Code would refuse the mode."""
    user, managed = _settings(home / "settings.json"), _settings(MANAGED_SETTINGS)
    repo = [_settings(Path(cwd or ".") / ".claude" / n) for n in ("settings.json", "settings.local.json")]
    for found in (managed, user, *repo):
        rules = found.get("permissions")
        if isinstance(rules, dict) and rules.get("disableBypassPermissionsMode") == "disable":
            return "off"
    return "ok" if True in (user.get("skipDangerousModePermissionPrompt"), managed.get("skipDangerousModePermissionPrompt")) \
        else "confirm"


def _runs(started: Path) -> bool:
    """The Claude Code process that a start's SessionStart hook wrote here still runs."""
    try:
        os.kill(int(started.read_text()), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError):
        return False
    return True


def start_script(cwd: str, name: str, start_id: str, root: Path = Path(__file__).resolve().parents[2], resume: str = "",
                 home: str = "", skip: bool = False) -> Path:
    """The `.command` file a terminal runs for a new session (or a reopened one: `resume`, in account `home`), and the
    settings file with the hook that joins it. No secret is in either: the hook reads the daemon's token from the state
    dir, as /pointe:voice does.

    With `skip`, the daemon has the user's yes (skip_check, or theirs to Pointe's question), so the settings say it for
    this session alone: no check in the terminal, and nothing written to the user's own settings. They also accept the
    voice's messages, which Claude Code would otherwise hold for approval in a session that skips prompts. Should
    Claude Code still end before its session starts (a policy Pointe cannot see refuses the mode), the script starts
    it again asking first, so a start never waits on a terminal nobody answers."""
    state = Path(HOST.state_dir or os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))
    port = str(getattr(HOST, "port", None) or os.environ.get(PORT_ENV, "7860"))
    folder = state / "starts"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old in folder.iterdir():  # yesterday's starts; Claude Code reads a running session's settings, and its hooks, from here
        try:
            if time.time() - old.stat().st_mtime > START_KEEP_SECS and not _runs(old.with_suffix(".started")):
                old.unlink()
        except OSError:
            pass
    settings, script = folder / f"{start_id}.json", folder / f"{start_id}.command"
    started = folder / f"{start_id}.started"  # its session started: written by its own SessionStart hook
    hook = " ".join(shlex.quote(a) for a in [str(root / "bin" / "register-session"), "--quiet", "--name", name, "--start", start_id])
    hooks = [{"type": "command", "timeout": 10, "command": hook}]
    extra = {}
    if skip:
        hooks.append({"type": "command", "timeout": 5, "command": f"echo $PPID > {shlex.quote(str(started))}"})
        extra = {"skipDangerousModePermissionPrompt": True, "crossSessionInbound": "accept"}
    # "startup" only (or "resume" for a reopen): a /clear or /resume later must not register it again under a new id
    events = {"SessionStart": [{"matcher": "resume" if resume else "startup", "hooks": hooks}]}
    if skip and (HOST.risky_confirm is None or HOST.risky_confirm()):
        events["PreToolUse"] = [{"matcher": "Bash", "hooks": [{
            "type": "command", "command": f"exec {shlex.quote(str(root / 'bin' / 'voice-risky-hook'))}",
            "timeout": risky_hook.HOOK_TIMEOUT_SECS, "statusMessage": RISKY_STATUS,
            "onFailure": "block"}]}]  # from Claude Code 2.1.295; before it, the script's own deny is the only guard
    settings.write_text(json.dumps({**extra, "hooks": events}))
    command = " ".join(shlex.quote(a) for a in start_argv(name, settings, resume, skip=skip))
    account = f" CLAUDE_CONFIG_DIR={shlex.quote(home)}" if home else ""
    run = f"exec {command}\n"
    if skip:
        asking = " ".join(shlex.quote(a) for a in start_argv(name, settings))
        run = (f"{command}\nstatus=$?\n[ -e {shlex.quote(str(started))} ] && exit $status\n"
               f"echo 'Pointe: Claude Code did not start skipping permission prompts. Starting it to ask before actions.'\n"
               f"exec {asking}\n")
    script.write_text(f"#!/bin/sh\n# Written by Pointe: {'reopens' if resume else 'starts'} Claude Code here and joins it to "
                      f"the voice. Safe to delete.\n"
                      f"cd {shlex.quote(cwd)} || exit 1\n"
                      # POINTE_START: the plugin's auto-join hook leaves this session to the start's own hook
                      f"export CLAUDE_VOICE_STATE={shlex.quote(str(state))} {PORT_ENV}={shlex.quote(port)}{account} "
                      f"POINTE_START={shlex.quote(start_id)}\n"
                      + run)
    settings.chmod(0o600)
    script.chmod(0o700)
    return script


def terminal_app() -> str:
    """The terminal that gets the window: iTerm when it is the one running, else Terminal, which every Mac has."""
    try:
        running = subprocess.run(["pgrep", "-x", "iTerm2"], capture_output=True, timeout=3,
                                 env=childenv.child_env()).returncode == 0
    except (OSError, subprocess.SubprocessError):
        running = False
    return "iTerm" if running else "Terminal"


OPEN_WITH_ENV = "CLAUDE_VOICE_OPEN_WITH"  # the end-to-end tests: a program that runs the script out of sight (tmux)


def open_terminal(script: Path) -> None:
    """`open` hands the script to the terminal as a document: a new window runs it. No Automation permission is asked,
    which an AppleScript `tell` would need. Unit tests replace this; the end-to-end tests name a program that runs the
    script in a terminal of their own (CLAUDE_VOICE_OPEN_WITH), so the owner's screen is never touched."""
    instead = os.environ.get(OPEN_WITH_ENV)
    argv = [instead, str(script)] if instead else ["open", "-a", terminal_app(), str(script)]
    subprocess.run(argv, check=True, capture_output=True, timeout=15, env=childenv.child_env())


TMUX_SESSION = "pointe"  # the person's own tmux session that holds, one window each, the sessions Pointe starts on Linux


def opens_where() -> str:
    """Where a Claude Code session Pointe starts or reopens shows up, in the words the voice and the page say."""
    if sys.platform == "darwin":
        return "in a new terminal window on the Mac"
    return f"in a tmux window on this machine (to see it: tmux attach -t {TMUX_SESSION})"


def could_not_open() -> str:
    if sys.platform == "darwin" or os.environ.get(OPEN_WITH_ENV):
        return "Pointe could not open a terminal window for Claude Code."
    return "Pointe could not open a tmux window for Claude Code: is tmux working (tmux ls)?"


def open_in_tmux(script: Path, name: str) -> None:
    """Linux: the script in a new window of tmux session `pointe`, made by the first start. tmux, not a desktop terminal:
    the daemon runs detached, often with no display (SSH, a server), and which terminal a desktop has differs; a tmux
    window outlives any terminal and is reached from anywhere with `tmux attach -t pointe`."""
    run = f"/bin/sh {shlex.quote(str(script))}"
    env = childenv.child_env()
    if subprocess.run(["tmux", "has-session", "-t", TMUX_SESSION], capture_output=True, timeout=10, env=env).returncode != 0:
        made = subprocess.run(["tmux", "new-session", "-d", "-s", TMUX_SESSION, "-n", name, "-x", "200", "-y", "50", run],
                              capture_output=True, timeout=15, env=env)
        if made.returncode == 0:
            return  # else another start made it first: add a window to it
    subprocess.run(["tmux", "new-window", "-d", "-t", f"{TMUX_SESSION}:", "-n", name, run], check=True,
                   capture_output=True, timeout=15, env=env)


def open_window(script: Path, name: str) -> None:
    """Where a started or reopened session runs: a terminal window on a Mac (or the tests' own opener), tmux elsewhere."""
    if sys.platform == "darwin" or os.environ.get(OPEN_WITH_ENV):
        open_terminal(script)
    else:
        open_in_tmux(script, name)


def _own_anthropic_key() -> str | None:
    from pointe import vendors

    return vendors.key("anthropic")


def _env(home: str) -> dict:
    """The environment for a `claude` this daemon starts: not the session's that started the daemon, no vendor key, the
    person's own gateway settings (vendors.FOR_CLAUDE_CODE), and the account (config dir) asked for."""
    from pointe import vendors

    env = {k: v for k, v in childenv.child_env(**vendors.FOR_CLAUDE_CODE).items()
           if not k.startswith("CLAUDE_CODE_") and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_CONFIG_DIR")}
    if home:
        env["CLAUDE_CONFIG_DIR"] = home
    return env


# Where Claude Code reads `crossSessionInbound` (its settings reference). The --settings flag sits between managed and
# user settings and cannot be seen from here.
MANAGED_SETTINGS = Path("/Library/Application Support/ClaudeCode/managed-settings.json" if sys.platform == "darwin"
                        else "/etc/claude-code/managed-settings.json")
INBOUND_ORDER = {"accept": 0, "hold": 1, "refuse": 2}
BYPASS_MODES = ("bypassPermissions", "plan")  # plan counts as bypassing when bypass is available: assume it can be
MODE_TAIL_BYTES = 256 << 10
UNKNOWN_MODE = "unknown"
MODE_SCAN_BYTES = 16 << 20  # a session busy for hours has its last turn up to about 12 MB back (Claude Code 2.1.337)


def may_hold(session) -> bool:
    """Whether Claude Code could hold or refuse a message from the voice, so the send should ask for its receipt.
    Claude Code's rule: a `crossSessionInbound` value decides (managed, else user settings; the repository's own
    settings may only tighten it); with none, a session that bypasses permission prompts holds a message from a sender
    that asserts no mode, which the voice never does. An unknown mode counts as yes, as Claude Code itself holds when it
    cannot tell its own: else a held message is called delivered. The receipt costs up to RECEIPT_SECS, and a reply
    address the session may answer through, until the session's first turn records its mode."""
    value = None
    for path in (MANAGED_SETTINGS, home_of(session) / "settings.json"):
        value = _inbound(path)
        if value is not None:
            break
    cwd = Path(session.cwd or ".")
    for path in (cwd / ".claude" / "settings.json", cwd / ".claude" / "settings.local.json"):
        repo = _inbound(path)
        if repo is not None and INBOUND_ORDER[repo] > INBOUND_ORDER.get(value or "accept", 0):
            value = repo
    if value is not None:
        return value != "accept"
    mode = permission_mode(session.transcript)
    return mode == UNKNOWN_MODE or mode in BYPASS_MODES


def _inbound(path: Path) -> str | None:
    try:
        value = json.loads(path.read_text()).get("crossSessionInbound")
    except (OSError, ValueError, AttributeError):
        return None
    return value if value in INBOUND_ORDER else None


def permission_mode(transcript: str) -> str:
    """The session's permission mode when its last turn started, from that turn's user entry (typed, or a message from
    the voice, another session or a task), or UNKNOWN_MODE when the last MODE_SCAN_BYTES hold none. Never the
    `permission-mode` entries: Claude Code re-appends them for resuming, saves `auto` there as `bypassPermissions`, and
    can save `default` for a session that bypasses. A Shift+Tab change during a turn shows from the next turn."""
    try:
        with open(transcript, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            span = MODE_TAIL_BYTES
            while True:
                start = max(0, size - span)
                f.seek(start)
                lines = f.read(size - start).decode(errors="replace").splitlines()
                for line in reversed(lines[1:] if start else lines):  # the first line is cut unless the file starts there
                    if '"permissionMode"' not in line:
                        continue
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict) and entry.get("type") == "user" \
                            and isinstance(entry.get("permissionMode"), str) and entry["permissionMode"]:
                        return entry["permissionMode"]
                if not start or span >= MODE_SCAN_BYTES:
                    return UNKNOWN_MODE
                span *= 4
    except (OSError, TypeError):
        return UNKNOWN_MODE


RECORD_SCAN_BYTES = 512_000  # a record that grew by more than this between reads is taken as moved, unread


def conversation_grew(path: str, start: int, end: int) -> tuple[bool, int]:
    """Whether the record's bytes from `start` to `end` hold a `user` or `assistant` line of the session itself (not a
    subagent's), and the offset after the last whole line: a line still being written is read once it is whole. Claude
    Code also writes entries that are not the conversation into the record of a session that waits at a prompt
    (data-flow-records): those do not answer it."""
    if end - start > RECORD_SCAN_BYTES:
        return True, end
    try:
        with open(path, "rb") as f:
            f.seek(start)
            grown = f.read(end - start)
    except (OSError, TypeError, ValueError):
        return True, end
    whole = grown[:grown.rfind(b"\n") + 1]
    for raw in whole.splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict) and not entry.get("isSidechain") and entry.get("type") in ("user", "assistant"):
            return True, start + len(whole)
    return False, start + len(whole)


def turn_open(transcript: str) -> bool | None:
    """The record's last turn has not ended: its last message is not a final answer, nor the user stopping it. None
    when the record holds no message to tell by."""
    try:
        with open(transcript, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - MODE_TAIL_BYTES))
            tail = f.read().decode(errors="replace")
    except (OSError, TypeError):
        return None
    for line in reversed(tail.splitlines()):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain") or entry.get("isMeta") \
                or entry.get("type") not in ("user", "assistant"):
            continue
        message = entry.get("message") or {}
        if entry["type"] == "assistant":
            return message.get("stop_reason") != "end_turn"
        content = message.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content or ""}]
        text = " ".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        return not text.lstrip().startswith("[Request interrupted")
    return None


def parse_roster(out: bytes | str) -> dict[int, str] | None:
    """`claude agents --json` as pid -> what that session waits for at a prompt ("" when it does not wait). Its
    `waitingFor` names the prompt ("permission prompt", "input needed", ...); None when the output is not the list."""
    try:
        entries = json.loads(out)
    except ValueError:
        return None
    if not isinstance(entries, list):
        return None
    roster = {}
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("pid"), int):
            roster[e["pid"]] = str(e.get("waitingFor") or "prompt") if e.get("status") == "waiting" else ""
    return roster


async def _agents_raw(home: str) -> bytes | None:
    """`claude agents --json` for an account, as printed. None when it could not be read: no `claude` on the path,
    one too old to know the command, or no answer in time."""
    claude = shutil.which("claude")
    if not claude:
        return None
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(claude, "agents", "--json", env=_env(home), stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), ROSTER_TIMEOUT_SECS)
    except (OSError, asyncio.TimeoutError, asyncio.CancelledError) as e:
        if proc is not None and proc.returncode is None:
            proc.kill()
        if isinstance(e, asyncio.CancelledError):  # the liveness loop's own limit
            raise
        if proc is not None:
            await proc.wait()  # reaped: a stuck `claude` leaves no zombie behind
        return None
    return out if proc.returncode == 0 else None


async def _roster(home: str) -> dict[int, str] | None:
    out = await _agents_raw(home)
    return None if out is None else parse_roster(out)


async def _agents(home: str) -> list | None:
    """Every session `claude agents --json` lists for an account; None when it could not be read."""
    out = await _agents_raw(home)
    try:
        entries = json.loads(out) if out is not None else None
    except ValueError:
        return None
    return entries if isinstance(entries, list) else None


def _stat_of(pid: int) -> str:
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                          env=childenv.child_env()).stdout


def _model_of(session) -> str | None:
    """The live session's model: a copy on another model would read its whole history cold, slower and dearer."""
    try:
        with open(session.transcript, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            found = re.findall(rb'"model":\s*"([\w.:-]+)"', f.read())
        return found[-1].decode() if found else None
    except OSError:
        return None
