"""A direct conversation with an agent, and the agent's profile, on the page (ui.html, ui_direct.html;
docs/features/direct-conversation.md). The conversation is drawn from the status's `direct`: her name and state, each
reply with the said part marked sentence by sentence and the rest under "On screen, not read aloud", Continue, Again,
Stop and Back, what Pointe caught with "Send to mika instead". The profile is in Settings, Agents: every field, saved
as it changes, the Mac's refusal in its own words, and the exact brief she receives. Headless Chrome against the stub
Mac (tests/page_rig.py); skipped where that Chrome is not installed. Every name and line is made up.

uv run --locked pytest -q tests/test_direct_page.py --runslow
"""

import asyncio
import copy
import os
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

HEBREW = "שלוש פגישות."
REPLIES = [
    {"id": "r1", "session": "mika", "at": 1.0, "text": "Two meetings. The first is at nine.\n---\n09:00 Team sync",
     "final": True, "state": "heard", "screen": "09:00 Team sync\n10:30 שיחה עם דנה", "how": "rule", "error": False,
     "silenced": False, "sentences": [{"text": "Two meetings.", "state": "heard"}, {"text": "The first is at nine.", "state": "heard"}]},
    {"id": "r2", "session": "mika", "at": 2.0, "text": "mika did not answer.", "final": True, "state": "shown", "screen": "mika did not answer.",
     "how": "screen", "error": True, "silenced": False, "sentences": []},
    {"id": "r3", "session": "mika", "at": 3.0, "text": "The deploy is running.", "final": True, "state": "shown",
     "screen": "The deploy is running.", "how": "screen", "error": False, "silenced": True, "sentences": []},
    {"id": "r4", "session": "mika", "at": 4.0, "text": HEBREW + " הראשונה בתשע. אחריה שיחה.", "final": True, "state": "speaking",
     "screen": "", "how": "fit", "error": False, "silenced": False,
     "sentences": [{"text": HEBREW, "state": "heard"}, {"text": "הראשונה בתשע.", "state": "speaking"}, {"text": "אחריה שיחה.", "state": "waiting"}]},
]


def direct(**over) -> dict:
    return {"agent": "mika", "name": "mika", "refer": "she", "pipe": "word", "pipe_label": "Word for word", "length": "concise",
            "state": "speaking", "working_for": None, "activity": "", "streams": True, "steers": True,
            "replies": copy.deepcopy(REPLIES), "can_continue": False, "caught": None, "send_instead": "Send to mika instead",
            "adherence": "Followed in 9 of her last 10 replies", "mic_notice": False, "timings": [], **over}


PROFILE = {"say_as": {}, "refer": "she", "voice": "", "voice_fallback": {}, "speed": None, "language": "follow", "length": "concise",
           "style": "", "call_me": "", "long_replies": "short", "code": "screen", "pipe": "word", "read_back": False,
           "after_pointe": False, "leave_after": 0, "notes": True}
FIELDS = {"say_as": "Say the name as", "refer": "Refer to as", "voice": "Voice", "voice_fallback": "Fallback voice", "speed": "Speed",
          "language": "Language", "length": "Reply length", "style": "Style", "call_me": "Call me", "long_replies": "Long replies",
          "code": "Code, tables, links", "pipe": "My words reach it", "read_back": "Read my words back before sending",
          "after_pointe": "Commands only after Pointe", "leave_after": "Leave after silence", "notes": "Keep notes"}
SENT = ["language", "length", "style", "call_me", "long_replies", "code"]
CHOICES = {"refer": ["she", "he", "they", "it"], "language": {"follow": "follows me", "he": "Hebrew", "en": "English"},
           "length": ["brief", "concise", "detailed", "thorough"],
           "long_replies": {"short": "The short part aloud, the rest on screen", "summarize": "Summarize long replies", "all": "Read all"},
           "code": {"screen": "Screen only", "describe": "Describe"},
           "pipe": {"word": "Word for word", "clean": "Cleaned up", "brief": "As a brief"}, "speed": [0.8, 0.9, 1.0, 1.1, 1.2]}
