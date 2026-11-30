"""The direct conversation, live (docs/features/direct-conversation.md): a real voice daemon (bench/agents/voice.py,
words in as text, the real mouth) in a direct conversation with the lab's OpenClaw and Hermes Agent on loopback.
Never an agent that is not on 127.0.0.1, never the live Pointe (a throwaway /tmp state folder and free ports).

    python3 bench/agents/direct.py <evidence folder> [--turns 8] [--openclaw URL] [--hermes URL]

For each agent: enter by voice (nothing is sent), questions in English and in Hebrew, words added to a running turn,
a stop, leave. It checks, turn by turn: the words reached the agent byte for byte, the reply was read as written (no
line of Pointe's between), Hebrew in gave Hebrew out, no sentence went to the mouth twice. The times are the daemon's
own `turn timing` lines: `agent_submit` after the turn was taken, and the first sound after the first sentence.
"""

import argparse
import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[0:0] = [str(ROOT / "tests"), str(Path(__file__).resolve().parent)]
from fleet import until  # noqa: E402
from live import Call, Transcript, Voice, mirror, replies  # noqa: E402

LOOPBACK = re.compile("^" + re.escape("http://127.0.0.1") + r":\d+$")  # the address whole: the egress gate reads its host
ENGLISH = ["What is the capital of Portugal?", "Name one moon of Jupiter.", "What is seven times eight?",
           "Which planet is the largest?", "What colour is a ripe banana?", "How many days are in a week?",
           "What is the opposite of hot?", "Name one ocean."]
HEBREW = ["מה בירת צרפת?", "כמה זה שלוש ועוד ארבע?", "איזה יום בא אחרי יום שני?", "מה הצבע של השמיים ביום בהיר?",
          "כמה רגליים יש לכלב?", "מה ההפך מגדול?", "איזו עונה באה אחרי החורף?", "כמה חודשים יש בשנה?"]
FIXED = ("Back.", "Stopped.", "Say back to leave.", "is still working.", "It is on your screen.", "חזרתי.", "עצרתי.")


class DirectVoice(Voice):
    def env(self) -> dict:
        env = super().env()
        env.update(CLAUDE_VOICE_MOUTH="elevenlabs:eleven_v4_turbo", POINTE_AGENTS_MOUTH="1")
        return env


class MouthCall(Call):
    """The page's side of a call with no microphone and the mouth on (live.py's reads only): the audio is dropped."""

    async def _hold(self) -> None:
        import asyncio

        from websockets.asyncio.client import connect

        self._loop, self._stop = asyncio.get_running_loop(), asyncio.Event()
        try:
            async with connect(f"ws://127.0.0.1:{self.voice.port}/voice/call", max_size=None,
                               additional_headers={"Authorization": f"Bearer {self.voice.token}"}) as ws:
                self.connected.set()
                reader = asyncio.ensure_future(self._drain(ws))
                await self._stop.wait()
                reader.cancel()
        except Exception as e:
            self.failed = f"{type(e).__name__}: {e}"
            self.connected.set()


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def timings(log: Path) -> list[dict]:
    out = []
    for line in log.read_text(errors="replace").splitlines():
        if "turn timing: " in line:
            try:
                out.append(json.loads(line.split("turn timing: ", 1)[1]))
            except ValueError:
                pass
    return [t for t in out if "agent_submit" in t]


def direct(voice) -> dict:
    return voice.status().get("direct") or {}


def ask(voice, tr, sid: str, words: str, secs: float = 180) -> dict:
    """One spoken turn: the words go in, and the reply that follows is waited for until its said part was handed over."""
    before, sent = len(replies(voice.state, sid)), len([e for e in mirror(voice.state, sid) if e["type"] == "user"])
    tr.say(words)
    until(f"the words reached {sid}", lambda: len([e for e in mirror(voice.state, sid) if e["type"] == "user"]) > sent, 30)
    until(f"{sid} replied", lambda: len(replies(voice.state, sid)) > before, secs)
    until("the reply is in the ledger, whole", lambda: any(r["final"] and r["state"] in ("speaking", "heard", "shown")
                                                           for r in direct(voice).get("replies", [])[-1:]), 30)
    until("the mouth is quiet", lambda: direct(voice).get("state") != "speaking" and voice.status().get("speaking") != "bot", 60)
    time.sleep(0.4)
    got = [e for e in mirror(voice.state, sid) if e["type"] == "user"][-1]["message"]["content"]
    record = direct(voice)["replies"][-1]
    return {"words": words, "message": got, "byte_equal": got.split("] ", 1)[-1].encode() == words.encode()
            if not got.startswith("[Pointe voice brief") else got.endswith("] " + words),
            "reply": replies(voice.state, sid)[-1], "said": [s["text"] for s in record["sentences"]],
            "screen": record["screen"], "how": record["how"], "said_twice": direct(voice).get("said_twice")}


