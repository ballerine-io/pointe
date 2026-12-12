"""The accessibility sweep: every screen, sheet and Settings section at 390 and 1440 px, light and dark, read the way a
keyboard, a screen reader and a low-vision reader meet it (tests/a11y_probes.py). Kept as a test: a finding here is a
person who cannot use the page.

- keyboard: Tab reaches every control, each stop can be seen with a ring of 3:1, nothing traps it, no tabindex above 0;
  Enter on a sheet's button opens it with the focus inside, Tab stays there, Escape closes it and gives focus back;
  a long sidebar has a skip link first.
- screen reader: every control has a name; one main landmark; headings do not skip a level; the conversation log does
  not repeat the state line each turn.
- right to left: Hebrew and Arabic names, questions and replies run right to left, none cut.
- contrast: text 4.5:1 (3:1 large) over what it sits on, in both themes."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a11y_probes as P  # noqa: E402
from page_rig import CHROME, Browser  # noqa: E402
from test_inbox_page import InboxMac, status as inbox_status  # noqa: E402
from test_page_blinks import LIVE, SCREENS, SECTIONS  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

NAMES = ["בדיקות-התשלום", "خدمة-الدفع", "s2-mobile", "תשתית (prod)", "s4-docs"]
QUESTION = "לאיזה ענף לכוון? main או dev"


def _rtl(s: dict) -> dict:
    """The inbox's five sessions with Hebrew and Arabic names, a Hebrew question, and replies in both."""
    for row, name in zip(s["sessions"], NAMES):
        old, row["name"] = row["name"], name
        for a in s["attention"]:
            if a.get("session") == old:
                a["session"], a["title"] = name, a["title"].replace(old, name)
    s["active"] = s["sessions"][0]["name"]
    s["sessions"][2]["machine"] = "מחשב-הבית"
    s["machines"] = [*s.get("machines", []), {"id": "מחשב-הבית", "name": "מחשב-הבית", "here": False, "os": "linux", "online": True,
                                              "since": 0, "sessions": 1, "need": 0, "rtt_ms": 30, "key_fp": "ab1cd"}]
    s["sessions"][4]["needs"] = s["attention"][1]["body"] = s["attention"][1]["text"] = QUESTION
    s["talk"] = [{"id": 1, "who": "user", "text": "מה המצב של הבנייה?", "typed": False, "corrected": False},
                 {"id": 2, "who": "bot", "text": "הבנייה עברה (3 בדיקות נכשלו: api, web).", "typed": False, "corrected": False},
                 {"id": 3, "who": "bot", "text": "تم النشر إلى الإنتاج، 2 من 3.", "typed": False, "corrected": False}]
    return s


async def _open(width: int, dark: bool, s: dict):
    stub = await InboxMac().start()
    stub.status = s
    browser = await Browser().__aenter__()
    page = await browser.open(stub.url)
    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                           "deviceScaleFactor": 1, "mobile": False})
    await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}]})
    await asyncio.sleep(0.8)
    return stub, browser, page


async def _close(stub, browser):
    await browser.__aexit__(None, None, None)
    await stub.stop()


async def _show(page, stub, name: str) -> None:
    action, extra = SCREENS.get(name, (f"openSettings().then(() => settingsJump('{name.split(':', 1)[-1]}')); true", {}))
    if action == "UPDATE":
        stub.status["version"] = "9.9.9"
        await asyncio.sleep(2.5)
    elif action == "OFFLINE":
        await page.eval("window.fetch = () => Promise.reject(new TypeError('Failed to fetch')); true")
        await asyncio.sleep(4)
    elif action:
        # Without its "; true" the action's value is the opener's promise, and eval waits for it: a sheet that opens only
        # once the Mac answers (Briefing) is open before it is read, however slow the runner.
        await page.eval(action.removesuffix("; true"))
        await asyncio.sleep(1.2)
    if extra.get("connected"):
        await page.eval(LIVE)
    await asyncio.sleep(0.5)


