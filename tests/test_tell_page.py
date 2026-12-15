"""Tell on the page's home (ui_handoffs.html in ui_inbox.html), in a headless Chrome against the stub Mac
(tests/page_rig.py). Skipped where that Chrome is not installed.

What a tell told is Pointe's line, never quoted as the session's words; a command line's proposal arms only with its
one-time code; a watch is on its working row, the rest under Watching, each with Stop watching; a working row arms from
the screen; Send this to shows the whole reply
and sends only once a target was picked and all of it was on screen, naming the digest it showed.

POINTE_TELL_SHOTS=<folder> also writes the screenshots (390 and 1440 wide, light and dark).
"""

import asyncio
import base64
import copy
import os
import sys
import time
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
SHOTS = os.environ.get("POINTE_TELL_SHOTS")
NOW = time.time()
EVIL = '<img src=x onerror="document.title=1">'
REPLY = ("The retry fix is in and the suite passes on staging.\n\nRun this before the release:\n```\ngit pull\n"
         "uv run --locked pytest -q tests/test_retry.py\n```\nNotes are in /work/billing/NOTES.md.\n"
         + "Why the queue idea was dropped: duplicate charges during failover, measured twice. " * 30)


def status() -> dict:
    """Every session on this Mac, whose rows name it ("studio") as the daemon's do: a machine on a row is not another one."""
    s = fixture(sessions=0)
    s["sessions"] = [
        {"id": "s-billing", "name": "billing", "harness": "claude-code", "capabilities": {"approvals": True}, "working": False, "waiting": False,
         "machine": "studio", "online": True, "request": None, "request_id": None, "voice_can_approve": False, "needs": None},
        {"id": "s-docs", "name": "docs", "harness": "claude-code", "capabilities": {"approvals": True}, "working": True, "waiting": False,
         "machine": "studio", "online": True, "request": None, "request_id": None, "voice_can_approve": False, "needs": None},
        {"id": "s-api", "name": "api", "harness": "claude-code", "capabilities": {"approvals": True}, "working": True, "waiting": False,
         "machine": "studio", "online": True, "request": None, "request_id": None, "voice_can_approve": False, "needs": None},
        {"id": "s-web", "name": "web", "harness": "claude-code", "capabilities": {"approvals": True}, "working": True, "waiting": False,
         "machine": "studio", "online": True, "request": None, "request_id": None, "voice_can_approve": False, "needs": None},
        {"id": "s-shop", "name": "shop", "harness": "codex", "capabilities": {"approvals": True}, "working": True, "waiting": False,
         "machine": "studio", "online": True, "request": None, "request_id": None, "voice_can_approve": False, "needs": None},
    ]
    s["attention"] = [
        {"id": "tell:o1", "kind": "agent_reply", "session": "billing", "title": '"billing" finished', "body": '"billing" finished.',
         "text": '"billing" finished.', "approvable": False, "at": NOW - 120, "tell": {"end": "done", "handoff": "h-1", "source": "s-billing", "name": "billing",
                                                         "gate": "send"}},
        {"id": "tell:o2", "kind": "agent_reply", "session": "", "title": '"infra" stopped with an error',
         "body": '"infra" stopped with an error.', "text": '"infra" stopped with an error.', "approvable": False, "at": NOW - 600,
         "tell": {"end": "failed", "handoff": "h-2", "source": "s-infra", "name": "infra"}},
        {"id": "tell:o3", "kind": "agent_reply", "session": "shop", "title": '"shop" is stuck',
         "body": '"shop" is stuck: it has waited for your approval for 12 minutes.', "text": "", "approvable": False,
         "at": NOW - 60, "tell": {"end": "stuck", "handoff": "h-3", "source": "s-shop", "name": "shop"}},
    ]
    return s


HANDOFFS = {"watching": [{"id": "h-3", "source": "s-shop", "name": "shop", "harness": "codex", "since": NOW - 1800,
                          "how": "voice", "expires_at": NOW - 1800 + 12 * 3600},
                         {"id": "h-4", "source": "s-web", "name": "web", "harness": "claude-code", "since": NOW - 300,
                          "how": "page", "expires_at": NOW - 300 + 12 * 3600}],
            "proposals": [{"id": "p-1", "source": "s-docs", "name": "docs", "harness": "claude-code", "at": NOW - 30, "by": "cli"}],
            "outcomes": [], "changed_outside": False}

CARDS = """(() => [...document.querySelectorAll('#inbox .ib-card')].map(c => ({trust: c.dataset.trust, tell: c.dataset.tell || '',
  name: (c.querySelector('.ib-head .nm') || {}).textContent, state: (c.querySelector('.ib-head .state') || {}).textContent,
  said: (c.querySelector('.ho-said') || {}).textContent || '', quoted: !!c.querySelector('blockquote'),
  buttons: [...c.querySelectorAll('.ib-actions button')].map(b => b.textContent)})))()"""