REFUSAL = "The style note is up to 300 letters; that one has 301."


class Mac(StubMac):
    """The stub Mac with one agent, mika, and her profile; /voice/direct answers as the daemon does."""

    def __init__(self):
        super().__init__()
        self.profile = copy.deepcopy(PROFILE)
        self.refuse = ""

    def view(self) -> dict:
        return {"agent": "mika", "profile": self.profile, "fields": FIELDS, "sent": SENT,
                "brief": f"[Pointe voice brief v1 #a41c]\nReply length: {self.profile['length']}.", "hash": "a41c",
                "how": "In front of the first message of the conversation, and again when the brief changes.",
                "agents_md": f"## Voice (Pointe)\nReply length: {self.profile['length']}.", "adherence": "", "choices": CHOICES}

    def routes(self, app) -> None:
        app.router.add_get("/voice/agents", self._agents)
        app.router.add_get("/voice/agents/{name}/profile", self._profile)
        app.router.add_post("/voice/agents/{name}/profile", self._profile_set)

    async def _agents(self, request):
        return web.json_response({"enabled": True, "kinds": [{"kind": "openclaw", "title": "OpenClaw", "approvals": True}],
                                  "agents": [{"name": "mika", "kind": "openclaw", "url": "http://127.0.0.1:28789", "agent": "",
                                              "title": "OpenClaw", "session_id": "agent-mika", "state": "online", "approvals": True}]})

    async def _profile(self, request):
        return web.json_response(self.view())

    async def _profile_set(self, request):
        body = await request.json()
        self.posts.append((request.path, body, 0.0))
        if self.refuse:
            return web.Response(status=409, text=self.refuse)
        self.profile.update(body)
        return web.json_response({**self.view(), "changed": list(body)})


async def _run(script, talking=None, width=None, reduce=False, mac=None):
    stub = await (mac or Mac)().start()
    stub.status = {**fixture(sessions=2, connected=True), "direct": talking, "agents": {"count": 1},
                   "agents_setting": {"on": True, "forced": False}}
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            if width:
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 2, "mobile": True})
            if reduce:
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
            await until(page, "typeof directFollow === 'function'")
            await page.eval("__fresh().then(() => true)")
            return await script(page, stub)
    finally:
        await stub.stop()


SHOWN = "(id => { const e = document.getElementById(id); return !!e && e.getClientRects().length > 0; })"


# ---------- the conversation ----------

def test_nothing_of_the_conversation_shows_outside_one():
    async def look(page, stub):
        return await page.eval(f"[{SHOWN}('direct'), document.getElementById('direct').hidden]")
    assert asyncio.run(_run(look)) == [False, True]


def test_the_header_says_who_and_what_she_is_doing_and_how_the_words_reach_her():
    async def look(page, stub):
        head = ("[document.getElementById('direct-head').textContent, document.getElementById('direct-sub').textContent,"
                " document.getElementById('direct-pipe').textContent, document.getElementById('direct-length').textContent]")
        speaking = await page.eval(head)
        named = await page.eval("[document.getElementById('direct').getAttribute('aria-labelledby'), document.getElementById('direct-head').tagName]")
        stub.status["direct"] = direct(state="working", working_for=72.4, activity="reading the calendar")
        await page.eval("__fresh().then(() => true)")
        working = await page.eval(head)
        stub.status["direct"] = direct(state="listening")
        await page.eval("__fresh().then(() => true)")
        return speaking, named, working, await page.eval(head)
    speaking, named, working, listening = asyncio.run(_run(look, direct()))
    assert speaking == ["mika, speaking", "", "Word for word", "Concise"]
    assert named == ["direct-head", "H2"], "a screen reader reads the header as the region's name"
    assert working == ["mika is working", "1 min 12 s · reading the calendar", "Word for word", "Concise"]
    assert listening[0] == "mika, listening"


