"""The fake OpenClaw gateway (tests/agent_fakes.py) and device tokens, as OpenClaw 2026.9.1 issues and checks them
(docs/gateway/protocol.md "Auth", docs/cli/devices.md; src/gateway/server/ws-connection/auth-context.ts and
src/infra/device-pairing-tokens.ts): an approved device gets `hello-ok.auth.deviceToken` and connects with it alone
later; a rotated, revoked or removed one is refused; a changed shared token leaves paired devices working."""

import asyncio
import sys
from pathlib import Path

import aiohttp

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_fakes import TOKEN, FakeOpenClaw, serve  # noqa: E402
from pointe.harnesses.openclaw import CLIENT, SCOPES  # noqa: E402
from pointe.harnesses.openclaw_device import Identity, new_key  # noqa: E402


async def _connect(url: str, identity: Identity | None, auth: dict, scopes=SCOPES) -> dict:
    """One handshake; the connect's answer."""
    async with aiohttp.ClientSession() as http:
        async with http.ws_connect(url.replace("http", "ws", 1)) as ws:
            challenge = (await ws.receive_json())["payload"]
            params = {"minProtocol": 4, "maxProtocol": 4, "client": dict(CLIENT), "role": "operator",
                      "scopes": list(scopes), "auth": auth}
            if identity is not None:
                params["device"] = identity.block(client=CLIENT, role="operator", scopes=list(scopes),
                                                  token=auth.get("token"), nonce=challenge["nonce"],
                                                  signed_at=challenge["ts"])
            await ws.send_json({"type": "req", "id": "c1", "method": "connect", "params": params})
            return await ws.receive_json()


def _code(frame: dict) -> str:
    return ((frame.get("error") or {}).get("details") or {}).get("code", "")


def _with(device_token: str) -> dict:
    """The device token alone, as OpenClaw's reference client sends a stored one: auth.token and auth.deviceToken."""
    return {"token": device_token, "deviceToken": device_token}


async def _paired(fake: FakeOpenClaw, url: str, me: Identity) -> tuple[str, str]:
    """Pair `me` (connect, approve, connect again): (its device token, the request approved)."""
    asked = await _connect(url, me, {"token": TOKEN})
    assert _code(asked) == "PAIRING_REQUIRED"
    request = asked["error"]["details"]["requestId"]
    fake.approve(request)
    hello = await _connect(url, me, {"token": TOKEN})
    assert hello["ok"], hello
    return hello["payload"]["auth"]["deviceToken"], request


def _run(scenario, remote: bool = True):
    fake = FakeOpenClaw(remote=remote)

    async def main():
        runner, url = await serve(fake.app())
        try:
            await scenario(fake, url)
        finally:
            await runner.cleanup()

    asyncio.run(main())


def test_an_approved_device_gets_a_device_token_and_connects_with_it_alone():
    async def scenario(fake, url):
        me = Identity(new_key())
        token, _ = await _paired(fake, url, me)
        auth = (await _connect(url, me, {"token": TOKEN}))["payload"]["auth"]
        assert (auth["deviceToken"], auth["role"], auth["scopes"]) == (token, "operator", SCOPES), "the same one again"
        assert token != TOKEN
        hello = await _connect(url, me, _with(token))
        assert hello["ok"] and hello["payload"]["auth"]["scopes"] == SCOPES, hello
        assert TOKEN not in str(fake.connects[-1]), "no shared token on that connect"

    _run(scenario)


def test_the_device_token_is_bound_to_its_device():
    async def scenario(fake, url):
        token, _ = await _paired(fake, url, Identity(new_key()))
        assert _code(await _connect(url, Identity(new_key()), _with(token))) == "AUTH_DEVICE_TOKEN_MISMATCH"
        assert _code(await _connect(url, None, _with(token))) == "AUTH_TOKEN_MISMATCH", "no device: only the shared check"

    _run(scenario)


def test_a_rotated_or_revoked_device_token_is_refused():
    async def scenario(fake, url):
        me = Identity(new_key())
        old, _ = await _paired(fake, url, me)
        new = fake.rotate(me.device_id)
        assert new != old
        assert _code(await _connect(url, me, _with(old))) == "AUTH_DEVICE_TOKEN_MISMATCH"
        # Only in auth.token, the gateway reads it as a shared token that failed: AUTH_TOKEN_MISMATCH.
        assert _code(await _connect(url, me, {"token": old})) == "AUTH_TOKEN_MISMATCH"
        assert (await _connect(url, me, _with(new)))["ok"]
        fake.revoke(me.device_id)
        assert _code(await _connect(url, me, _with(new))) == "AUTH_DEVICE_TOKEN_MISMATCH"
        hello = await _connect(url, me, {"token": TOKEN})
        assert hello["ok"] and hello["payload"]["auth"]["deviceToken"] not in (old, new), "still paired: a new one"

    _run(scenario)


def test_a_removed_device_is_refused_then_asked_to_pair_again():
    async def scenario(fake, url):
        me = Identity(new_key())
        token, first = await _paired(fake, url, me)
        fake.remove(me.device_id)
        assert _code(await _connect(url, me, _with(token))) == "AUTH_DEVICE_TOKEN_MISMATCH"
        again = await _connect(url, me, {"token": TOKEN})
        assert _code(again) == "PAIRING_REQUIRED"
        assert again["error"]["details"]["requestId"] != first, "a new request"

    _run(scenario)


def test_fewer_scopes_than_asked_is_a_scope_mismatch_not_a_bad_token():
    async def scenario(fake, url):
        me = Identity(new_key())
        token, _ = await _paired(fake, url, me)
        narrow = fake.rotate(me.device_id, scopes=["operator.read", "operator.write"])
        assert _code(await _connect(url, me, _with(narrow))) == "AUTH_SCOPE_MISMATCH"
        assert (await _connect(url, me, _with(narrow), scopes=["operator.read", "operator.write"]))["ok"]
        assert token != narrow

    _run(scenario)


def test_a_changed_shared_token_leaves_paired_devices_working():
    async def scenario(fake, url):
        me, other = Identity(new_key()), Identity(new_key())
        token, _ = await _paired(fake, url, me)
        fake.change_token("a-new-made-up-token")
        assert (await _connect(url, me, _with(token)))["ok"], "a backend client's device token has no shared issuer"
        assert _code(await _connect(url, other, {"token": TOKEN})) == "AUTH_TOKEN_MISMATCH"
        assert _code(await _connect(url, me, {"token": TOKEN})) == "AUTH_TOKEN_MISMATCH"
        assert _code(await _connect(url, other, {"token": "a-new-made-up-token"})) == "PAIRING_REQUIRED"

    _run(scenario)


def test_on_its_own_loopback_the_gateway_issues_no_device_token():
    async def scenario(fake, url):
        me = Identity(new_key())
        hello = await _connect(url, me, {"token": TOKEN})
        assert hello["ok"] and "deviceToken" not in hello["payload"]["auth"], hello
        assert fake.paired == {} and fake.pending == {}, "no pairing record"
        fake.change_token("a-new-made-up-token")
        assert _code(await _connect(url, me, {"token": TOKEN})) == "AUTH_TOKEN_MISMATCH"

    _run(scenario, remote=False)