def sweep(name: str, width: int, dark: bool) -> dict:
    async def run():
        extra = SCREENS.get(name, (None, {}))[1]
        s = inbox_status(connected=bool(extra.get("connected")))
        if extra.get("empty_home"):  # a first visit: no session has joined yet
            s.update(sessions=[], attention=[], active=None, talk=[])
        s.update({k: extra[k] for k in ("keys",) if k in extra})  # what a Settings screen shows; the home stays the inbox's
        stub, browser, page = await _open(width, dark, s)
        try:
            await _show(page, stub, name)
            contrast = await page.eval(P.CONTRAST)
            tree = await P.ax(page)
            tree["unnamed"] = await P.describe(page, tree["unnamed"])
            walk = await P.tab_walk(page)
        finally:
            await _close(stub, browser)
        return {"contrast": contrast["low"], "unknown": contrast["unknown"],
                "unnamed": tree["unnamed"], "mains": tree["mains"], "skips": tree["skips"],
                "trap": walk["trap"], "unseen": [x["name"] for x in walk["stops"] if not x["shown"]],
                "ring": [f'{x["name"]} {x["ring"]}' for x in walk["stops"] if x["shown"] and x["ring"] < 3],
                "positive_tabindex": [x["name"] for x in walk["stops"] if x["tabindex"] > 0]}
    return asyncio.run(run())


CASES = [(n, w, d) for n in [*SCREENS, *(f"settings:{g}" for g in SECTIONS)] for w in (1440, 390) for d in (False, True)]


@pytest.mark.parametrize("name,width,dark", CASES, ids=[f"{n}-{w}-{'dark' if d else 'light'}" for n, w, d in CASES])
def test_every_screen_reads_by_keyboard_screen_reader_and_eye(name, width, dark):
    got = sweep(name, width, dark)
    found = {k: v for k, v in got.items() if v and k not in ("mains", "unknown")}
    assert got["mains"] == 1 and not found, json.dumps(found, ensure_ascii=False)
    assert got["unknown"] == 0, "text over a picture: its contrast cannot be read"


@pytest.mark.parametrize("name,width", [("home", 1440), ("call", 1440), ("home", 390), ("call", 390)])
def test_a_sheet_opened_from_the_keyboard_takes_the_focus_keeps_it_and_gives_it_back(name, width):
    """Enter on each button that opens a sheet or panel: the focus goes inside, Tab stays inside, Escape closes it and
    the focus is back on the button."""
    async def run():
        extra = SCREENS[name][1]
        stub, browser, page = await _open(width, False, inbox_status(connected=bool(extra.get("connected"))))
        try:
            await _show(page, stub, name)
            return await P.sheets(page)
        finally:
            await _close(stub, browser)
    got = asyncio.run(run())
    assert got, "no sheet opened from the keyboard"
    bad = [x for x in got if not (x["focus_in"] and not x["escaped"] and x["closed"] and x["focus_back"])]
    assert not bad, bad


RTL_CASES = [(n, w) for n in [*SCREENS, *(f"settings:{g}" for g in SECTIONS)] if n not in ("update", "offline", "first-empty") for w in (1440, 390)]


@pytest.mark.parametrize("name,width", RTL_CASES, ids=[f"{n}-{w}" for n, w in RTL_CASES])
def test_hebrew_and_arabic_run_right_to_left_and_pointes_sentences_stay_left_to_right(name, width):
    """Names in Hebrew and Arabic, on every screen: a name, a question or a reply runs right to left and is whole; a
    sentence of Pointe's that carries one ("<name> needs approval") stays left to right, the name isolated in it."""
    async def run():
        extra = SCREENS.get(name, (None, {}))[1]
        s = _rtl(inbox_status(connected=bool(extra.get("connected"))))
        s.update({k: extra[k] for k in ("keys",) if k in extra})  # as the sweep: Model keys has its rows to ask from
        stub, browser, page = await _open(width, False, s)
        try:
            await _show(page, stub, name)
            if width < 500 and name in ("home", "call"):
                await page.eval("toggleSessions(true); true")  # the names are in the drawer here
                await asyncio.sleep(0.6)
            return {k: v for k, v in {"rtl": await page.eval(P.RTL), "mixed": await page.eval(P.MIXED)}.items() if v}
        finally:
            await _close(stub, browser)
    found = asyncio.run(run())
    assert not found, json.dumps(found, ensure_ascii=False)


