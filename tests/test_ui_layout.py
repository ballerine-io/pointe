"""The page's layout rules that a restyle can break without any test of behaviour noticing (docs/design/ux-review-web.md).

The page runs in a headless Chrome against the stub Mac (tests/page_rig.py) at a desktop, a small-laptop and a phone
width: a session's name is never cut while it fits in two lines, nothing runs off a phone's screen, every control a
finger can reach is at least 44 px, the sessions sheet is out of the way while closed, the Showing pane is on screen at
every width and leaves the call its room, the conversation stays on its newest turn when a card takes room from it, a
session's Rename and Disconnect are a finger's reach on touch, and the dock keeps its labels where they fit.
Skipped where that Chrome is not installed.
"""

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render();"
LONG = ("Bash(cd /srv/shop && uv run pytest -q tests/integration/test_checkout_flow.py::test_coupon_applies_before_tax --maxfail=1 && "
        "curl -sS https://deploy.example.test/hooks/" + "a" * 120 + ")")


def _run(steps, status=None, touch=False):
    """`steps` is a list of (width, js-before, expression); returns the expression's value for each, from one page.
    `touch`: a phone's touch screen alone, no mouse."""
    async def run():
        stub = await StubMac().start()
        stub.status = status or fixture(sessions=4, talk=8, connected=True)
        out = []
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                if touch:
                    await page.cdp("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
                for width, before, expr in steps:
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 800,
                                                                           "deviceScaleFactor": 1, "mobile": False})
                    await page.eval(f"(async () => {{ {before} await __fresh(); return true; }})()")
                    await asyncio.sleep(0.6)
                    out.append(await page.eval(expr))
        finally:
            await stub.stop()
        return out
    return asyncio.run(run())


def _named(names):
    status = fixture(sessions=len(names), talk=4, connected=True)
    for row, name in zip(status["sessions"], names):
        row["name"] = name
    status["sessions"][1].update(waiting=True, working=False, request="Bash(make deploy)", request_id="perm-1", voice_can_approve=True)
    status["sessions"][2].update(needs="which branch should it target?", working=False)
    status["active"] = names[0]
    return status


NAMES = ["checkout", "orders-gateway-refactor-2026", "בדיקות-התשלום-של-החנות", "infra-terraform-production", "a", "payments-service-migration"]
ROWS = """[...document.querySelectorAll('#list .s')].map(r => { const n = r.querySelector('.nm'), t = r.querySelector('.tag');
  return {name: n.textContent, cut: n.scrollWidth > n.clientWidth + 1 || n.scrollHeight > n.clientHeight + 1,
          tagHeight: Math.round(t.getBoundingClientRect().height),
          overlap: !!r.querySelector('.why') && n.getBoundingClientRect().bottom > r.querySelector('.why').getBoundingClientRect().top + 1}; })"""


def test_a_session_name_is_whole_and_its_state_is_one_line_at_every_width():
    """Names win: a name up to 28 characters (what short() lets through) shows whole in the sessions column, on two lines
    at most, and "needs you" never breaks into two."""
    assert all(len(n) <= 28 for n in NAMES)
    got = _run([(1440, LIVE, ROWS), (1024, "", ROWS), (390, "toggleSessions(true);", ROWS)], _named(NAMES))
    for rows in got:
        assert sorted(r["name"] for r in rows) == sorted(NAMES)
        assert not [r for r in rows if r["cut"]], rows
        assert not [r for r in rows if r["overlap"]], rows  # a two-line name never runs into the reason under it
        assert not [r for r in rows if r["tagHeight"] > 20], rows  # one line of 11.5 px


OVERFLOW = """(() => { const off = [];
  for (const e of document.querySelectorAll('main *, #attention *, .sheetbg.open *')) {
    if (e.closest('#show-body, pre, .snav, #speakers, .filters, .arts')) continue;  // these scroll sideways on purpose
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    if (!r.width || cs.visibility === 'hidden' || e.closest('[hidden]')) continue;
    if (r.right > innerWidth + 1 || r.left < -1) off.push((e.id || e.className || e.tagName) + ' ' + Math.round(r.left) + '..' + Math.round(r.right)); }
  return {page: document.documentElement.scrollWidth - innerWidth, off: off.slice(0, 8)}; })()"""


def test_nothing_runs_off_a_phone_screen():
    status = fixture(sessions=6, machines=3, talk=8, approval=True, connected=True)
    status["sessions"][1]["request"] = LONG
    status["conflicts"] = [{"id": "k1", "a": "s0-shop", "b": "s1-api", "at_a": 1, "at_b": 2, "asked": ["a"], "claim_a": "The old price column stays until Friday.",
                            "claim_b": "The old price column was dropped yesterday.", "why": "Both are about the orders table."}]
    got = _run([(390, LIVE, OVERFLOW), (390, "openSettings();", OVERFLOW), (390, "closeSheet('settingssheet'); openSheet('moresheet');", OVERFLOW),
                (360, "closeSheet('moresheet');", OVERFLOW)], status)
    for r in got:
        assert r["page"] <= 0 and not r["off"], r


# A control's target is what a finger hits: the element, something inside it, or the label (or session row) that wraps it. Probed 21 px
# each way from its middle, so a small mark with room around it (a chip, a close button) counts for the room it takes.
TARGETS = """(() => { const small = [];
  const sel = 'button, [role=button], select, input:not([type=hidden]), textarea, summary';
  for (const e of document.querySelectorAll(sel)) {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    if (!r.width || !r.height || cs.visibility === 'hidden' || e.disabled || e.closest('[hidden]')) continue;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(cx, cy);
    const wrap = e.matches('.s > .nm, .mrow > .mname') ? e.parentElement : e.closest('label');  // a session's name is its row's button: the row takes the tap
    const mine = t => !!t && (e.contains(t) || t.contains(e) && !!t.closest('label') || (wrap || e).contains(t));
    if (!mine(top)) continue;  // under a sheet, or scrolled out of its list
    const box = (e.closest('.snav, #speakers, .filters, .arts, #list, #recent, .spanel, .sheetbox, #talk, #notelist') || document.body).getBoundingClientRect();
    for (const [dx, dy] of [[-21, 0], [21, 0], [0, -21], [0, 21]]) {
      const x = cx + dx, y = cy + dy;
      if (x < box.left || x > box.right || y < box.top || y > box.bottom || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;  // a scroller's edge
      if (!mine(document.elementFromPoint(x, y))) { small.push((e.id || e.className || e.tagName) + ' "' + (e.textContent || '').trim().slice(0, 16) + '" '
                                                              + Math.round(r.width) + 'x' + Math.round(r.height) + ' @' + dx + ',' + dy); break; }
    } }
  return small; })()"""


def test_every_control_on_a_phone_is_44_px_to_the_finger():
    status = fixture(sessions=6, machines=3, talk=8, approval=True, connected=True)
    status["phones"] = {"paired": [{"id": "p1", "name": "Dana's iPhone", "online": True, "paired_at": 1.0, "last_seen": 2.0}]}
    got = _run([
        (390, LIVE, TARGETS),                                                    # the call, an approval card, the dock
        (390, "toggleSessions(true);", TARGETS),                                 # the sessions sheet: chips, rows, footer
        (390, "toggleSessions(false); openSettings();", TARGETS),                # Settings: the strip, switches, selects
        (390, "closeSheet('settingssheet'); openSheet('moresheet');", TARGETS),  # More
        (390, "closeSheet('moresheet'); openBriefing();", TARGETS),
        (390, "closeSheet('briefsheet'); toggleSessions(true); openRowSheet('s0-shop');", TARGETS),  # a session's Rename and Disconnect
        (390, "closeSheet('rowsheet'); toggleSessions(false); openSessionsManager();", TARGETS),  # the Sessions manager
        (390, "document.querySelector('#mgr-list .mmore').click(); document.getElementById('mgr-select').click();", TARGETS),  # its menu, select mode
    ], status, touch=True)  # a phone: with a mouse beside it, a row's ⋯ lies over the row and comes under the pointer
    for small in got:
        # a session row's rename and disconnect marks are a pointer's (they show on hover), not a finger's
        assert not [s for s in small if not s.startswith("edit")], small


