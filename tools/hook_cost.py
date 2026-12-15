"""What the plugin's Claude Code hooks cost, measured: the wall time from starting a hook's command to its exit, the way
Claude Code runs a command hook (shell form: `sh -c <command>`, the event's JSON on stdin; code.claude.com/docs/en/hooks,
"Shell form"). Without the plugin no hook runs at all, so each row is Pointe's whole cost for that event; `sh -c true`
is shown too, as what any command hook costs.

    python3 tools/hook_cost.py [--runs 300]

Each round runs every row once, in turn, so a change in the machine's load reaches every row alike; the numbers are
medians and 95th percentiles over the rounds. "Per tool call" is PreToolUse then PostToolUse in the same round, summed:
what each tool call pays. The PostToolUse event carries a 256 KB tool response, as a large file read does. Throwaway
state folders only (never ~/.claude-voice), Pointe not running. docs/security/footprint.md publishes the result; CI runs
it on an otherwise idle Mac (.github/workflows/test.yml, keychain-macos).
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
sys.path.insert(0, str(ROOT))
EVENT = {"session_id": "0f6d2c1e-7a54-4c1e-9d2b-5b8f0e3a9c41", "transcript_path": "/tmp/session.jsonl", "cwd": "/tmp/project",
         "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Read",
         "tool_input": {"file_path": "/tmp/project/src/server.ts"}}
# A large tool response, as PostToolUse carries after a big Read or a long command's output.
POST = {**EVENT, "hook_event_name": "PostToolUse", "tool_response": {"type": "text", "file": {
    "filePath": "/tmp/project/src/server.ts", "content": "export const line = 'x'.repeat(60);\n" * 7000}}}


# An ordinary command, and one on the list of pointe/risky.py, in a session Pointe started to skip permission prompts.
BASH = {**EVENT, "permission_mode": "bypassPermissions", "tool_name": "Bash", "tool_input": {"command": "npm test -- --run cart"}}
RISKY = {**BASH, "tool_input": {"command": "git push --force origin main"}}


def main(argv: list[str]) -> int:
    from pointe.footprint import hook_script

    runs = int(argv[argv.index("--runs") + 1]) if "--runs" in argv else 300
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    command = {event: [h["command"] for g in groups for h in g["hooks"]] for event, groups in hooks.items()}
    small, large = json.dumps(EVENT).encode(), json.dumps(POST).encode()
    with tempfile.TemporaryDirectory() as tmp:
        states = {name: Path(tmp) / name for name in ("new", "set-up", "stop-elsewhere")}
        for state in states.values():
            (state / "stop").mkdir(parents=True)
        for name in ("set-up", "stop-elsewhere"):
            (state := states[name]).joinpath("token").write_text("t")
            state.joinpath("daemon.pid").write_text("999999\n")  # a Pointe that stopped: no such process
        # a stop waiting for another session, left by a running daemon (bin/voice-stop-hook checks its pid)
        daemon = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)", "pointe/daemon.py"])
        (states["stop-elsewhere"] / "stop" / "another-session").write_text(f"{time.time()} {daemon.pid}\n")
        pre, post = command["PreToolUse"][0], command["PostToolUse"][0]
        rows = [("sh -c true: any command hook, for comparison", "true", "new", small),
                ("PreToolUse, stop hook, no stop waiting", pre, "new", small),
                ("PostToolUse, stop hook, no stop waiting, 256 KB event", post, "new", large),
                ("PreToolUse, a stop waiting for another session", pre, "stop-elsewhere", small),
                ("PreToolUse, the stop hook's script started directly (before the check)",
                 '"${CLAUDE_PLUGIN_ROOT}"/bin/voice-stop-hook', "set-up", small)]
        for state, label in (("new", "never set up"), ("set-up", "set up, Pointe stopped")):
            rows += [(f"{event}, {hook_script(c)}, {label}", c, state, small)
                     for event in ("PermissionRequest", "SessionStart") for c in command[event]]
        risky = str(ROOT / "bin" / "voice-risky-hook")
        rows += [("PreToolUse on Bash, voice-risky-hook, an ordinary command", risky, "set-up", json.dumps(BASH).encode()),
                 ("PreToolUse on Bash, voice-risky-hook, a listed one, Pointe stopped", risky, "set-up", json.dumps(RISKY).encode())]
        times: dict[str, list[float]] = {name: [] for name, *_ in rows}
        times["Per tool call: PreToolUse + PostToolUse"] = []
        try:
            for round_ in range(runs + 10):
                for name, cmd, state, stdin in rows:
                    env = {"HOME": tmp, "PATH": "/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(states[state]),
                           "CLAUDE_PLUGIN_ROOT": str(ROOT), "CLAUDE_VOICE_DAEMON_PORT": "7989"}
                    start = time.perf_counter()
                    subprocess.run(["/bin/sh", "-c", cmd.replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))], input=stdin, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if round_ >= 10:  # the first rounds warm the caches
                        times[name].append((time.perf_counter() - start) * 1000)
                if round_ >= 10:
                    times["Per tool call: PreToolUse + PostToolUse"].append(times[rows[1][0]][-1] + times[rows[2][0]][-1])
        finally:
            daemon.kill()
    print(f"{platform.platform()}, {os.cpu_count()} cores, load {os.getloadavg()[0]:.1f}; {runs} rounds; milliseconds\n")
    print(f"{'':76} median    p95")
    for name, got in times.items():
        got = sorted(got)
        print(f"{name:76} {statistics.median(got):6.1f} {got[int(len(got) * 0.95) - 1]:6.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
