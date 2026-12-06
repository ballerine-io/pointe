"""Sinks (pointe/sinks.py, docs/features/alerts.md "ntfy, Telegram and webhooks"): one message per item that needs the
user, through ntfy, Telegram or a webhook, never while the user is at the Mac, and no route back. Offline: every post
goes to a fake endpoint in this process, and the Keychain is a dict (conftest.py turns sinks.SYSTEM off besides).

uv run pytest -q tests/test_sinks.py
"""

import ast
import asyncio
import hashlib
import hmac
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
import attention  # noqa: E402
import mac  # noqa: E402
import prefs as prefs_mod  # noqa: E402
import sinks  # noqa: E402

CREDENTIAL = "sk-proj-abcdefghijklmnop1234567890"


class Secrets:
    """The Keychain, as a dict. Counts reads: a sink that is off never reads one."""

    def __init__(self, **saved):
        self.saved, self.reads = dict(saved), 0

    def get(self, name):
        self.reads += 1
        return self.saved.get(name)

    def save(self, name, value):
        self.saved[name] = value

    def forget(self, name):
        self.saved.pop(name, None)


class Endpoint:
    """Every sink's server: records each post and answers with the next status in `script` (then 200). A status that
    is an exception is raised, as a network error is."""

    def __init__(self, *script):
        self.posts, self.script, self.gate = [], list(script), None

    async def __call__(self, post):
        self.posts.append(post)
        if self.gate is not None:
            await self.gate.wait()
        status = self.script.pop(0) if self.script else 200
        if isinstance(status, BaseException):
            raise status
        return status


class Rig:
    def __init__(self, tmp_path, *, on=("ntfy",), secrets=None, endpoint=None, folder=None):
        self.folder = folder or tmp_path
        self.store = attention.Store(self.folder)
        self.prefs = prefs_mod.Prefs(self.folder / "prefs.json")
        changes = {f"sinks.{n}": True for n in on}
        if "ntfy" in on:
            changes["sinks.ntfy_topic"] = "pointe-test-topic"
        if "telegram" in on:
            changes["sinks.telegram_chat"] = "12345"
        self.prefs.update(changes)
        self.secrets = secrets if secrets is not None else Secrets(telegram="1:bot-token", webhook="https://hooks.example/abc")
        self.endpoint = endpoint or Endpoint()
        self.away, self.quiet, self.bodies, self.sleeps = True, set(), {}, []

        async def at_mac():
            return not self.away

        async def sleep(secs):
            self.sleeps.append(secs)

        self.sinks = sinks.Sinks(self.store.reader(), prefs=self.prefs, folder=self.folder, at_mac=at_mac, live=self.live,
                                 secrets=self.secrets, post=self.endpoint, sleep=sleep)

    def live(self):
        """The status entries, as daemon._attention gives them: each joined to its item."""
        return [{"item": i.id, "kind": i.kind, "title": i.title, "body": self.bodies.get(i.id, i.body),
                 "quiet": i.id in self.quiet} for i in self.store.open_items()]

    def open(self, key="k1", kind="question", **fields):
        trust = "held" if kind == "permission" else "reported"
        return self.store.open(kind=kind, trust=trust, source="session", action_digest=self.store.digest(key=key), key=key,
                               session="billing", session_id="s-billing",
                               title=fields.pop("title", "billing needs approval" if trust == "held" else "billing needs you"),
                               body=fields.pop("body", "Bash: open Pointe to see the exact request"), **fields)

    def start(self):
        self.sinks._wake = asyncio.Event()
        self.sinks._catch_up()
        self.sinks._unlisten = self.store.reader().listen(self.sinks._heard)

    async def round(self):
        await self.sinks.tick()
        await asyncio.gather(*list(self.sinks._tasks))

    def sent(self, sink=None):
        return [json.loads(p.body) for p in self.endpoint.posts if sink is None or p.sink == sink]


def run(coro):
    return asyncio.run(coro)


# ---------- one message per item ----------

