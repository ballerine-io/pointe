"""The page's half of "the truth about the link" (ui_phone_link.html): Settings → Phone asks where the phone will be used
before the code and picks the route and steps for that answer; the Mac's check of a route leads with the link's state in
the words every surface uses (phone_check.STATES); a page opened on the phone that loses its Mac says why. Headless Chrome
against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed (CI on Linux).

uv run --locked pytest -q tests/test_phone_link_page.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone_check  # noqa: E402
from page_rig import CHROME, ROOT, Browser, StubMac, fixture  # noqa: E402

PARTIAL = (ROOT / "pointe" / "ui_phone_link.html").read_text()
needs_chrome = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

TS = {"kind": "tailscale", "host": "mac.tail1234.ts.net", "listen": "100.101.102.103", "label": "Tailscale", "usable": True,
      "problem": None, "words": "Tailscale (mac.tail1234.ts.net): works wherever this Mac and the phone have internet.",
      "current": False, "new_certificate": False, "recommended": True}
WIFI = {"kind": "wifi", "host": "192.168.1.20", "listen": "192.168.1.20", "label": "Same Wi-Fi", "usable": True, "problem": None,
        "words": "Same Wi-Fi (192.168.1.20): only while the phone is on this Wi-Fi.", "current": False,
        "new_certificate": False, "recommended": False}
NO_TS = {**TS, "host": "", "listen": "", "usable": False, "problem": "Tailscale is not running on this Mac.", "recommended": False}


async def _run(script):
    stub = await StubMac().start()
    stub.status = fixture(sessions=1)
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await asyncio.sleep(0.6)
            return await page.eval(script)
    finally:
        await stub.stop()


def _choose(routes: list[dict], answer: str) -> str:
    return f"""(() => {{
        showRoutes({{current: null, routes: {json.dumps(routes)}, advice: null}});
        document.querySelector('#ph-where [data-where="{answer}"]').click();
        return {{pick: phonePick && phonePick.kind, beside: phoneBesideAsk(), how: document.getElementById('ph-where-how').textContent,
                 asked: document.getElementById('ph-where').textContent,
                 pressed: [...document.querySelectorAll('#ph-where [data-where]')].map(b => b.getAttribute('aria-pressed'))}};
    }})()"""


@needs_chrome
def test_the_question_comes_before_the_code_and_each_answer_picks_its_route_and_steps():
    home = asyncio.run(_run(_choose([TS, WIFI], "wifi")))
    assert "Where will you use your phone?" in home["asked"] and home["pick"] == "wifi", home
    assert home["pressed"] == ["true", "false", "false"]
    assert home["beside"] == {}, "the answer is the consent: on this Wi-Fi only, no Tailscale listener"
    assert "at home" in home["asked"] and "Tailscale on both" in home["asked"], "the page says why the answer matters"
    anywhere = asyncio.run(_run(_choose([TS, WIFI], "anywhere")))
    assert anywhere["pick"] == "wifi" and anywhere["beside"] == {"beside": "tailscale"}, anywhere
    assert "Tailscale app on your iPhone" in anywhere["how"], anywhere
    no_wifi = asyncio.run(_run(_choose([TS, {**WIFI, "usable": False}], "anywhere")))
    assert no_wifi["pick"] == "tailscale" and no_wifi["beside"] == {}, no_wifi
    no_ts = asyncio.run(_run(_choose([NO_TS, WIFI], "anywhere")))
    assert no_ts["pick"] is None or no_ts["pick"] != "tailscale", no_ts
    assert "your own VPN" in no_ts["how"] and "tailscale.com/download" in no_ts["how"], no_ts
    vpn = asyncio.run(_run(_choose([TS, WIFI], "vpn")))
    assert "beside another VPN" in vpn["how"] and "Twingate" in vpn["how"], vpn


@needs_chrome
def test_the_macs_check_of_a_route_leads_with_the_links_state():
    got = asyncio.run(_run("""(() => {
        showRouteCheck({ok: false, kind: 'tailscale', host: 'mac.tail1234.ts.net', said: 'mac.tail1234.ts.net does not reach this Mac.',
                        fix: 'Is Tailscale connected on both?', help: 'https://github.com/ballerine-io/pointe/blob/main/docs/phone/tailscale.md',
                        state: 'wrong_network', state_label: 'Wrong network'});
        return document.getElementById('ph-route-check').textContent;
    })()"""))
    assert got.startswith("Wrong network") and "does not reach this Mac" in got, got


@needs_chrome
@needs_chrome
def test_the_page_says_when_tailscale_was_not_added_and_why():
    got = asyncio.run(_run("""(() => {
        phoneBesideSaid({added: null, note: 'Tailscale is not added: the certificate does not name it.'});
        const a = document.getElementById('ph-beside').textContent;
        phoneBesideSaid({added: 'mac.tail1234.ts.net', note: null});
        const b = document.getElementById('ph-beside').textContent;
        phoneBesideSaid({added: 'mac.tail1234.ts.net', note: 'iPhone app 0.12.6 and earlier check the name.'});
        const c = document.getElementById('ph-beside').textContent;
        phoneBesideSaid(null);
        return [a, b, document.getElementById('ph-beside').hidden, c];
    })()"""))
    assert got[0].startswith("Tailscale is not added") and "mac.tail1234.ts.net" in got[1] and got[2] is True, got
    assert "mac.tail1234.ts.net" in got[3] and got[3].endswith("iPhone app 0.12.6 and earlier check the name."), got


def test_a_page_on_the_phone_that_loses_its_mac_says_why_and_what_to_do():
    assert asyncio.run(_run("phoneLinkWhy()")) == ("Your Mac may be asleep (a closed lid sleeps it), or this phone is on another "
                                                   "network. Wake the Mac; away from its Wi-Fi, Tailscale must be on.")


def test_the_page_includes_the_partial_where_the_daemon_and_the_rig_do():
    page = (ROOT / "pointe" / "ui.html").read_text()
    assert "{{PHONE_LINK}}" in page
    for served_by in ("pointe/daemon.py", "tests/page_rig.py"):
        assert '"{{PHONE_LINK}}"' in (ROOT / served_by).read_text() and "ui_phone_link.html" in (ROOT / served_by).read_text()
    assert "onclick=" not in PARTIAL, "handlers attach in script: the page's CSP hashes inline handlers in ui.html only"
    assert "—" not in PARTIAL


def test_the_page_names_tailscale_as_the_wifi_hint_does():
    assert "Tailscale on both" in PARTIAL and "Tailscale on both" in phone_check.HINTS["wifi"]


def test_the_mac_app_says_the_pages_where_line():
    """The Mac app's Phone sheet has no "Where will you use your phone?" step: it says the same line the page shows."""
    import re
    sheet = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "PhoneSheet.swift").read_text()
    mac = re.search(r'static let whereLine = "([^"]*)"', sheet).group(1)
    page = re.search(r"why: '([^']*)'", PARTIAL).group(1)
    assert mac == page and "Tailscale" in mac
    assert "PhoneCopy.whereLine" in sheet, "and shows it"