def test_a_reply_shows_its_said_part_by_sentence_and_the_rest_under_its_label():
    async def look(page, stub):
        return await page.eval("""[...document.querySelectorAll('#direct-replies > li')].map(li => ({
          id: li.id, who: li.querySelector('.dwho').textContent, pointe: li.classList.contains('pointe'),
          said: [...li.querySelectorAll('.dsent')].map(s => [s.textContent.trim(), s.dataset.state]),
          label: (li.querySelector('.dscreen-label') || {}).textContent || '',
          screen: [...li.querySelectorAll('.dscreen > *')].map(p => [p.textContent, p.dir, getComputedStyle(p).direction]),
          note: (li.querySelector('.dnote') || {}).textContent || ''}))""")
    first, error, silenced, hebrew = asyncio.run(_run(look, direct()))
    assert first["id"] == "direct-reply-r1" and first["who"] == "mika" and not first["pointe"]
    assert first["said"] == [["Two meetings.", "heard"], ["The first is at nine.", "heard"]]
    assert first["label"] == "On screen, not read aloud"
    assert first["screen"] == [["09:00 Team sync", "auto", "ltr"], ["10:30 שיחה עם דנה", "auto", "rtl"]], "each line reads in its own direction"
    assert error["pointe"] and error["who"] == "Pointe", "Pointe's own line about a failed turn is not hers"
    assert error["screen"] == [["mika did not answer.", "auto", "ltr"]] and error["label"] == ""
    assert silenced["note"] == "Not read aloud: the stop could not be confirmed." and silenced["label"] == "On screen, not read aloud"
    assert [s[1] for s in hebrew["said"]] == ["heard", "speaking", "waiting"]


def test_the_sentence_being_said_is_marked_by_more_than_colour_and_hebrew_reads_from_the_right():
    async def look(page, stub):
        return await page.eval("""(() => { const li = document.getElementById('direct-reply-r4'), said = li.querySelector('.dsaid');
          const [heard, now, later] = [...li.querySelectorAll('.dsent')].map(s => getComputedStyle(s));
          return {dir: [said.dir, getComputedStyle(said).direction], current: li.querySelector('.dsent[data-state=speaking]').getAttribute('aria-current'),
                  line: [heard.textDecorationLine, now.textDecorationLine], weight: [heard.fontWeight, now.fontWeight],
                  dim: [heard.opacity, later.opacity], say: li.querySelector('.dsent[data-state=speaking] .sr').textContent,
                  english: getComputedStyle(document.querySelector('#direct-reply-r1 .dsaid')).direction}; })()""")
    got = asyncio.run(_run(look, direct()))
    assert got["dir"] == ["auto", "rtl"] and got["english"] == "ltr"
    assert got["current"] == "true" and got["say"].strip() == "Being said now:"
    assert got["line"] == ["none", "underline"], "an underline, not only a colour"
    assert int(got["weight"][1]) > int(got["weight"][0])
    assert float(got["dim"][1]) < float(got["dim"][0]) == 1.0, "what waits to be said is dimmed"


class SlowAgain(Mac):
    """A Mac that answers Again's POST a while after the others: requests sent together can land in any order."""
    async def _post(self, request):
        if request.path == "/voice/direct" and (await request.json()).get("do") == "again":
            await asyncio.sleep(0.4)
        return await super()._post(request)