def test_one_post_per_item_on_opened_only(tmp_path):
    async def go():
        rig = Rig(tmp_path, on=sinks.NAMES)
        rig.start()
        item = rig.open()
        await rig.round()
        assert sorted(p.sink for p in rig.endpoint.posts) == ["ntfy", "telegram", "webhook"], "one post per sink"
        rig.open()  # the same key again: the item as it is, no event
        rig.store.close_item(item.id, "expired")
        rig.open()  # seen again: reopened, which is not news
        await rig.round()
        await rig.round()
        assert len(rig.endpoint.posts) == 3
        rig.open(key="k2")
        await rig.round()
        assert len(rig.endpoint.posts) == 6, "a new item is a new message"
    run(go())


def test_the_first_start_posts_nothing_that_waited_already(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        rig.open()
        rig.start()
        await rig.round()
        assert rig.endpoint.posts == []
        rig.open(key="k2")
        await rig.round()
        assert len(rig.endpoint.posts) == 1
    run(go())


def test_the_worker_posts_on_its_own(tmp_path):
    """Through start(): the listener queues, the loop posts, and stop() ends it."""
    async def go():
        rig = Rig(tmp_path)
        rig.sinks.start()
        rig.open()
        for _ in range(200):
            if rig.endpoint.posts:
                break
            await asyncio.sleep(0.01)
        await rig.sinks.stop()
        assert len(rig.endpoint.posts) == 1
    run(go())


# ---------- quiet at the Mac ----------

def test_nothing_is_posted_while_the_mac_had_input_in_the_last_minute(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        rig.start()
        rig.away = False
        rig.open()
        await rig.round()
        await rig.round()
        assert rig.endpoint.posts == [], "held while the user is at the Mac"
        rig.away = True
        await rig.round()
        assert len(rig.endpoint.posts) == 1, "posted once the user left, since it still waits"
    run(go())


def test_an_item_answered_while_held_is_never_posted(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        rig.start()
        rig.away = False
        item = rig.open()
        await rig.round()
        rig.store.answer(item.id, digest=item.action_digest, decision="reply", principal="owner", via="page", text="ok")
        rig.away = True
        await rig.round()
        assert rig.endpoint.posts == [] and item.id in rig.sinks.done
    run(go())


def test_a_quiet_entry_is_held_and_a_dismissed_one_is_not_posted(tmp_path):
    """A night shift's blocker (the entry's `quiet`) waits for morning; an item with no live entry (dismissed on a
    screen) is never posted."""
    async def go():
        rig = Rig(tmp_path)
        rig.start()
        night = rig.open(key="night")
        rig.quiet.add(night.id)
        await rig.round()
        assert rig.endpoint.posts == []
        rig.quiet.clear()
        await rig.round()
        assert len(rig.endpoint.posts) == 1
        gone = rig.open(key="gone")
        rig.live = lambda: []
        rig.sinks._live = rig.live
        await rig.round()
        assert len(rig.endpoint.posts) == 1 and gone.id in rig.sinks.pending
    run(go())


@pytest.mark.parametrize("idle, at", [(0.0, True), (59.0, True), (61.0, False), (None, False)])
def test_at_the_mac_is_the_alerts_rule_read_fresh(idle, at):
    """mac.AT_MAC_SECS, the rule the phone's alerts follow, read now when no status poll kept it fresh."""
    reads = []

    async def read():
        reads.append(1)
        return idle

    async def go():
        clock = mac.IdleClock(read=read, clock=lambda: 1000.0)
        assert await clock.at_mac() is at
        assert await clock.at_mac() is at and len(reads) == 1, "a fresh reading is not read again"
    run(go())


# ---------- what a message says ----------

def test_fixed_words_by_default_and_the_read_out_only_when_set(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        rig.start()
        a = rig.open(key="a", kind="permission")
        rig.bodies[a.id] = "run: npm test"
        await rig.round()
        assert rig.sent()[-1]["title"] == "billing needs approval"
        assert rig.sent()[-1]["message"] == "Bash: open Pointe to see the exact request"
        rig.prefs.update({"sinks.readout": True})
        b = rig.open(key="b", kind="permission")
        rig.bodies[b.id] = "run: npm test"
        await rig.round()
        assert rig.sent()[-1]["message"] == "run: npm test"
    run(go())


@pytest.mark.parametrize("words", [f"run: export OPENAI_API_KEY={CREDENTIAL}",
                                   f'run: curl -H "Authorization: Bearer {CREDENTIAL}" https://api.example',
                                   "run: rm -rf ‮/tmp"])
def test_a_credential_like_request_sends_only_the_fixed_words(tmp_path, words):
    async def go():
        rig = Rig(tmp_path, on=sinks.NAMES)
        rig.prefs.update({"sinks.readout": True})
        rig.start()
        item = rig.open(kind="permission")
        rig.bodies[item.id] = words
        await rig.round()
        assert len(rig.endpoint.posts) == 3
        for post in rig.endpoint.posts:
            text = post.body.decode()
            assert CREDENTIAL not in text and "‮" not in text and "\\u202e" not in text
            assert "Bash: open Pointe to see the exact request" in text
    run(go())


def test_each_sink_post_has_its_shape():
    m = sinks.Message(item="abc", kind="permission", title="billing needs approval", body="Bash: open Pointe", link=sinks.LINK)
    ntfy = sinks.ntfy_post("https://ntfy.example/", "pointe-t", None, m)
    assert ntfy.url == "https://ntfy.example/" and "Authorization" not in ntfy.headers
    assert json.loads(ntfy.body) == {"topic": "pointe-t", "title": "billing needs approval", "message": "Bash: open Pointe",
                                     "priority": 4, "click": "pointe://open"}
    assert sinks.ntfy_post(sinks.NTFY_SERVER, "t", "tk_secret", m).headers["Authorization"] == "Bearer tk_secret"
    tg = sinks.telegram_post("1:bot", "-100", m)
    assert tg.url == "https://api.telegram.org/bot1:bot/sendMessage"
    assert json.loads(tg.body)["text"] == "billing needs approval\nBash: open Pointe", "Telegram links no pointe://"
    linked = sinks.Message(**{**m.__dict__, "link": "https://mac.example.ts.net/voice"})
    assert json.loads(sinks.telegram_post("1:bot", "-100", linked).body)["text"].endswith("\nhttps://mac.example.ts.net/voice")
    hook = sinks.webhook_post("https://hooks.example/x", "s3cret", m, 5.0)
    body = json.loads(hook.body)
    assert body["source"] == "pointe" and body["item"] == "abc" and body["text"] == "billing needs approval: Bash: open Pointe"
    want = "sha256=" + hmac.new(b"s3cret", hook.body, hashlib.sha256).hexdigest()
    assert hook.headers["X-Pointe-Signature"] == want
    assert "X-Pointe-Signature" not in sinks.webhook_post("https://hooks.example/x", None, m, 5.0).headers
    assert "bot" not in repr(tg) and "s3cret" not in repr(hook)


# ---------- a restart ----------

def test_a_restart_posts_nothing_already_posted(tmp_path):
    async def go():
        first = Rig(tmp_path)
        first.start()
        posted = first.open(key="posted")
        await first.round()
        first.away = False
        held = first.open(key="held")  # held at the Mac when the daemon stops
        await first.round()
        assert len(first.endpoint.posts) == 1
        saved = json.loads((tmp_path / sinks.FILE).read_text())
        assert saved["epoch"] == first.store.epoch and saved["seq"] == first.store.seq and posted.id in saved["done"]
        first.store.close()

        second = Rig(tmp_path)  # a new start: a new epoch, the same item ids
        assert second.store.epoch != first.store.epoch
        late = second.open(key="late")  # opened before the sinks start
        second.start()
        await second.round()
        assert len(second.endpoint.posts) == 2, "the held item and the one opened meanwhile; never the posted one"
        assert {posted.id, held.id, late.id} <= set(second.sinks.done)
    run(go())


def test_a_post_cut_short_by_a_stop_is_posted_after_the_restart(tmp_path):
    async def go():
        rig = Rig(tmp_path)
        rig.endpoint.gate = asyncio.Event()
        rig.start()
        item = rig.open()
        await rig.sinks.tick()
        await asyncio.sleep(0.05)
        await rig.sinks.stop()
        assert item.id not in rig.sinks.done and item.id not in rig.sinks.sending
        rig.store.close()
        again = Rig(tmp_path)
        again.start()
        await again.round()
        assert len(again.endpoint.posts) == 1
    run(go())


# ---------- failures ----------

def test_a_failed_post_is_tried_again_with_backoff(tmp_path):
    async def go():
        rig = Rig(tmp_path, endpoint=Endpoint(503, OSError("unreachable"), 429, 200))
        rig.start()
        item = rig.open()
        await rig.round()
        assert len(rig.endpoint.posts) == 4 and rig.sleeps == list(sinks.BACKOFF_SECS[:3])
        assert item.id in rig.sinks.done
    run(go())


def test_a_refused_post_is_not_tried_again(tmp_path):
    async def go():
        rig = Rig(tmp_path, endpoint=Endpoint(401))
        rig.start()
        rig.open()
        await rig.round()
        assert len(rig.endpoint.posts) == 1 and rig.sleeps == []
    run(go())


def test_it_gives_up_after_the_last_try_and_stops_when_the_item_is_answered(tmp_path):
    async def go():
        rig = Rig(tmp_path, endpoint=Endpoint(*[OSError()] * 10))
        rig.start()
        rig.open()
        await rig.round()
        assert len(rig.endpoint.posts) == len(sinks.BACKOFF_SECS) + 1
        rig.endpoint.script = [OSError()] * 10
        item = rig.open(key="k2")
        real_sleep = rig.sinks._sleep

        async def answered_meanwhile(secs):
            await real_sleep(secs)
            if rig.store.get(item.id).waiting():
                rig.store.answer(item.id, digest=item.action_digest, decision="dismiss", principal="owner", via="page")
        rig.sinks._sleep = answered_meanwhile
        before = len(rig.endpoint.posts)
        await rig.round()
        assert len(rig.endpoint.posts) == before + 1, "no try after the item stopped waiting"
    run(go())


def test_a_post_never_holds_the_daemon(tmp_path):
    """A sink that hangs: the store's write, its listeners and a round all return; the post waits in its own task."""
    async def go():
        rig = Rig(tmp_path)
        rig.endpoint.gate = asyncio.Event()
        rig.start()
        rig.open()
        await asyncio.wait_for(rig.sinks.tick(), 1)
        await asyncio.sleep(0.05)
        rig.open(key="k2")  # the listener runs inside the store's write
        assert len(rig.endpoint.posts) == 1 and len(rig.sinks._tasks) == 1
        rig.endpoint.gate.set()
        await asyncio.gather(*list(rig.sinks._tasks))
    run(go())


# ---------- off means off: no host, no secret ----------

def test_with_every_sink_off_nothing_is_read_or_posted_and_no_host_is_contacted(tmp_path):
    async def go():
        rig = Rig(tmp_path, on=())
        rig.start()
        rig.open()
        await rig.round()
        assert rig.endpoint.posts == [] and rig.sinks.hosts() == [] and rig.secrets.reads == 0
        assert rig.sinks.view()["hosts"] == [] and rig.secrets.reads == 0
        rig.prefs.update({"sinks.ntfy": True, "sinks.ntfy_topic": "pointe-x"})
        rig.open(key="k2")
        await rig.round()
        assert len(rig.endpoint.posts) == 1, "turned on later: only what opens after"
    run(go())


def test_the_egress_allowlist_names_each_sink_host_as_on_only_when_its_sink_is_on(tmp_path):
    rig = Rig(tmp_path, on=())
    assert rig.sinks.hosts() == []
    rig.prefs.update({"sinks.ntfy": True, "sinks.ntfy_topic": "pointe-x"})
    assert rig.sinks.hosts() == ["ntfy.sh"]
    rig.prefs.update({"sinks.telegram": True, "sinks.telegram_chat": "1", "sinks.webhook": True})
    assert rig.sinks.hosts() == ["api.telegram.org", "hooks.example", "ntfy.sh"]
    allow = {}
    for line in (ROOT / "docs" / "security" / "egress-allowlist.txt").read_text().splitlines():
        words = line.split(None, 1)
        if words and not words[0].startswith("#"):
            allow[words[0]] = words[1] if len(words) > 1 else ""
    for url in (sinks.NTFY_SERVER, sinks.TELEGRAM_API):
        host = sinks.host_of(url)
        assert host in allow and "only while" in allow[host] and "sinks.py" in allow[host], host


# ---------- no route back (NEXT.md D7) ----------

ANSWERING = {"claim", "commit", "release", "answer", "close_item", "snooze", "_apply_answer", "_person_answered",
             "apply_answer", "approve", "deny"}
IMPORTS_ALLOWED = {"__future__", "asyncio", "contextlib", "hashlib", "hmac", "json", "os", "re", "secrets", "subprocess",
                   "sys", "time", "dataclasses", "pathlib", "typing", "urllib.parse", "loguru", "readout", "aiohttp",
                   "vendors", "keys", "childenv", "fastapi", "fastapi.responses", "remote"}


def test_no_sink_imports_or_calls_the_answer_path():
    tree = ast.parse((ROOT / "pointe" / "sinks.py").read_text())
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= IMPORTS_ALLOWED, f"a sink imports {sorted(imported - IMPORTS_ALLOWED)}"
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree)
              if isinstance(n, ast.Call)}
    assert not called & ANSWERING, f"a sink calls {sorted(called & ANSWERING)}"
    words = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    for path in ("/voice/approve", "/voice/attention", "/voice/answer", "getUpdates", "setWebhook", "getWebhookInfo"):
        assert not any(path in w for w in words), f"a sink names {path}: it would read something back"
    # ntfy's ways to read a topic: /<topic>/json, /sse, /raw, /ws
    assert not [w for w in words if w.rstrip("/").endswith(("/json", "/sse", "/raw", "/ws")) and not w.endswith("application/json")]


def test_a_post_reads_nothing_back():
    tree = ast.parse((ROOT / "pointe" / "sinks.py").read_text())
    http = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "http_post")
    reads = {n.func.attr for n in ast.walk(http) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not reads & {"json", "text", "read", "content", "iter_chunked"}


def test_the_sink_routes_answer_nothing(tmp_path):
    from fastapi import FastAPI

    app = FastAPI()
    store = attention.Store(tmp_path)
    got = sinks.install(app, SimpleNamespace(reader=store.reader(), prefs=prefs_mod.Prefs(tmp_path / "p.json"),
                                             folder=tmp_path, at_mac=None, live=list))
    routes = {(m, r.path) for r in app.routes if r.path.startswith("/voice") for m in r.methods}
    assert routes == {("GET", "/voice/sinks"), ("POST", "/voice/sinks"), ("POST", "/voice/sinks/test")}
    assert isinstance(got.reader, attention.Reader)
    assert not [name for name in ANSWERING | {"open"} if hasattr(got.reader, name)]


def test_the_daemon_gives_the_sinks_a_reader_only():
    import daemon as d

    assert isinstance(d.SINKS.reader, attention.Reader)


# ---------- settings and secrets ----------

def test_secrets_go_to_the_keychain_never_to_the_prefs_file(tmp_path):
    rig = Rig(tmp_path, on=(), secrets=Secrets())
    status, view = rig.sinks.configure({"ntfy": {"on": True, "token": "tk_ntfy_secret"},
                                        "telegram": {"on": True, "chat": "-1001", "token": "123:tg-secret"},
                                        "webhook": {"on": True, "url": "https://hooks.example/T0/B0/xyz", "secret": "whsec"}})
    assert status == 200, view
    on_disk = (tmp_path / "prefs.json").read_text() + (tmp_path / "settings-changes.log").read_text()
    for secret in ("tk_ntfy_secret", "tg-secret", "xyz", "whsec"):
        assert secret not in on_disk and secret not in json.dumps(view)
    assert rig.secrets.saved == {"ntfy": "tk_ntfy_secret", "telegram": "123:tg-secret",
                                 "webhook": "https://hooks.example/T0/B0/xyz", "webhook_secret": "whsec"}
    assert view["webhook"]["host"] == "hooks.example" and view["ntfy"]["token"] is True
    status, view = rig.sinks.configure({"ntfy": {"token": ""}})
    assert status == 200 and "ntfy" not in rig.secrets.saved and view["ntfy"]["token"] is False


def test_turning_ntfy_on_makes_a_long_random_topic(tmp_path):
    rig = Rig(tmp_path, on=(), secrets=Secrets())
    status, view = rig.sinks.configure({"ntfy": {"on": True}})
    topic = view["ntfy"]["topic"]
    assert status == 200 and len(topic) >= 30 and sinks.valid_topic(topic)
    assert view["ntfy"]["subscribe"] == f"https://ntfy.sh/{topic}" and view["hosts"] == ["ntfy.sh"]
    _, again = rig.sinks.configure({"ntfy": {"on": True}})
    assert again["ntfy"]["topic"] == topic, "kept"
    _, new = rig.sinks.configure({"ntfy": {"new_topic": True}})
    assert new["ntfy"]["topic"] != topic


@pytest.mark.parametrize("body, status", [
    ({"telegram": {"on": True, "chat": "1"}}, 409),  # no bot token
    ({"telegram": {"on": True, "token": "1:x"}}, 409),  # no chat
    ({"webhook": {"on": True}}, 409),
    ({"webhook": {"on": True, "url": "http://hooks.example/x"}}, 400),  # https only
    ({"ntfy": {"server": "http://ntfy.example"}}, 400),
    ({"ntfy": {"token": "two\nlines"}}, 400),
    ({"link": "javascript:alert(1)"}, 400),
    ({"telegram": {"chat": "not a chat"}}, 400),
])
def test_a_wrong_setting_saves_nothing(tmp_path, body, status):
    rig = Rig(tmp_path, on=(), secrets=Secrets())
    got, _ = rig.sinks.configure(body)
    assert got == status and rig.secrets.saved == {}
    assert not any(rig.prefs.get(f"sinks.{n}") for n in sinks.NAMES)


def test_send_a_test_tries_each_sink_once(tmp_path):
    async def go():
        rig = Rig(tmp_path, on=sinks.NAMES, endpoint=Endpoint(200, 401, OSError()))
        rig.away = False  # a test is sent at the Mac too
        results = await rig.sinks.send_test()
        assert results == {"ntfy": "sent", "telegram": "refused (401)", "webhook": "not reached"} and rig.sleeps == []
        assert all(sinks.TEST_BODY in p.body.decode() for p in rig.endpoint.posts)
    run(go())


def test_uninstall_removes_every_sink_secret():
    import uninstall

    assert set(uninstall.SINK_ITEMS) == set(sinks.ITEMS.values())


def test_the_link_opens_the_iphone_app():
    """sinks.LINK is the link the app takes as "just open" (OpenLink.swift), not the pairing sheet's."""
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "OpenLink.swift").read_text()
    assert sinks.LINK == "pointe://open" and 'host = "open"' in swift
    root = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "PointeRoot.swift").read_text()
    assert root.index("OpenLink.matches(url)") < root.index("flow.opened(url)")


def test_the_notify_command_takes_test_only():
    assert sinks.main([]) == 2 and sinks.main(["send"]) == 2


def test_no_post_leaves_a_test():
    with pytest.raises(OSError):
        run(sinks.http_post(sinks.Post("ntfy", "https://ntfy.sh/", b"{}", {})))
    assert sinks.Keychain().get("telegram") is None and sinks.Keychain().save("telegram", "x") is not None


# ---------- the daemon ----------

def test_the_daemon_route_shows_every_sink_off_by_default():
    import daemon as d
    from test_orchestrator import client_for

    got = client_for(d).get("/voice/sinks")
    assert got.status_code == 200 and got.json()["hosts"] == []
    assert client_for(d).post("/voice/sinks/test", json={}).status_code == 409
