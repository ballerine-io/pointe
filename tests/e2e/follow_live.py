"""Live check of the follower (pointe/follow.py) on a real session you run. NOT run by the build: it reads your own
Claude Code, Codex or OpenCode session, and your turns spend on your own login.

It follows one session you name, with no call and no daemon, and prints each turn_end event as it comes. It sends
nothing to the agent and writes nothing outside a temporary folder. Then you do, in that session:
  1. a short turn that ends by itself              -> expect one event, kind done_candidate
  2. a turn you stop (Esc, Ctrl-C, or its stop)    -> expect one event, kind interrupted, and none after it
  3. a turn that starts background work and ends   -> expect one event, kind partial (Claude Code: a background
     ("run `sleep 60` in the background, then end") shell or agent; OpenCode v2.3.0+: a background job)
  4. wait for that work to finish                  -> Claude Code wakes: one more event, done_candidate
  5. (Claude Code with a Stop hook that blocks)    -> still one event per turn
Write down, per row, what printed. Every row is unverified until this has run.

  uv run --locked python -u -I tests/e2e/follow_live.py cc <path to the session's .jsonl> <its pid>
  uv run --locked python -u -I tests/e2e/follow_live.py cx <thread id>      # Codex 0.131.0+, started with --remote
  uv run --locked python -u -I tests/e2e/follow_live.py oc <session id>     # OpenCode v2.0.4+, its service running

Codex: following resumes the thread, which names this script ("pointe") as the thread's client for its later turns.
"""

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[2] / "pointe"), str(Path(__file__).resolve().parents[2])]
import follow  # noqa: E402
import harnesses  # noqa: E402
from sessions import Session  # noqa: E402


def session_for(kind: str, args: list[str]) -> Session:
    if kind == "cc":
        transcript, pid = args[0], int(args[1])
        return Session(id=Path(transcript).stem, name="live", cwd=str(Path(transcript).parent), pid=pid,
                       transcript=transcript, harness="claude-code", home=str(Path(transcript).parents[2]))
    if kind == "cx":
        return Session(id=args[0], name="live", cwd="/", pid=0, transcript="", harness="codex")
    if kind == "oc":
        return Session(id=args[0], name="live", cwd="/", pid=0, transcript="", harness="opencode")
    raise SystemExit(__doc__)


async def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    harnesses.HOST.state_dir = Path(tempfile.mkdtemp(prefix="follow-live-"))
    session = session_for(sys.argv[1], sys.argv[2:])
    adapter = harnesses.of(session)
    await adapter.probe(session)  # Codex: connects and reads its version; OpenCode: reads its version
    follower = follow.Follower()
    started = time.time()
    follower.listen(lambda e: print(f"+{e['at'] - started:7.1f}s  {e['kind']:15} turn {e['turn_id']}", flush=True))
    why = await follower.want(session, "handoff")
    if why:
        raise SystemExit(f"not followed: {why} (Codex needs 0.131.0+, OpenCode v2.0.4+)")
    print(f"following {adapter.name} {session.id}; do the five rows in the docstring. Ctrl-C ends.", flush=True)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await follower.drop(session.id)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    print(json.dumps({"checked": "by hand: compare the printed events with the five rows"}))
