"""The apps' side chat fixture is what the daemon's own model makes (pointe/sidechat.py): `Chat.status` for
/voice/status, `Chat.view` and `Chat.summary` for GET /voice/side-chat, `Pending.view` for the read-back. The Swift test
(SideChatTests.testWhatTheDaemonSendsDecodes) decodes the same file, so a field the daemon renames fails one of the
two. `python3 tests/test_side_chat_app_fixture.py --write` writes the file again."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pointe import sidechat as sc  # noqa: E402

FIXTURE = ROOT / "apps" / "PointeKit" / "Tests" / "PointeUIUnitTests" / "Fixtures" / "side-chat-daemon.json"


def captured() -> dict:
    names = {"s-bill": "billing", "s-shop": "shop"}

    def chat(state: str, why: str = "", ended: float = 0.0) -> sc.Chat:
        return sc.Chat(id="a1b2", a="s-bill", b="s-shop", names=names, said=names, topic="the retry contract for failed charges",
                       started_at=1700000000.0, state=state, why=why, turn="s-bill" if state != "ended" else "", ended_at=ended,
                       messages=[sc.Message(1, "", "s-bill", 1700000001.0, "The user's own words: the retry contract for failed charges"),
                                 sc.Message(2, "s-bill", "s-shop", 1700000060.0, "I can retry three times with backoff.", hidden=2),
                                 sc.Message(3, "s-shop", "s-bill", 1700000120.0, "Accepted. The key goes in a header.", cut=True)])

    run = chat("running")
    held = chat("waiting_yes")
    held.messages.append(sc.Message(4, "s-bill", "s-shop", 1700000180.0, "Please approve the push.", state="waits_yes"))
    held.held = {"n": 4, "sender": "s-bill", "target": "s-shop", "body": "x",
                 "line": "billing wants to tell shop: approve the push. Send it?", "at": 1700000181.0}
    done = chat("ended", why=next(iter(sc.ENDS)), ended=1700000400.0)
    done.bottom_line = "They agreed on a header. Open: who owns the migration."
    pend = sc.Pending(id="p1", line="Side chat. billing and shop, about: the retry contract for failed charges. Up to 6 "
                                    "messages and 10 minutes. Start?", at=1700000000.0)
    now = 1700000200.0
    return {"status": {"connected": True, "sessions": [], "side_chat": run.status(now), "side_chat_pending": pend.view(now)},
            "running": {"chat": run.view(now)}, "held": {"chat": held.view(now)}, "ended": {"chat": done.view(now)},
            "index": {"current": run.view(now), "pending": pend.view(now), "history": [done.summary(), run.summary()]},
            "ended_status": {"connected": True, "sessions": [], "side_chat": done.status(now), "side_chat_pending": None}}


def test_the_apps_fixture_is_what_the_daemon_makes():
    assert json.loads(FIXTURE.read_text()) == captured(), "run python3 tests/test_side_chat_app_fixture.py --write"


if __name__ == "__main__" and "--write" in sys.argv:
    FIXTURE.write_text(json.dumps(captured(), indent=1) + "\n")