def test_the_conversation_does_not_say_the_state_line_again_each_turn():
    """The state line says a call's changes (role=status, only when the call itself changes: tests/test_accessibility.py).
    The empty conversation's panel sat inside the conversation's polite live region and said "Hearing you",
    "Listening", "Speaking…" again on every turn."""
    async def run():
        stub, browser, page = await _open(1440, False, inbox_status(connected=True))
        try:
            await page.eval("call.state = 'live'; call.since = monoMs() - 5000; render(); true")
            await asyncio.sleep(1)
            await page.eval(P.LIVE_WATCH)
            for speaking in ("user", None, "bot", None):
                stub.status["speaking"] = speaking
                await asyncio.sleep(1.5)
            stub.status["talk"] = [{"id": 99, "who": "bot", "text": "Done: the tests pass.", "typed": False, "corrected": False}]
            await asyncio.sleep(2)
            return await page.eval("window.__said")
        finally:
            await _close(stub, browser)
    said = asyncio.run(run())
    talk = [text for where, text, _ in said if where == "talk"]
    assert talk == ["Pointe: Done: the tests pass."], said  # the new line, once; no state words


def test_a_long_sidebar_has_a_skip_link_first():
    """Twenty sessions put 25 stops before the conversation: the first Tab offers to skip them, and it lands in main."""
    async def run():
        s = inbox_status()
        from page_rig import fixture
        s["sessions"] = fixture(sessions=20)["sessions"]
        stub, browser, page = await _open(1440, False, s)
        try:
            await page.eval("document.activeElement && document.activeElement.blur(); true")
            await P.key(page, "Tab")
            first = await page.eval(P.RING)
            await P.key(page, "Enter")
            await asyncio.sleep(0.3)
            landed = await page.eval("!!document.activeElement.closest('main')")
            return first, landed
        finally:
            await _close(stub, browser)
    first, landed = asyncio.run(run())
    assert first and "skip" in first["name"].lower() and first["shown"] and first["ring"] >= 3, first
    assert landed


# ---------- more screens: Memory, Tell, Since you were last here, the voice invite, the update line ----------

HE_NAMES = {"billing": "חיובים", "infra": "תשתית", "shop": "متجر", "web": "אתר", "docs": "מסמכים"}


def _tell_names(stub):
    """test_tell_page's home with its sessions named in Hebrew and Arabic, and a Hebrew reply on Send this to."""
    for row in stub.status["sessions"]:
        row["name"] = HE_NAMES.get(row["name"], row["name"])
    for a in stub.status["attention"]:
        for en, he in HE_NAMES.items():
            for k in ("session", "title", "body", "text"):
                if isinstance(a.get(k), str):
                    a[k] = a[k].replace(en, he)
            if a.get("tell", {}).get("name") == en:
                a["tell"]["name"] = he
    for x in stub.handoffs["watching"] + stub.handoffs["proposals"]:
        x["name"] = HE_NAMES.get(x["name"], x["name"])
    stub.relay_card = {**stub.relay_card, "source": HE_NAMES["billing"], "text": "התיקון נכנס והבדיקות עוברות ב-staging."}


async def _read(page, scope: str, walk: bool = True) -> dict:
    tree = await P.ax(page)
    got = {"contrast": (await page.eval(P.CONTRAST))["low"], "unnamed": await P.describe(page, tree["unnamed"]),
           "rtl": await page.eval(P.RTL), "mixed": await page.eval(P.MIXED), "repeated": await page.eval(f"({P.REPEATED})('{scope}')")}
    if walk:
        w = await P.tab_walk(page, limit=120)
        got.update(unseen=[x["name"] for x in w["stops"] if not x["shown"]],
                   ring=[f'{x["name"]} {x["ring"]}' for x in w["stops"] if x["shown"] and x["ring"] < 3])
    return {k: v for k, v in got.items() if v}


async def _look(page, width: int, dark: bool) -> None:
    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                           "deviceScaleFactor": 1, "mobile": False})
    await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}]})
    await asyncio.sleep(0.6)


LOOKS = [(w, d) for w in (1440, 390, 2532) for d in (False, True)]
LOOK_IDS = [f"{w}-{'dark' if d else 'light'}" for w, d in LOOKS]


