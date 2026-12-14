"""What the accessibility sweep (tests/test_page_a11y.py) reads off the page: contrast of every piece of text, the
accessibility tree's names, landmarks and headings, where Tab goes and whether focus can be seen, what the live
regions say, and which way right-to-left text runs. Each probe returns findings only: an empty list is a pass."""

import asyncio

# Colour as the eye gets it: each ancestor's background composited from the root down, the text's own alpha and every
# opacity between them. A background image or gradient (the brand's few) makes the backdrop unknown: those are skipped
# and counted, never passed.
COLOUR = r"""
const parse = s => {
  let m = s.match(/^rgba?\(([^)]+)\)/);
  if (m) { const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
  m = s.match(/^color\(srgb ([^)]+)\)/);
  if (m) { const p = m[1].split(/[\s/]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1]; }
  return null; };
const over = (top, under) => { const a = top[3] + under[3] * (1 - top[3]); if (!a) return [0, 0, 0, 0];
  return [0, 1, 2].map(i => (top[i] * top[3] + under[i] * under[3] * (1 - top[3])) / a).concat([a]); };
const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const backdrop = e => {  // [every colour the text can sit on, unknown]: a gradient's stops each count, the worst decides
  const chain = []; for (let x = e; x; x = x.parentElement) chain.push(x);
  let bgs = [[255, 255, 255, 1]], unknown = false;
  for (const x of chain.reverse()) { const cs = getComputedStyle(x);
    const c = parse(cs.backgroundColor); if (c && c[3] > 0) bgs = bgs.map(b => over(c, b));
    if (cs.backgroundImage !== 'none') {
      if (/url\(/.test(cs.backgroundImage)) unknown = true;
      const stops = [...cs.backgroundImage.matchAll(/rgba?\([^)]*\)|color\(srgb[^)]*\)/g)].map(m => parse(m[0])).filter(Boolean);
      bgs = bgs.concat(...stops.map(g => bgs.map(b => over(g, b))));
      if (bgs.length > 12) bgs = bgs.slice(0, 12);
    } }
  return [bgs, unknown]; };
const fade = e => { let o = 1; for (let x = e; x; x = x.parentElement) o *= parseFloat(getComputedStyle(x).opacity); return o; };
"""

CONTRAST = "(() => {" + COLOUR + r"""
  const out = [], seen = new Set(); let unknown = 0;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const e = t.parentElement; if (!e || seen.has(e) || !t.textContent.trim()) continue;
    seen.add(e);
    const range = document.createRange(); range.selectNodeContents(t);
    const r = range.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue;
    const cs = getComputedStyle(e);
    if (cs.visibility !== 'visible' || e.closest('[hidden], [inert], .sr, [aria-hidden=true] svg')) continue;
    if (e.closest('button:disabled, input:disabled, select:disabled, [aria-disabled=true]')) continue;  // inactive: exempt (WCAG 1.4.3)
    const o = fade(e); if (o < 0.05) continue;  // not shown yet (fading in, or the page before .ready)
    const [bgs, unsure] = backdrop(e); if (unsure) { unknown++; continue; }
    const fg0 = parse(cs.color); if (!fg0) { unknown++; continue; }
    const size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight) >= 700;
    const large = size >= 24 || (size >= 18.66 && bold), need = large ? 3 : 4.5;
    const got = Math.min(...bgs.map(bg => ratio(over([fg0[0], fg0[1], fg0[2], fg0[3] * o], bg), bg)));
    if (got < need - 0.005) out.push({where: (e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).join('.') : ''))
                                       + (e.closest('[id]') && !e.id ? ' in #' + e.closest('[id]').id : ''),
                                      text: t.textContent.trim().slice(0, 30), ratio: Math.round(got * 100) / 100, need, size});
  }
  return {low: out, unknown}; })()"""

