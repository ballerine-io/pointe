"""Sinks: a message on the user's phone, through a service they already read, when something waits for them
(docs/features/alerts.md, "ntfy, Telegram and webhooks"). No server run by Ballerine: the daemon posts straight to the
user's ntfy server (ntfy.sh by default), their own Telegram bot, or their own webhook.

The rules, each tested in tests/test_sinks.py:
- One message per item, on its `opened` event only (docs/design/attention-items.md). A reopened, carried or answered
  item posts nothing. A restart posts nothing already posted: the item ids handled are kept in sinks.json in the state
  folder, with the last (epoch, seq) seen.
- Fixed words by default: the item's own title and body ("billing needs approval", "Bash: open Pointe to see the exact
  request"). The setting `sinks.readout` adds the read-out form, taken from the live status entry (alerts.py's rule,
  never the file), and only when it holds nothing credential-like (readout.redact) and nothing hidden.
- Quiet while the user is at the Mac: no message while this Mac had input in the last minute (mac.AT_MAC_SECS). The
  item is held, not dropped: it is posted once the user has left, if it still waits. A night shift's blocker is held
  the same way (the entry's `quiet`).
- No route back, ever (NEXT.md D7). A sink gets an attention.Reader, which cannot answer; it posts and reads nothing
  back: not a reply's body, not a Telegram update, not an ntfy subscription. It imports nothing that answers.
- Secrets (the ntfy token, the Telegram bot token, the webhook's URL and its signing secret) live in the Keychain
  (keys.save), never in prefs.json. A host is contacted only while its sink is on.
- A post that fails is tried again with backoff, in its own task: the daemon never waits for a sink.
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets as _random
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlsplit

import readout


class _Logger:
    """loguru, imported on first use: prefs.py takes this module's checks with the standard library only (`pointe
    auto-join` runs it with the system's python3)."""

    def __getattr__(self, level: str):
        from loguru import logger as loguru

        return getattr(loguru, level)


logger = _Logger()

SYSTEM = True  # tests turn it off: no Keychain read or write, and no post leaves the process

NAMES = ("ntfy", "telegram", "webhook")
NTFY_SERVER = "https://ntfy.sh"
TELEGRAM_API = "https://api.telegram.org"
# Opens the iPhone app (PointeRoot.onOpenURL): the page's own address is the user's to set, when they reach it by name.
LINK = "pointe://open"
# Keychain items. The webhook's URL is one too: a Slack or Discord webhook URL is itself the credential.
ITEMS = {"ntfy": "pointe.sink.ntfy-token", "telegram": "pointe.sink.telegram-token",
         "webhook": "pointe.sink.webhook-url", "webhook_secret": "pointe.sink.webhook-secret"}
FILE = "sinks.json"  # the item ids handled and the last (epoch, seq) seen
KEEP = 2000  # item ids remembered: far more than wait at once
TIMEOUT_SECS = 10.0
BACKOFF_SECS = (2.0, 5.0, 15.0, 45.0, 120.0)  # the waits between tries: six tries over about three minutes
CHECK_SECS = 5.0  # how often a held item is looked at again
MAX_TEXT = 200  # attention.MAX_TEXT: a message is as short as an item's own words
SECRET_MAX = 1024
TEST_TITLE = "Pointe"
TEST_BODY = "A test from Pointe. When something needs you and you are away from your Mac, it arrives here."

_TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # ntfy's own rule for a topic name
_CHAT = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z0-9_]{5,32})$")  # a chat id, or a channel's @name


# ---------- settings: what prefs.py checks ----------

def new_topic() -> str:
    """Long and random: on a public ntfy server, whoever knows a topic reads it."""
    return "pointe-" + _random.token_urlsafe(24)


def https(url) -> bool:
    if not isinstance(url, str) or len(url) > 500 or any(c.isspace() for c in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and parts.username is None and parts.password is None


def valid_server(value) -> bool:
    return https(value)


def valid_topic(value) -> bool:
    return value == "" or (isinstance(value, str) and bool(_TOPIC.match(value)))


def valid_chat(value) -> bool:
    return value == "" or (isinstance(value, str) and bool(_CHAT.match(value)))


def valid_link(value) -> bool:
    return value in ("", LINK) or https(value)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _secret_ok(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= SECRET_MAX and value.isascii() and value.isprintable()


# ---------- the message ----------

@dataclass(frozen=True)
class Message:
    item: str
    kind: str
    title: str
    body: str
    link: str


def shareable(text: str) -> bool:
    """Words a message may carry: nothing credential-like (the rule the voice follows) and nothing hidden."""
    return readout.redact(text) is not None and not readout._hidden(text.replace("\n", " ").replace("\t", " "))


def message(item, entry: dict | None, read_out: bool, link: str) -> Message:
    """The item's fixed words; with `read_out`, the live entry's read-out form in place of the body when it is safe."""
    body = item.body
    shown = (entry or {}).get("body")
    if read_out and isinstance(shown, str) and shown.strip() and shareable(shown):
        body = shown
    return Message(item=item.id, kind=item.kind, title=(item.title or "Pointe needs you")[:MAX_TEXT],
                   body=body[:MAX_TEXT], link=link)


# ---------- the posts ----------

@dataclass(frozen=True)
class Post:
    sink: str
    url: str
    body: bytes
    headers: dict

    def __repr__(self) -> str:  # never the URL or a header: a Telegram URL and an Authorization header hold a token
        return f"Post({self.sink})"


def ntfy_post(server: str, topic: str, token: str | None, m: Message) -> Post:
    """ntfy's JSON publishing: one POST to the server's root."""
    payload = {"topic": topic, "title": m.title, "message": m.body, "priority": 4 if m.kind == "permission" else 3}
    if m.link:
        payload["click"] = m.link
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    return Post("ntfy", server.rstrip("/") + "/", json.dumps(payload, ensure_ascii=False).encode(), headers)


def telegram_post(token: str, chat: str, m: Message) -> Post:
    """sendMessage only. Telegram makes no link of pointe://, so only an https link is added."""
    text = f"{m.title}\n{m.body}" + (f"\n{m.link}" if m.link.startswith("https://") else "")
    payload = {"chat_id": chat, "text": text, "link_preview_options": {"is_disabled": True}}
    return Post("telegram", f"{TELEGRAM_API}/bot{token}/sendMessage", json.dumps(payload, ensure_ascii=False).encode(),
                {"Content-Type": "application/json"})


def webhook_post(url: str, secret: str | None, m: Message, at: float) -> Post:
    """JSON; `text` too, which Slack and Mattermost show as it is. With a secret, X-Pointe-Signature is
    sha256=<HMAC-SHA-256 of the body, hex>."""
    payload = {"source": "pointe", "item": m.item, "kind": m.kind, "title": m.title, "body": m.body, "link": m.link,
               "at": at, "text": f"{m.title}: {m.body}"}
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if secret:
        headers["X-Pointe-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return Post("webhook", url, body, headers)


async def http_post(post: Post) -> int:
    """The status only: the answer's body is never read. No redirect is followed, so a token goes nowhere else."""
    if not SYSTEM:
        raise OSError("posts are off in tests")
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECS)) as session:
        async with session.post(post.url, data=post.body, headers=post.headers, allow_redirects=False) as response:
            return response.status


# ---------- the secrets ----------

class Keychain:
    """The sinks' secrets in the Keychain (the login keyring on Linux), read once and kept in this process's memory."""

    def __init__(self):
        self._known: dict[str, str | None] = {}

    def get(self, name: str) -> str | None:
        if name in self._known:
            return self._known[name]
        if not SYSTEM:
            return None
        import vendors

        try:
            value = vendors.from_store(ITEMS[name])
        except (OSError, subprocess.TimeoutExpired):
            return None  # not kept: a locked keyring is not an absent secret
        self._known[name] = value
        return value

    def save(self, name: str, value: str) -> str | None:
        """None when saved and read back, else why not, in words that hold no part of it."""
        if not SYSTEM:
            return "the Keychain is off in tests"
        import keys

        why = keys.save(ITEMS[name], value)
        if why is None:
            self._known[name] = value
        return why

    def forget(self, name: str) -> None:
        self._known[name] = None
        if not SYSTEM:
            return
        import childenv

        command = (["/usr/bin/security", "delete-generic-password", "-s", ITEMS[name]] if sys.platform == "darwin"
                   else ["secret-tool", "clear", "service", ITEMS[name]])
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(command, capture_output=True, timeout=10, env=childenv.child_env())


# ---------- delivery ----------

@dataclass(frozen=True)
class Target:
    name: str
    host: str
    build: Callable[[Message, float], Post]


class Sinks:
    """`reader`: an attention.Reader. `prefs`: the daemon's Prefs. `at_mac()`: whether the user touched this Mac in the
    last minute (mac.IdleClock.at_mac). `live()`: the status entries, each with its `item` id (daemon._attention)."""

    def __init__(self, reader, *, prefs, folder: Path, at_mac: Callable[[], Awaitable[bool]],
                 live: Callable[[], list[dict]], secrets=None, post: Callable[[Post], Awaitable[int]] = http_post,
                 sleep: Callable[[float], Awaitable] = asyncio.sleep, clock: Callable[[], float] = time.time):
        self.reader, self.prefs, self.path = reader, prefs, Path(folder) / FILE
        self.secrets = secrets if secrets is not None else Keychain()
        self._at_mac, self._live, self._post, self._sleep, self._clock = at_mac, live, post, sleep, clock
        self.epoch, self.seq = "", 0
        self.pending: dict[str, None] = {}  # item ids to post, oldest first: new, or held while the user is at the Mac
        self.sending: set[str] = set()
        self.done: dict[str, None] = {}  # item ids handled: posted, given up, or with no sink on when they opened
        self._wake: asyncio.Event | None = None
        self._unlisten: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._saved: tuple[str, int] = ("", -1)  # the (epoch, seq) last written to the file

    # ---- what is on ----

    def targets(self) -> list[Target]:
        """The sinks that are on and have what they need. Reads the Keychain: call it off the event loop."""
        get, out = self.prefs.get, []
        if get("sinks.ntfy") and (topic := get("sinks.ntfy_topic")):
            server, token = get("sinks.ntfy_server"), self.secrets.get("ntfy")
            out.append(Target("ntfy", host_of(server), lambda m, at: ntfy_post(server, topic, token, m)))
        if get("sinks.telegram") and (chat := get("sinks.telegram_chat")) and (bot := self.secrets.get("telegram")):
            out.append(Target("telegram", host_of(TELEGRAM_API), lambda m, at: telegram_post(bot, chat, m)))
        if get("sinks.webhook") and (url := self.secrets.get("webhook")):
            signing = self.secrets.get("webhook_secret")
            out.append(Target("webhook", host_of(url), lambda m, at: webhook_post(url, signing, m, at)))
        return out

    def hosts(self) -> list[str]:
        """Every host a sink would contact now: none while every sink is off."""
        return sorted({t.host for t in self.targets()})

    # ---- start and stop ----

    def start(self) -> None:
        """On the daemon's event loop, once the store is loaded."""
        self._wake = asyncio.Event()
        self._catch_up()
        self._unlisten = self.reader.listen(self._heard)
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
        for task in [self._task, *self._tasks]:
            if task is not None:
                task.cancel()
        for task in [self._task, *self._tasks]:
            if task is not None:
                with contextlib.suppress(BaseException):
                    await task

    def _catch_up(self) -> None:
        """What waits and was never handled is posted (held items, and what opened while the daemon was down); on the
        first start ever, what waits already is not news."""
        saved = self._load()
        waiting = self.reader.open_items(self._clock())
        if saved is None:
            self.done = dict.fromkeys(i.id for i in waiting)
        else:
            self.done = dict.fromkeys(saved.get("done") or [])
            self._rescan()
        self.epoch, self.seq = self.reader.epoch, self.reader.seq
        self._save()

    def _rescan(self) -> None:
        """The store's epoch changed (docs/design/attention-items.md, "The reader's rule"): read what waits again."""
        for item in self.reader.open_items(self._clock()):
            if item.id not in self.done and item.id not in self.sending:
                self.pending.setdefault(item.id, None)

    def _heard(self, event: dict) -> None:
        """A listener: on the event loop, so it only notes the event."""
        if self.epoch and event.get("epoch") != self.epoch:
            self.epoch = event.get("epoch", "")
            self._rescan()
        self.epoch, self.seq = event.get("epoch", self.epoch), event.get("seq", self.seq)
        if event.get("type") == "opened":
            item_id = (event.get("item") or {}).get("id")
            if item_id and item_id not in self.done and item_id not in self.sending:
                self.pending[item_id] = None
        if self.pending and self._wake is not None:
            self._wake.set()

    async def _run(self) -> None:
        while True:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), CHECK_SECS)
            self._wake.clear()
            if not self.pending:
                continue
            try:
                await self.tick()
            except Exception as e:  # a sink that fails never stops the next item. The type only: its text may hold a URL
                logger.warning(f"sinks: a round failed ({type(e).__name__})")

    # ---- one round ----

    async def tick(self) -> None:
        """Each pending item: dropped when it no longer waits or no sink is on, held while the user is at the Mac or
        its entry is quiet, else posted to every sink that is on. Then the last (epoch, seq) heard is saved."""
        try:
            await self._tick()
        finally:
            if (self.epoch, self.seq) != self._saved:
                self._save()

    async def _tick(self) -> None:
        now = self._clock()
        targets = await asyncio.to_thread(self.targets)
        for item_id in list(self.pending):
            item = self.reader.get(item_id)
            if item is None or item.state not in ("open", "snoozed") or not targets:
                self._handled(item_id)
        if not self.pending or await self._at_mac():
            return
        entries = {e["item"]: e for e in self._live() if isinstance(e, dict) and e.get("item")}
        read_out, link = bool(self.prefs.get("sinks.readout")), self.prefs.get("sinks.link")
        for item_id in list(self.pending):
            item, entry = self.reader.get(item_id), entries.get(item_id)
            # No entry: dismissed on a screen, or it stopped waiting a moment ago. A snoozed item waits for its time.
            if item is None or entry is None or entry.get("quiet") or not item.waiting(now):
                continue
            del self.pending[item_id]
            self.sending.add(item_id)
            task = asyncio.get_running_loop().create_task(self._deliver(message(item, entry, read_out, link), targets))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _deliver(self, m: Message, targets: list[Target]) -> None:
        """Handled once every sink sent it, refused it or was given up on. Cut short by a stop, it is not: the next
        start posts it again rather than lose it."""
        try:
            await asyncio.gather(*(self._send(t, m) for t in targets))
        finally:
            self.sending.discard(m.item)
        self._handled(m.item)

    async def _send(self, target: Target, m: Message) -> str:
        for n in range(len(BACKOFF_SECS) + 1):
            if n:
                await self._sleep(BACKOFF_SECS[n - 1])
                item = self.reader.get(m.item)
                if item is None or not item.waiting():
                    return "no longer waits"
            result = await self.try_once(target.build(m, self._clock()))
            if result != "not reached":
                return result
        logger.warning(f"sinks: {target.name} not reached after {len(BACKOFF_SECS) + 1} tries: item {m.item} not sent")
        return "not reached"

    async def try_once(self, post: Post) -> str:
        """`sent`, `refused (<status>)` (not tried again: the setting is wrong) or `not reached` (tried again). Logs
        the sink and the status only: a URL or an error's text can hold a token."""
        try:
            status = await asyncio.wait_for(self._post(post), TIMEOUT_SECS + 5)
        except Exception as e:
            logger.info(f"sinks: {post.sink} not reached ({type(e).__name__})")
            return "not reached"
        if 200 <= status < 300:
            return "sent"
        if status in (408, 429) or status >= 500:
            logger.info(f"sinks: {post.sink} answered {status}: tried again")
            return "not reached"
        logger.warning(f"sinks: {post.sink} refused the message ({status}): check its setting")
        return f"refused ({status})"

    async def send_test(self) -> dict:
        """`pointe notify test` and the page's Send a test: one try per sink that is on, now, at the Mac or not."""
        targets = await asyncio.to_thread(self.targets)
        m = Message(item="test", kind="test", title=TEST_TITLE, body=TEST_BODY, link=self.prefs.get("sinks.link"))
        results = await asyncio.gather(*(self.try_once(t.build(m, self._clock())) for t in targets))
        return {t.name: r for t, r in zip(targets, results)}

    # ---- the file ----

    def _handled(self, item_id: str) -> None:
        self.pending.pop(item_id, None)
        self.done.pop(item_id, None)
        self.done[item_id] = None
        while len(self.done) > KEEP:
            del self.done[next(iter(self.done))]
        self._save()

    def _load(self) -> dict | None:
        try:
            saved = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return None
        return saved if isinstance(saved, dict) and isinstance(saved.get("done"), list) else None

    def _save(self) -> None:
        self._saved = (self.epoch, self.seq)
        data = json.dumps({"epoch": self.epoch, "seq": self.seq, "done": list(self.done)})
        tmp = self.path.with_suffix(".tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(data)
            os.replace(tmp, self.path)
        except OSError as e:  # a restart may post again what this round posted; nothing else is lost
            logger.warning(f"sinks: {self.path} not written: {type(e).__name__}: {e}")

    # ---- the settings ----

    def view(self) -> dict:
        """What the page shows. Whether a secret is saved is read only for a sink that is on: a sink never turned on
        never touches the Keychain."""
        get = self.prefs.get
        server, topic = get("sinks.ntfy_server"), get("sinks.ntfy_topic")
        webhook = self.secrets.get("webhook") if get("sinks.webhook") else None
        return {
            "ntfy": {"on": get("sinks.ntfy"), "server": server, "topic": topic,
                     "subscribe": f"{server.rstrip('/')}/{topic}" if topic else "",
                     "token": bool(self.secrets.get("ntfy")) if get("sinks.ntfy") else None},
            "telegram": {"on": get("sinks.telegram"), "chat": get("sinks.telegram_chat"),
                         "token": bool(self.secrets.get("telegram")) if get("sinks.telegram") else None},
            "webhook": {"on": get("sinks.webhook"), "host": host_of(webhook) if webhook else "",
                        "secret": bool(self.secrets.get("webhook_secret")) if get("sinks.webhook") else None},
            "readout": get("sinks.readout"), "link": get("sinks.link"), "hosts": self.hosts(),
        }

    def configure(self, body: dict) -> tuple[int, str | dict]:
        """The page's Save: settings to prefs.json, secrets to the Keychain. Everything is checked before anything is
        saved. Reads and writes the Keychain: call it off the event loop."""
        if not isinstance(body, dict):
            return 400, "Not a settings change."
        changes, saves, forget = {}, {}, []
        if "readout" in body:
            changes["sinks.readout"] = body["readout"]
        if "link" in body:
            changes["sinks.link"] = body["link"]
        ntfy, telegram, webhook = (body.get(n) if isinstance(body.get(n), dict) else {} for n in NAMES)
        if "server" in ntfy:
            changes["sinks.ntfy_server"] = ntfy["server"]
        if ntfy.get("new_topic"):
            changes["sinks.ntfy_topic"] = new_topic()
        if "chat" in telegram:
            changes["sinks.telegram_chat"] = str(telegram["chat"]).strip()
        for name, part, key in (("ntfy", ntfy, "token"), ("telegram", telegram, "token"), ("webhook", webhook, "url"),
                                ("webhook_secret", webhook, "secret")):
            if part.get(key) == "":
                forget.append(name)
            elif part.get(key) is not None:
                value = str(part[key]).strip()
                if not _secret_ok(value) or (name == "webhook" and not https(value)):
                    what = "an https:// URL" if name == "webhook" else "plain text on one line"
                    return 400, f"The {name.replace('_', ' ')} must be {what}."
                saves[name] = value
        for name, part in (("ntfy", ntfy), ("telegram", telegram), ("webhook", webhook)):
            if "on" in part:
                changes[f"sinks.{name}"] = part["on"]
        will = {**{k: self.prefs.get(k) for k in ("sinks.ntfy", "sinks.ntfy_topic", "sinks.telegram",
                                                  "sinks.telegram_chat", "sinks.webhook")}, **changes}
        has = lambda name: name in saves or (name not in forget and bool(self.secrets.get(name)))  # noqa: E731
        if will["sinks.ntfy"] is True and not will["sinks.ntfy_topic"]:
            changes["sinks.ntfy_topic"] = new_topic()  # turned on for the first time: its topic is made here
        if will["sinks.telegram"] is True and not (will["sinks.telegram_chat"] and has("telegram")):
            return 409, "Telegram needs its bot token and a chat id."
        if will["sinks.webhook"] is True and not has("webhook"):
            return 409, "The webhook needs its URL."
        try:
            self.prefs.check(changes)
        except ValueError as e:
            return 400, str(e)
        for name, value in saves.items():
            if why := self.secrets.save(name, value):
                return 409, f"Not saved: {why}."
        for name in forget:
            self.secrets.forget(name)
        self.prefs.update(changes)
        return 200, self.view()


# ---------- the daemon's side ----------

def install(app, host) -> Sinks:
    """The routes, and the worker for the daemon's lifespan. In daemon.py:

        SINKS = sinks.install(app, SimpleNamespace(reader=ATTENTION.reader(), prefs=PREFS, folder=STATE_DIR,
                                                   at_mac=IDLE.at_mac, live=lambda: _attention()))

    Every route is the owner's: the page on this Mac, a script with its token, or the owner's phone. None of them
    answers an item."""
    from contextlib import asynccontextmanager

    from fastapi import Request
    from fastapi.responses import PlainTextResponse

    from remote import Remote

    sinks = Sinks(host.reader, prefs=host.prefs, folder=host.folder, at_mac=host.at_mac, live=host.live)

    def owner(request: Request) -> bool:
        return not Remote.on_tls_listener(request.scope) or bool(request.scope.get("state", {}).get("pointe_phone"))

    refused = PlainTextResponse("forbidden", status_code=403)

    @app.get("/voice/sinks")
    async def sinks_view(request: Request):
        return await asyncio.to_thread(sinks.view) if owner(request) else refused

    @app.post("/voice/sinks")
    async def sinks_set(request: Request):
        if not owner(request):
            return refused
        try:
            body = await request.json()
        except ValueError:
            body = None
        status, result = await asyncio.to_thread(sinks.configure, body)
        return result if status == 200 else PlainTextResponse(result, status_code=status)

    @app.post("/voice/sinks/test")
    async def sinks_test(request: Request):
        if not owner(request):
            return refused
        results = await sinks.send_test()
        return {"results": results} if results else PlainTextResponse("No sink is on.", status_code=409)

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(_app):
        async with previous(_app):
            sinks.start()
            try:
                yield
            finally:
                await sinks.stop()

    app.router.lifespan_context = lifespan
    return sinks


# ---------- the command line: pointe notify test ----------

def main(argv: list[str]) -> int:
    if argv != ["test"]:
        print("usage: pointe notify test", file=sys.stderr)
        return 2
    import childenv

    bin_dir = Path(__file__).resolve().parents[1] / "bin"
    if subprocess.run([str(bin_dir / "voice-ours")], stdin=subprocess.DEVNULL, env=childenv.child_env()).returncode:
        print("Pointe is not running. Start it with pointe open, then try again.", file=sys.stderr)
        return 1
    got = subprocess.run([str(bin_dir / "voice-ask"), "cli", "/voice/sinks/test", "-X", "POST",
                          "-H", "content-type: application/json", "--data-binary", "{}"], capture_output=True, text=True,
                         env=childenv.child_env())
    if got.returncode:
        print(got.stderr.strip() or "No sink is on. Turn one on in Settings, Alerts.", file=sys.stderr)
        return 1
    results = json.loads(got.stdout).get("results") or {}
    for name, result in results.items():
        print(f"{name}: {result}")
    return 0 if all(r == "sent" for r in results.values()) else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with python -I: its own folder is not on the path
    sys.exit(main(sys.argv[1:]))