@pytest.mark.parametrize("mac", [Mac, SlowAgain], ids=["prompt", "again-late"])
def test_the_buttons_post_what_they_say(mac):
    async def click(page, stub):
        shown = await page.eval(f"['continue', 'again', 'stop', 'back'].map(k => {SHOWN}('direct-' + k))")
        names = await page.eval("['continue', 'again', 'stop', 'back'].map(k => document.getElementById('direct-' + k).textContent.trim())")
        stub.status["direct"] = direct(state="listening", can_continue=True)
        await page.eval("__fresh().then(() => true)")
        cut = await page.eval(f"['continue', 'again', 'stop', 'back'].map(k => {SHOWN}('direct-' + k))")
        for n, key in enumerate(("continue", "again", "back"), 1):  # each click once the one before it has landed
            await page.eval(f"document.getElementById('direct-{key}').click(); true")
            await stub.posted("/voice/direct", n)
        stub.status["direct"] = direct(state="working", working_for=3.0)
        await page.eval("__fresh().then(() => true)")
        await page.eval("document.getElementById('direct-stop').click(); true")
        return shown, names, cut, await stub.posted("/voice/direct", 4)
    shown, names, cut, posts = asyncio.run(_run(click, direct(), mac=mac))
    assert shown == [False, True, True, True], "Continue only for a reply that was cut; Stop while she speaks"
    assert names == ["Continue", "Again", "Stop", "Back"]
    assert cut == [True, True, False, True], "nothing to stop while she listens"
    assert posts == [{"do": "continue"}, {"do": "again"}, {"do": "back"}, {"do": "stop"}]


def test_a_refused_button_says_why():
    class Closed(Mac):
        async def _post(self, request):
            if request.path == "/voice/direct":
                return web.json_response({"detail": "no direct conversation is open"}, status=409)
            return await super()._post(request)

    async def click(page, stub):
        await page.eval("document.getElementById('direct-again').click(); true")
        return await until(page, "document.getElementById('problem').textContent")

    async def run():
        stub = await Closed().start()
        stub.status = {**fixture(sessions=1, connected=True), "direct": direct()}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await until(page, "typeof directFollow === 'function'")
                await page.eval("__fresh().then(() => true)")
                return await click(page, stub)
        finally:
            await stub.stop()
    assert asyncio.run(run()) == "Again did not reach mika: no direct conversation is open"


def test_what_pointe_caught_shows_with_send_instead():
    async def look(page, stub):
        before = await page.eval(f"{SHOWN}('direct-caught')")
        stub.status["direct"] = direct(caught={"kind": "stop", "said": "עצרי", "did": "Stopped", "agent": "mika", "at": 5.0})
        await page.eval("__fresh().then(() => true)")
        line = await page.eval("[document.getElementById('direct-caught-line').textContent, document.getElementById('direct-send').textContent]")
        await page.eval("document.getElementById('direct-send').click(); true")
        return before, line, await stub.posted("/voice/direct", 1)
    before, line, posts = asyncio.run(_run(look, direct()))
    assert before is False
    assert line == ["Caught by Pointe: “עצרי”. Stopped.", "Send to mika instead"]
    assert posts == [{"do": "send", "text": "עצרי"}]


def test_adherence_shows_when_the_mac_has_a_line():
    async def look(page, stub):
        with_line = await page.eval(f"[{SHOWN}('direct-adherence'), document.getElementById('direct-adherence').textContent]")
        stub.status["direct"] = direct(adherence="")
        await page.eval("__fresh().then(() => true)")
        return with_line, await page.eval(f"{SHOWN}('direct-adherence')")
    assert asyncio.run(_run(look, direct())) == ([True, "Followed in 9 of her last 10 replies"], False)


def test_the_open_microphone_notice_offers_the_two_settings_and_stays_dismissed():
    async def look(page, stub):
        quiet = await page.eval(f"{SHOWN}('direct-mic')")
        stub.status["direct"] = direct(mic_notice=True)
        await page.eval("__fresh().then(() => true)")
        words = await page.eval("[document.getElementById('direct-mic-text').textContent, ...['ptt', 'addressed', 'dismiss'].map(k => document.getElementById('direct-mic-' + k).textContent)]")
        await page.eval("document.getElementById('direct-mic-ptt').click(); true")
        prefs = await stub.posted("/voice/prefs", 1)
        await page.eval("document.getElementById('direct-mic-dismiss').click(); true")
        gone = await page.eval(f"{SHOWN}('direct-mic')")
        await page.cdp("Page.reload")
        await page.wait_for_page()
        await until(page, "typeof directFollow === 'function'")
        await page.eval("__fresh().then(() => true)")
        return quiet, words, prefs, gone, await page.eval(f"[{SHOWN}('direct'), {SHOWN}('direct-mic')]")
    quiet, words, prefs, gone, later = asyncio.run(_run(look, direct()))
    assert quiet is False
    assert words == ["The microphone is always on and voice lock is off: talk in the room would reach mika, who can act on it.",
                     "Hold to talk", "Only when I say Pointe", "Dismiss"]
    assert prefs == [{"microphone": "ptt"}]
    assert gone is False and later == [True, False], "dismissed once, it stays dismissed in this browser"