async def _home(size=(1440, 900), look="light", stub_setup=None, act=None, shot=None, ready=4, mac=StubMac):
    stub = await mac().start()
    stub.status = status()
    stub.handoffs = copy.deepcopy(HANDOFFS)  # its own: a stub_setup that renames rows (test_page_a11y) never reaches the next test
    stub.handoff_codes = {"p-1": "code-one-time"}
    stub.relay_card = {"source": "billing", "source_id": "s-billing", "text": REPLY, "cut": 0, "hidden": 0,
                       "depth": 0, "digest": "d" * 64,
                       "describe": "about 300 words, with 2 commands and one file path"}
    if stub_setup:
        stub_setup(stub)
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await page.cdp("Emulation.setDeviceMetricsOverride", {"width": size[0], "height": size[1], "deviceScaleFactor": 2,
                                                                  "mobile": size[0] < 600})
            await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": look},
                                                                      {"name": "prefers-reduced-motion", "value": "reduce"}]})
            for _ in range(60):
                if await page.eval(f"document.querySelectorAll('#inbox .ib-card').length >= {ready}"
                                   + (" && !!document.querySelector('[id^=ho-stop-]')" if ready >= 4 else "")):
                    break
                await asyncio.sleep(0.1)
            got = {"cards": await page.eval(CARDS)}
            if act:
                got.update(await act(page, stub) or {})
            if shot and SHOTS:
                await asyncio.sleep(0.3)
                data = (await page.cdp("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False}))["data"]
                Path(SHOTS).mkdir(parents=True, exist_ok=True)
                Path(SHOTS, f"{shot}-{size[0]}-{look}.png").write_bytes(base64.b64decode(data))
            return got
    finally:
        await stub.stop()


def test_what_a_tell_told_is_pointes_line_never_the_sessions_words():
    cards = {c["name"]: c for c in asyncio.run(_home())["cards"]}
    assert (cards["billing"]["state"], cards["billing"]["said"]) == ("Finished", '"billing" finished.')
    assert (cards["infra"]["state"], cards["infra"]["said"]) == ("Stopped with an error", '"infra" stopped with an error.')
    assert cards["shop"]["state"] == "Stuck"
    assert not any(c["quoted"] for c in cards.values() if c["tell"])  # a line, not "Its words"
    assert not any("pprove" in b for c in cards.values() for b in c["buttons"])
    assert "Send billing's reply to…" in cards["billing"]["buttons"] and not any("reply to" in b for b in cards["shop"]["buttons"])
    assert cards["infra"]["buttons"] == ["Dismiss"]  # gone from the voice: nothing to hear or send


def test_needs_you_counts_every_card_a_tell_drew_even_for_a_session_that_left():
    async def act(page, stub):
        return {"count": await page.eval("document.querySelector('#inbox section h3 .n').textContent"),
                "line": await page.eval("document.getElementById('sub').textContent")}

    got = asyncio.run(_home(act=act))
    assert got["count"].strip() == str(len(got["cards"])) == "4"
    assert "4 need you" in got["line"]  # the line under the state counts as the section does


def test_a_proposal_arms_only_with_its_code():
    async def act(page, stub):
        await page.eval("document.getElementById('ib-h_p-1-watch').click(); true")
        return {"posts": await stub.posted("/voice/handoffs/confirm", 1)}

    got = asyncio.run(_home(act=act))
    proposal = next(c for c in got["cards"] if c["trust"] == "proposal")
    assert proposal["name"] == "A command line" and proposal["state"] == "asks Pointe to watch docs"
    assert proposal["buttons"] == ["Watch it", "No"]
    assert got["posts"] == [{"id": "p-1", "code": "code-one-time"}]


ON_CALL = """(() => [...document.querySelectorAll('#attention .ho-proposal')].filter(c => c.offsetParent !== null).map(c => ({
  name: c.querySelector('.ib-head .nm').textContent, state: c.querySelector('.ib-head .state').textContent,
  buttons: [...c.querySelectorAll('button')].map(b => b.textContent)})))()"""


def _on_a_call(stub):
    stub.status["connected"] = True
    stub.handoffs["proposals"][0]["by"] = "voice"


def test_a_watch_asked_for_on_a_call_is_confirmed_on_the_call_screen():
    """"I will watch docs once you confirm it on Pointe's page" was said on a call, and the page showed nothing to
    confirm: the proposal's card was drawn on the home only, which a call hides."""
    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ho-proposal')")
        shown = await page.eval(ON_CALL)
        await until(page, "!document.querySelector('#attention .ho-proposal button').disabled")
        await page.eval("[...document.querySelectorAll('#attention .ho-proposal button')].find(b => b.textContent === 'Watch it').click(); true")
        posts = await stub.posted("/voice/handoffs/confirm", 1)
        stub.handoffs["proposals"] = []
        await page.eval("hoFetch().then(() => true)")
        return {"shown": shown, "posts": posts, "after": await page.eval(ON_CALL)}

    got = asyncio.run(_home(stub_setup=_on_a_call, ready=0, act=act, shot="on-a-call"))
    assert got["shown"] == [{"name": "A voice on the call", "state": "asks Pointe to watch docs", "buttons": ["Watch it", "No"]}]
    assert got["posts"] == [{"id": "p-1", "code": "code-one-time"}]
    assert got["after"] == []


def test_a_proposal_that_comes_during_a_call_shows_without_leaving_it():
    def setup(stub):
        _on_a_call(stub)
        stub.late, stub.handoffs["proposals"] = stub.handoffs["proposals"], []

    async def act(page, stub):
        await until(page, "document.body.classList.contains('inboxhome') === false && hoData && hoData.proposals.length === 0")
        stub.handoffs["proposals"] = stub.late
        await until(page, "!!document.querySelector('#attention .ho-proposal')", 9)
        return {"shown": await page.eval(ON_CALL)}

    assert len(asyncio.run(_home(stub_setup=setup, ready=0, act=act))["shown"]) == 1


def test_a_watch_card_never_takes_a_tap_meant_for_an_approval():
    """A proposal that came while an approval waited pushed the approval card up, so "Watch it" stood where Approve had
    been. It now waits for the approval, and its buttons take no tap just after they appear."""
    def setup(stub):
        _on_a_call(stub)
        stub.status["sessions"][1].update(waiting=True, request_id="r1", request='Bash\n{"command": "make"}', voice_can_approve=True)

    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ask') && hoItems().length === 1")
        await asyncio.sleep(1.5)  # the next status draws again
        during = await page.eval(ON_CALL)
        await page.eval("window.__first = null; new MutationObserver(() => { const b = document.querySelectorAll('#attention .ho-proposal button');"
                        " if (b.length && !window.__first) window.__first = [...b].map(x => x.disabled); })"
                        ".observe(document.getElementById('attention'), {childList: true, subtree: true}); true")
        stub.status["sessions"][1].update(waiting=False, request_id=None, request=None, voice_can_approve=False)
        first = await until(page, "window.__first")
        await until(page, "[...document.querySelectorAll('#attention .ho-proposal button')].every(b => !b.disabled)")
        return {"during": during, "first": first}

    got = asyncio.run(_home(stub_setup=setup, ready=0, act=act))
    assert got["during"] == []
    assert got["first"] == [True, True]


def test_an_approval_that_replaces_a_watch_card_takes_no_tap_meant_for_it():
    """Deny stood where Watch it and No had been, and answered at once."""
    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ho-proposal')")
        await page.eval("window.__deny = null; new MutationObserver(() => { const b = document.querySelector('#attention .ask button.deny');"
                        " if (b && window.__deny === null) window.__deny = b.disabled; })"
                        ".observe(document.getElementById('attention'), {childList: true, subtree: true}); true")
        stub.status["sessions"][1].update(waiting=True, request_id="r1", request='Bash\n{"command": "make"}', voice_can_approve=True)
        await until(page, "window.__deny !== null")
        first = await page.eval("window.__deny")
        await until(page, "!document.querySelector('#attention .ask button.deny').disabled")
        return {"first": first, "watch": await page.eval(ON_CALL)}

    got = asyncio.run(_home(stub_setup=_on_a_call, ready=0, act=act))
    assert got["first"] is True and got["watch"] == []


def test_a_watch_card_stays_beside_an_approval_nobody_here_can_answer():
    """Such a card has no buttons to tap by mistake, and it can wait for long."""
    def setup(stub):
        _on_a_call(stub)
        stub.status["sessions"][1].update(waiting=True, request_id="r1", request='Bash\n{"command": "make"}', can_answer=False)

    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ask')")
        await until(page, "!!document.querySelector('#attention .ho-proposal')", 5)
        return {"buttons": await page.eval("document.querySelectorAll('#attention .ask button').length")}

    assert asyncio.run(_home(stub_setup=setup, ready=0, act=act))["buttons"] == 0


def test_an_approval_that_becomes_answerable_over_a_watch_card_approves_nothing_by_mistake():
    """A request the page loaded with skipped Approve's wait: when it became answerable here, Approve came at once where
    Watch it had been."""
    def setup(stub):
        _on_a_call(stub)
        stub.status["sessions"][1].update(waiting=True, request_id="r1", request='Bash\n{"command": "make"}',
                                          voice_can_approve=True, can_answer=False)

    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ho-proposal')")
        await page.eval("window.__first = null; new MutationObserver(() => { const b = document.querySelectorAll('#attention .ask .answer button');"
                        " if (b.length && !window.__first) window.__first = [...b].map(x => x.disabled); })"
                        ".observe(document.getElementById('attention'), {childList: true, subtree: true}); true")
        stub.status["sessions"][1].update(can_answer=True)
        first = await until(page, "window.__first")
        await until(page, "[...document.querySelectorAll('#attention .ask .answer button')].every(b => !b.disabled)")
        return {"first": first}

    assert asyncio.run(_home(stub_setup=setup, ready=0, act=act))["first"] == [True, True]



def test_a_second_redraw_does_not_end_the_wait_early():
    """Anything that redrew the approval card inside the wait, such as a second request, gave its buttons back at once."""
    def setup(stub):
        _on_a_call(stub)
        stub.status["sessions"][1].update(waiting=True, request_id="r1", request='Bash\\n{"command": "make"}',
                                          voice_can_approve=True, can_answer=False)

    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ho-proposal')")
        await page.eval("""(() => { const buttons = () => [...document.querySelectorAll('#attention .ask .answer button')];
            window.__after = null; let at = 0;
            new MutationObserver(() => { if (!at && buttons().length) { at = monoMs(); setTimeout(() => {
                status.sessions[2] = {...status.sessions[2], waiting: true, request_id: 'r2', request: 'Bash\\n{}'};
                attentionShown = ''; render(); window.__after = [monoMs() - at, buttons().map(b => b.disabled)]; }, 150); } })
              .observe(document.getElementById('attention'), {childList: true, subtree: true}); return true; })()""")
        stub.status["sessions"][1].update(can_answer=True)
        waited, held = await until(page, "window.__after")
        await until(page, "[...document.querySelectorAll('#attention .ask .answer button')].every(b => !b.disabled)")
        return {"waited": waited, "held": held}

    got = asyncio.run(_home(stub_setup=setup, ready=0, act=act))
    assert got["waited"] < 600 and got["held"] == [True, True]


def test_a_request_that_comes_in_the_wait_still_has_approves_own_wait():
    """The wait that a watch card began ended, and gave Approve back on a request that had only just come."""
    async def act(page, stub):
        await until(page, "!!document.querySelector('#attention .ho-proposal')")
        await page.eval("""(() => { window.__live = null; const waits = id => { status = {...status, sessions: status.sessions.map((x, i) => i === 1
              ? {...x, waiting: true, request_id: id, request: 'Bash\\n{"command": "make ' + id + '"}', voice_can_approve: true} : x)}; attentionShown = ''; render(); };
            waits('r1'); setTimeout(() => { waits('r2'); const at = monoMs(), look = setInterval(() => {
              const b = document.querySelector('#attention .ask button.allow'); if (b && !b.disabled) { clearInterval(look); window.__live = monoMs() - at; } }, 20); }, 450); return true; })()""")
        stub.status["sessions"][1].update(waiting=True, request_id="r2", request='Bash\\n{"command": "make r2"}', voice_can_approve=True)
        return {"live": await until(page, "window.__live")}

    assert asyncio.run(_home(stub_setup=_on_a_call, ready=0, act=act))["live"] >= 650



def test_a_watch_card_that_goes_when_tapped_says_why():
    """Its session had left: the reason was written on the card, which went with it."""
    async def act(page, stub):
        await until(page, "[...document.querySelectorAll('#attention .ho-proposal button')].some(b => !b.disabled)")
        await page.eval("""(() => { const real = window.fetch; window.fetch = async (u, o) => {
            if (!String(u).startsWith('/voice/handoffs/confirm')) return real(u, o);
            return new Response(JSON.stringify({detail: '"docs" has left, so there is nothing to watch.'}), {status: 404}); }; return true; })()""")
        stub.handoffs["proposals"] = []
        await page.eval("document.querySelector('#attention .ho-proposal button').click(); true")
        return {"said": await until(page, "document.getElementById('problem').textContent")}

    assert asyncio.run(_home(stub_setup=_on_a_call, ready=0, act=act))["said"] == '"docs" has left, so there is nothing to watch.'


HEADS = "[...document.querySelectorAll('#inbox section h3')].map(h => h.firstChild.textContent)"
ROWS = """[...document.querySelectorAll('#inbox .ib-rows li')].map(li => ({cls: li.className, text: li.innerText.replace(/\\s+/g, ' '),
  buttons: [...li.querySelectorAll('button')].map(b => [b.id, b.textContent])}))"""


def test_a_watch_is_on_its_working_row_and_only_the_rest_are_under_watching():
    """One feature had four names, and a watched session sat under Armed, under Working and in the sidebar at once.
    A working session's watch is now on its Working row ("Watching", with Stop watching); a section named Watching
    lists only the watches on sessions that are not working. "Armed" is said nowhere."""
    def setup(stub):
        stub.handoffs["watching"].append({"id": "h-5", "source": "s-billing", "name": "billing", "harness": "claude-code",
                                          "since": NOW - 60, "how": "page", "expires_at": NOW - 60 + 12 * 3600})

    async def act(page, stub):
        await until(page, "!!document.getElementById('ho-stop-h-5')")
        got = {"heads": await page.eval(HEADS), "rows": await page.eval(ROWS),
               "text": await page.eval("document.getElementById('inbox').innerText")}
        await page.eval("document.getElementById('ho-stop-h-3').click(); true")
        got["cancel"] = await stub.posted("/voice/handoffs/cancel", 1)
        await page.eval("document.getElementById('ho-tell-s-api').click(); true")
        got["arm"] = await stub.posted("/voice/handoffs/tell", 1)
        return got

    got = asyncio.run(_home(stub_setup=setup, act=act))
    assert "Armed" not in got["text"] and "Armed" not in "".join(got["heads"]), got["heads"]
    assert [h for h in got["heads"] if h in ("Working", "Watching")] == ["Working", "Watching"], got["heads"]
    working = {r["text"].split(" ")[0]: r for r in got["rows"] if "working" in r["cls"].split()}
    assert set(working) == {"api", "web"}, working  # docs and shop are under Needs you
    assert "Working · Watching" in working["web"]["text"], working["web"]  # watched: the row says so, with the way out
    assert working["web"]["buttons"] == [["ho-stop-h-4", "Stop watching"]], working["web"]
    assert working["api"]["buttons"] == [["ho-tell-s-api", "Tell me when done"]], working["api"]
    watching = [r for r in got["rows"] if "ho-armed" in r["cls"].split()]
    assert [r["text"].split(" ")[0] for r in watching] == ["shop", "billing"], watching  # on no Working row: stuck, idle
    assert watching[1]["text"].startswith("billing Watching since ") and watching[1]["buttons"] == [["ho-stop-h-5", "Stop watching"]]
    assert got["cancel"] == [{"id": "h-3"}] and got["arm"] == [{"id": "s-api"}]


def test_a_session_on_another_machine_has_no_watch_control_and_is_no_target():
    def setup(stub):
        stub.status["machines"] = fixture(machines=2)["machines"]
        for x in stub.status["sessions"]:
            if x["id"] in ("s-api", "s-web"):
                x["machine"] = "devbox"

    async def act(page, stub):
        rows = await page.eval(ROWS)
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        await until(page, "!!document.querySelector('.ho-targets button')")
        return {"rows": rows, "targets": await page.eval("[...document.querySelectorAll('.ho-targets button')].map(b => b.textContent)")}

    got = asyncio.run(_home(stub_setup=setup, act=act))
    working = [r for r in got["rows"] if "working" in r["cls"].split()]
    assert len(working) == 2 and not any(r["buttons"] for r in working), working
    watching = [r for r in got["rows"] if "ho-armed" in r["cls"].split()]
    assert ["ho-stop-h-4", "Stop watching"] in [b for r in watching for b in r["buttons"]], watching  # its watch can still be stopped
    assert got["targets"] == ["docs", "shop"], got["targets"]


def test_a_reply_from_another_machine_has_no_send_this_to():
    """The Mac refuses a relay from another machine (relay_other_machine): the card does not offer one."""
    def setup(stub):
        stub.status["machines"] = fixture(machines=2)["machines"]
        stub.status["sessions"][0]["machine"] = "devbox"

    cards = {c["name"]: c for c in asyncio.run(_home(stub_setup=setup))["cards"]}
    assert cards["billing"]["state"] == "Finished" and cards["billing"]["buttons"] == ["Hear it", "Dismiss"], cards["billing"]


def test_send_this_to_shows_all_of_it_and_sends_only_once_read_and_aimed():
    async def act(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        for _ in range(40):
            if await page.eval("!!document.querySelector('.ho-relay .ib-exact')"):
                break
            await asyncio.sleep(0.1)
        state = lambda: page.eval("(() => { const b = document.getElementById('ib-t_tell_o1-relay-send'); return {disabled: b.disabled, "
                                  "label: b.textContent, more: !document.querySelector('.ho-relay .ib-line.warn').hidden, "
                                  "text: document.querySelector('.ho-relay .ib-exact').textContent, "
                                  "line: [...document.querySelectorAll('.ho-relay .ib-line')].map(l => l.textContent)}; })()")
        before = await state()
        before["code"] = await page.eval("[...document.querySelectorAll('.ho-relay .ib-exact pre.ho-code')].map(p => p.innerText)")
        before["shown"] = await page.eval("document.querySelector('.ho-relay .ib-exact').innerText")
        await page.eval("[...document.querySelectorAll('.ho-targets button')].find(b => b.textContent === 'docs').click(); true")
        await asyncio.sleep(0.2)
        aimed = await state()
        await page.eval("document.querySelector('.ho-relay .ib-exact').scrollIntoView({block: 'center'}); true")
        await asyncio.sleep(0.2)
        await page.eval("(() => { const b = document.querySelector('.ho-relay .ib-exact'); b.scrollTop = b.scrollHeight; "
                        "b.dispatchEvent(new Event('scroll')); return true; })()")
        await asyncio.sleep(0.2)
        read = await state()
        await page.eval("document.getElementById('ib-t_tell_o1-relay-send').click(); true")
        return {"before": before, "aimed": aimed, "read": read, "sent": await stub.posted("/voice/relay/send", 1)}

    got = asyncio.run(_home(size=(390, 844), act=act))
    assert got["before"]["text"] == REPLY and got["before"]["disabled"]
    # a code fence reads as code, not as backticks; the text the box holds is still the reply as it goes
    assert got["before"]["code"] == ["git pull\nuv run --locked pytest -q tests/test_retry.py\n"], got["before"]["code"]
    assert "```" not in got["before"]["shown"], got["before"]["shown"]
    assert "It is about 300 words, with 2 commands and one file path." in got["before"]["line"]
    assert got["aimed"]["disabled"] and got["aimed"]["more"] and got["aimed"]["label"] == "Send to docs"
    assert not got["read"]["disabled"] and not got["read"]["more"]
    assert got["sent"] == [{"source": "s-billing", "target": "s-docs", "digest": "d" * 64}]


def test_a_name_with_markup_is_text():
    def evil(stub):
        stub.status["sessions"][0]["name"] = stub.status["attention"][0]["session"] = EVIL
        stub.status["attention"][1]["tell"]["name"] = EVIL  # a source that left: its card goes by the name in the entry
        stub.handoffs = {**HANDOFFS, "watching": [{**HANDOFFS["watching"][0], "name": EVIL}, HANDOFFS["watching"][1]]}

    async def act(page, stub):
        return {"title": await page.eval("document.title"), "imgs": await page.eval("document.querySelectorAll('#inbox img').length")}

    got = asyncio.run(_home(stub_setup=evil, act=act))
    assert got["title"] != "1" and got["imgs"] == 0
    assert any(c["name"] == EVIL for c in got["cards"])


def test_a_finished_turn_whose_end_was_not_certain_has_no_send_this_to():
    def unsure(stub):
        stub.status["attention"][0]["tell"]["gate"] = "tell_only"

    cards = {c["name"]: c for c in asyncio.run(_home(stub_setup=unsure))["cards"]}
    assert cards["billing"]["said"] == '"billing" finished.' and not any("reply to" in b for b in cards["billing"]["buttons"])
    assert "Hear it" in cards["billing"]["buttons"]


def _one_folder(stub):
    """Two sessions in one folder: A named by its agent's title ("Fix login"), B named shop (review of b60eb3ae). A's
    outcome is A's card, aimed at by id, and every line on it names A as the sidebar does."""
    rows = stub.status["sessions"]
    rows[0].update(id="sA", name="Fix login")
    rows.insert(1, {**rows[1], "id": "sB", "name": "shop", "working": False})
    stub.status["sessions"] = [r for r in rows if r["id"] != "s-shop"]
    stub.status["attention"] = [{**stub.status["attention"][0], "session": "Fix login",  # body: what a sink posts
                                 "title": '"shop" (started 14:02) finished', "body": '"shop" (started 14:02) finished.',
                                 "text": '"shop" (started 14:02) finished.',
                                 "tell": {"end": "done", "handoff": "h-1", "source": "sA", "name": "Fix login", "gate": "send",
                                          "line": '"Fix login" finished.'}}]
    stub.handoffs = {**HANDOFFS, "watching": [], "proposals": []}
    stub.relay_card = {**stub.relay_card, "source": "Fix login", "source_id": "sA"}


def test_two_sessions_in_one_folder_each_keep_their_own_card_and_target():
    async def act(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        for _ in range(40):
            if await page.eval("!!document.querySelector('.ho-relay .ho-targets button')"):
                break
            await asyncio.sleep(0.1)
        targets = await page.eval("[...document.querySelectorAll('.ho-targets button')].map(b => [b.textContent, b.dataset.session])")
        opened = await page.eval("""({pressed: [...document.querySelectorAll('.ho-targets button[aria-pressed=true]')].length,
            label: document.getElementById('ib-t_tell_o1-relay-send').textContent,
            of: document.querySelector('.ho-relay .ho-of').textContent})""")
        await page.eval("document.querySelector('.ho-targets button[data-session=sB]').click(); true")
        await asyncio.sleep(0.2)
        await page.eval("(() => { const b = document.querySelector('.ho-relay .ib-exact'); b.scrollTop = b.scrollHeight; return true; })()")
        await asyncio.sleep(0.4)
        await page.eval("document.getElementById('ib-t_tell_o1-relay-send').click(); true")
        return {"targets": targets, "opened": opened, "fetched": getattr(stub, "card_asks", []),
                "sent": await stub.posted("/voice/relay/send", 1)}

    got = asyncio.run(_home(stub_setup=_one_folder, act=act, ready=1))
    [card] = [c for c in got["cards"] if c["tell"]]
    assert card["name"] == "Fix login" and card["said"] == '"Fix login" finished.'
    assert got["opened"] == {"pressed": 0, "label": "Send", "of": "Fix login's last reply, as it would go. It is that agent's words, not yours or Pointe's."}
    assert any(b.endswith("reply to…") for b in card["buttons"]) and "Hear it" in card["buttons"]  # found by id: a title-named session too
    assert ["shop", "sB"] in got["targets"] and not [t for t in got["targets"] if t[1] == "sA"]
    assert got["fetched"] == ["sA"]
    assert got["sent"] == [{"source": "sA", "target": "sB", "digest": "d" * 64}]


def test_hidden_characters_are_said_on_the_card():
    def hidden(stub):
        stub.relay_card = {**stub.relay_card, "hidden": 20}

    async def act(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        for _ in range(40):
            if await page.eval("!!document.querySelector('.ho-relay .ib-exact')"):
                break
            await asyncio.sleep(0.1)
        return {"note": await page.eval("(document.querySelector('.ho-relay .ho-hidden') || {}).textContent || ''")}

    got = asyncio.run(_home(stub_setup=hidden, act=act))
    assert got["note"] == "This reply had hidden characters; Pointe removed 20."


def test_send_waits_until_the_end_of_the_reply_was_in_view_not_merely_scrolled_to():
    """The box scrolled to its end while the page around it had scrolled the box out of view is not read."""
    async def act(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        for _ in range(40):
            if await page.eval("!!document.querySelector('.ho-relay .ib-exact')"):
                break
            await asyncio.sleep(0.1)
        await page.eval("[...document.querySelectorAll('.ho-targets button')].find(b => b.textContent === 'docs').click(); true")
        await asyncio.sleep(0.3)
        away = await page.eval("""(() => { const box = document.querySelector('.ho-relay .ib-exact');
            let p = box.parentElement; while (p && !(p.scrollHeight > p.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(p).overflowY))) p = p.parentElement;
            const scroller = p || document.scrollingElement; scroller.scrollTop = scroller.scrollHeight;
            return box.getBoundingClientRect().bottom < 0 || box.getBoundingClientRect().top > innerHeight; })()""")
        await asyncio.sleep(0.3)
        await page.eval("(() => { const b = document.querySelector('.ho-relay .ib-exact'); b.scrollTop = b.scrollHeight; b.dispatchEvent(new Event('scroll')); return true; })()")
        await asyncio.sleep(0.4)
        hidden_read = await page.eval("!document.getElementById('ib-t_tell_o1-relay-send').disabled")
        await page.eval("document.querySelector('.ho-relay .ib-exact').scrollIntoView({block: 'center'}); true")
        await asyncio.sleep(0.4)
        shown_read = await page.eval("!document.getElementById('ib-t_tell_o1-relay-send').disabled")
        return {"away": away, "hidden_read": hidden_read, "shown_read": shown_read}

    got = asyncio.run(_home(size=(1440, 700), stub_setup=_long_page, act=act))
    assert got["away"], "the test must first take the box out of view"
    assert not got["hidden_read"] and got["shown_read"]


def _long_page(stub):
    """More sessions below the card, so the page can scroll it away."""
    extra = [{**stub.status["sessions"][2], "id": f"s-x{i}", "name": f"x{i}"} for i in range(30)]
    stub.status["sessions"] = stub.status["sessions"] + extra


@pytest.mark.skipif(not SHOTS, reason="POINTE_TELL_SHOTS is not set")
@pytest.mark.parametrize("size", [(390, 844), (1440, 900)])
@pytest.mark.parametrize("look", ["light", "dark"])
def test_screenshots(size, look):
    asyncio.run(_home(size=size, look=look, shot="home"))

    async def open_card(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        await asyncio.sleep(0.5)
        await page.eval("[...document.querySelectorAll('.ho-targets button')].find(b => b.textContent === 'docs').click(); true")
        await asyncio.sleep(0.2)
        await page.eval("document.querySelector('.ho-relay').scrollIntoView({block: 'center'}); true")

    asyncio.run(_home(size=size, look=look, act=open_card, shot="send-this-to"))

    async def armed(page, stub):
        await page.eval("document.querySelector('[id^=ho-stop-]').closest('section').scrollIntoView({block: 'start'}); true")

    asyncio.run(_home(size=size, look=look, act=armed, shot="armed-and-working"))

    def ends(stub):  # what Pointe says when it cannot say finished (review of b60eb3ae)
        rows = [("o4", "s-api", "api", "asked", '"api" asked you something', '"api" asked you something.'),
                ("o5", "s-web", "web", "unsure", 'Not sure whether "web" finished',
                 'I can\'t tell whether "web" finished: Pointe was not watching the whole time.'),
                ("o6", "s-gone", "infra", "left", '"infra" left', '"infra" left before it finished.'),
                ("o7", "s-docs", "docs", "canceled_outside", 'Your watch on "docs" was stopped',
                 'A program on this Mac stopped your watch on "docs".')]
        names = {"s-api": "api", "s-web": "web", "s-docs": "docs"}
        stub.status["attention"] = [
            {"id": f"tell:{i}", "kind": "agent_reply", "session": names.get(src, ""), "title": t, "body": b, "text": b,
             "approvable": False, "at": NOW - 60 * k, "tell": {"end": end, "handoff": f"h-{i}", "source": src, "name": n}}
            for k, (i, src, n, end, t, b) in enumerate(rows, 1)]
        stub.status["attention"].append(
            {"id": "tell:set-aside", "kind": "agent_reply", "session": "", "title": "Watches set aside",
             "body": handoffs_words("set_aside"), "text": "", "approvable": False, "at": None, "quiet": True,
             "tell": {"end": "set_aside", "handoff": "", "source": "", "name": ""}})
        stub.handoffs = {**HANDOFFS, "watching": [], "proposals": []}

    asyncio.run(_home(size=size, look=look, stub_setup=ends, ready=4, shot="what-pointe-saw"))

    def folder_and_hidden(stub):
        _one_folder(stub)
        stub.relay_card = {**stub.relay_card, "hidden": 20}

    async def open_one(page, stub):
        await page.eval("document.getElementById('ib-t_tell_o1-send').click(); true")
        await asyncio.sleep(0.5)
        await page.eval("document.querySelector('.ho-targets button[data-session=sB]').click(); true")
        await asyncio.sleep(0.2)
        await page.eval("document.querySelector('.ho-relay').scrollIntoView({block: 'center'}); true")

    asyncio.run(_home(size=size, look=look, stub_setup=folder_and_hidden, act=open_one, ready=1, shot="one-folder-hidden"))


def handoffs_words(key: str) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from pointe import handoffs

    return handoffs.WORDS[key]


# ---------- a failed action on Since, Memory and Tell is said in words ----------

# The next request to a path in window.__fail fails as a dropped network does ({drop: true}), or is answered with
# {status, detail}; any method.
FAIL_NEXT = """window.__fail = {}; window.__rejections = 0; addEventListener('unhandledrejection', () => window.__rejections++);
  const real = window.fetch;
  window.fetch = async (u, o) => { const f = window.__fail[String(u)];
    if (f) { delete window.__fail[String(u)];
      if (f.drop) throw new TypeError('Failed to fetch');
      return new Response(JSON.stringify({detail: f.detail}), {status: f.status, headers: {'content-type': 'application/json'}}); }
    return real(u, o); }; true"""
LINES = """(() => ({problem: document.getElementById('problem').textContent, mem: document.getElementById('mem-err').textContent,
  rejections: window.__rejections}))()"""


def test_a_failed_close_arm_or_memory_load_says_why_in_words_never_the_browsers():
    """Closing an open loop that failed said nothing; the memory view showed the browser's "Failed to fetch" and its
    Turn memory on never looked at the answer; a Tell refused with no reason said the Mac had not answered."""
    async def act(page, stub):
        await page.eval(FAIL_NEXT)
        out = {}
        steps = [("since-drop", "'/voice/since/loops'", "{drop: true}", "sinceClose('l1', 'done')", "problem"),
                 ("since-refused", "'/voice/since/loops'", "{status: 409, detail: 'That loop is already closed.'}",
                  "sinceClose('l1', 'done')", "problem"),
                 ("tell-bare", "'/voice/handoffs/tell'", "{status: 500, detail: ''}", "hoArm('s-api')", "problem"),
                 ("memory-drop", "'/voice/memory'", "{drop: true}", "memLoad()", "mem"),
                 ("memory-on-drop", "'/voice/prefs'", "{drop: true}", "memTurnOn()", "mem"),
                 ("memory-on-refused", "'/voice/prefs'", "{status: 400, detail: 'memory.on cannot change during a meeting'}",
                  "memTurnOn()", "mem")]
        for name, path, fail, call, where in steps:
            await page.eval("sayProblem('', 0); document.getElementById('mem-err').textContent = ''; true")
            await page.eval(f"window.__fail[{path}] = {fail}; {call}; true")
            out[name] = await until(page, f"(l => l.{where} && l)({LINES})")
        return out
    got = asyncio.run(_home(act=act))
    reached = "The Mac did not answer, so nothing changed."
    assert got["since-drop"]["problem"].startswith(reached), got["since-drop"]
    assert got["since-refused"]["problem"] == "That loop is already closed.", got["since-refused"]
    assert got["tell-bare"]["problem"] == "Not done: the Mac said 500.", got["tell-bare"]
    assert got["memory-drop"]["mem"].startswith(reached), got["memory-drop"]
    assert got["memory-on-drop"]["mem"].startswith(reached), got["memory-on-drop"]
    assert got["memory-on-refused"]["mem"] == "memory.on cannot change during a meeting", got["memory-on-refused"]
    assert all(v["rejections"] == 0 for k, v in got.items() if k != "cards"), got


SINCE = {"since_label": "yesterday 18:00", "sent": [{"to": ["billing"], "words": "check the migration"}],
         "approved": [], "finished": ["billing"], "failed": [], "stuck": [],
         "loops": [{"id": "l1", "label": "check the migration", "session": "billing", "by": "Dana", "said": True}],
         "watching": [{"session": "web"}]}


def test_since_says_what_it_holds_names_the_loops_and_leaves_the_watches_to_the_home():
    """"Since you were last here" had no word on what it holds; its loops ("Open loops") came with Done / Not mine and
    no word on what a loop is; and it listed the watches a third time, beside Working and the sidebar."""
    class SinceMac(StubMac):
        def routes(self, app):
            async def since(request):
                return web.json_response(SINCE)
            app.router.add_get("/voice/since", since)

    async def act(page, stub):
        sec = "[...document.querySelectorAll('#inbox section')].find(s => s.querySelector('h3').textContent.startsWith('Since you were last here'))"
        await until(page, f"!!({sec})")
        return {"since": await page.eval(f"({sec}).innerText")}

    text = asyncio.run(_home(act=act, mac=SinceMac))["since"]
    assert "What you sent and approved, and what your sessions did." in text, text
    assert "Things you said you would do" in text and "check the migration about billing, by Dana" in text, text
    assert "Armed" not in text and "tell me when it is done" not in text, text


def test_a_send_with_no_words_says_a_message_to_its_sessions_as_speech_does():
    """A send whose words are not quoted (the model's own message) showed only the session's name after "You sent:",
    as if the name were what was sent. It reads as speech says it (since.py `_sent_sentence`): a message to the session."""
    since = {**SINCE, "sent": [{"to": ["billing"], "words": "check the migration"}, {"to": ["docs"], "words": None},
                               {"to": ["api", "web"], "words": None}, {"to": ["api", "web"], "words": "ship it"}]}

    class SinceMac(StubMac):
        def routes(self, app):
            async def answer(request):
                return web.json_response(since)
            app.router.add_get("/voice/since", answer)

    async def act(page, stub):
        line = "[...document.querySelectorAll('#inbox .sn-line')].find(d => d.textContent.startsWith('You sent: '))"
        await until(page, f"!!({line})")
        return {"sent": await page.eval(f"({line}).textContent")}

    sent = asyncio.run(_home(act=act, mac=SinceMac))["sent"]
    # several sessions are joined as speech joins them, with or without words
    assert sent == 'You sent: billing "check the migration"; a message to docs; a message to api and web; api and web "ship it"', sent