SIDE = """(() => { const s = document.getElementById('side'), r = s.getBoundingClientRect(), cs = getComputedStyle(s);
  return {visible: cs.visibility === 'visible', onScreen: r.right > 1, shadow: cs.boxShadow !== 'none', open: document.body.classList.contains('sheet'),
          sessbtn: getComputedStyle(document.getElementById('sessbtn')).display !== 'none', focus: document.activeElement.id,
          scrim: getComputedStyle(document.body, '::before').content !== 'none'}; })()"""


def test_the_sessions_sheet_is_out_of_the_way_closed_and_closes_with_escape():
    esc = "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));"
    desk, closed, opened, escaped = _run([(1440, LIVE, SIDE), (390, "", SIDE), (390, "toggleSessions(true);", SIDE), (390, esc, SIDE)])
    assert desk["visible"] and desk["onScreen"] and not desk["sessbtn"], desk  # a column: no button that opens nothing
    assert not closed["visible"] and not closed["onScreen"] and not closed["shadow"] and closed["sessbtn"], closed
    assert opened["visible"] and opened["onScreen"] and opened["scrim"] and opened["focus"] == "sideclose", opened
    assert not escaped["open"] and not escaped["visible"], escaped


SHOW = """(() => { const r = id => document.querySelector(id).getBoundingClientRect();
  const show = r('#show'), dock = r('.dock'), main = r('main'), top = r('.top'), btns = [...document.querySelectorAll('.dock-side .btn')].filter(b => b.offsetParent);
  return {shown: show.width > 200 && show.height > 150 && show.left >= -1 && show.right <= innerWidth + 1 && show.top >= 0 && show.bottom <= innerHeight + 1,
          overDock: show.bottom > dock.top + 1 && show.top < dock.bottom && show.left < dock.right && show.right > dock.left,
          overTop: show.top < top.bottom - 1 && show.left < top.right && show.right > top.left, main: Math.round(main.width),
          dockRows: new Set(btns.map(b => Math.round(b.getBoundingClientRect().top))).size,
          subLines: Math.round(r('#sub').height / parseFloat(getComputedStyle(document.getElementById('sub')).lineHeight))}; })()"""


def test_the_showing_pane_is_on_screen_and_leaves_the_call_its_room():
    status = fixture(sessions=3, talk=8, connected=True)
    status["showing"] = {"id": "sh1", "session": "s0-shop", "summary": "the coupon fix and its test", "current": "a1", "at": 1.0,
                         "artifacts": [{"id": "a1", "kind": "edit", "name": "checkout.py", "path": "shop/checkout.py"}]}
    got = _run([(1440, LIVE, SHOW), (1280, "", SHOW), (1024, "", SHOW), (390, "", SHOW)], status)
    for r in got:
        assert r["shown"] and not r["overDock"] and not r["overTop"], r
    for r in got[:3]:  # beside the call: the call keeps a usable column, its dock in one row, its status line whole
        assert r["main"] >= 540 and r["dockRows"] == 1 and r["subLines"] == 1, r


def test_the_newest_turn_stays_in_view_when_a_card_takes_room():
    status = fixture(sessions=4, talk=30, connected=True)
    gap = "(() => { const t = document.getElementById('talk'); return Math.round(t.scrollHeight - t.scrollTop - t.clientHeight); })()"
    card = ("window.__s = window.__s || 1; const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o); "
            "if (String(u).startsWith('/voice/status') && !(o && o.method)) { const j = await r.json(); j.sessions[1] = {...j.sessions[1], waiting: true, working: false, "
            "request: 'Bash(make deploy)\\nline two\\nline three', request_id: 'perm-9', voice_can_approve: true}; return new Response(JSON.stringify(j)); } return r; };")
    before, after = _run([(1440, LIVE, gap), (1440, card, gap + " + (document.querySelector('#attention .ask') ? 0 : 9999)")], status)
    assert before <= 2 and after <= 2, (before, after)


MIC = """(() => { const m = document.getElementById('mic').getBoundingClientRect(), l = document.getElementById('miclabel').getBoundingClientRect();
  const ring = parseFloat((getComputedStyle(document.getElementById('mic')).boxShadow.match(/(\\d+)px(?=\\s*$|\\s*,)/) || [0, 0])[1]) || 0;
  const cap = document.getElementById('caption').getBoundingClientRect();
  return {state: document.body.dataset.state, clear: l.top - m.bottom, ring: (getComputedStyle(document.getElementById('mic')).boxShadow.match(/0px 0px 0px (\\d+)px/) || [0, 0])[1] | 0,
          hiddenCaption: document.getElementById('caption').hidden ? Math.round(cap.height) : -1}; })()"""


def test_the_talking_ring_clears_the_label_and_a_hidden_caption_takes_no_room():
    status = fixture(sessions=3, talk=4, connected=True)
    status["ptt"] = {"mode": "ptt", "open": True, "sent_bytes": 0, "room_heard": False}
    status["whisper"] = {"on": True, "held": None, "suggest_ptt": False, "lock_note": None}
    talking = LIVE + "ptt.held.add('key'); ptt.sent = true; render();"
    for r in _run([(1440, talking, MIC), (390, "", MIC)], status):
        assert r["state"] == "talking" and r["ring"] > 0 and r["ring"] < r["clear"], r
        assert r["hiddenCaption"] == 0, r  # whisper mode's larger caption must not pad the hidden one


MORE = """(() => [...document.querySelectorAll('#list .s')].map(r => { const b = r.querySelector('.more'), rect = b.getBoundingClientRect();
  return {shown: getComputedStyle(b).display !== 'none' && rect.width > 0, w: Math.round(rect.width), h: Math.round(rect.height),
          label: b.getAttribute('aria-label')}; }))()"""


