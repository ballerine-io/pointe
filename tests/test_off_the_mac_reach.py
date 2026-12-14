"""What a caller on the phone listener (TLS: the phone's key, or a browser paired over the private network) cannot do to
the Mac: hold its push to talk, open its microphone on its own call, or learn the version without a secret.
Offline: the daemon's HTTP app, no listener bound."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]

HOST = "studio.example.internal"
SKEW = {"x-pointe-client": "cli/99.0 api=99"}


@pytest.fixture
def w(tmp_path, monkeypatch):
    from pointe import daemon
    from fastapi.testclient import TestClient
    from pointe.remote import COOKIE, TLS_PORT

    monkeypatch.setattr(daemon, "_run_on_the_mac", lambda *c: None)
    (tmp_path / "cert.pem").write_text("x"), (tmp_path / "key.pem").write_text("x")
    for name, value in (("host", HOST), ("token", "pair-secret"), ("cert", tmp_path / "cert.pem"), ("key", tmp_path / "key.pem")):
        monkeypatch.setattr(daemon.REMOTE, name, value)
    monkeypatch.setattr(daemon.REMOTE, "_fresh_token", lambda: None)
    monkeypatch.setattr(daemon, "state", daemon.State())
    phone_key = daemon.PHONES.mint("test phone", "test-device", "10.0.0.9")
    tls = f"https://{HOST}:{TLS_PORT}"
    client = lambda base, **kw: TestClient(daemon.app, base_url=base, follow_redirects=False, **kw)  # noqa: E731
    ns = SimpleNamespace(
        d=daemon, tls=tls, TLS_PORT=TLS_PORT, client=client,
        # The Mac's own page, by its cookie: LocalAuth keeps the token of the worker's first request, which an earlier
        # test may have set (test_orchestrator sets "secret"), so daemon.TOKEN here is not always the one it takes.
        mac=client("http://127.0.0.1:7860", cookies={"pointe_local": daemon.PAGE_KEY}), mac_auth={},
        phone=client(tls), phone_auth={"authorization": f"Bearer {phone_key}"},
        browser=client(tls, cookies={COOKIE: "pair-secret"}), own={"origin": tls})
    before = daemon.PREFS.get("microphone")
    yield ns
    daemon.PREFS.update({"microphone": before})
    daemon.PHONES.unpair_all()


def _mac_call(w, monkeypatch, from_elsewhere=False):
    """A call up, the Mac's own (its page or app) unless `from_elsewhere`; the press is recorded."""
    pressed, told = [], []

    async def remote(want):
        pressed.append(want)
        return want

    async def send_text(text):
        told.append(json.loads(text))

    w.d.state.conn = SimpleNamespace(ptt=SimpleNamespace(remote=remote))
    w.d.state.call_socket = SimpleNamespace(send_text=send_text)
    w.d.state.call_from_elsewhere = from_elsewhere
    return pressed, told


# ---------- S5: the Mac's press ----------

def test_a_paired_browser_over_tls_cannot_hold_the_macs_push_to_talk(w, monkeypatch):
    w.d.PREFS.update({"microphone": "ptt"})
    pressed, told = _mac_call(w, monkeypatch)
    r = w.browser.post("/voice/talk", json={"action": "on"}, headers=w.own)
    assert r.status_code == 403 and pressed == [] and told == []
    assert w.phone.post("/voice/talk", json={"action": "on"}, headers=w.phone_auth).status_code == 403
    r = w.mac.post("/voice/talk", json={"action": "on"}, headers=w.mac_auth)  # `pointe talk` on the Mac itself
    assert r.status_code == 200 and pressed == [True]


# ---------- S5: the microphone setting ----------

@pytest.mark.parametrize("who", ["phone", "browser"])
@pytest.mark.parametrize("mode", ["always", "addressed"])
def test_off_the_mac_the_microphone_cannot_be_opened_on_the_macs_own_call(w, monkeypatch, who, mode):
    from pointe import addressed

    mode = addressed.MODE if mode == "addressed" else mode
    w.d.PREFS.update({"microphone": "ptt"})
    _mac_call(w, monkeypatch)
    post = (lambda b: w.phone.post("/voice/prefs", json=b, headers=w.phone_auth)) if who == "phone" else \
        (lambda b: w.browser.post("/voice/prefs", json=b, headers=w.own))
    r = post({"microphone": mode})
    assert r.status_code == 403 and w.d.PREFS.get("microphone") == "ptt", r.text
    assert "on the Mac" in r.json()["detail"]