@pytest.mark.parametrize("width", [1280, 402])
def test_every_control_of_the_conversation_has_a_name_and_nothing_runs_off_the_screen(width):
    from test_accessibility import UNNAMED

    async def look(page, stub):
        return await page.eval(UNNAMED), await page.eval(
            "[...document.querySelectorAll('#direct, #direct *')].filter(e => e.getClientRects().length && !e.closest('.sr') && "
            "e.getBoundingClientRect().right > innerWidth + 1).map(e => e.id || e.className)")
    talking = direct(mic_notice=True, can_continue=True, caught={"kind": "stop", "said": "stop", "did": "Stopped", "agent": "mika", "at": 5.0})
    assert asyncio.run(_run(look, talking, width=width)) == ([], [])


# ---------- the profile ----------

OPEN = "document.getElementById('agent-profile-mika').click(); true"


async def _profile(page, stub):
    await page.eval("openSettings().then(() => settingsJump('agents')); true")
    await until(page, "!!document.getElementById('agent-profile-mika')")
    await page.eval(OPEN)
    await until(page, "!!document.getElementById('prof-length')")


def _set(field: str, value: str) -> str:
    return (f"(() => {{ const e = document.getElementById('prof-{field}'); e.value = {value!r}; "
            "e.dispatchEvent(new Event('change', {bubbles: true})); return true; })()")


def test_the_profile_opens_with_every_field_her_brief_and_what_is_sent():
    async def look(page, stub):  # from the conversation's Profile: Settings opens on it
        await page.eval("document.getElementById('direct-profile').click(); true")
        await until(page, "!!document.getElementById('prof-length')")
        return await page.eval("""({
          shown: document.getElementById('settingssheet').classList.contains('open') && !document.getElementById('agent-profile-box').hidden,
          title: document.getElementById('prof-title').textContent,
          controls: [...document.querySelectorAll('#agent-profile-box [id^=prof-]')].filter(e => /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName))
            .map(e => [e.id.slice(5), e.tagName === 'INPUT' ? e.type : e.tagName.toLowerCase(), e.type === 'checkbox' ? e.checked : e.value]),
          length: [...document.getElementById('prof-length').options].map(o => [o.value, o.textContent]),
          language: [...document.getElementById('prof-language').options].map(o => [o.value, o.textContent]),
          sent: [...document.querySelectorAll('#agent-profile-box .psent')].map(e => [e.closest('[data-field]').dataset.field, e.textContent]),
          style: [document.getElementById('prof-style').maxLength, document.getElementById('prof-style-count').textContent],
          brief: [document.getElementById('prof-brief').textContent, document.getElementById('prof-brief').tagName, document.getElementById('prof-how').textContent],
          copy: document.getElementById('prof-copy').textContent,
          unnamed: [...document.querySelectorAll('#agent-profile-box input, #agent-profile-box select, #agent-profile-box textarea')]
            .filter(e => !(e.getAttribute('aria-label') || (e.labels && [...e.labels].map(l => l.textContent).join('')) || '').trim()).map(e => e.id)})""")
    got = asyncio.run(_run(look, direct()))
    assert got["shown"] and got["title"] == "mika's profile"
    assert got["controls"] == [
        ["say_as-en", "text", ""], ["say_as-he", "text", ""], ["refer", "select", "she"], ["voice", "text", ""],
        ["voice_fallback-en", "text", ""], ["voice_fallback-he", "text", ""], ["speed", "select", ""],
        ["language", "select", "follow"], ["length", "select", "concise"], ["style", "textarea", ""], ["call_me", "text", ""],
        ["long_replies", "select", "short"], ["code", "select", "screen"], ["pipe", "select", "word"],
        ["read_back", "checkbox", False], ["after_pointe", "checkbox", False], ["leave_after", "number", "0"], ["notes", "checkbox", True]]
    assert got["length"] == [["brief", "Brief"], ["concise", "Concise"], ["detailed", "Detailed"], ["thorough", "Thorough"]]
    assert got["language"] == [["follow", "Follows me"], ["he", "Hebrew"], ["en", "English"]]
    assert got["sent"] == [[f, "Sent to mika"] for f in ("language", "length", "style", "call_me", "long_replies", "code")]
    assert got["style"] == [300, "0 of 300"]
    assert got["brief"] == ["[Pointe voice brief v1 #a41c]\nReply length: concise.", "PRE",
                            "In front of the first message of the conversation, and again when the brief changes."]
    assert got["copy"] == "Copy for AGENTS.md" and got["unnamed"] == []