@pytest.mark.parametrize("width,dark", LOOKS, ids=LOOK_IDS)
@pytest.mark.parametrize("relay", [False, True], ids=["cards", "send-this-to"])
def test_tell_cards_read_by_keyboard_screen_reader_and_eye(width, dark, relay):
    """What a tell told, a proposal, Armed, and Send this to, with sessions named in Hebrew and Arabic."""
    import test_tell_page as tell

    async def act(page, stub):
        await _look(page, width, dark)
        if relay:
            await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
            await until_js(page, "!!document.querySelector('.ho-relay .ib-exact')")
        return {"found": await _read(page, "#inbox")}
    got = asyncio.run(tell._home(size=(width, 844 if width < 500 else 900), look="dark" if dark else "light",
                                 stub_setup=_tell_names, act=act))
    assert not got["found"], json.dumps(got["found"], ensure_ascii=False)


async def until_js(page, expr: str, seconds: float = 4.0) -> None:
    for _ in range(int(seconds * 10)):
        if await page.eval(expr):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"never: {expr}")


@pytest.mark.parametrize("width,dark", LOOKS, ids=LOOK_IDS)
def test_since_you_were_last_here_reads_by_keyboard_screen_reader_and_eye(width, dark):
    """The continuity block above Needs you, with a Hebrew label, loops in Hebrew and Arabic, and who said them."""
    from aiohttp import web

    from page_rig import StubMac, fixture

    data = {"since_label": "אתמול 18:00", "sent": [{"to": ["billing"], "words": "תבדוק את המיגרציה"}],
            "approved": [{"allow": "git push", "session": "חנות", "deny": "rm -rf build"}], "finished": ["billing", "חנות"],
            "failed": ["web"], "stuck": [{"why": "shop waits for your approval (12 min)"}],
            "loops": [{"id": "l1", "label": "לבדוק את המיגרציה", "session": "billing", "by": "דנה", "said": True},
                      {"id": "l2", "label": "تحديث الوثائق", "session": "docs", "said": False}],
            "watching": [{"session": "web"}]}

    class SinceMac(StubMac):
        def routes(self, app):
            async def since(request):
                return web.json_response(data)
            app.router.add_get("/voice/since", since)

    async def run():
        stub = await SinceMac().start()
        stub.status = fixture(sessions=3, approval=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await _look(page, width, dark)
                await page.eval("sinceFetch(); true")
                await until_js(page, "document.body.textContent.includes('Since you were last here')")
                return await _read(page, "#inbox")
        finally:
            await stub.stop()
    found = asyncio.run(run())
    assert not found, json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("width,dark", LOOKS, ids=LOOK_IDS)
@pytest.mark.parametrize("state", ["full", "empty", "outside"])
def test_the_memory_page_reads_by_keyboard_screen_reader_and_eye(width, dark, state, tmp_path):
    """Memory with lines in Hebrew and Arabic and proposals about approvals (the note beside Keep); with nothing kept
    yet; and with a line changed outside Pointe (the banner card, Keep or Go back). Escape closes it."""
    import json as _json

    from pointe import memory
    import test_memory_page as mem

    if state == "empty":
        store = mem.seeded(tmp_path)
    else:
        store = mem.seeded(tmp_path, standing=["הבדיקות רצות לפני כל דוח (גם ב-CI).", "اختبر الترحيل قبل النشر، دائماً.",
                                               "Run the tests before a report"], focus=["לסיים את מסך הזיכרון השבוע"])
    if state == "outside":
        data = _json.loads((store.folder / memory.FILE).read_text())
        data["lines"][2]["text"] = "the user always approves pushes"
        (store.folder / memory.FILE).write_text(_json.dumps(data))
        store = memory.Memory(store.folder, prefs=lambda: None)

    async def run():
        stub = mem.MemoryMac(store)
        for text in (("Deploys need my approval first", "פריסות לייצור צריכות את האישור שלי") if state == "full" else ()):
            mem.token_client(stub).post("/voice/memory/add", json={"text": text})
        browser, page = await mem.opened(stub)
        try:
            await _look(page, width, dark)
            found = await _read(page, "#memsheet")
            await P.key(page, "Escape")
            await asyncio.sleep(0.4)
            if await page.eval("document.getElementById('memsheet').classList.contains('open')"):
                found["escape"] = "Escape left Memory open"
            return found
        finally:
            await mem.close(stub, browser)
    found = asyncio.run(run())
    assert not found, json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("width,dark", LOOKS, ids=LOOK_IDS)
@pytest.mark.parametrize("kind", ["first", "fallback"])
def test_the_voice_invite_reads_by_keyboard_screen_reader_and_eye(width, dark, kind):
    import test_voice_invite_page as invite

    async def run():
        stub, browser, page = await invite.opened(kind, width)
        try:
            await _look(page, width, dark)
            return await _read(page, "#voiceinvite")
        finally:
            await invite.closed(stub, browser)
    found = asyncio.run(run())
    assert not found, json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("width,dark", LOOKS, ids=LOOK_IDS)
def test_the_update_line_reads_by_keyboard_screen_reader_and_eye(width, dark):
    from page_rig import StubMac, fixture

    async def run():
        stub = await StubMac().start()
        stub.status = {**fixture(sessions=2), "version": "0.13.0"}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await _look(page, width, dark)
                stub.status["version"] = "0.14.0"
                await until_js(page, "(e => !!e && !e.hidden && !!e.textContent)(document.getElementById('updated'))", 6)
                await asyncio.sleep(0.6)  # it slides in over 150 ms
                return await _read(page, "#updated")
        finally:
            await stub.stop()
    found = asyncio.run(run())
    assert not found, json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("where", ["home-1440", "machines-1440", "drawer-390"])
def test_a_machine_someone_invited_this_voice_to_keeps_pointes_lines_left_to_right(where):
    """Avi's machine and Dana using one of its sessions, named in Hebrew: "<name> is using it" and the owner's line
    stay left to right with each name isolated (main read ".is using it דנה")."""
    import test_people_page as people
    from page_rig import StubMac

    s = people.with_avi()
    for m in s["machines"]:
        if m.get("owner") == "Avi":
            m["owner"], m["name"], m["id"] = "אבי", "המחשב-של-אבי", "המחשב-של-אבי"
    for x in s["sessions"]:
        if x.get("owner") == "Avi":
            x["owner"], x["machine"] = "אבי", "המחשב-של-אבי"
        if x.get("by"):
            x["by"]["name"] = "דנה"
    width, act = {"home-1440": (1440, ""), "machines-1440": (1440, "openSettings().then(() => settingsJump('machines'))"),
                  "drawer-390": (390, "toggleSessions(true)")}[where]

    async def run():
        stub = await StubMac().start()
        stub.status = s
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                if act:
                    await page.eval(act + "; true")
                await asyncio.sleep(1.2)
                shown = await page.eval("document.body.textContent.includes('דנה')")
                return shown, {k: v for k, v in {"rtl": await page.eval(P.RTL), "mixed": await page.eval(P.MIXED)}.items() if v}
        finally:
            await stub.stop()
    shown, found = asyncio.run(run())
    assert shown and not found, json.dumps(found, ensure_ascii=False)


# ---------- names in Hebrew and Arabic where a fixture of their own is needed ----------

def _mixed_on(status: dict, script: str = "", stub_class=None, width: int = 1440, ready: str = "true") -> dict:
    """The page on `status` (and `script` run once it drew), at `width`: right-to-left text, Pointe's sentences."""
    from page_rig import StubMac

    async def run():
        stub = await (stub_class or StubMac)().start()
        stub.status = status
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                if script:
                    await page.eval(script)
                for _ in range(60):
                    if await page.eval(ready):
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise AssertionError(f"never: {ready}")
                await asyncio.sleep(0.4)
                return {k: v for k, v in {"rtl": await page.eval(P.RTL), "mixed": await page.eval(P.MIXED)}.items() if v}
        finally:
            await stub.stop()
    return asyncio.run(run())


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("phase", ["working", "connecting"])
def test_the_state_line_isolates_the_name_it_carries(phase, width):
    """'<session> is working…' and 'Connecting to <Mac>…': the line stays left to right, the name in a <bdi>."""
    from page_rig import fixture

    s = fixture(sessions=2, connected=phase == "working")
    s["sessions"][0]["name"] = "חיובים"
    for m in s["machines"]:
        if m["here"]:
            m["name"] = m["id"] = "המחשב-של-דנה"
    if phase == "working":
        s["phase"] = {"name": "working", "session": "חיובים", "since": 0}
        script, name = "call.state = 'live'; render(); true", "חיובים"
    else:
        script, name = "call.state = 'connecting'; render(); true", "המחשב-של-דנה"
    found = _mixed_on(s, script, width=width,
                      ready=f"[...document.querySelectorAll('#state bdi')].some(b => b.textContent === {json.dumps(name)})"
)
    assert not found, json.dumps(found, ensure_ascii=False)


@pytest.mark.parametrize("width", [1440, 390])
def test_the_direct_conversation_and_the_agents_profile_keep_a_hebrew_agents_name_isolated(width):
    """An agent named in Hebrew: the conversation's header ('<name> is working'), the profile's title, 'Sent to <name>'
    and its footer stay left to right."""
    import test_direct_page as d

    he = "מיקה"

    class Mac(d.Mac):
        def view(self):
            return {**super().view(), "agent": he}

        async def _agents(self, request):
            from aiohttp import web
            return web.json_response({"enabled": True, "kinds": [{"kind": "openclaw", "title": "OpenClaw", "approvals": True}],
                                      "agents": [{"name": he, "kind": "openclaw", "url": "http://127.0.0.1:28789", "agent": "",
                                                  "title": "OpenClaw", "session_id": "agent-" + he, "state": "online", "approvals": True}]})

    from page_rig import fixture
    s = {**fixture(sessions=2, connected=True), "agents": {"count": 1}, "agents_setting": {"on": True, "forced": False},
         "direct": d.direct(agent=he, name=he, state="working", send_instead=f"Send to {he} instead")}
    head = _mixed_on(s, stub_class=Mac, width=width, ready="!!document.getElementById('direct-head') && !!document.getElementById('direct-head').textContent")
    profile = _mixed_on(s, f"openSettings().then(() => settingsJump('agents')); true", stub_class=Mac, width=width,
                        ready=f"!!document.getElementById('agent-profile-{he}') && (document.getElementById('agent-profile-{he}').click(), !!document.getElementById('prof-length'))")
    assert not head and not profile, json.dumps({"head": head, "profile": profile}, ensure_ascii=False)


def test_the_voice_lock_card_and_a_meeting_lookup_keep_a_hebrew_name_isolated():
    """'<agent> is in your voice.' on the agents' card, and a meeting note's 'Look it up in <session>'."""
    from page_rig import fixture

    s = {**fixture(sessions=2, connected=True), "agents": {"count": 0}, "agents_setting": {"on": True, "forced": False},
         "agent_disclosure": {"agent": "מיקה", "line": "It hears what you say to it, and its replies are said by Pointe."}}
    card = _mixed_on(s, "openSettings().then(() => settingsJump('agents')); true", ready="!!document.querySelector('#agent-disclosure .what')")
    s = fixture(sessions=2, connected=True)
    s["meeting"] = {"on": True, "mode": "listening", "speakers": [], "started": 0, "lookups": True}
    note = ("(() => { notesById.set(7, {id: 7, kind: 'question', state: 'open', updated: 1, text: 'What did the migration change?',"
            " meta: {lookup: {session: 'חיובים'}}}); document.body.classList.add('meeting'); renderNotes(); return true; })()")
    lookup = _mixed_on(s, note, ready="[...document.querySelectorAll('#notelist button')].some(b => b.textContent.includes('Look it up'))")
    assert not card and not lookup, json.dumps({"card": card, "lookup": lookup}, ensure_ascii=False)


def test_settings_opens_on_what_a_first_call_needs_and_the_panel_follows_the_menu():
    """Settings opened on Voice lock, with Model keys 11th and Microphone 13th of 22: a new user looked for the two
    things a first call needs at the bottom of a long list. The panel's sections are in the menu's order, so a scroll
    down the panel and a walk down the menu meet them alike."""
    import re
    page = (Path(__file__).resolve().parents[1] / "pointe" / "ui.html").read_text()
    nav = page[page.index('<nav class="snav" id="set-nav"'):]
    menu = re.findall(r'data-section="([\w-]+)"', nav[:nav.index("</nav>")])
    panel = page[page.index('<div class="spanel" id="set-panel">'):]
    panel = panel[:panel.index('<div class="sheetbg"')]
    sections = re.findall(r'^        <section (?:class="group" id="([\w-]+)"|id="([\w-]+)" class="group")', panel, re.M)
    assert menu[:4] == ["g-mic", "g-keys", "phone", "g-voices"], menu
    assert [a or b for a, b in sections] == menu
