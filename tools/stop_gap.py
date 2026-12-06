"""How much later a spoken stop would land with the stop hook on PreToolUse only, from Claude Code's own transcripts:
each tool's run time (its tool_use to its tool_result) and the model's time before the next tool of the same turn (that
tool_result to the next tool_use). Reads only those timestamps.

    python3 tools/stop_gap.py [N]      the N most recent transcripts under ~/.claude/projects (default 200)

A stop lands at the next hook. With PreToolUse and PostToolUse, a stop said while a tool runs lands when the tool ends,
and one said while the model writes lands before the next tool starts. With PreToolUse only, the first waits for the
model's next gap too; with PostToolUse only, the second lets one more tool run. docs/security/footprint.md publishes the
result and the choice it led to.
"""
from __future__ import annotations

import glob
import json
import os
import statistics
import sys
from datetime import datetime


def _at(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def pairs(path: str) -> list[tuple[float, float]]:
    """(a tool's run time, the model's time after it before the next tool of the turn), in seconds."""
    out, started, ended = [], {}, None
    for line in open(path, errors="replace"):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = (entry.get("message") or {}).get("content") if isinstance(entry.get("message"), dict) else None
        if entry.get("isSidechain") or "timestamp" not in entry:
            continue
        if not isinstance(content, list):
            ended = None if entry.get("type") == "user" else ended  # a prompt typed: a new turn
            continue
        at = _at(entry["timestamp"])
        for block in (b for b in content if isinstance(b, dict)):
            if block.get("type") == "tool_use":
                if ended is not None:
                    out.append((ended[1], at - ended[0]))
                    ended = None
                started[block.get("id")] = at
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in started:
                ended = (at, at - started.pop(block["tool_use_id"]))
            elif block.get("type") == "text" and entry.get("type") == "user":
                ended = None
    return [(run, gap) for run, gap in out if 0 <= run < 3600 and 0 <= gap < 600]


def main(argv: list[str]) -> int:
    count = int(argv[0]) if argv else 200
    files = sorted(glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")), key=os.path.getmtime)[-count:]
    got = [p for f in files for p in pairs(f)]
    if not got:
        print("no transcripts with two tools in one turn")
        return 1
    runs, gaps = sorted(r for r, _ in got), sorted(g for _, g in got)
    tools, model = sum(runs), sum(gaps)
    print(f"{len(files)} transcripts, {len(got)} tool calls followed by another in the same turn")
    print(f"tool run time: median {statistics.median(runs):.1f} s, 90th percentile {runs[int(len(runs) * .9)]:.1f} s")
    print(f"model time before the next tool: median {statistics.median(gaps):.1f} s, 90th percentile "
          f"{gaps[int(len(gaps) * .9)]:.1f} s")
    print(f"share of a turn's time spent in tools: {tools / (tools + model):.0%}")
    print(f"a stop said at a random moment of a turn, PreToolUse only: {sum(r * g for r, g in got) / (tools + model):.1f} s "
          "later on average")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