def test_a_field_is_saved_as_it_changes_and_the_brief_follows():
    async def change(page, stub):
        await _profile(page, stub)
        await page.eval(_set("length", "brief"))
        await stub.posted("/voice/agents/mika/profile", 1)
        brief = await until(page, "document.getElementById('prof-brief').textContent.includes('brief.') && document.getElementById('prof-brief').textContent")
        await page.eval(_set("say_as-he", "מיקה"))
        await stub.posted("/voice/agents/mika/profile", 2)
        await page.eval(_set("say_as-en", "Mika"))
        await stub.posted("/voice/agents/mika/profile", 3)
        await page.eval("document.getElementById('prof-notes').click(); true")
        await stub.posted("/voice/agents/mika/profile", 4)
        await page.eval(_set("leave_after", "120"))
        await stub.posted("/voice/agents/mika/profile", 5)
        await page.eval(_set("speed", "1.1"))
        await stub.posted("/voice/agents/mika/profile", 6)
        await page.eval(_set("speed", ""))
        return brief, await stub.posted("/voice/agents/mika/profile", 7), await page.eval("document.getElementById('prof-err').textContent")
    brief, posts, err = asyncio.run(_run(change))
    assert brief == "[Pointe voice brief v1 #a41c]\nReply length: brief."
    assert posts == [{"length": "brief"}, {"say_as": {"he": "מיקה"}}, {"say_as": {"en": "Mika", "he": "מיקה"}}, {"notes": False},
                     {"leave_after": 120}, {"speed": 1.1}, {"speed": None}]
    assert err == ""


def test_a_refused_value_shows_the_macs_sentence_beside_its_field():
    async def change(page, stub):
        await _profile(page, stub)
        stub.refuse = REFUSAL
        await page.eval(_set("style", "x" * 301))
        said = await until(page, "document.getElementById('prof-err').textContent")
        where = await page.eval("[document.getElementById('prof-err').getAttribute('role'), document.getElementById('prof-err').previousElementSibling.dataset.field, "
                                "document.getElementById('prof-style').value.length]")
        stub.refuse = "Reply length is one of: brief, concise, detailed, thorough."
        await page.eval(_set("length", "brief"))
        await until(page, "document.getElementById('prof-err').textContent.startsWith('Reply length')")
        return said, where, await page.eval("[document.getElementById('prof-err').previousElementSibling.dataset.field, document.getElementById('prof-length').value]")
    said, where, choice = asyncio.run(_run(change))
    assert said == REFUSAL and where == ["alert", "style", 301], "the words typed stay, to be fixed"
    assert choice == ["length", "concise"], "a choice the Mac refused goes back to what it holds"