def test_a_sessions_rename_and_disconnect_are_behind_a_44_px_button_on_touch():
    """On a phone, or a touch screen of any width, a row has no hover to show its Rename and Disconnect marks: a ⋯
    button does, 44 px square. With a mouse on a wide screen the row keeps its hover marks and no ⋯."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=4, talk=4, connected=True)
        out = {}
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                for name, width, touch in (("desk", 1440, False), ("phone", 390, True), ("touchDesk", 1440, True)):
                    if touch:  # turned off, touch emulation hands back the machine's own: on a Linux runner, no mouse (hover: none)
                        await page.cdp("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 500 else 900,
                                                                           "deviceScaleFactor": 1, "mobile": False})
                    await page.eval(f"(async () => {{ {LIVE} toggleSessions({'true' if width < 500 else 'false'}); await __fresh(); return true; }})()")
                    await asyncio.sleep(0.6)
                    out[name] = await page.eval(MORE)
        finally:
            await stub.stop()
        return out
    got = asyncio.run(run())
    assert got["desk"] and not [r for r in got["desk"] if r["shown"]], got["desk"]
    for rows in (got["phone"], got["touchDesk"]):
        assert len(rows) == 4 and all(r["shown"] and r["w"] >= 44 and r["h"] >= 44 for r in rows), rows
    assert sorted(r["label"] for r in got["phone"]) == [f"Rename or disconnect {n}" for n in ("s0-shop", "s1-api", "s2-mobile", "s3-infra")]


HYBRID_ROW = """(n => { const r = document.querySelectorAll('#list .s')[n], m = r.querySelector('.more'), cs = getComputedStyle(m);
  return {seen: cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity === '1', focused: document.activeElement === m}; })"""
CUT = """[...document.querySelectorAll('#list .s .nm')].filter(n => n.scrollWidth > n.clientWidth + 1 || n.scrollHeight > n.clientHeight + 1).map(n => n.textContent)"""
NAME_ROOM = "[...document.querySelectorAll('#list .s .nm')].map(n => Math.round(n.getBoundingClientRect().width))"


def test_on_a_touch_screen_with_a_trackpad_a_rows_more_button_takes_no_room_and_comes_on_hover_focus_or_a_tap():
    """A laptop with a touch screen and a trackpad answers (hover: none) and showed every row's 44 px ⋯ at 1440, so
    names lost their room and were cut at two lines. With any fine pointer, ⋯ lies over the row's right edge, seen
    under the pointer, with the keyboard's focus in the row, or after a tap on the row; touch alone keeps it shown."""
    async def run():
        out = {}
        for kind in ("desk", "hybrid"):
            stub = await StubMac().start()
            stub.status = _named(NAMES)
            try:
                async with Browser(Browser.HYBRID if kind == "hybrid" else Browser.MOUSE) as browser:
                    page = await browser.open(stub.url)
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                    await page.eval(f"(async () => {{ {LIVE} await __fresh(); return true; }})()")
                    await asyncio.sleep(0.6)
                    out[kind] = {"room": await page.eval(NAME_ROOM), "cut": await page.eval(CUT)}
                    if kind == "desk":
                        continue
                    out["media"] = await page.eval("[matchMedia('(hover: none)').matches, matchMedia('(any-pointer: fine)').matches]")
                    out["rest"] = await page.eval(f"[0, 1, 2, 3, 4, 5].map(n => ({HYBRID_ROW})(n).seen)")
                    x, y = await page.eval("(r => [r.left + 60, r.top + r.height / 2])(document.querySelectorAll('#list .s')[3].getBoundingClientRect())")
                    await page.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
                    await asyncio.sleep(0.3)
                    out["hover"] = await page.eval(f"({HYBRID_ROW})(3)")
                    await page.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 1200, "y": 880})
                    await asyncio.sleep(0.3)
                    out["left"] = await page.eval(f"({HYBRID_ROW})(3)")
                    await page.eval("document.querySelectorAll('#list .s')[4].querySelector('.more').focus(); true")
                    out["keyboard"] = await page.eval(f"({HYBRID_ROW})(4)")
                    await page.eval("document.activeElement.blur(); true")
                    x, y = await page.eval("(r => [r.left + 60, r.top + r.height / 2])(document.querySelectorAll('#list .s')[5].getBoundingClientRect())")
                    await page.cdp("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
                    await page.cdp("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                    await asyncio.sleep(0.4)
                    out["tap"] = await page.eval(f"({HYBRID_ROW})(5)")
            finally:
                await stub.stop()
        return out
    got = asyncio.run(run())
    assert got["media"] == [True, True], got  # the device this is about: no hover as its first pointer, a fine one beside it
    assert got["hybrid"]["room"] == got["desk"]["room"] and not got["hybrid"]["cut"], got  # ⋯ takes none of a name's room
    assert got["rest"] == [False] * 6, got
    assert got["hover"]["seen"] and not got["left"]["seen"], got
    assert got["keyboard"] == {"seen": True, "focused": True}, got
    assert got["tap"]["seen"], got


SHEET = """(() => ({open: document.getElementById('rowsheet').classList.contains('open'), name: document.getElementById('row-name').textContent,
  focus: document.activeElement.id, cut: document.getElementById('row-cut').textContent, side: document.body.classList.contains('sheet'),
  renaming: [...document.querySelectorAll('#list .s input')].map(i => i.value)}))()"""


def test_the_rows_sheet_renames_and_disconnects_with_two_taps():
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=4, talk=4, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False})
                await page.eval(f"(async () => {{ {LIVE} toggleSessions(true); await __fresh(); return true; }})()")
                await asyncio.sleep(0.6)
                tap = "[...document.querySelectorAll('#list .s')].find(r => r.querySelector('.nm').textContent === 's1-api').querySelector('.more').click();"
                await page.eval(f"(() => {{ {tap} return true; }})()")
                await asyncio.sleep(0.3)
                opened = await page.eval(SHEET)
                switched = [p for p, _, _ in stub.posts if p == "/voice/switch"]  # the tap on ⋯ is not a tap on the row
                await page.eval("document.getElementById('row-cut').click()")
                await asyncio.sleep(0.3)
                asked = await page.eval(SHEET)
                cut_after_one = [b for p, b, _ in stub.posts if p == "/voice/disconnect"]
                await page.eval("document.getElementById('row-cut').click()")
                await asyncio.sleep(0.3)
                done = await page.eval(SHEET)
                cut = [b for p, b, _ in stub.posts if p == "/voice/disconnect"]
                await page.eval(f"(() => {{ toggleSessions(true); {tap} return true; }})()")  # Rename from the sessions sheet
                await asyncio.sleep(0.3)
                await page.eval("document.getElementById('row-rename').click()")
                await asyncio.sleep(0.3)
                renamed = await page.eval(SHEET)
        finally:
            await stub.stop()
        return opened, switched, asked, cut_after_one, done, cut, renamed
    opened, switched, asked, cut_after_one, done, cut, renamed = asyncio.run(run())
    assert opened["open"] and opened["name"] == "s1-api" and opened["focus"] == "row-rename" and opened["cut"] == "Disconnect", opened
    assert not switched
    assert asked["open"] and asked["side"] and asked["cut"] == "Tap again to disconnect" and not cut_after_one, asked  # the first tap only asks
    assert not done["open"] and cut == [{"name": "s1-api"}], (done, cut)
    assert not renamed["open"] and renamed["side"] and renamed["renaming"] == ["s1-api"] and renamed["focus"] == "", renamed  # the row's rename box, focused


DOCK = """(() => { const r = e => e.getBoundingClientRect();
  return [...document.querySelectorAll('.dock-side')].map(side => { const btns = [...side.children].filter(b => getComputedStyle(b).display !== 'none' && !b.hidden);
    return {rows: new Set(btns.map(b => Math.round(r(b).top))).size, inside: btns.every(b => r(b).left >= r(side).left - 1 && r(b).right <= r(side).right + 1),
            labels: btns.map(b => { const l = b.querySelector('.lb'); return r(l).width > 2 && r(l).height < 20 ? l.textContent : null; })}; }); })()"""