@pytest.mark.parametrize("who", ["phone", "browser"])
def test_off_the_mac_the_microphone_is_still_set_for_its_own_call_with_no_call_and_toward_push_to_talk(w, monkeypatch, who):
    post = (lambda b: w.phone.post("/voice/prefs", json=b, headers=w.phone_auth)) if who == "phone" else \
        (lambda b: w.browser.post("/voice/prefs", json=b, headers=w.own))
    w.d.PREFS.update({"microphone": "ptt"})
    assert post({"microphone": "always"}).status_code == 200 and w.d.PREFS.get("microphone") == "always"  # no call up
    _mac_call(w, monkeypatch)
    assert post({"microphone": "ptt"}).status_code == 200 and w.d.PREFS.get("microphone") == "ptt"  # closing is fine
    _mac_call(w, monkeypatch, from_elsewhere=True)  # the call is the phone's (or that page's) own
    assert post({"microphone": "always"}).status_code == 200 and w.d.PREFS.get("microphone") == "always"


def test_on_the_mac_the_microphone_is_set_as_before(w, monkeypatch):
    w.d.PREFS.update({"microphone": "ptt"})
    _mac_call(w, monkeypatch)
    assert w.mac.post("/voice/prefs", json={"microphone": "always"}, headers=w.mac_auth).status_code == 200
    assert w.d.PREFS.get("microphone") == "always"


# ---------- S6: the version ----------

@pytest.mark.parametrize("host", [HOST, "localhost", "127.0.0.1"])
def test_the_tls_listener_tells_a_caller_without_a_secret_no_version(w, host):
    """ClientSkew looked at the Host header, not the listener: `Host: localhost` on 7443 got the 426 and the version."""
    r = w.client(f"https://{host}:{w.TLS_PORT}").get("/voice/status", headers=SKEW)
    assert r.status_code != 426 and w.d.VERSION not in r.text, (host, r.status_code, r.text[:200])


def test_a_paired_phone_is_answered_as_before(w):
    """The phone app learns the Mac's version from the status it is allowed to read, never from this sentence."""
    assert w.phone.get("/voice/status", headers={**SKEW, **w.phone_auth}).status_code == 200


def test_a_caller_on_this_mac_still_hears_it(w):
    r = w.mac.get("/voice/status", headers=SKEW)
    assert r.status_code == 426 and w.d.VERSION in r.json()["error"]


# ---------- the voice model's context stays on the Mac (iphone-app.md, "What stays on the Mac") ----------

def test_the_voice_models_context_is_read_on_the_mac_only(w):
    assert w.browser.get("/voice/context", headers=w.own).status_code == 403
    assert w.phone.get("/voice/context", headers=w.phone_auth).status_code == 403
    assert w.mac.get("/voice/context", headers=w.mac_auth).status_code == 200


def test_the_page_over_the_private_network_says_the_context_is_on_the_mac_only():
    """The page's "What the voice holds" gets 403 off the Mac: it says where to look, and is not left half drawn."""
    import asyncio
    import os

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from aiohttp import web
    from page_rig import CHROME, Browser, StubMac, fixture

    if not os.path.exists(CHROME):
        pytest.skip("headless Chrome is not installed here")

    async def refused(request):
        return web.json_response({"detail": "What the voice holds is shown on the Mac only."}, status=403)

    async def run():
        stub = StubMac()
        stub._context = refused
        await stub.start()
        stub.status = fixture(sessions=1, connected=True)
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                return await page.eval("(async () => { await __fresh(); await loadCtx(); return "
                                       "[$('ctx-total').textContent, $('ctx-rows').children.length]; })()")
        finally:
            await stub.stop()

    total, rows = asyncio.run(run())
    assert total.startswith("Shown on the Mac only") and rows == 0


# ---------- the log never carries the phone listener's secrets ----------

def test_the_log_masks_the_pairing_secret_and_the_home_screen_key(w):
    """daemon._mask_keys covered the vendor keys, the page key and the token, not the TLS listener's pairing secret
    (its cookie) or the Home Screen app's key derived from it, which the 303 to /voice?k= carries."""
    for secret in (w.d.REMOTE.token, w.d.REMOTE.app_key, w.d.PAGE_KEY, w.d.TOKEN):
        # a loguru record: a line logged without an exception carries "exception": None
        record = {"message": f"GET /voice?k={secret} 303 cookie={secret}", "exception": None}
        w.d._mask_keys(record)
        assert secret not in record["message"] and "[key]" in record["message"], secret