# The focused element's ring: an outline, or a box-shadow ring, on it or on the row that draws it for it (.s:has(...)),
# and its contrast with what is around it (WCAG 2.4.11/1.4.11: 3:1).
RING = "(() => {" + COLOUR + r"""
  const e = document.activeElement; if (!e || e === document.body) return null;
  const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
  const name = (e.id ? '#' + e.id : e.tagName.toLowerCase() + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/)[0] : ''))
               + (!e.id && e.closest('[id]') ? ' in #' + e.closest('[id]').id : '') + ' "' + (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 24) + '"';
  const shown = r.width > 0 && r.height > 0 && cs.visibility === 'visible' && fade(e) > 0.5
                && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  let best = 0, how = 'none';
  for (const x of [e, e.parentElement, e.parentElement && e.parentElement.parentElement]) {
    if (!x) continue; const s = getComputedStyle(x);
    const parts = [];
    if (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 1) parts.push(parse(s.outlineColor));
    for (const m of (s.boxShadow === 'none' ? '' : s.boxShadow).matchAll(/(rgba?\([^)]*\)|color\(srgb[^)]*\))\s+0px\s+0px\s+0px\s+(\d+(?:\.\d+)?)px/g))
      if (parseFloat(m[2]) >= 2) parts.push(parse(m[1]));
    const [bgs] = backdrop(x.parentElement || x);
    for (const c of parts) if (c) { const got = Math.min(...bgs.map(bg => ratio(over(c, bg), bg))); if (got > best) { best = got; how = x === e ? 'own' : 'ancestor'; } }
  }
  return {name, shown, ring: Math.round(best * 100) / 100, how, tabindex: e.tabIndex,
          sheet: (e.closest('.sheetbg.open, [role=dialog]') || {}).id || ''}; })()"""

INTERACTIVE = {"button", "link", "textbox", "searchbox", "checkbox", "radio", "switch", "combobox", "listbox", "slider",
               "spinbutton", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "option", "treeitem"}


async def ax(page) -> dict:
    """Unnamed controls, landmarks and the heading outline, from Chrome's own accessibility tree."""
    await page.cdp("Accessibility.enable")
    nodes = (await page.cdp("Accessibility.getFullAXTree", {}))["nodes"]
    unnamed, landmarks, headings = [], [], []
    for n in nodes:
        if n.get("ignored"):
            continue
        role = (n.get("role") or {}).get("value", "")
        name = ((n.get("name") or {}).get("value") or "").strip()
        if role in INTERACTIVE and not name:
            unnamed.append(f"{role} #{n.get('backendDOMNodeId')}")
        if role in ("main", "navigation", "banner", "complementary", "contentinfo", "region", "search", "form"):
            landmarks.append((role, name))
        if role == "heading":
            level = next((p["value"]["value"] for p in n.get("properties", []) if p["name"] == "level"), 0)
            headings.append((level, name[:40]))
    skips = [f"h{a} -> h{b} ({nb})" for (a, _), (b, nb) in zip(headings, headings[1:]) if b > a + 1]
    return {"unnamed": unnamed, "landmarks": landmarks, "headings": headings, "skips": skips,
            "mains": sum(1 for r, _ in landmarks if r == "main")}


async def describe(page, backend_ids: list[str]) -> list[str]:
    """An unnamed node as markup a person can find."""
    out = []
    for b in backend_ids:
        nid = int(b.split("#")[1])
        try:
            obj = (await page.cdp("DOM.resolveNode", {"backendNodeId": nid}))["object"]
            got = await page.cdp("Runtime.callFunctionOn", {"objectId": obj["objectId"], "returnByValue": True,
                                                             "functionDeclaration": "function () { return this.outerHTML.slice(0, 140); }"})
            out.append(b.split("#")[0] + " " + got["result"]["value"])
        except Exception as e:  # noqa: BLE001  a node gone between the tree and the ask
            out.append(f"{b} ({e})")
    return out


async def key(page, name: str, shift: bool = False) -> None:
    codes = {"Tab": 9, "Escape": 27, "Enter": 13}
    text = {"Enter": "\r"}.get(name)  # a key that types is a keyDown with its text: that is what activates a button
    for kind in ("keyDown" if text else "rawKeyDown", "keyUp"):
        await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": name, "code": name, "windowsVirtualKeyCode": codes[name],
                                                  "modifiers": 8 if shift else 0, **({"text": text} if text and kind == "keyDown" else {})})
    await asyncio.sleep(0.05)