def test_the_dock_keeps_its_labels_where_they_fit():
    """Measured, not guessed: at 1024 px beside the sessions column (and from 1000 px, and from 761 px with no column)
    every dock button keeps its label on one row, the longest ones too; at 999 px they are tooltips."""
    status = fixture(sessions=3, talk=4, connected=True)
    long = {**status, "whisper": {"on": True, "held": None, "suggest_ptt": False, "lock_note": None},
            "challenge": {"id": "c1", "on": True, "plan": "Ship it.", "items": [], "verdict": None}}
    got = _run([(1024, LIVE, DOCK), (1000, "", DOCK), (761, "", DOCK), (999, "", DOCK), (390, "", DOCK)], status)
    longs = _run([(1024, LIVE, DOCK), (1000, "", DOCK), (761, "", DOCK)], long)
    for sides in got[:3] + longs:
        assert all(s["rows"] == 1 and s["inside"] and None not in s["labels"] for s in sides), sides
    assert [s["labels"] for s in got[0]] == [["Brain dump", "Meeting", "Briefing"], ["Challenge", "Whisper", "Type"]]
    assert [s["labels"] for s in longs[0]][1] == ["End challenge", "Whispering", "Type"]  # Read went to More: no room for it
    assert all(s["rows"] == 1 and set(s["labels"]) == {None} for s in got[3]), got[3]
    assert [s["labels"] for s in got[4]] == [["Brain dump", "Type"], ["Sessions", "Hang up"]]  # a phone: the app's four, labelled


OVERLAPS = """(() => { const btns = [...document.querySelectorAll('.dock button')].filter(b => b.offsetParent && getComputedStyle(b).visibility !== 'hidden');
  const box = b => (b.querySelector('.ic') || b).getBoundingClientRect(), out = [];
  for (const [i, a] of btns.entries()) for (const b of btns.slice(i + 1)) {
    if (a.contains(b) || b.contains(a)) continue;
    const p = box(a), q = box(b), x = Math.min(p.right, q.right) - Math.max(p.left, q.left), y = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
    if (x > 0.5 && y > 0.5) out.push(a.id + ' over ' + b.id + ' by ' + Math.round(x)); }
  return out; })()"""


def test_no_dock_button_covers_another_on_the_first_call_or_after():
    """The first call hides the mode switch and most of the dock; Hang up still has its own room beside the mic, so Type
    never slides under it (QA round 1: 16 px of overlap from 901 to 1440 px)."""
    widths = (1440, 1280, 1100, 1024, 901, 800, 600, 390, 360)
    first = fixture(sessions=1, talk=1, connected=True)
    first["first_call"] = True
    for status in (first, fixture(sessions=3, talk=4, connected=True)):
        got = _run([(w, LIVE, OVERLAPS) for w in widths], status)
        assert got == [[]] * len(widths), dict(zip(widths, got))


SHORT = """(async () => { const hit = s => { const e = document.querySelector(s); e.scrollIntoView({block: 'nearest'}); const b = e.getBoundingClientRect();
    const t = document.elementFromPoint(b.left + Math.min(12, b.width / 2), b.top + b.height / 2); return !!t && (e === t || e.contains(t)); };
  const what = document.querySelector('#attention .ask .what').getBoundingClientRect();
  const atLoad = what.top >= 0 && what.bottom <= innerHeight && hit('#attention .ask .what');
  return {atLoad, approve: hit('#attention .ask .allow'), mic: hit('#mic'), hangup: hit('#hangup')}; })()"""


def test_on_a_short_screen_the_approval_card_is_never_under_the_conversation():
    """A phone held sideways (844x390) or a laptop at 200 % zoom (720x450): the card's header, which names the session
    that asks, shows when the page opens, and the card and the dock can be reached; no bubble lies over them."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=4, talk=12, approval=True, connected=True)
        out = []
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                for w, h in ((844, 390), (720, 450)):
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
                    await page.eval(f"(async () => {{ {LIVE} await __fresh(); document.querySelector('main').scrollTop = 0; return true; }})()")
                    await asyncio.sleep(0.6)
                    out.append(await page.eval(SHORT))
        finally:
            await stub.stop()
        return out
    for r in asyncio.run(run()):
        assert r == {"atLoad": True, "approve": True, "mic": True, "hangup": True}, r


def test_the_newest_turn_is_in_view_when_the_page_opens_with_a_card_up():
    """The first paint scrolls to the newest turn and the card then takes its room in the same frame: the scroll event
    that follows is the page's own, not the user scrolling up, so the conversation stays on its newest turn."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=4, talk=30, approval=True, connected=True)
        out = []
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                for w, h in ((1440, 900), (390, 844)):
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": w < 500})
                    await page.cdp("Page.reload", {"ignoreCache": True})
                    await asyncio.sleep(0.3)
                    await page.wait_for_page()
                    await asyncio.sleep(0.8)
                    out.append(await page.eval("(() => { const t = document.getElementById('talk'); return [Math.round(t.scrollHeight - t.scrollTop - t.clientHeight),"
                                               " !!document.querySelector('#attention .ask')]; })()"))
        finally:
            await stub.stop()
        return out
    for gap, card in asyncio.run(run()):
        assert card and gap <= 2, (gap, card)


MACH = """(() => { const row = document.getElementById('mach-invitebtn').parentElement;
  return {revoke: [...document.querySelectorAll('#mach-list button')].filter(b => b.offsetParent).map(b => b.textContent),
          emptyRow: !!row.offsetParent && ![...row.children].some(c => c.offsetParent)}; })()"""


def test_a_page_that_may_not_change_machines_offers_neither_revoke_nor_an_empty_row():
    """A phone's browser over the TLS listener is refused every machine change (hub_nodes.owner): it shows the machines,
    no Revoke that always fails with "forbidden", and no empty row where Invite would be."""
    owner = fixture(sessions=3, machines=2, connected=True)
    remote = {**owner, "can_invite": False}
    (mine,), (theirs,) = (_run([(390, "openSettings();", MACH)], s) for s in (owner, remote))
    assert mine == {"revoke": ["Revoke"], "emptyRow": False}, mine
    assert theirs == {"revoke": [], "emptyRow": False}, theirs


def test_more_is_never_an_empty_sheet():
    """The first call hides everything More would hold, so on a phone it offers no More at all."""
    more = """(() => ({more: !!document.getElementById('morebtn').offsetParent,
                    items: [...document.getElementById('more-list').children].filter(c => getComputedStyle(c).display !== 'none').length}))()"""
    first = fixture(sessions=1, talk=1, connected=True)
    first["first_call"] = True
    for status in (first, fixture(sessions=3, talk=4, connected=True)):
        (r,) = _run([(390, LIVE, more)], status)
        assert not r["more"] or r["items"] > 0, r


def test_the_new_session_selects_look_like_every_other_select():
    """The Agent and Folder pickers keep the chevron every select on the page has: without it they read as text fields."""
    look = """(() => [...document.querySelectorAll('#newsheet select')].filter(e => e.offsetParent).map(e => {
      const cs = getComputedStyle(e); return {id: e.id, chevron: cs.backgroundImage.startsWith('url('), room: parseFloat(cs.paddingRight)}; }))()"""
    (got,) = _run([(1440, "await openNewSession();", look)], fixture(sessions=2, connected=True))
    assert got and all(s["chevron"] and s["room"] >= 28 for s in got), got


def test_the_typed_message_field_has_a_name_and_shows_its_focus():
    """WCAG 2.4.7 and 4.1.2: focused, the field draws the page's focus ring; its name is not only a placeholder."""
    focus = """(() => { const e = document.getElementById('typed'); e.focus(); const cs = getComputedStyle(e);
      return {ring: cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2, name: e.getAttribute('aria-label') || (e.labels[0] || {}).textContent || ''}; })()"""

    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=2, talk=2, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setFocusEmulationEnabled", {"enabled": True})  # headless has no focused window
                await page.eval(f"(async () => {{ {LIVE} await __fresh(); return true; }})()")
                await asyncio.sleep(0.5)
                return await page.eval(focus)
        finally:
            await stub.stop()
    r = asyncio.run(run())
    assert r["ring"] and r["name"].strip(), r