def test_copy_for_agents_md_copies_her_text_and_profile_closes_again():
    async def copy_it(page, stub):
        await _profile(page, stub)
        await page.eval("window.copied = null; navigator.clipboard.writeText = async t => { copied = t; }; true")
        await page.eval("document.getElementById('prof-copy').click(); true")
        said = await until(page, "document.getElementById('prof-copy').textContent === 'Copied' && copied")
        pressed = await page.eval("document.getElementById('agent-profile-mika').getAttribute('aria-expanded')")
        await page.eval(OPEN)
        return said, pressed, await page.eval(f"[{SHOWN}('agent-profile-box'), document.getElementById('agent-profile-mika').getAttribute('aria-expanded')]")
    assert asyncio.run(_run(copy_it)) == ("## Voice (Pointe)\nReply length: concise.", "true", [False, "false"])


# ---------- what a voice-only control did, on the page (voice_lines.py) ----------

def test_a_voice_only_control_leaves_its_line_on_the_page_in_the_macs_words_and_goes_with_it():
    busy = "Not sent. shop is working on Noa's request from 14:02. Say send it anyway, and it goes."
    quiet = "Keeping tide quiet: you asked. Its finished turns are not read aloud, and wait under “updates from other sessions”. Say “stop keeping tide quiet” to hear it again."

    async def look(page, stub):
        lines = "[...document.querySelectorAll('#voicelines li')].map(li => [li.id, li.dataset.kind, li.textContent])"
        before = await page.eval(f"[{SHOWN}('voicelines'), {lines}]")
        stub.status["voice_lines"] = [{"id": 1, "kind": "quiet", "line": quiet, "at": 1.0}, {"id": 2, "kind": "busy", "line": busy, "at": 2.0}]
        await page.eval("__fresh().then(() => true)")
        shown = await page.eval(f"[{SHOWN}('voicelines'), document.getElementById('voicelines').getAttribute('role'), {lines}]")
        buttons = await page.eval("document.querySelectorAll('#voicelines button, #voicelines a').length")
        stub.status["voice_lines"] = []
        await page.eval("__fresh().then(() => true)")
        after = await page.eval(f"[{SHOWN}('voicelines'), {lines}]")
        return before, shown, buttons, after
    before, shown, buttons, after = asyncio.run(_run(look))
    assert before == [False, []] and after == [False, []]
    assert shown == [True, "status", [["voiceline-quiet", "quiet", quiet], ["voiceline-busy", "busy", busy]]]
    assert buttons == 0, "a record of what was said: no tap stands in for the spoken words"


# ---------- a request, in a conversation: Pointe's to ask ----------

def test_in_a_conversation_the_request_card_says_pointe_asks_and_what_a_yes_answers():
    async def look(page, stub):
        stub.status = {**fixture(sessions=2, approval=True, connected=True), "agents": {"count": 1}, "agents_setting": {"on": True, "forced": False}}
        waiting = next(x for x in stub.status["sessions"] if x["waiting"])
        await page.eval("__fresh().then(() => true)")
        card = "(() => { const a = document.querySelector('.ask'); return a ? [a.querySelector('.what').textContent.trim(), [...a.querySelectorAll('.answer button')].map(b => b.textContent), !!document.getElementById('ask-scoped')] : null; })()"
        outside = await until(page, card)
        stub.status["direct"] = direct(agent=waiting["name"], name="mika")
        waiting["scope_allowed"] = True
        await page.eval("__fresh().then(() => true)")
        inside = await until(page, f"(() => {{ const c = {card}; return c && c[2] ? c : null; }})()")
        note = await page.eval("[...document.querySelectorAll('.ask .need')].map(n => n.textContent)")
        return outside, inside, note
    outside, inside, note = asyncio.run(_run(look))
    assert outside[1] == ["Deny", "Approve"] and outside[0].endswith("needs approval") and outside[2] is False
    assert inside[0] == "Pointe asks · mika needs your yes" and inside[1] == ["No", "Yes, once"]
    assert any("A yes here answers this request only: it is not sent into the conversation." in n for n in note)
    assert "To approve this exact request again in this session, say “yes for this session”." in note