async def tab_walk(page, limit: int = 160) -> dict:
    """Tab from the top of the page until focus comes back round (or `limit`): the order, the stops a person cannot
    see, the ones with no visible ring, positive tabindex, and a loop that never comes back to the start (a trap)."""
    await page.eval("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); true")
    stops, ids = [], []
    for _ in range(limit):
        await key(page, "Tab")
        await asyncio.sleep(0.03)
        got = await page.eval(RING)
        ident = await page.eval("(() => { const e = document.activeElement; if (!e || e === document.body) return 'body';"
                                " if (!e.__k) e.__k = String(Math.random()); return e.__k; })()")
        if ident in ids:
            first = ids.index(ident)
            return {"stops": stops, "loop_from": first, "trap": first > 0 and "body" not in ids[first:]}
        ids.append(ident)
        if got:
            stops.append(got)
    return {"stops": stops, "loop_from": None, "trap": True}


# Live regions: what each says over a few seconds. A timer or a list that re-announces itself every tick is noise.
LIVE_WATCH = r"""(() => { window.__said = [];
  // the nearest element that says how its changes are told: aria-live="off" inside a live region silences that part
  const owner = n => { for (let x = n.nodeType === 1 ? n : n.parentElement; x; x = x.parentElement) {
    if (x.hasAttribute('aria-live')) return x.getAttribute('aria-live') === 'off' ? null : x;
    if (x.matches('[role=status], [role=alert], [role=log]')) return x; } return null; };
  new MutationObserver(ms => { const hit = new Set(); for (const m of ms) { const o = owner(m.target); if (o) hit.add(o); }
    for (const o of hit) window.__said.push([(o.id || o.className || o.tagName), (o.textContent || '').trim().slice(0, 40), performance.now()]); })
    .observe(document.body, {subtree: true, childList: true, characterData: true});
  return true; })()"""

# Right-to-left text: each element whose own text holds Hebrew or Arabic letters runs right to left, or sits in an
# isolate (dir=auto, <bdi>, unicode-bidi isolate/plaintext) that lets it; and none is cut.
RTL = r"""(() => { const out = [], R = /[֐-׿؀-ۿ]/;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const e = t.parentElement; if (!e || seen.has(e) || !R.test(t.textContent)) continue; seen.add(e);
    const r = e.getBoundingClientRect(); if (!r.width || getComputedStyle(e).visibility !== 'visible' || e.closest('[hidden], .sr')) continue;  // .sr: said, not seen
    let ok = false;
    for (let x = e; x && x !== document.body; x = x.parentElement) {
      const cs = getComputedStyle(x);
      // isolated AND free to run right to left: dir=auto (or <bdi>, or plaintext) picks the direction from the text itself;
      // an isolate with the page's ltr (the agent's reply) put a Hebrew line's final "." at its left end
      if (x.tagName === 'BDI' || x.getAttribute('dir') === 'auto' || /plaintext/.test(cs.unicodeBidi)
          || (cs.direction === 'rtl' && /isolate/.test(cs.unicodeBidi))) { ok = true; break; }
      if (x.tagName === 'INPUT' || x.tagName === 'TEXTAREA') { ok = x.getAttribute('dir') === 'auto'; break; }
    }
    const cut = e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).textOverflow !== 'ellipsis' && getComputedStyle(e).overflowX !== 'visible';
    if (!ok || cut) out.push({where: (e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + (typeof e.className === 'string' ? e.className.split(' ')[0] : ''))
                              + (!e.id && e.closest('[id]') ? ' in #' + e.closest('[id]').id : ''), text: t.textContent.trim().slice(0, 30), isolated: ok, cut});
  }
  return out; })()"""


