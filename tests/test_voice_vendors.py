"""Cartesia and Deepgram as voices (pointe/vendors.py, pointe/voice_matrix.py): a key and Pipecat's own service, no new
dependency. Neither is in any role's order: a person chooses one in Settings, Voices. Offline: nothing is called.

uv run --locked pytest -q tests/test_voice_vendors.py
"""

import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]

import keys  # noqa: E402
import vendors  # noqa: E402
import voice_matrix as vm  # noqa: E402


@pytest.fixture(autouse=True)
def _synthetic_keys(monkeypatch):
    monkeypatch.setenv("CARTESIA_API_KEY", "synthetic-cartesia")
    monkeypatch.setenv("DEEPGRAM_API_KEY", "synthetic-deepgram")


def test_every_mouth_pointe_can_speak_with_has_a_key_and_a_builder():
    built = {m.vendor for m in vm.MOUTHS if m.built and not m.local}
    assert built <= set(vendors.KEYS), "a vendor in the table that no key can be saved for"
    assert not {m.vendor for m in vm.MOUTHS if not m.built} & set(vendors.KEYS), "a key for a vendor Pointe cannot speak with"


def test_neither_is_picked_unless_chosen(monkeypatch):
    for order in vendors.ROLE_ORDERS.values():
        assert not {"cartesia", "deepgram"} & {c.split(":")[0] for c in order}
    assert vendors.filled({"cartesia", "deepgram"}) == dict.fromkeys(vendors.ROLE_ORDERS)  # they fill no role alone
    status = vendors.key_status({"gemini"})
    assert status["keys"]["cartesia"] == status["keys"]["deepgram"] == "optional"
    monkeypatch.setenv("CLAUDE_VOICE_MOUTH", "deepgram:aura-2")
    assert vendors.pick("CLAUDE_VOICE_MOUTH", vendors.MOUTH_ORDER) == "deepgram:aura-2"


def test_deepgram_speaks_with_its_first_featured_voice_and_takes_a_speed():
    mouth = vendors.build_mouth("deepgram:aura-2", 24000, None)
    assert mouth._settings.voice == "aura-2-thalia-en" and mouth._settings.speed is None
    mouth = vendors.build_mouth("deepgram:aura-2:aura-2-apollo-en", 24000, None, speed=1.2)
    assert mouth._settings.voice == "aura-2-apollo-en" and mouth._settings.speed == 1.2
    assert vendors.speed_delta(mouth, 0.8).speed == 0.8


def test_cartesia_needs_a_voice_and_says_where_to_choose_one():
    with pytest.raises(SystemExit, match="Cartesia needs a voice. Choose one in Settings, Voices"):
        vendors.build_mouth("cartesia:sonic-3.6", 24000, None)
    mouth = vendors.build_mouth("cartesia:sonic-3.6:synthetic-voice-id", 24000, None, speed=1.1)
    assert (mouth._settings.model, mouth._settings.voice) == ("sonic-3.6", "synthetic-voice-id")
    assert mouth._settings.generation_config.speed == 1.1


def test_their_keys_are_not_read_when_the_voice_stays_on_the_mac(monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_VOICE_LOCAL", "1")
    assert vendors.key("cartesia") is None and vendors.key("deepgram") is None


@pytest.mark.parametrize("vendor, host, header", [("cartesia", "api.cartesia.ai", "X-api-key"),
                                                  ("deepgram", "api.deepgram.com", "Authorization")])
def test_the_key_check_asks_the_vendor_once_and_reads_a_refusal(vendor, host, header, monkeypatch):
    asked = []

    class Opener:
        def __init__(self, code):
            self.code = code

        def open(self, request, timeout=None):
            asked.append(request)
            if self.code != 200:
                raise urllib.error.HTTPError(request.full_url, self.code, "no", {}, None)
            return type("R", (), {"close": lambda self: None})()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Opener(200))
    assert keys.check(vendor) == (True, f"The {vendor} key works.")
    assert len(asked) == 1 and host in asked[0].full_url and f"synthetic-{vendor}" in asked[0].get_header(header)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Opener(401))
    ok, said = keys.check(vendor)
    assert ok is False and f"synthetic-{vendor}" not in said and f"pointe key {vendor}" in said


def test_the_key_command_knows_where_each_key_is_made():
    for vendor in vendors.KEYS:
        assert keys.WHERE[vendor].startswith("https://") and keys.LABEL[vendor] and keys.CREATE[vendor]