def run_agent(voice, tr, name: str, turns: int) -> dict:
    sid, out = f"agent-{name}", {"turns": []}
    sent_before = len(mirror(voice.state, sid))
    tr.mark(f"{name}: enter by voice")
    tr.say(f"Talk to {name}.")
    until(f"in a conversation with {name}", lambda: direct(voice).get("agent") == name, 30)
    time.sleep(1.0)
    out["nothing_sent_on_entry"] = len(mirror(voice.state, sid)) == sent_before
    for words in (ENGLISH[:turns] + HEBREW[:turns]):
        row = ask(voice, tr, sid, words)
        row["hebrew_in"] = bool(re.search(r"[֐-׿]", words))
        row["hebrew_out"] = bool(re.search(r"[֐-׿]", " ".join(row["said"]) or row["reply"]))
        out["turns"].append(row)
        print(f"   {name}: {row['said'] or row['reply'][:80]!r}", flush=True)
    tr.mark(f"{name}: words added to a running turn")
    before = len(replies(voice.state, sid))
    tr.say("Write four short sentences about rivers.")
    time.sleep(1.2)
    tr.say("Also end with the single word PINEAPPLE.")
    until(f"{name} answered the turn", lambda: len(replies(voice.state, sid)) > before, 180)
    time.sleep(3)
    added = [e for e in mirror(voice.state, sid) if e["type"] == "user" and e.get("pointeAdded")]
    out["steer"] = {"added_to_the_running_turn": bool(added), "replies": len(replies(voice.state, sid)) - before,
                    "pineapple": "PINEAPPLE" in " ".join(replies(voice.state, sid)[before:]).upper()}
    until("the mouth is quiet", lambda: voice.status().get("speaking") != "bot", 90)
    tr.mark(f"{name}: stop while it works")
    before = len(replies(voice.state, sid))
    since = tr.last_id()
    tr.say("Write a three hundred word essay about mountains.")
    time.sleep(1.5)
    began = time.time()
    tr.say("stop")
    said = tr.wait_bot(since, lambda t: "Stopped" in t or "could not stop" in t, secs=30, quiet=1.0)
    out["stop"] = {"said": said, "secs": round(time.time() - began, 2), "stopped": "Stopped." in said}
    time.sleep(3)
    out["stop"]["essay_read"] = any("mountain" in " ".join(s["text"] for s in r["sentences"]).lower() and r["state"] == "heard"
                                    for r in direct(voice).get("replies", [])[-1:])
    tr.mark(f"{name}: leave")
    tr.say("back")
    until("back in orchestrator mode", lambda: voice.status().get("mode") == "orchestrator", 30)
    time.sleep(2)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence")
    parser.add_argument("--turns", type=int, default=8)
    parser.add_argument("--openclaw", default="http://127.0.0.1:18789")
    parser.add_argument("--hermes", default="http://127.0.0.1:18642")
    args = parser.parse_args()
    assert LOOPBACK.match(args.openclaw) and LOOPBACK.match(args.hermes), "the lab agents on loopback only"
    out = Path(args.evidence)
    out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="pointe-direct-proof-", dir="/tmp"))
    voice = DirectVoice(root, {"openclaw": "pointe-lab.openclaw-gateway-token", "hermes": "pointe-lab.hermes-api-key"},
                        out / "calls.jsonl")
    (voice.state / "agents.json").write_text(json.dumps({"agents": [
        {"name": "openclaw", "kind": "openclaw", "url": args.openclaw, "agent": "", "added": time.time()},
        {"name": "hermes", "kind": "hermes", "url": args.hermes, "agent": "", "added": time.time() + 1}]}))
    (voice.state / "agents.json").chmod(0o600)
    tr = Transcript(voice, out / "transcript.md")
    results: dict = {"state": str(voice.state)}
    call = None
    try:
        voice.start()
        voice.post("/voice/prefs", {"agents.on": True})
        until("both agents are sessions", lambda: {"openclaw", "hermes"} <= {s["name"] for s in voice.status()["sessions"]}, 60)
        call = MouthCall(voice).open()
        tr.mark("the call opens")
        tr.wait_bot(-1, secs=60)
        for name in ("hermes", "openclaw"):
            results[name] = run_agent(voice, tr, name, args.turns)
    finally:
        tr.poll()
        tr.write()
        if call is not None:
            try:
                call.close()
            except Exception:
                pass
        log = voice.state.parent / f"{voice.name}.log"
        rows = timings(log) if log.exists() else []
        voice.stop()
        if log.exists():
            (out / "daemon.log").write_text(log.read_text(errors="replace"))
    submit = [t["agent_submit"] - t.get("settled", 0) for t in rows]
    start = [t["first_sound"] - t["first_sentence"] for t in rows if "first_sound" in t and "first_sentence" in t]
    turns = [row for name in ("hermes", "openclaw") for row in results.get(name, {}).get("turns", [])]
    results["bars"] = {
        "turns": len(turns),
        "words_reach_the_agent_ms": {"n": len(submit), "median": statistics.median(submit) if submit else None,
                                     "p90": pct(submit, 0.9) if submit else None, "max": max(submit, default=None)},
        "reply_starts_after_first_text_ms": {"n": len(start), "median": statistics.median(start) if start else None,
                                             "p95": pct(start, 0.95) if start else None, "max": max(start, default=None)},
        "byte_equal": sum(1 for t in turns if t["byte_equal"]), "said_twice": max((t["said_twice"] or 0 for t in turns), default=0),
        "hebrew_in_hebrew_out": f"{sum(1 for t in turns if t['hebrew_in'] and t['hebrew_out'])} of {sum(1 for t in turns if t['hebrew_in'])}",
        "english_in_english_out": f"{sum(1 for t in turns if not t['hebrew_in'] and not t['hebrew_out'])} of {sum(1 for t in turns if not t['hebrew_in'])}",
        "middleman_lines": [t["text"] for t in tr.turns.values() if t["who"] == "assistant"
                            and re.search(r"\bI asked\b|\bshe says\b|\bit says\b|\bI'll ask\b|\bsent to\b", t["text"], re.I)],
    }
    (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
    (out / "timings.json").write_text(json.dumps(rows, indent=1))
    print(json.dumps(results["bars"], indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