def test_a_screen_reader_hears_an_approval_and_the_call_changing_but_not_each_turn():
    """The approval card's region is live; the call's own changes (connected, muted) are read out, the Speaking and
    Listening of every turn are not, since they would talk over the voice."""
    say = "[document.getElementById('attention').getAttribute('aria-live'), document.getElementById('statesay').textContent]"
    status = fixture(sessions=3, talk=2, approval=True, connected=True)
    off, live, muted = _run([(1440, "", say), (1440, LIVE, say), (1440, "muted = true; render();", say)], status)
    talking = status | {"speaking": "bot"}
    _, first, turn = _run([(1440, "", say), (1440, LIVE, say), (1440, "", say)], talking)
    assert off == ["polite", ""], off
    assert live == ["polite", "Listening"] and muted[1] == "Mic off", (live, muted)
    assert first[1] == turn[1] == "Speaking…", (first, turn)  # said once, as the call came up


KEYS = {"line": "Setup: Free start. Every role is filled.", "setup": "free",
        "keys": {"gemini": "in use", "openai": "optional", "anthropic": "optional", "soniox": "optional", "elevenlabs": "optional"},
        "uses": {"gemini": ["brain", "reader", "checker", "ears", "mouth"]},
        "setups": [{"id": "free", "name": "Free start", "short": "One Gemini key.", "pick_for": "trying Pointe at no cost",
                    "cost": "$0 until the free quota ends; about $0.70 to $0.95 with billing on"},
                   {"id": "openai", "name": "One OpenAI key", "short": "One OpenAI key.", "pick_for": "people who already pay for OpenAI",
                    "cost": "about $0.95"}]}
KEYROWS = """(() => { const x = e => Math.round(e.getBoundingClientRect().left), lh = e => parseFloat(getComputedStyle(e).lineHeight) || 20;
  const rows = [...document.querySelectorAll('#pref-keys .r')], heads = [...document.querySelectorAll('#pref-setups .shead2 b')];
  const use = [...document.querySelectorAll('#pref-setups .r button')], help = [...document.querySelectorAll('#pref-setups .help')];
  return {states: new Set(rows.map(r => x(r.querySelector('.kstate')))).size,
          names: heads.map(b => Math.round(b.getBoundingClientRect().height / lh(b))),
          helpIndent: help.map((h, i) => x(h) + parseFloat(getComputedStyle(h).paddingLeft) - x(heads[i])),
          use: use.map(b => Math.round(b.getBoundingClientRect().height))}; })()"""


def test_model_keys_states_line_up_and_a_setup_reads_as_a_choice():
    """The state column starts at one x; a setup's name keeps one line beside a long cost; its description lines up with
    its name; Use this setup is a button a finger hits, not a thin bar that reads as a divider."""
    status = {**fixture(sessions=2, connected=True), "keys": KEYS}
    for r in _run([(1440, "openSettings();", KEYROWS), (390, "", KEYROWS)], status):
        assert r["states"] == 1 and r["names"] == [1, 1] and all(abs(d) <= 1 for d in r["helpIndent"]), r
        assert r["use"] and all(h >= 36 for h in r["use"]), r


def test_a_first_open_offers_no_phone_errand_and_a_later_one_names_the_paired_phone():
    """A first open is no time for a phone errand; once a phone is paired and cannot reach this Mac, the line says so."""
    phone = "(() => { const b = document.getElementById('connect-phone'); return [!!b.offsetParent, b.textContent]; })()"
    first = {**fixture(sessions=2), "first_call": True, "phone_listener": False, "phones": {"paired": [{"name": "phone"}]}}
    later = {**first, "first_call": False}
    (a,), (b,) = (_run([(1440, "", phone)], s) for s in (first, later))
    assert a[0] is False, a
    assert b[0] is True and b[1].startswith("Your phone"), b


def test_an_invite_with_no_address_offers_the_pages_own_phone_step():
    fail = """const f = window.fetch; window.fetch = async (u, o) => String(u).startsWith('/voice/hub/invite') && o && o.method === 'POST'
      ? new Response('Not set up yet: run `pointe pair wifi`.', {status: 409, headers: {'x-pointe-fix': 'phone'}}) : f(u, o);
      openSettings(); await inviteMachine(); window.fetch = f;"""
    said = "(() => { const e = document.getElementById('mach-err'); return [e.textContent, !!e.querySelector('button')]; })()"
    (r,) = _run([(1440, fail, said)], fixture(sessions=2, machines=2, connected=True))
    assert "`" not in r[0] and "pointe pair" not in r[0] and "Phone" in r[0] and r[1], r


def test_fix_the_key_shows_only_beside_the_refused_key():
    """With a key refused, Fix the key goes with Cannot hear you; not with Pointe not answering, nor with a call that is
    up on another device. The not-answering line names no internal host."""
    probe = "(() => [!!document.getElementById('fixkey').offsetParent, (document.getElementById('connect-why')?.textContent || '') + ' ' + document.getElementById('problem').textContent, location.host])()"
    refused = {**fixture(sessions=2, talk=2, connected=True), "key_refused": {"vendor": "gemini", "ears": True}}
    down = "window.fetch = async () => { throw new TypeError('Failed to fetch'); }; await __fresh(); await __fresh();"
    mine, elsewhere, dead = _run([(1440, LIVE, probe), (1440, "call.state = 'off'; render();", probe), (1440, down, probe)], refused)
    assert mine[0] is True, mine
    assert elsewhere[0] is False, elsewhere
    assert dead[0] is False and "not running" in dead[1] and dead[2] not in dead[1], dead


def test_a_gone_artifact_is_named_not_led_by_a_colon():
    status = fixture(sessions=2, talk=4, connected=True)
    status["showing"] = {"id": "sh1", "session": "s0-shop", "summary": "the coupon fix", "current": "a1", "at": 1.0,
                         "artifacts": [{"id": "a1", "kind": "file", "name": "checkout.py", "path": "shop/checkout.py"}]}
    (msg,) = _run([(1440, LIVE, "(document.querySelector('#show-body .msg') || {}).textContent")], status)
    assert msg and not msg.startswith(":") and msg.startswith("checkout.py: "), msg


def test_space_on_a_session_row_switches_as_enter_does():
    """A row's name is its button: Space presses it, as it presses every button (WAI-ARIA button pattern)."""
    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=3, talk=2, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setFocusEmulationEnabled", {"enabled": True})
                await page.eval(f"(async () => {{ {LIVE} await __fresh(); [...document.querySelectorAll('#list .s .nm')]"
                                ".find(n => n.textContent === 's2-mobile').focus(); return true; })()")
                for kind in ("keyDown", "keyUp"):
                    await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": " ", "code": "Space", "windowsVirtualKeyCode": 32,
                                                             **({"text": " "} if kind == "keyDown" else {})})
                await asyncio.sleep(0.4)
                return [b for p, b, _ in stub.posts if p == "/voice/switch"], await page.eval("muted")
        finally:
            await stub.stop()
    switched, muted = asyncio.run(run())
    assert switched == [{"name": "s2-mobile"}] and muted is False, (switched, muted)