# Every visible control that opens a sheet or panel, as a keyboard reaches it: Enter opens it, Tab stays inside, Escape
# closes it and gives the focus back to the control.
OPENERS = r"""(() => { let k = 0;
  return [...document.querySelectorAll('button, [role=button]')].filter(b => {
    const r = b.getBoundingClientRect(), on = (b.getAttribute('onclick') || '') + ' ' + (b.id || '');
    return r.width && r.height && getComputedStyle(b).visibility === 'visible' && !b.disabled && !b.closest('.sheetbg.open')
      && /open[A-Z]\w*\(|toggleSessions\(true|morebtn|^\S*\bmore\b/.test(on); })
    .map(b => { b.dataset.opener = String(++k); return [k, (b.id || b.className) + ' "' + (b.getAttribute('aria-label') || b.textContent).trim().slice(0, 24) + '"']; }); })()"""
OPEN_BOX = "(() => { const b = trapBox() || (document.body.classList.contains('sheet') ? document.getElementById('side') : null); return b ? (b.id || 'box') : ''; })()"


async def sheets(page) -> list[dict]:
    out = []
    for k, label in await page.eval(OPENERS):
        await page.eval(f"document.querySelector('[data-opener=\"{k}\"]').focus(); true")
        await key(page, "Enter")
        await asyncio.sleep(0.6)
        box = await page.eval(OPEN_BOX)
        if not box:
            continue  # it opened no sheet here (a menu item, or nothing to show)
        focus_in = await page.eval(f"(() => {{ const b = document.getElementById('{box}'), a = document.activeElement; return !!b && (b.contains(a) || a === b); }})()")
        escaped = []
        for _ in range(25):
            await key(page, "Tab")
            inside = await page.eval(f"(() => {{ const b = document.getElementById('{box}'); const a = document.activeElement;"
                                     " return !!b && (b.contains(a) || a === b); })()")
            if not inside:
                escaped.append(await page.eval("(a => (a.id || a.className || a.tagName) + '')(document.activeElement)"))
                break
        await key(page, "Escape")
        await asyncio.sleep(0.5)
        still = await page.eval(OPEN_BOX)
        back = await page.eval(f"document.activeElement === document.querySelector('[data-opener=\"{k}\"]')")
        out.append({"opener": label, "box": box, "focus_in": focus_in, "escaped": escaped, "closed": not still, "focus_back": back})
        if still:  # leave it closed for the next opener
            await page.eval("(() => { const id = openSheetId(); if (id) closeSheet(id); toggleSessions(false); closeCtx && closeCtx(); return true; })()")
            await asyncio.sleep(0.3)
    return out


# Pointe's English sentence carrying a Hebrew or Arabic name: dir=auto on the whole line takes rtl from the name, and
# the English runs right to left, its full stop at the far left (".finished "חיובים""). The sentence stays ltr and the
# name alone is the isolate (<bdi>). Flags each element laid out rtl whose words are mostly Latin.
MIXED = r"""(() => { const out = [], R = /[֐-׿؀-ۿ]/g, L = /[A-Za-z]/g;
  for (const e of document.querySelectorAll('body *')) {
    if (['SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'OPTION'].includes(e.tagName)) continue;
    const all = e.textContent || '', r = (all.match(R) || []).length, l = (all.match(L) || []).length;
    if (!r || l <= r * 1.2 || !e.getClientRects().length || getComputedStyle(e).visibility !== 'visible' || e.closest('.sr')) continue;
    if (!e.matches(':dir(rtl)') || (e.parentElement && e.parentElement.matches(':dir(rtl)') && !e.hasAttribute('dir'))) continue;
    out.push((e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + (typeof e.className === 'string' ? e.className.split(' ')[0] : ''))
             + (!e.id && e.closest('[id]') ? ' in #' + e.closest('[id]').id : '') + ' :: ' + all.trim().slice(0, 60));
  }
  return out; })()"""

# Buttons a screen reader lists by name: two that say only "Done" cannot be told apart (the inbox's say whose).
REPEATED = r"""(scope => { const c = {};
  for (const b of document.querySelectorAll(scope + ' button')) { if (!b.getClientRects().length) continue;
    const n = (b.getAttribute('aria-label') || b.textContent).trim(); c[n] = (c[n] || 0) + 1; }
  return Object.entries(c).filter(([, k]) => k > 1).map(([n, k]) => `${n} x${k}`); })"""
