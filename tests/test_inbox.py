"""The inbox's data (pointe/inbox.py, docs/features/inbox.md): "Done since" from the attention store's `done` events,
served at GET /voice/inbox, and the words the page and the apps share. Offline: no model, no network.

The page's side is tests/test_inbox_page.py; the Mac's is apps/PointeKit/Tests/PointeUIUnitTests/InboxTests.swift.

uv run pytest -q tests/test_inbox.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import attention  # noqa: E402
from pointe import guards  # noqa: E402
from pointe import inbox  # noqa: E402
from test_attention import AUTH, two  # noqa: E402,F401  (two: a store of this test's own, two sessions)
from test_orchestrator import d  # noqa: E402,F401  (d: the daemon)


def test_done_since_is_one_line_per_session_newest_first_with_its_turns(tmp_path):
    store = attention.Store(tmp_path)
    store.done("billing", "session", at=1000.0)
    store.done("shop", "session", at=1100.0)
    store.done("billing", "session", at=1200.0)
    store.done("billing", "session", machine="devbox", at=1250.0)  # another machine's billing is another session
    store.done("docs", "session", at=900.0)  # before the user last looked
    got = inbox.view(store.reader(), 950.0, now=2000.0)
    assert [(g["session"], g["machine"], g["turns"], g["first_at"], g["last_at"]) for g in got["done"]] == [
        ("billing", "devbox", 1, 1250.0, 1250.0), ("billing", "", 2, 1000.0, 1200.0), ("shop", "", 1, 1100.0, 1100.0)]
    assert got["since"] == 950.0 and got["epoch"] == store.epoch and got["seq"] == store.seq


def test_a_turn_told_late_is_news_now_and_says_when_it_ended(tmp_path):
    """The user looked after it ended and before Pointe told it: it is still listed, with its own time."""
    store = attention.Store(tmp_path)
    store.done("billing", "session", at=1200.0, ended=700.0)
    store.done("billing", "session", at=1300.0, ended=1299.0)
    (line,) = inbox.view(store.reader(), 950.0, now=2000.0)["done"]
    assert (line["turns"], line["first_at"], line["last_at"]) == (2, 700.0, 1299.0)
    assert inbox.view(store.reader(), 1400.0, now=2000.0)["done"] == []


def test_a_since_in_the_future_or_not_a_number_reads_as_now(tmp_path):
    store = attention.Store(tmp_path)
    store.done("billing", "session", at=1000.0)
    for since in (5000.0, float("nan"), float("inf")):
        assert inbox.view(store.reader(), since, now=2000.0) == {"since": 2000.0, "done": [], "epoch": store.epoch,
                                                                    "seq": store.seq}


def test_done_since_keeps_names_and_times_only(tmp_path):
    store = attention.Store(tmp_path)
    store.done("billing", "session", at=1000.0)
    (line,) = inbox.view(store.reader(), 0, now=2000.0)["done"]
    assert set(line) == {"session", "session_id", "machine", "source", "turns", "first_at", "last_at"}


def test_the_route_serves_what_finished_and_takes_the_phones_key(d, two):
    client, _ = two
    attention.finished(d.ATTENTION, next(s for s in d.REGISTRY.sessions.values() if s.name == "river-lantern"))
    got = client.get("/voice/inbox", params={"since": 0}, headers=AUTH).json()
    assert [(g["session"], g["turns"]) for g in got["done"]] == [("river-lantern", 1)]
    assert client.get("/voice/inbox", params={"since": 4e9}, headers=AUTH).json()["done"] == []  # since later than now: now
    assert guards.phone_path("/voice/inbox")


def test_the_route_is_behind_the_same_lock_as_the_rest(d, two):
    from fastapi.testclient import TestClient

    stranger = TestClient(d.app, base_url="http://127.0.0.1:7860")
    assert stranger.get("/voice/inbox").status_code == stranger.get("/voice/status").status_code == 403
    assert stranger.get("/voice/inbox", headers={"authorization": "Bearer nope"}).status_code == 403


# ---------- the words: one set, on the page and in the apps ----------

def page_copy() -> dict:
    page = (ROOT / "pointe" / "ui_inbox.html").read_text()
    block = page[page.index("const INBOX_COPY = {"):]
    block = block[:block.index("};")]
    return {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block)}


def app_copy() -> dict:
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "Inbox.swift").read_text()
    block = swift[swift.index("enum InboxCopy"):]
    block = block[:block.index("\n}\n")]
    return dict(re.findall(r'static let (\w+) = "((?:[^"\\]|\\.)*)"', block))


def camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(w.title() for w in rest)


def test_the_page_and_the_apps_say_the_same_words():
    want = {camel(k): v for k, v in inbox.COPY.items()}
    assert page_copy() == want
    assert app_copy() == want


def test_no_word_a_reported_card_uses_says_approve():
    for key in ("asks", "at_terminal", "failed", "stopped_at", "replied", "reply", "hear_it", "dismiss", "not_held", "its_words"):
        assert "approv" not in inbox.COPY[key].lower(), key


def test_no_em_dash_in_the_words():
    assert not any("—" in v for v in inbox.COPY.values())


def test_both_pages_say_the_hidden_part_line_word_for_word():
    """A request with a masked part (inbox.HIDDEN): the page card and the inbox say the inbox's own line."""
    for page in ("ui.html", "ui_inbox.html"):
        text = (ROOT / "pointe" / page).read_text().replace("\\'", "'")
        assert f"'{inbox.HIDDEN}'" in text, page