def test_mode_settings_nav_and_the_page_title_carry_their_roles():
    """The Mode switch is a group of two buttons whose choice is pressed; the Settings section in view is aria-current;
    the page has one h1."""
    probe = """(() => ({group: document.querySelector('#modesec .seg').getAttribute('role'),
      modes: [...document.querySelectorAll('#modesec .seg button')].filter(b => !b.hidden).map(b => b.getAttribute('aria-pressed')),
      current: [...document.querySelectorAll('#set-nav button')].filter(b => b.getAttribute('aria-current') === 'true').map(b => b.textContent),
      h1: [...document.querySelectorAll('h1')].map(h => h.textContent.trim())}))()"""
    (r,) = _run([(1440, "openSettings(); settingsJump('machines');", probe)], fixture(sessions=2, machines=2, connected=True))
    assert r["group"] == "group" and r["modes"] == ["true", "false"], r
    assert r["current"] == ["Machines"] and r["h1"] == ["Pointe"], r


def test_the_folders_field_lines_up_with_the_other_settings_rows():
    probe = """(() => { const f = document.getElementById('pref-folders').closest('.field'), t = document.getElementById('pref-folders');
      const text = document.createRange(); text.selectNodeContents(f.firstChild); const row = document.getElementById('pref-conflicts').closest('label, .tick, .r, .field');
      const inset = e => Math.round(e.getBoundingClientRect().left + parseFloat(getComputedStyle(e).paddingLeft));
      return [Math.round(text.getBoundingClientRect().left), inset(row), Math.round(t.getBoundingClientRect().left) - Math.round(f.getBoundingClientRect().left)]; })()"""
    for label, row, box in _run([(1440, "openSettings();", probe), (390, "", probe)], fixture(sessions=2, connected=True)):
        assert abs(label - row) <= 1 and box >= 13, (label, row, box)


BAR = """(() => { const r = e => e.getBoundingClientRect(), dock = r(document.querySelector('.dock')), mic = r(document.getElementById('mic'));
  const btns = [...document.querySelectorAll('.dock .btn')].filter(b => getComputedStyle(b).display !== 'none' && !b.hidden && r(b).width);
  const shown = btns.filter(b => getComputedStyle(b).visibility !== 'hidden');
  const overlaps = [];
  for (const a of shown) for (const b of [...shown, document.getElementById('mic')]) { if (a === b) continue;
    const x = r(a).getBoundingClientRect ? r(a) : r(a), y = r(b);
    if (x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1) overlaps.push(a.id + '/' + b.id); }
  const left = Math.min(...btns.map(b => r(b).left)), right = Math.max(...btns.map(b => r(b).right));
  return {order: btns.sort((a, b) => r(a).left - r(b).left).map(b => b.querySelector('.lb').textContent.trim()),
          labels: shown.map(b => { const l = b.querySelector('.lb'); return r(l).width > 2 && r(l).height < 20 ? l.textContent.trim() : null; }),
          rows: new Set(btns.map(b => Math.round((r(b).top + r(b).bottom) / 2 / 8))).size, overlaps,
          micOff: Math.round(Math.abs((mic.left + mic.right) / 2 - (dock.left + dock.right) / 2)),
          margins: [Math.round(left - dock.left), Math.round(dock.right - right)],
          more: !!document.querySelector('.top #morebtn') && !document.getElementById('morebtn').hidden}; })()"""


def test_the_phone_bar_is_the_apps_five_labelled_controls_in_one_row():
    """One component on every surface (apps/PointeKit/Sources/PointeUI/BottomBar.swift): Brain dump and Type, the mic in
    the exact middle, Sessions and Hang up, each with its label, on one row from a 320 px phone up; More is the app's •••
    in the top bar. With no call Hang up keeps its slot, as the app's does, so the mic never moves."""
    status = fixture(sessions=4, talk=4, connected=True)
    off = "call.state = 'off'; render();"
    widths = [320, 344, 360, 390, 430, 560, 700]
    got = _run([(w, LIVE, BAR) for w in widths] + [(w, off, BAR) for w in (320, 390)], status)
    for w, r in zip(widths + [320, 390], got):
        assert r["order"] == ["Brain dump", "Type", "Sessions", "Hang up"], (w, r)
        assert r["rows"] == 1 and not r["overlaps"] and r["micOff"] <= 2 and r["more"], (w, r)
        assert abs(r["margins"][0] - r["margins"][1]) <= 6, (w, r)
        assert None not in r["labels"], (w, r)


HANG = """(() => { const r = e => e.getBoundingClientRect(), h = r(document.getElementById('hangup'));
  return [...document.querySelectorAll('.dock-side .btn')].filter(b => b.offsetParent && r(b).width)
    .map(b => ({id: b.id, gap: Math.round(Math.max(r(b).left - h.right, h.left - r(b).right))})).filter(g => g.gap < 8); })()"""


def test_hang_up_never_lies_over_a_dock_button_on_a_desktop():
    """The first call hides the mode switch, so the middle column is the mic's width; Hang up beside it ran 16-20 px over
    Type. With the Showing pane open it sat flush against Challenge."""
    first = fixture(sessions=3, talk=0, connected=True)
    first["first_call"] = True
    for got in _run([(w, LIVE, HANG) for w in (1440, 1280, 1024, 800)], first):
        assert got == [], got
    showing = fixture(sessions=3, talk=4, connected=True)
    showing["showing"] = {"id": "sh1", "session": "s0-shop", "summary": "the coupon fix", "current": "a1", "at": 1.0,
                          "artifacts": [{"id": "a1", "kind": "edit", "name": "checkout.py", "path": "shop/checkout.py"}]}
    for got in _run([(w, LIVE, HANG) for w in (1440, 1280, 1024)], showing):
        assert got == [], got


DRAWER = """(() => { const r = e => e.getBoundingClientRect(), list = document.getElementById('list');
  const hot = [...list.querySelectorAll('.s')].find(x => x.querySelector('.tag.hot'));
  return {nested: list.scrollHeight > list.clientHeight + 1, hot: hot ? [Math.round(r(hot).top), Math.round(r(hot).bottom)] : null,
          vh: innerHeight, side: document.getElementById('side').scrollHeight > document.getElementById('side').clientHeight}; })()"""


def test_the_phone_sessions_drawer_scrolls_as_one_and_shows_the_session_that_needs_you():
    """Nine sessions on a phone: the list scrolled in a third of the screen, cut a row mid-height, and the one waiting on
    an approval was under the cut. The drawer scrolls as one sheet, and opening it brings a session that needs you into view."""
    status = fixture(sessions=9, machines=3, talk=4, approval=True, connected=True)
    status["sessions"][1], status["sessions"][8] = status["sessions"][8], status["sessions"][1]
    got = _run([(390, LIVE + "toggleSessions(true);", DRAWER), (360, "toggleSessions(false); toggleSessions(true);", DRAWER)], status)
    for r in got:
        assert not r["nested"], r
        assert r["hot"] and r["hot"][0] >= 0 and r["hot"][1] <= r["vh"], r


COLUMN = """(() => { const r = e => e.getBoundingClientRect(), list = document.getElementById('list'), box = r(list), more = document.getElementById('list-hot');
  const hot = [...list.querySelectorAll('.s')].filter(x => x.querySelector('.tag.hot'));
  const out = hot.filter(x => r(x).bottom > box.bottom + 1 || r(x).top < box.top - 1);
  return {room: Math.round(box.height), hidden: out.length, names: out.map(x => x.querySelector('.nm').textContent), more: more.hidden ? '' : more.textContent, fades: list.classList.contains('below')}; })()"""


