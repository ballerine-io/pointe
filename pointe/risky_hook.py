"""A command on the list of risky.py waits for the user's yes: the half that runs inside Claude Code's PreToolUse hook.

bin/voice-risky-hook starts this file with the hook's event on stdin, its own process id and Claude Code's. Nothing printed: the
command is not on the list, and it runs. Else one decision: "allow" only on a yes the user gave to this very command,
"deny" on a no and on everything else. Nothing asks in the terminal when this ends without an answer, and Claude Code
lets a command run when its hook fails, so a Pointe that is stopped, refuses or sends a reply that cannot be read is a deny.

The wait is one request to the Pointe on this machine (risky_confirm.py). Claude Code stops the hook when the user
presses Esc there, the connection closes with this process, and the card goes. A Pointe that restarts is asked again.

Standard library only (Python 3.9), with nothing imported from the folder the agent works in: `python -I` runs it.
"""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import os
import secrets
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTE = "/voice/risky-hook"
WAIT_SECS = 12 * 3600.0
HOOK_TIMEOUT_SECS = 43_500  # the hook's own limit, in the session's settings: past WAIT_SECS, so the deny is printed
AGAIN_SECS = 60.0  # how long a Pointe that went away during the wait is asked again: a restart
SKIPS = "bypassPermissions"
# Claude Code runs a hook with the Bash matcher for a command Claude starts with the Monitor tool too (from 2.1.314); its
# input holds the command in the same field. A deny stops it; an allow changes nothing there.
TOOLS = ("Bash", "Monitor")
SAID_NO = "The user said no to this."
_DONT = "Do not run it or an equivalent. Go on with other work, or stop and say what you need."
NOT_CONFIRMED = f"The user has not confirmed this command. {_DONT}"
# A no the user did not say: why nobody was asked, so that the agent can tell the user.
SLOW = f"Pointe did not answer within 3 seconds, so the user was not asked about this command. {_DONT}"
LEFT = ("Pointe could not ask the user about this command: this session is no longer joined to Pointe. Do not run it or an "
        "equivalent. Ask the user to run it, or to join this session to Pointe again.")
OLD = ("Pointe could not ask the user about this command: this hook and the running Pointe are different versions "
       f"(`pointe restart` after an update fixes it). {_DONT}")


class Refused(Exception):
    """Pointe answered, and not with a yes or a no: asking again changes nothing. Its one argument: what the agent is told."""


class Gone(ConnectionError):
    """The connection closed while the user was being asked."""


def digest(command: str, cwd: str) -> str:
    """Names the command and the folder it runs in: the yes must be for exactly these."""
    return hashlib.sha256(json.dumps([command, cwd]).encode()).hexdigest()


def _beside(name: str):
    """Another file of this folder as a module: `-I` leaves the folder off the import path, and it stays off."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "pointe" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ask(event: dict, deadline: float, readers: list[int], port: int, state: Path) -> str | None:
    """One request to Pointe, open until the user answers: "allow", "deny", or None when they did not in its time. OSError
    when nothing answers (Gone when it had the request), Refused for any other reply. `readers`: the processes that read
    this one's answer."""
    if subprocess.run([str(ROOT / "bin" / "voice-ours")], stdin=subprocess.DEVNULL, env=_beside("childenv").child_env()).returncode:
        raise ConnectionError("no Pointe of this user listens there")  # the token and the yes are for our own only
    skew = _beside("skew")
    token = (state / "token").read_text().strip()
    headers = {"Authorization": f"Bearer {token}", skew.HEADER: skew.header("hook", skew.version())}
    health = http.client.HTTPConnection("127.0.0.1", port, timeout=3)  # one that hangs would hold the command for hours
    try:
        health.request("GET", "/voice/health")
        if health.getresponse().status != 200:
            raise ConnectionError("Pointe does not answer")
    finally:
        health.close()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", ROUTE, json.dumps(event).encode(), {**headers, "Content-Type": "application/json"})
        while not select.select([conn.sock], [], [], 1.0)[0]:
            if time.time() >= deadline:
                return None
            if not all(map(_alive, readers)):
                os._exit(1)  # Claude Code stopped the hook, or ended: nobody reads an answer any more
        reply = conn.getresponse()
        body = reply.read(65536)
    except (http.client.HTTPException, OSError) as e:
        raise Gone(str(e)) from e
    finally:
        conn.close()
    if reply.status == 503:  # it is stopping
        raise Gone("stopping")
    try:
        got = json.loads(body)
    except ValueError:
        got = None
    if reply.status == skew.STATUS:
        raise Refused(OLD)
    if reply.status != 200 or not isinstance(got, dict) or (got.get("id"), got.get("digest")) != (event["id"], event["digest"]):
        raise Refused(NOT_CONFIRMED)
    if got.get("left") is True:
        raise Refused(LEFT)
    return got.get("verdict") if got.get("verdict") in ("allow", "deny") else None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def decide(event: dict, readers: list[int]) -> tuple[str, str] | None:
    """(decision, reason), or None for a command that is not on the list."""
    command = (event.get("tool_input") or {}).get("command")
    cwd = event.get("cwd") or ""
    # A session that asks (the start that fell back to it, or the user's switch) has its own prompt: once is enough.
    if event.get("tool_name") not in TOOLS or (event.get("permission_mode") or SKIPS) != SKIPS:
        return None
    risk = _beside("risky").command(command, cwd or None, os.environ.get("CLAUDE_PROJECT_DIR"))
    if risk is None:
        return None
    asked = {**{k: event.get(k) for k in ("session_id", "cwd", "agent_id", "tool_name", "tool_input")},
             "risk": risk, "id": secrets.token_hex(8), "digest": digest(command, cwd)}
    state = Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")
    port = int(os.environ.get("CLAUDE_VOICE_DAEMON_PORT") or 7860)
    deadline, again, why = time.time() + WAIT_SECS, 0.0, NOT_CONFIRMED
    while True:
        try:
            verdict = ask(asked, deadline, readers, port, state)
        except Refused as e:
            verdict, why = None, e.args[0]
        except OSError as e:
            if isinstance(e, Gone):
                again = time.time() + AGAIN_SECS
            if time.time() < min(again, deadline):
                time.sleep(1)
                continue
            verdict = None
            why = SLOW if isinstance(e, socket.timeout) else NOT_CONFIRMED  # only the health check has a timeout of its own
        return ("allow", "The user confirmed this in Pointe.") if verdict == "allow" else \
            ("deny", SAID_NO if verdict == "deny" else why)


def main() -> None:
    try:
        decided = decide(json.load(sys.stdin), [int(a) for a in sys.argv[1:3]])
    except Exception:  # whatever it is, the command was not confirmed
        decided = ("deny", NOT_CONFIRMED)
    if decided is not None:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decided[0],
                                                 "permissionDecisionReason": decided[1]}}))


if __name__ == "__main__":
    main()
