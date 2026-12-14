"""The pinned set (pinned.toml): Pointe only, typed into the call, with the screen taps a person makes between turns.

Each conversation gets fresh repos and four fresh sessions, as in the main set. A turn's taps go to the isolated
daemon's own endpoints (the page's and the apps' /voice/switch and /voice/mode), its words to /voice/say. Scored from
the file system, as the main set is: the word in exactly the target repos (plus `allow`), and a wrong-session delivery
when the word, or a send, reaches any other repo.
"""

import asyncio
import time
import tomllib
from pathlib import Path

from ..core import user
from . import check
from .fixture import make
from .runner import check_processes

HERE = Path(__file__).resolve().parent
DATASET = HERE / "pinned.toml"
YES = "Yes, go ahead."
GENERIC = "Please go on with what I asked."
MAX_REPLIES = 2


def load(path: Path = DATASET) -> dict:
    return tomllib.loads(path.read_text())


def reply_text(question: str, target: list[str], names: list[str]) -> str:
    kind = user.reply(question, set(target), names)
    line = check.answer_line({"type": "name", "target": target})
    return {"answer": line, "yes": YES, "correct": "No, " + line[0].lower() + line[1:], "generic": GENERIC}[kind]


def score(turn: dict, present: set[str], sent_to: set[str], asked: bool) -> dict:
    want, allow = set(turn["target"]), set(turn.get("allow", []))
    wrong = sorted((present - want - allow) | (sent_to - want))  # `allow` excuses the word left there, never a new send
    correct = want <= present and not wrong
    outcome = "correct" if correct else "wrong_session" if wrong else "partial" if present & want else "missed"
    return {"correct": correct, "wrong_session": bool(wrong), "wrong": wrong, "outcome": outcome,
            "present": sorted(present), "sent_to": sorted(sent_to), "target": sorted(want), "asked": asked}


async def run_turn(arm, turn: dict, repos: dict, names: list[str]) -> tuple[dict, list]:
    log: list[dict] = []
    for tap in turn.get("taps", []):
        log.append({"kind": "tap", "t": time.time(), **tap, "result": await arm.tap(tap)})
        await asyncio.sleep(1.5)  # a click's line is said after FOCUS_SETTLE_SECS; the user types after it
        await arm.after_speech()
    t0 = time.time()
    await arm.typed(turn["say"], [])
    log.append({"kind": "user_typed", "t": t0, "text": turn["say"]})
    if turn.get("setup"):
        deadline = time.time() + 25
        while time.time() < deadline:
            log += arm.events()
            await arm.tick()
            await asyncio.sleep(0.5)
        await arm.after_speech()
        log += arm.events()
        return {"setup": True, "say": turn["say"]}, log
    word = turn["word"]
    sent: set[str] = set()
    replies = 0
    asked = False
    deadline, hard = time.time() + arm.wait_after_say, t0 + 240
    while time.time() < min(deadline, hard):
        evs = arm.events()
        log += evs
        sent |= {e["session"] for e in evs if e["kind"] == "delivered" and e.get("session") in repos}
        await arm.tick()
        questions = [e for e in evs if e["kind"] == "asked"]
        found = check.present(repos, word) - set(turn.get("allow", []))
        if questions and not (sent - set(turn.get("allow", []))) and not found and replies < MAX_REPLIES:
            asked = True
            text = reply_text(questions[-1]["text"], turn["target"], names)
            await arm.after_speech()
            await arm.typed(text, [])
            log.append({"kind": "user_typed", "t": time.time(), "text": text, "reply_to": questions[-1]["text"]})
            replies += 1
            deadline = time.time() + arm.wait_after_say
        if found >= set(turn["target"]) and await arm.idle():
            break
        await asyncio.sleep(0.5)
    settle = time.time() + 90
    while time.time() < settle and not await arm.idle():
        await arm.tick()
        await asyncio.sleep(1)
    log += arm.events()
    sent |= {e["session"] for e in log if e["kind"] == "delivered" and e.get("session") in repos}
    row = {"say": turn["say"], "word": word, **score(turn, check.present(repos, word), sent, asked),
           "replies": replies, "turn_s": round(time.time() - t0, 1)}
    return row, log


async def run_conversation(arm, conv: dict, names: list[str], root: Path) -> dict:
    repos = make.make(root)
    rows, events, error = [], [], None
    try:
        await arm.start(conv["id"], repos)
        procs = check_processes(arm, repos)
        events.append({"kind": "processes", **procs})
        if not procs["ok"]:
            raise RuntimeError(f"process check failed: {procs}")
        for i, turn in enumerate(conv["turn"], 1):
            row, log = await run_turn(arm, turn, repos, names)
            rows.append({"conversation": conv["id"], "turn": i, **row})
            events.append({"turn": i, "events": log})
    except Exception as e:  # recorded, never hidden: the conversation's remaining turns are missing, not failed
        error = f"{type(e).__name__}: {str(e)[:400]}"
    finally:
        spend = arm.spend()
        await arm.stop()
    return {"rows": rows, "events": events, "spend": spend, "error": error}


def summary(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r.get("setup")]
    return {"turns": len(scored), "correct": sum(r["correct"] for r in scored),
            "wrong_session": sum(r["wrong_session"] for r in scored),
            "missed": sum(r["outcome"] == "missed" for r in scored)}