def test_a_long_sessions_column_gives_the_list_the_room_and_names_who_needs_you_below_the_cut():
    """Twelve sessions on three machines at 1440x720 (here 1440x800): Recent requests kept a third of the column, the list got 169 px,
    both sessions waiting on an approval were under the cut, and the cut sliced a row with no fade."""
    status = fixture(sessions=12, machines=3, talk=4, approval=True, connected=True)
    status["sessions"][1], status["sessions"][10] = status["sessions"][10], status["sessions"][1]
    status["sessions"][9].update(needs="which branch should it target?", working=False)
    got = _run([(1440, LIVE, COLUMN), (1440, "document.getElementById('list-hot').click();", COLUMN)], status)
    assert got[0]["room"] >= 240 and got[0]["fades"], got[0]
    n = got[0]["hidden"]
    assert n and got[0]["more"] == f"{n} more {'needs' if n == 1 else 'need'} you ↓", got[0]
    assert got[0]["names"][0] not in got[1]["names"], got  # the tap brings it into view


def test_the_context_panel_keeps_the_keyboard_inside_and_gives_it_back():
    """The panel is a modal dialog over a scrim: focus starts on its Close, Tab never lands behind it (51 stops did),
    Escape returns to the opener, and a click on the scrim closes it."""
    where = "[document.activeElement.id, !!document.activeElement.closest('#ctxpanel')]"

    async def run():
        stub = await StubMac().start()
        stub.status = fixture(sessions=4, talk=6, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.cdp("Emulation.setFocusEmulationEnabled", {"enabled": True})
                await page.eval(f"(async () => {{ {LIVE} await __fresh(); $('ctx').focus(); openCtx(); return true; }})()")
                await asyncio.sleep(0.4)
                stops = [await page.eval(where)]
                for _ in range(40):
                    for kind in ("keyDown", "keyUp"):
                        await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
                    stops.append(await page.eval(where))
                modal = await page.eval("document.getElementById('ctxpanel').getAttribute('aria-modal')")
                scrim = await page.eval("(() => { const p = document.getElementById('ctxpanel').getBoundingClientRect(), t = document.elementFromPoint(p.left - 40, 200);"
                                        " return !!t && t.id === 'ctxscrim'; })()")
                for kind in ("keyDown", "keyUp"):
                    await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
                await asyncio.sleep(0.2)
                back = await page.eval("document.activeElement.id")
                return stops, modal and scrim and "true", back
        finally:
            await stub.stop()
    stops, modal, back = asyncio.run(run())
    assert modal == "true" and stops[0][1], stops[0]
    assert all(inside for _, inside in stops), [s for s in stops if not s[1]]
    assert back == "ctx", back


A11Y = """(() => { const rows = [...document.querySelectorAll('#list .s')];
  const nested = rows.filter(r => r.matches('[role=button]') && r.querySelector('button, [role=button]')).length;
  const names = rows.map(r => r.querySelector('[role=button]').getAttribute('aria-label'));
  const card = document.querySelector('#attention .ask'), att = document.getElementById('attention');
  return {nested, names, card: card && [card.getAttribute('role'), document.getElementById(card.getAttribute('aria-labelledby')).textContent],
          live: att.getAttribute('aria-live'), state: document.getElementById('statesay').getAttribute('role'),
          speakers: [...document.querySelectorAll('#talk li')].slice(0, 2).map(li => li.querySelector('.sr').textContent),
          mic: document.getElementById('mic').getAttribute('aria-pressed')}; })()"""


def test_a_screen_reader_hears_the_card_the_call_the_rows_and_who_spoke():
    """Found by a DOM audit (QA round 5): the approval card had no role and no live region, the call state none, a row
    was a role=button holding a button with its name run together ('billing/mainCapprove✎×⋯git push...'), bubbles had
    no speaker, the mic no pressed state, and Space did nothing on a row."""
    status = fixture(sessions=3, talk=4, approval=True, connected=True)
    got = _run([(1280, LIVE, A11Y),
                (1280, "muted = true; render(); document.querySelectorAll('#list .s .nm')[2].focus();",
                 "[document.getElementById('mic').getAttribute('aria-pressed'), document.activeElement.getAttribute('aria-label').split(',')[0]]"),
                (1280, "document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}));", "status.active")],
               status)
    a = got[0]
    assert a["nested"] == 0 and a["names"][0] == "s1-api, Claude, needs approval: Bash(rm -rf build && make test)", a
    assert all(n and "✎" not in n and "×" not in n for n in a["names"]), a
    assert a["card"] == ["group", "s1-api needs approval"] and a["live"] == "polite" and a["state"] == "status", a
    assert a["speakers"] == ["You: ", "Pointe: "] and a["mic"] == "false", a
    assert got[1][0] == "true" and got[1][1] != "s0-shop", got  # not the active one
    assert got[2] == got[1][1], got  # Space switched to the focused row


def test_a_phone_page_before_the_first_hello_offers_no_empty_more():
    """Before the first hello everything More holds is hidden (body.firstrun), and More opened an empty sheet (W6)."""
    first = fixture(sessions=1, talk=0, connected=False)
    first["first_call"] = True
    shown = "[getComputedStyle(document.getElementById('morebtn')).display, [...document.getElementById('more-list').children].filter(c => getComputedStyle(c).display !== 'none').length]"
    got = _run([(390, "", shown)], first)
    assert got[0][1] == 0 and got[0][0] == "none", got
    later = _run([(390, "", shown)], fixture(sessions=1, talk=2, connected=True))
    assert later[0][0] != "none" and later[0][1] > 0, later


def test_the_phone_hint_is_not_shown_on_a_first_open_or_while_the_mac_is_away():
    """The Mac's own page said 'Your phone cannot reach this Mac yet' on its first open, and under Reconnecting after
    Pointe crashed (QA round 5): it is for a paired phone and a Mac that answers, nothing else."""
    status = fixture(sessions=1, talk=0, connected=False)
    status["phone_listener"] = False
    hint = "!document.getElementById('connect-phone').hidden"
    assert _run([(1280, "", hint)], status) == [False]  # no phone paired: a newcomer's first open
    status["phones"] = {"paired": [{"name": "phone"}]}
    down = ("const f = window.fetch; window.fetch = (u, o) => String(u).startsWith('/voice/status') ? Promise.reject(new Error('down')) : f(u, o);"
            " await __fresh(); await __fresh();")
    got = _run([(1280, "", hint), (1280, "wantCall = true; render();", hint), (1280, "wantCall = false; " + down, hint)], status)
    assert got == [True, False, False], got


def test_settings_done_with_the_mac_away_says_so_in_words_and_machines_do_not_claim_online():
    """QA round 5 (phone page, hub down): Done showed a raw 'Failed to fetch', and Machines still said 'online · 1 ms'
    from the last status the page could read."""
    status = fixture(sessions=2, machines=2, talk=2, connected=True)
    down = ("window.fetch = () => Promise.reject(new TypeError('Failed to fetch'));"
            " await openSettings().catch(() => {}); await __fresh(); await saveSettings().catch(() => {});")
    got = _run([(390, down, "[document.getElementById('seterr').textContent, [...document.querySelectorAll('#mach-list .mmeta')].map(m => m.textContent)]")],
               status)
    err, machines = got[0]
    assert err and "Failed to fetch" not in err and "Mac" in err, err
    assert machines and not [m for m in machines if "online" in m], machines


def test_settings_that_did_not_load_save_nothing():
    """Settings opened while the Mac did not answer its prefs showed the form's defaults, and Done wrote them over the
    Mac's: permissions "ask" became "skip", push to talk became always on."""
    flaky = ("const real = window.fetch; window.posted = [];"
             " window.fetch = (u, o) => { if (o && o.method === 'POST') posted.push(String(u));"
             " return String(u) === '/voice/prefs' && !(o && o.method) ? Promise.resolve(new Response('{}', {status: 503})) : real(u, o); };"
             " await openSettings(); await saveSettings();")
    got = _run([(1280, flaky, "[document.getElementById('seterr').textContent, document.getElementById('setdone')?.disabled, posted]")])
    err, disabled, posted = got[0]
    assert "did not load" in err and disabled and posted == [], got


def test_a_sheet_opened_on_a_touch_screen_rings_nothing():
    """WebKit drew a focus box round 'Meeting ended' and a ring on the first control of Settings and New session when they
    opened on a phone (QA round 5, Playwright WebKit): a touch opens a sheet with the sheet itself focused, unringed."""
    touch = ("const mm = window.matchMedia; window.matchMedia = q => q === '(hover: none)' ? {matches: true} : mm(q);"
             " openSheet('settingssheet'); await new Promise(r => requestAnimationFrame(() => setTimeout(r, 50)));")
    ring = "[document.activeElement.classList.contains('sheetbox'), getComputedStyle(document.activeElement).outlineStyle]"
    assert _run([(390, touch, ring)]) == [[True, "none"]]


def test_the_call_keeps_a_readable_width_on_a_wide_screen():
    """At 1920 px Deny and Approve were 750 px each; at 2560 px the conversation was 2,240 px wide and the text box
    2,114 px (QA round 5). The call keeps a column of about 1,100 px, centred; the top bar keeps the whole width."""
    status = fixture(sessions=3, talk=6, approval=True, connected=True)
    widths = """(() => { const w = s => Math.round(document.querySelector(s).getBoundingClientRect().width);
      return {approve: w('#attention .allow'), typed: w('#typed'), talk: Math.round(document.getElementById('talk').clientWidth
        - parseFloat(getComputedStyle(document.getElementById('talk')).paddingLeft) * 2), top: w('.top'), main: w('main')}; })()"""
    got = _run([(2560, LIVE, widths), (1920, "", widths), (1280, "", widths)], status)
    for r in got[:2]:
        assert r["approve"] <= 560 and r["typed"] <= 1100 and r["talk"] <= 1100 and r["top"] == r["main"], r
    assert got[2]["typed"] > 800, got[2]  # a laptop keeps its width


def test_a_row_that_scrolls_sideways_fades_where_more_is_hidden():
    """Phone layout (QA round 5): the Settings strip and the meeting's filters were cut mid-chip with no fade."""
    got = _run([(390, "openSettings();", "[...document.querySelector('.settings .snav').classList].filter(c => c.startsWith('fade'))"),
                (390, "const n = document.querySelector('.settings .snav'); n.scrollLeft = n.scrollWidth;",
                 "[...document.querySelector('.settings .snav').classList].filter(c => c.startsWith('fade'))"),
                (1280, "", "[...document.querySelector('.settings .snav').classList].filter(c => c.startsWith('fade'))")])
    assert got == [["fade-r"], ["fade-l"], []], got


def test_a_mac_that_stopped_answering_leaves_no_stale_sessions_line_and_an_empty_briefing_list_no_heading():
    """QA round 5: '4 sessions · 1 needs you' stayed under 'Pointe is not answering', and the Briefing
    sheet said 'Last 7 briefings' over 'No briefings yet.'"""
    status = fixture(sessions=4, talk=2, approval=True, connected=True)
    # A poll already on its way with the real fetch would answer after the outage and undo it ("On a call elsewhere"
    # under -n auto): the outage starts once none is, and lasts until the page has counted it.
    down = ("while (inflight) await new Promise(r => setTimeout(r, 10));"
            " window.fetch = () => Promise.reject(new TypeError('Failed to fetch'));"
            " for (let i = 0; i < 20 && (fails < 3 || inflight); i++) { await poll(); await new Promise(r => setTimeout(r, 10)); }")
    got = _run([(1280, "showBriefings([]);", "document.getElementById('brf-list-h').hidden"),
                (1280, down, "[document.getElementById('state').textContent, document.getElementById('sub').textContent]")], status)
    assert got[0] is True, got
    assert got[1][0] == "Pointe stopped" and "session" not in got[1][1], got


def test_hang_up_is_the_apps_quiet_disc_with_a_red_glyph():
    """Parity (QA round 5): the page's Hang up was a solid red disc, the iPhone and Mac apps' a neutral disc with a red
    glyph (BottomBar.swift, tint Brand.dangerText)."""
    look = """(() => { const ic = getComputedStyle(document.querySelector('#hangup .ic')), side = getComputedStyle(document.querySelector('#typebtn .ic'));
      return [ic.backgroundColor === side.backgroundColor, ic.color !== side.color]; })()"""  # the bar's disc; its own red glyph
    for got in _run([(390, LIVE, look), (1280, "", look)], fixture(sessions=2, talk=2, connected=True)):
        assert got == [True, True], got


ONE_HANG = """(() => { const r = e => e.getBoundingClientRect(), vis = e => { const b = r(e), cs = getComputedStyle(e);
    return b.width > 0 && b.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden]'); };
  const hang = [...document.querySelectorAll('button')].filter(b => vis(b) && /hang up/i.test(b.textContent));
  const shown = l => r(l).width > 2 && r(l).height > 2;
  const h = document.getElementById('hangup'), mic = r(document.getElementById('mic'));
  const others = [...document.querySelectorAll('.dock-side .btn')].filter(vis).map(b => shown(b.querySelector('.lb')));
  return {hang: hang.map(b => b.id), label: shown(h.querySelector('.lb')), others: others.length && others.every(Boolean),
          gap: Math.round(Math.max(r(h).left - mic.right, mic.left - r(h).right))}; })()"""


def test_a_call_shows_one_hang_up_labelled_as_the_dock_and_the_apps():
    """Final review, round 5: on a desktop the call showed an unlabelled hang-up disc against the mic and a second Hang up
    in the top bar; the apps show one, labelled, in the bar. One Hang up at every width, its label shown wherever the
    dock's other labels are, and clear of the mic."""
    status = fixture(sessions=3, talk=4, connected=True)
    widths = (1440, 1280, 1024, 800, 390, 320)
    for w, r in zip(widths, _run([(w, LIVE, ONE_HANG) for w in widths], status)):
        assert r["hang"] == ["hangup"], (w, r)
        assert r["label"] == r["others"], (w, r)
        assert r["gap"] >= 8, (w, r)


def test_a_short_phone_in_a_meeting_gives_the_notes_the_room_of_the_mic_switch():
    """QA round 3: on a short phone a meeting's notes had a sliver between the top bar and the dock; the Always on / Hold
    to talk switch above the mic took that room, and in a meeting the mic is the room's."""
    async def run():
        stub = await StubMac().start()
        # A meeting the Mac reports, as the page learns of one: a class set by hand is taken off by the next poll.
        stub.status = {**fixture(sessions=2, talk=2, connected=True),
                       "meeting": {"on": True, "id": "m1", "ending": False, "mode": "listening", "since": time.time() - 60,
                                   "speakers": [], "owner_known": False, "hand": None, "speaking": False, "paused": False,
                                   "vendors": [], "recording": True, "sessions": [], "auto_lookups": False, "turns": 0}}
        out = []
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                assert await until(page, "document.body.classList.contains('meeting')")
                for w, h in ((360, 640), (390, 844)):
                    await page.cdp("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 2, "mobile": True})
                    await page.eval(f"(async () => {{ {LIVE} return true; }})()")
                    await until(page, "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))")
                    out.append(await page.eval("getComputedStyle(document.querySelector('.micmode')).display"))
        finally:
            await stub.stop()
        return out
    short, tall = asyncio.run(run())
    assert short == "none" and tall != "none", (short, tall)
