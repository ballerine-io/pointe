"""Sinks: a message on the user's phone, through a service they already read, when something waits for them
(docs/features/alerts.md, "ntfy, Telegram and webhooks"). No server run by Ballerine: the daemon posts straight to the
user's ntfy server (ntfy.sh by default), their own Telegram bot, or their own webhook.

The rules, each tested in tests/test_sinks.py:
- One message per item, on its `opened` event only (docs/design/attention-items.md). A reopened, carried or answered
  item posts nothing. What was handled is kept in sinks.json in the state folder by the item's key and action digest,
  so a restart, or a store that takes the file over and opens the same thing under a new id, posts nothing twice.
- Fixed words by default: the item's own title and body ("billing needs approval", "Bash: open Pointe to see the exact
  request"). The setting `sinks.readout` adds the read-out form, taken from the live status entry (alerts.py's rule,
  never the file), and only when it holds nothing credential-like (readout.redact) and nothing hidden. Links in a
  message are broken (`https[:]//`), and a webhook's chat text has Slack's `& < >` escaped and Discord's mentions off.
- Quiet while the user is at this computer: nothing while it had input in the last minute (mac.AT_MAC_SECS), checked
  before every try. The item is held, not dropped. A night shift's blocker is held the same way (the entry's
  `quiet`). A Linux hub cannot read its idle time, so there it always posts.
- Items from another machine are posted only by the hub they report to: a machine this voice dialed is somebody
  else's hub, which posts its own.
- No route back, ever. A sink gets an attention.Reader, which cannot answer; it posts and reads nothing
  back but the status and a Retry-After header: not a reply's body, not a Telegram update, not an ntfy subscription.
- Secrets (the ntfy token, kept with the host it was given for; the Telegram bot token; the webhook's URL and its
  signing secret) live in the Keychain (keys.save), never in prefs.json. Settings change only through POST
  /voice/sinks, never /voice/prefs. A host is contacted only while its sink is on.
- A post that is not reached is tried again while the item waits, more slowly each time, in its own task: the daemon
  never waits for a sink. Before each try the sink is looked up again: turned off or moved to another host, that
  delivery is dropped.
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets as _random
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlsplit

if __name__ == "__main__":  # `pointe notify` runs it with python -I: its own folder is not on the path, and readout is there
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pointe import readout  # noqa: E402


class _Logger:
    """loguru, imported on first use: prefs.py takes this module's checks with the standard library only (`pointe
    auto-join` runs it with the system's python3)."""

    def __getattr__(self, level: str):
        from loguru import logger as loguru

        return getattr(loguru, level)


logger = _Logger()

SYSTEM = True  # tests turn it off: no Keychain read or write, and no post leaves the process

NAMES = ("ntfy", "telegram", "webhook")
PREFIX = "sinks."  # the prefs keys, set only through POST /voice/sinks
NTFY_SERVER = "https://ntfy.sh"
TELEGRAM_API = "https://api.telegram.org"
# Opens the iPhone app (PointeKit OpenLink); an older app shows its pairing sheet for it, so it is a choice, not the
# default.
LINK = "pointe://open"
APP_WITH_LINK = "0.12.7"  # the first iPhone app that opens pointe://open as itself
# Keychain items. The webhook's URL is one too: a Slack or Discord webhook URL is itself the credential.
ITEMS = {"ntfy": "pointe.sink.ntfy-token", "telegram": "pointe.sink.telegram-token",
         "webhook": "pointe.sink.webhook-url", "webhook_secret": "pointe.sink.webhook-secret"}
FILE = "sinks.json"
KEEP = 2000  # handled items remembered, oldest out first: far more than wait at once
TIMEOUT_SECS = 10.0
# Before the next try of a post not reached: quick at first, then every ten minutes for as long as the item waits.
BACKOFF_SECS = (5.0, 15.0, 45.0, 120.0, 300.0, 600.0)
CHECK_SECS = 5.0  # how often what waits is looked at again
PER_ROUND = 5  # tries a sink is given each round, oldest item first: a long absence does not end in a burst
STOP_AFTER = 10  # server errors (5xx) in a row that stop a sink until its settings change or a test
MAX_TEXT = 200  # attention.MAX_TEXT: a message is as short as an item's own words
SECRET_MAX = 1024
TEST_TITLE = "Pointe"
TEST_BODY = "A test from Pointe. When something needs you and you are away from your computer, it arrives here."
# What a refusal most likely means, said with its status.
REFUSED = {400: "check the settings", 401: "check the token", 403: "check the token", 404: "check the address"}

_TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # ntfy's own rule for a topic name
_CHAT = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z0-9_]{5,32})$")  # a chat id, or a channel's @name
_BOT = re.compile(r"^\d{3,15}:[A-Za-z0-9_-]{20,64}$")  # BotFather's token: the bot's id, a colon, its secret
_SCHEME = re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]{1,15}):(?=//)")
_WWW = re.compile(r"\bwww\.", re.I)
_DOMAIN = re.compile(r"\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")  # a bare name a chat makes a link of: evil.example
NOT_FOUND = 44  # /usr/bin/security's exit for an item that is not there (errSecItemNotFound)


class Unreadable(Exception):
    """The Keychain did not answer (locked, timed out): not the same as no secret."""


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


def server_of(url: str) -> str:
    """The host and its port: another port is another server, whose token is not this one's."""
    return urlsplit(url).netloc.lower()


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


def defang(text: str) -> str:
    """No link a chat or a phone would open: a scheme's colon becomes `[:]` and a `www.` becomes `www[.]`."""
    return _WWW.sub(lambda m: m.group(0)[:3] + "[.]", _SCHEME.sub(r"\1[:]", text))


def message(item, entry: dict | None, read_out: bool, link: str) -> Message:
    """The item's fixed words; with `read_out`, the live entry's read-out form in place of the body when it is safe."""
    body = item.body
    shown = (entry or {}).get("body")
    if read_out and isinstance(shown, str) and shown.strip() and shareable(shown):
        body = _DOMAIN.sub(lambda m: m.group(0).replace(".", "[.]"), defang(shown))  # the agent's words: no name links
    return Message(item=item.id, kind=item.kind, title=defang(item.title or "Pointe needs you")[:MAX_TEXT],
                   body=defang(body)[:MAX_TEXT], link=link)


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
    """ntfy's JSON publishing: one POST to the server's root. Markdown stays off."""
    payload = {"topic": topic, "title": m.title, "message": m.body, "priority": 4 if m.kind == "permission" else 3}
    if m.link:
        payload["click"] = m.link
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    return Post("ntfy", server.rstrip("/") + "/", json.dumps(payload, ensure_ascii=False).encode(), headers)


def telegram_post(token: str, chat: str, m: Message) -> Post:
    """sendMessage, plain text (no parse_mode). Telegram makes no link of pointe://, so only an https link is added."""
    text = f"{m.title}\n{m.body}" + (f"\n{m.link}" if m.link.startswith("https://") else "")
    payload = {"chat_id": chat, "text": text, "link_preview_options": {"is_disabled": True}}
    return Post("telegram", f"{TELEGRAM_API}/bot{token}/sendMessage", json.dumps(payload, ensure_ascii=False).encode(),
                {"Content-Type": "application/json"})


def _slack(text: str) -> str:
    """Slack's and Mattermost's escapes: `<!channel>`, and a link with a label of its own, stay words."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def webhook_post(url: str, secret: str | None, m: Message, at: float) -> Post:
    """JSON. `text` is what Slack and Mattermost show, `content` what Discord shows, with no mention allowed. With a
    secret, X-Pointe-Signature is sha256=<HMAC-SHA-256 of the body, hex>."""
    line = f"{m.title}: {m.body}"
    payload = {"source": "pointe", "item": m.item, "kind": m.kind, "title": m.title, "body": m.body, "link": m.link,
               "at": at, "text": _slack(line), "content": line, "allowed_mentions": {"parse": []}}
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if secret:
        headers["X-Pointe-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return Post("webhook", url, body, headers)


async def http_post(post: Post) -> tuple[int, float | None]:
    """The status and a Retry-After header in seconds: the answer's body is never read. No redirect is followed, so a
    token goes nowhere else. HTTPS_PROXY is followed, as the user set it."""
    if not SYSTEM:
        raise OSError("posts are off in tests")
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECS), trust_env=True) as session:
        async with session.post(post.url, data=post.body, headers=post.headers, allow_redirects=False) as response:
            wait = response.headers.get("Retry-After", "")
            return response.status, float(wait) if wait.isdigit() else None


# ---------- the secrets ----------

class Keychain:
    """The sinks' secrets in the Keychain (the login keyring on Linux), read once and kept in this process's memory."""

    def __init__(self):
        self._known: dict[str, str | None] = {}

    def get(self, name: str) -> str | None:
        """None when there is none; Unreadable when the store did not answer (locked, timed out, failed): that is not
        kept, so the next round reads it again."""
        if name in self._known:
            return self._known[name]
        if not SYSTEM:
            return None
        value = _lookup(ITEMS[name])
        self._known[name] = value
        return value

    def save(self, name: str, value: str) -> str | None:
        """None when saved and read back, else why not, in words that hold no part of it."""
        if not SYSTEM:
            return "the Keychain is off in tests"
        from pointe import keys

        why = keys.save(ITEMS[name], value)
        if why is None:
            self._known[name] = value
        return why

    def forget(self, name: str) -> None:
        self._known[name] = None
        if not SYSTEM:
            return
        from pointe import childenv

        command = (["/usr/bin/security", "delete-generic-password", "-s", ITEMS[name]] if sys.platform == "darwin"
                   else ["secret-tool", "clear", "service", ITEMS[name]])
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(command, capture_output=True, timeout=10, env=childenv.child_env())


def _lookup(item: str) -> str | None:
    """One read of the system's store. Only "not there" is None (the Keychain's exit 44; secret-tool's failure with
    nothing on stderr); anything else raises Unreadable. vendors.from_store gives None for both, which would read a
    locked Keychain as a sink with no secret."""
    from pointe import childenv

    if sys.platform == "darwin":
        command = ["/usr/bin/security", "find-generic-password", "-s", item, "-w"]
    elif tool := shutil.which("secret-tool"):
        command = [tool, "lookup", "service", item]
    else:
        return None  # no Secret Service at all: nothing is saved there either
    try:
        got = subprocess.run(command, capture_output=True, text=True, timeout=5, env=childenv.child_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unreadable(item) from e
    if got.returncode == 0:
        return got.stdout.strip() or None
    if got.returncode == NOT_FOUND if sys.platform == "darwin" else not got.stderr.strip():
        return None
    raise Unreadable(item)


def ntfy_token(saved: str | None, server: str) -> str | None:
    """The ntfy token is saved as `<host:port> <token>`: it goes only to the server it was given for."""
    where, _, token = (saved or "").partition(" ")
    return token if token and where == server_of(server) else None


# ---------- delivery ----------

@dataclass(frozen=True)
class Target:
    name: str
    host: str
    build: Callable[[Message, float], Post]


@dataclass
class Delivery:
    """One item on its way. Its message and its sinks are fixed at the first try."""
    message: Message | None = None
    hosts: dict = field(default_factory=dict)  # sink -> the host its first try went to
    done: set = field(default_factory=set)  # sinks that sent it, refused it, or were turned off or moved
    tries: dict = field(default_factory=dict)
    next_at: dict = field(default_factory=dict)
    flying: set = field(default_factory=set)


def _token(item) -> str:
    """What a handled item is remembered by: its key and its action. A store that takes the file over opens what still
    waits under new ids, with the same key and digest; a new action under a key has a new digest."""
    return hashlib.sha256(f"{item.key}\n{item.action_digest}".encode()).hexdigest()[:16]


class Sinks:
    """`reader`: an attention.Reader. `prefs`: the daemon's Prefs. `at_mac()`: whether the user touched this computer
    in the last minute (mac.IdleClock.at_mac). `live()`: the status entries, each with its `item` id
    (daemon._attention). `hub_node(machine)`: the machine reports to this one (a node of this hub)."""

    def __init__(self, reader, *, prefs, folder: Path, at_mac: Callable[[], Awaitable[bool]],
                 live: Callable[[], list[dict]], hub_node: Callable[[str], bool] = lambda machine: False, secrets=None,
                 post: Callable[[Post], Awaitable] = http_post, clock: Callable[[], float] = time.time):
        self.reader, self.prefs, self.path = reader, prefs, Path(folder) / FILE
        self.secrets = secrets if secrets is not None else Keychain()
        self._at_mac, self._live, self._hub_node, self._post, self._clock = at_mac, live, hub_node, post, clock
        self.epoch, self.seq = "", 0  # the reader's place: a new epoch means read what waits again
        self.pending: dict[str, Delivery] = {}  # item id -> its delivery, oldest first
        self.done: dict[str, None] = {}  # _token of each item handled: posted, refused, or with no sink on
        self._wake: asyncio.Event | None = None
        self._unlisten: Callable[[], None] | None = None
        self._task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._saved: tuple[str, int] = ("", -1)
        self.errors: dict[str, int] = {}  # server errors in a row, by sink
        self.stopped: dict[str, str] = {}  # sinks stopped after STOP_AFTER of them: why, for the card

    # ---- what is on ----

    def targets(self) -> list[Target]:
        """The sinks that are on and have what they need. Reads the Keychain (call it off the event loop); raises
        Unreadable when a sink that is on cannot have its secret read now."""
        get, out = self.prefs.get, []
        if get("sinks.ntfy") and (topic := get("sinks.ntfy_topic")):
            server = get("sinks.ntfy_server")
            token = ntfy_token(self.secrets.get("ntfy"), server)
            out.append(Target("ntfy", host_of(server), lambda m, at: ntfy_post(server, topic, token, m)))
        if get("sinks.telegram") and (chat := get("sinks.telegram_chat")) and (bot := self.secrets.get("telegram")):
            out.append(Target("telegram", host_of(TELEGRAM_API), lambda m, at: telegram_post(bot, chat, m)))
        if get("sinks.webhook") and (url := self.secrets.get("webhook")):
            signing = self.secrets.get("webhook_secret")
            out.append(Target("webhook", host_of(url), lambda m, at: webhook_post(url, signing, m, at)))
        return out

    def hosts(self) -> list[str]:
        """Every host a sink would contact now: none while every sink is off."""
        try:
            return sorted({t.host for t in self.targets()})
        except Unreadable:
            return []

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
        tasks = [t for t in (self._task, *self._tasks) if t is not None]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(BaseException):
                await task

    def _catch_up(self) -> None:
        """What waits and was never handled is posted (held items, and what opened while the daemon was down); on the
        first start ever, what waits already is not news."""
        saved = self._load()
        if saved is None:
            self.done = dict.fromkeys(_token(i) for i in self.reader.open_items(self._clock()))
        else:
            self.done = dict.fromkeys(saved.get("done") or [])
            self._rescan()
        self.epoch, self.seq = self.reader.epoch, self.reader.seq
        self._save()

    def _rescan(self) -> None:
        """The store's epoch changed (docs/design/attention-items.md, "The reader's rule"): read what waits again."""
        for item in self.reader.open_items(self._clock()):
            if _token(item) not in self.done:
                self.pending.setdefault(item.id, Delivery())

    def _heard(self, event: dict) -> None:
        """A listener: on the event loop, so it only notes the event."""
        if self.epoch and event.get("epoch") != self.epoch:
            self.epoch = event.get("epoch", "")
            self._rescan()
        self.epoch, self.seq = event.get("epoch", self.epoch), event.get("seq", self.seq)
        if event.get("type") == "opened" and isinstance(event.get("item"), dict):
            item = event["item"]
            token = hashlib.sha256(f"{item.get('key')}\n{item.get('action_digest')}".encode()).hexdigest()[:16]
            if item.get("id") and token not in self.done:
                self.pending.setdefault(item["id"], Delivery())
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
            except Exception as e:  # never stops the next round. The type only: its text may hold a URL
                logger.warning(f"sinks: a round failed ({type(e).__name__})")

    # ---- one round ----

    async def tick(self) -> None:
        """Drop what no longer waits; while the user is away, post what is new and try again what is due. Then the
        reader's place is saved."""
        try:
            await self._tick()
        finally:
            if (self.epoch, self.seq) != self._saved:
                self._save()

    async def _tick(self) -> None:
        now = self._clock()
        for item_id in list(self.pending):
            item = self.reader.get(item_id)
            if item is None or item.state not in ("open", "snoozed") or (item.machine and not self._hub_node(item.machine)):
                self._handled(item_id, item)
        if not self.pending:
            return
        try:
            targets = {t.name: t for t in await asyncio.to_thread(self.targets) if t.name not in self.stopped}
        except Unreadable:
            return  # a locked Keychain is not a sink turned off: everything waits for the next round
        for item_id, d in list(self.pending.items()):
            if not targets and not d.flying:  # every sink off: nothing is held for a sink turned on later
                self._handled(item_id, self.reader.get(item_id))
                continue
            for name, host in d.hosts.items():  # turned off, or moved to another host, since its first try: dropped
                if name not in targets or targets[name].host != host:
                    d.done.add(name)
            self._finish(item_id, d)
        if not self.pending or await self._at_mac():
            return
        entries, given = None, dict.fromkeys(targets, 0)
        read_out, link = bool(self.prefs.get("sinks.readout")), self.prefs.get("sinks.link")
        for item_id, d in list(self.pending.items()):
            item = self.reader.get(item_id)
            if d.message is None:
                if entries is None:
                    entries = {e["item"]: e for e in self._live() if isinstance(e, dict) and e.get("item")}
                entry = entries.get(item_id)
                if entry is None:  # dismissed on a screen, or claimed: never posted, never looked at again
                    self._handled(item_id, item)
                    continue
                if entry.get("quiet") or item is None or not item.waiting(now):
                    continue  # a night shift's blocker, or snoozed: held
                d.message = message(item, entry, read_out, link)
                d.hosts = {t.name: t.host for t in targets.values()}
            elif item is None or not item.waiting(now):
                continue  # snoozed since its first try: tried again once it waits again
            for name in d.hosts:
                if name in d.next_at:  # a clock stepped back: never more than the longest wait away
                    d.next_at[name] = min(d.next_at[name], now + BACKOFF_SECS[-1])
                if name in d.done or name in d.flying or d.next_at.get(name, 0.0) > now or given[name] >= PER_ROUND:
                    continue
                given[name] += 1
                d.flying.add(name)
                task = asyncio.get_running_loop().create_task(self._attempt(item_id, d, targets[name]))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _attempt(self, item_id: str, d: Delivery, target: Target) -> None:
        try:
            result, wait, status = await self._try(target.build(d.message, self._clock()))
        finally:
            d.flying.discard(target.name)
        self._count(target.name, status)
        if result == "not reached" and target.name not in self.stopped:
            n = d.tries[target.name] = d.tries.get(target.name, 0) + 1
            wait = min(max(wait or 0.0, BACKOFF_SECS[min(n, len(BACKOFF_SECS)) - 1]), BACKOFF_SECS[-1])
            d.next_at[target.name] = self._clock() + wait
        else:
            d.done.add(target.name)
        self._finish(item_id, d)

    def _count(self, name: str, status: int | None) -> None:
        """A server error (5xx) counts; an answer from the server ends the count; a network error leaves it."""
        if status is None:
            return
        self.errors[name] = self.errors.get(name, 0) + 1 if status >= 500 else 0
        if self.errors[name] >= STOP_AFTER and name not in self.stopped:
            self.stopped[name] = f"refused ({STOP_AFTER} server errors in a row: check the server, then Send a test)"
            logger.warning(f"sinks: {name} stopped after {STOP_AFTER} server errors in a row")

    def restart(self) -> None:
        """The settings changed, or a test was sent: a stopped sink is tried again."""
        self.errors.clear()
        self.stopped.clear()

    def _finish(self, item_id: str, d: Delivery) -> None:
        """Handled once every sink of its first try sent it, refused it, or was turned off or moved."""
        if self.pending.get(item_id) is d and d.message is not None and not d.flying and set(d.hosts) <= d.done:
            self._handled(item_id, self.reader.get(item_id))

    async def try_once(self, post: Post) -> tuple[str, float | None]:
        """`sent`, `refused (<status>: <what to check>)` (not tried again: the setting is wrong) or `not reached`
        (tried again), and how long the server asked to wait (its Retry-After header: a body is never read)."""
        result, wait, _ = await self._try(post)
        return result, wait

    async def _try(self, post: Post) -> tuple[str, float | None, int | None]:
        """try_once, with the status (None when no server answered). Logs the sink and the status only: a URL or an
        error's text can hold a token."""
        try:
            got = await asyncio.wait_for(self._post(post), TIMEOUT_SECS + 5)
        except Exception as e:
            logger.info(f"sinks: {post.sink} not reached ({type(e).__name__})")
            return "not reached", None, None
        status, wait = got if isinstance(got, tuple) else (got, None)
        if 200 <= status < 300:
            return "sent", None, status
        if status in (408, 429) or status >= 500:
            logger.info(f"sinks: {post.sink} answered {status}: tried again")
            return "not reached", wait, status
        logger.warning(f"sinks: {post.sink} refused the message ({status}): check its setting")
        return f"refused ({status}: {REFUSED.get(status, 'check the settings')})", None, status

    async def send_test(self) -> dict:
        """`pointe notify test` and the page's Send a test: one try per sink that is on, with the saved settings, now,
        at the computer or not."""
        try:
            targets = await asyncio.to_thread(self.targets)
        except Unreadable:
            return {"keychain": "not read: unlock it and try again"}
        self.restart()
        m = Message(item="test", kind="test", title=TEST_TITLE, body=TEST_BODY, link=self.prefs.get("sinks.link"))
        results = await asyncio.gather(*(self.try_once(t.build(m, self._clock())) for t in targets))
        return {t.name: r for t, (r, _) in zip(targets, results)}

    # ---- the file ----

    def _handled(self, item_id: str, item) -> None:
        self.pending.pop(item_id, None)
        if item is not None:
            token = _token(item)
            self.done.pop(token, None)
            self.done[token] = None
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
        never touches the Keychain. Reads the Keychain: call it off the event loop."""
        get = self.prefs.get

        def has(name):
            try:
                return bool(self.secrets.get(name))
            except Unreadable:
                return None

        server, topic = get("sinks.ntfy_server"), get("sinks.ntfy_topic")
        try:
            webhook = self.secrets.get("webhook") if get("sinks.webhook") else None
            ntfy = ntfy_token(self.secrets.get("ntfy"), server) if get("sinks.ntfy") else None
        except Unreadable:
            webhook = ntfy = None
        return {
            "ntfy": {"on": get("sinks.ntfy"), "server": server, "topic": topic,
                     "subscribe": f"{server.rstrip('/')}/{topic}" if topic else "", "public": host_of(server) == "ntfy.sh",
                     "token": bool(ntfy) if get("sinks.ntfy") else None, "stopped": self.stopped.get("ntfy", "")},
            "telegram": {"on": get("sinks.telegram"), "chat": get("sinks.telegram_chat"),
                         "token": has("telegram") if get("sinks.telegram") else None,
                         "stopped": self.stopped.get("telegram", "")},
            "webhook": {"on": get("sinks.webhook"), "host": host_of(webhook) if webhook else "",
                        "secret": has("webhook_secret") if get("sinks.webhook") else None,
                        "stopped": self.stopped.get("webhook", "")},
            "readout": get("sinks.readout"), "link": get("sinks.link"), "app_with_link": APP_WITH_LINK,
            # Off a Mac the idle time is not read (mac.IdleClock): the user is never "at this computer", so it posts.
            "at_computer": sys.platform == "darwin", "keychain": "Keychain" if sys.platform == "darwin" else "login keyring",
            "hosts": self.hosts(),
        }

    def prepare(self, body: dict) -> tuple[int, str | dict]:
        """The page's Save, all but the prefs: checks everything, then saves and removes secrets. Returns the prefs
        changes to make on the event loop (the daemon's Prefs is not written from two threads). Reads and writes the
        Keychain: call it off the event loop."""
        if not isinstance(body, dict):
            return 400, "Not a settings change."
        changes, saves, forget = {}, {}, []
        if "readout" in body:
            changes["sinks.readout"] = body["readout"]
        if "link" in body:
            changes["sinks.link"] = body["link"]
        ntfy, telegram, webhook = (body.get(n) if isinstance(body.get(n), dict) else {} for n in NAMES)
        if "server" in ntfy:
            if not https(ntfy["server"]):
                return 400, "The ntfy server must be an https:// address."
            changes["sinks.ntfy_server"] = ntfy["server"].rstrip("/")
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
                if name == "webhook" and not https(value):
                    return 400, "The webhook must be an https:// address."
                if name == "telegram" and not _BOT.match(value):
                    return 400, "That is not a bot token: BotFather gives one like 123456789:AAE…, with the colon."
                if not _secret_ok(value):
                    return 400, f"The {name.replace('_', ' ')} must be plain text on one line."
                saves[name] = value
        for name, part in (("ntfy", ntfy), ("telegram", telegram), ("webhook", webhook)):
            if "on" in part:
                changes[f"sinks.{name}"] = part["on"]
            elif name in ("telegram", "webhook") and name in forget:  # Remove of what it cannot send without: off too
                changes[f"sinks.{name}"] = False
        keys = ("sinks.ntfy", "sinks.ntfy_server", "sinks.ntfy_topic", "sinks.telegram", "sinks.telegram_chat",
                "sinks.webhook")
        will = {**{k: self.prefs.get(k) for k in keys}, **changes}
        try:
            has = lambda name: name in saves or (name not in forget and bool(self.secrets.get(name)))  # noqa: E731
            if will["sinks.ntfy"] is True and not will["sinks.ntfy_topic"]:
                changes["sinks.ntfy_topic"] = new_topic()  # turned on for the first time: its topic is made here
            if will["sinks.telegram"] is True and not (will["sinks.telegram_chat"] and has("telegram")):
                return 409, "Telegram needs its bot token and a chat id."
            if will["sinks.webhook"] is True and not has("webhook"):
                return 409, "The webhook needs its URL."
            moved = server_of(will["sinks.ntfy_server"]) != server_of(self.prefs.get("sinks.ntfy_server"))
            if moved and "ntfy" not in saves and "ntfy" not in forget and self.secrets.get("ntfy"):
                forget.append("ntfy")  # a token is for the server it was given for, never the next one
        except Unreadable:
            return 409, "The Keychain did not answer: unlock it and try again."
        if "ntfy" in saves:
            saves["ntfy"] = f"{server_of(will['sinks.ntfy_server'])} {saves['ntfy']}"
        try:
            self.prefs.check(changes)
        except ValueError as e:
            return 400, str(e)
        for name, value in saves.items():
            if why := self.secrets.save(name, value):
                return 409, f"Not saved: {why}."
        for name in forget:
            self.secrets.forget(name)
        return 200, changes

    def configure(self, body: dict) -> tuple[int, str | dict]:
        """prepare, the prefs change and the view at once: for a caller on one thread (tests, a script)."""
        status, result = self.prepare(body)
        if status != 200:
            return status, result
        self.prefs.update(result)
        self.restart()
        return 200, self.view()


# ---------- the daemon's side ----------

def install(app, host) -> Sinks:
    """The routes, and the worker for the daemon's lifespan. In daemon.py:

        SINKS = sinks.install(app, SimpleNamespace(reader=ATTENTION.reader(), prefs=PREFS, folder=STATE_DIR,
                                                   at_mac=IDLE.at_mac, live=lambda: _attention(), hub_node=...))

    Every route is the owner's: the page on this computer, a script with its token, or the owner's phone app; never a
    page opened over the private network. None of them answers an item."""
    from contextlib import asynccontextmanager

    from fastapi import Request
    from fastapi.responses import PlainTextResponse

    sinks = Sinks(host.reader, prefs=host.prefs, folder=host.folder, at_mac=host.at_mac, live=host.live,
                  hub_node=getattr(host, "hub_node", lambda machine: False))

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
        status, result = await asyncio.to_thread(sinks.prepare, body)
        if status != 200:
            return PlainTextResponse(result, status_code=status)
        sinks.prefs.update(result)  # on the event loop, as every other change of the daemon's prefs
        sinks.restart()
        return await asyncio.to_thread(sinks.view)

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


def owner(request) -> bool:
    """The page on this computer, a script with its token, or the owner's phone app: never a page opened over the
    private network (the TLS listener), which another paired browser can be."""
    from pointe.remote import Remote

    scope = getattr(request, "scope", None)
    if scope is None:  # no ASGI scope: the daemon calling its own route in-process, never a network client
        return True
    return not Remote.on_tls_listener(scope) or bool(scope.get("state", {}).get("pointe_phone"))


def private(prefs: dict) -> dict:
    """GET /voice/prefs without the ntfy topic: whoever knows it reads every message. The owner's GET /voice/sinks
    shows it."""
    return {k: v for k, v in prefs.items() if k != "sinks.ntfy_topic"}


def refused_in_prefs(body: dict) -> bool:
    """POST /voice/prefs never changes a sink: a page opened over the private network could point every message, and
    the saved token, at a server of its choosing."""
    return any(isinstance(k, str) and k.startswith(PREFIX) for k in body)


# ---------- the command line: pointe notify test ----------

def main(argv: list[str]) -> int:
    if argv != ["test"]:
        print("usage: pointe notify test", file=sys.stderr)
        return 2
    from pointe import childenv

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
    print("With the saved settings:")
    for name, result in results.items():
        print(f"{name}: {result}")
    return 0 if all(r == "sent" for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
