"""What each of the plugin's Claude Code hooks costs, measured: the wall time from starting the hook's command to its
exit, the way Claude Code runs it (`/bin/sh -c <command>`, the hook's JSON on stdin), against `/bin/sh -c true`
started the same way: the cost of starting any command hook at all, which Claude Code pays with or without Pointe's
code in it.

    python3 tools/hook_cost.py [--runs 300]

Each round runs every row once, in turn, so a change in the machine's load reaches every row alike; the numbers are
medians and 95th percentiles over the rounds. Throwaway state folders only (never ~/.claude-voice), Pointe not
running. docs/security/footprint.md publishes the result.
"""
from __future__ import annotations

import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pointe"))
EVENT = {"session_id": "0f6d2c1e-7a54-4c1e-9d2b-5b8f0e3a9c41", "transcript_path": "/tmp/session.jsonl", "cwd": "/tmp/project",
         "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Bash",
         "tool_input": {"command": "ls -la src && git status --short", "description": "List files and show status"}}


def main(argv: list[str]) -> int:
    from footprint import hook_script

    runs = int(argv[argv.index("--runs") + 1]) if "--runs" in argv else 300
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    commands: dict[str, list[str]] = {}
    for event, groups in hooks.items():
        for group in groups:
            for hook in group["hooks"]:
                commands.setdefault(hook["command"], []).append(event)
    with tempfile.TemporaryDirectory() as tmp:
        states = {name: Path(tmp) / name for name in ("new", "set-up", "stop-elsewhere")}
        for state in states.values():
            (state / "stop").mkdir(parents=True)
        for name in ("set-up", "stop-elsewhere"):
            (states[name] / "token").write_text("t")
            (states[name] / "daemon.pid").write_text("999999")  # a Pointe that stopped: no such process
        (states["stop-elsewhere"] / "stop" / "another-session").write_text("")
        rows = [("/bin/sh -c true: the floor, any command hook", "true", "new")]
        for state, label in (("new", "Pointe never set up"), ("set-up", "set up, Pointe not running")):
            rows += [(f"{hook_script(c)} ({', '.join(e)}), {label}", c, state) for c, e in commands.items()]
        stop = next(c for c, e in commands.items() if "PreToolUse" in e)
        rows += [("bin/voice-stop-hook, a stop waiting for another session", stop, "stop-elsewhere"),
                 ("bin/voice-stop-hook started directly, as before the check", '"${CLAUDE_PLUGIN_ROOT}"/bin/voice-stop-hook', "set-up")]
        stdin = json.dumps(EVENT).encode()
        times: dict[str, list[float]] = {name: [] for name, _, _ in rows}
        for round_ in range(runs + 10):
            for name, command, state in rows:
                env = {"HOME": tmp, "PATH": "/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(states[state]),
                       "CLAUDE_PLUGIN_ROOT": str(ROOT), "CLAUDE_VOICE_DAEMON_PORT": "7989"}
                start = time.perf_counter()
                subprocess.run(["/bin/sh", "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))], input=stdin, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if round_ >= 10:  # the first rounds warm the caches
                    times[name].append((time.perf_counter() - start) * 1000)
    floor = statistics.median(times[rows[0][0]])
    load = os.getloadavg()[0]
    print(f"{platform.platform()}, {os.cpu_count()} cores, load {load:.1f}; {runs} rounds; milliseconds\n")
    print(f"{'':74} median    p95  above the floor")
    for name, _, _ in rows:
        got = sorted(times[name])
        median, p95 = statistics.median(got), got[int(len(got) * 0.95) - 1]
        print(f"{name:74} {median:6.1f} {p95:6.1f}  {median - floor:6.1f}" if name != rows[0][0] else f"{name:74} {median:6.1f} {p95:6.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
