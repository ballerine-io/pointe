"""The daemon's routes for voices (pointe/voice_routes.py) and the call's own wiring. Offline: the vendor is a fake.

uv run --locked pytest -q tests/test_voice_routes.py
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]

from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

JESSICA, BRIAN = "cgSgspJ2msm6clMCkdW9", "nPczCjzI2devNBz1zQrb"


@pytest.fixture
def c(d, monkeypatch, tmp_path):  # noqa: F811
    """The daemon with an ElevenLabs mouth, its key, two agents and a fake vendor that counts what it is asked."""
    for env in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "SONIOX_API_KEY", "CARTESIA_API_KEY", "DEEPGRAM_API_KEY",
                "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic-elevenlabs")
    monkeypatch.setattr(d.vendors, "_stored", lambda vendor, keep=True: __import__("os").environ.get(d.vendors.KEYS[vendor][0]))
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="gemini:b", reader="gemini:r", checker="gemini:c", ears="soniox",
                                                     mouth="elevenlabs:eleven_v4_turbo"))
    monkeypatch.setattr(d.voices, "AGENTS", lambda: ["mika", "luke"])
    monkeypatch.setattr(d.voices, "STATE_DIR", tmp_path)
    monkeypatch.setattr(d.voices, "_library", {})
    made = []

    async def synth(choice, text, speed):
        made.append((choice, text, speed))
        return b"\1\0" * 2400
    monkeypatch.setattr(d.voices, "SYNTH", synth)
    yield SimpleNamespace(d=d, client=client_for(d), made=made)


def test_the_screen_reads_one_answer(c):
    got = c.client.get("/voice/voices").json()
    assert got["vendor"] == "elevenlabs" and got["pointe"]["en"]["name"] == "Eric"
    assert {f["id"]: f["state"] for f in got["features"]}["hebrew"] == "ok"
    assert [a["name"] for a in got["agents"]] == ["mika", "luke"] and got["alike"] == []
    assert len([x for x in got["voices"] if x["cast"]]) == 12


def test_choosing_a_voice_for_pointe_in_hebrew_and_for_an_agent(c):
    got = c.client.post("/voice/voices", json={"who": "pointe", "language": "he", "voice": JESSICA}).json()
    assert got["pointe"]["he"]["name"] == "Jessica" and got["pointe"]["en"]["name"] == "Eric"
    got = c.client.post("/voice/voices", json={"who": "mika", "voice": BRIAN}).json()
    assert got["agents"][0]["voice"]["name"] == "Brian"
    assert c.d.voices.voice_for("mika").voice == BRIAN and c.d.voices.voice_for(None, "he").voice == JESSICA
    assert c.client.post("/voice/voices", json={"who": "nobody", "voice": BRIAN}).status_code == 404
    assert c.client.post("/voice/voices", json={"who": "mika", "voice": "not a voice"}).status_code == 400
    assert c.client.post("/voice/voices", json={"who": "pointe", "language": "fr", "voice": BRIAN}).status_code == 400


def test_two_agents_given_one_voice_are_named_and_pick_for_me_parts_them(c):
    c.client.post("/voice/voices", json={"who": "mika", "voice": BRIAN})
    got = c.client.post("/voice/voices", json={"who": "luke", "voice": BRIAN}).json()
    assert [p["line"] for p in got["alike"]] == ["mika and luke sound alike. In one call you may not tell them apart."]
    got = c.client.post("/voice/voices", json={"pick_for": "luke"}).json()
    assert got["alike"] == [] and got["agents"][1]["voice"]["id"] != BRIAN


def test_a_favourite_is_kept_and_taken_back(c):
    assert c.client.post("/voice/voices", json={"favourite": JESSICA}).json()["favourites"] == [JESSICA]
    got = c.client.post("/voice/voices", json={"favourite": JESSICA, "on": False}).json()
    assert got["favourites"] == [] and not next(x for x in got["voices"] if x["id"] == JESSICA)["favourite"]


def test_a_preview_is_the_sample_line_in_that_voice_kept_after_the_first(c):
    first = c.client.post("/voice/voices/preview", json={"voice": JESSICA, "language": "en", "who": "mika", "speed": 1.1})
    assert first.status_code == 200 and first.headers["content-type"] == "audio/wav" and first.content[:4] == b"RIFF"
    assert first.headers["x-pointe-preview"] == "made" and first.headers["x-pointe-cost"] == "", "under a cent: no cost shown"
    assert c.made == [(f"elevenlabs:eleven_v4_turbo:{JESSICA}", "Hi, this is mika. I finished, and two things are waiting for you.", 1.1)]
    again = c.client.post("/voice/voices/preview", json={"voice": JESSICA, "language": "en", "who": "mika", "speed": 1.1})
    assert again.headers["x-pointe-preview"] == "kept" and again.content == first.content and len(c.made) == 1
    hebrew = c.client.post("/voice/voices/preview", json={"voice": JESSICA, "language": "he"})
    assert hebrew.status_code == 200 and c.made[-1][1] == "היי, כאן פוינט. סיימתי, ושני דברים מחכים לך."
    assert c.client.post("/voice/voices/preview", json={"voice": JESSICA, "speed": 3}).status_code == 400


def test_the_persons_own_sample_line_is_what_a_preview_says(c):
    c.client.post("/voice/voices", json={"sample": {"en": "Morning {owner}. {name} here."}})
    c.client.post("/voice/voices/preview", json={"voice": JESSICA, "who": "luke"})
    assert c.made[-1][1] == "Morning. luke here."
    c.client.post("/voice/voices", json={"sample": {"en": ""}})  # empty: Pointe's own line again
    assert c.client.get("/voice/voices").json()["sample"]["en"].endswith("two things are waiting for you.")


def test_without_the_vendors_key_nothing_is_sent_and_the_answer_says_which_key(c, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    monkeypatch.setattr(c.d.voices, "FETCH", lambda url, headers: pytest.fail("a vendor was asked with no key"))
    got = c.client.post("/voice/voices/preview", json={"voice": JESSICA})
    assert got.status_code == 409 and got.json() == {"detail": "No ElevenLabs key is saved, so nothing was sent. Add one: pointe key elevenlabs"}
    assert c.made == []
    assert c.client.get("/voice/voices/all").status_code == 409
    row = next(f for f in c.client.get("/voice/voices").json()["features"] if f["id"] == "previews")
    assert row["state"] == "greyed" and row["suggest"]["command"] == "pointe key elevenlabs"


def test_all_voices_reads_the_vendors_list_with_the_key(c, monkeypatch):
    asked = []

    def fetch(url, headers):
        asked.append(headers)
        return {"voices": [{"voice_id": "synthVoiceOwn0000001", "name": "Robin at the desk", "is_owner": True}], "has_more": False}
    monkeypatch.setattr(c.d.voices, "FETCH", fetch)
    got = c.client.get("/voice/voices/all").json()
    assert asked == [{"xi-api-key": "synthetic-elevenlabs"}]
    assert [(x["name"], x["own"]) for x in got["voices"] if not x["cast"]] == [("Robin at the desk", True)]


def test_only_the_owners_screens_reach_the_voices(c, monkeypatch):
    from remote import Remote
    monkeypatch.setattr(Remote, "on_tls_listener", staticmethod(lambda scope: True))  # a page over the network, with a person's key
    assert c.client.get("/voice/voices").status_code == 403
    assert c.client.post("/voice/voices", json={"who": "pointe", "voice": BRIAN}).status_code == 403
    assert c.client.post("/voice/voices/preview", json={"voice": BRIAN}).status_code == 403 and c.made == []


def test_another_vendor_is_chosen_at_the_mac_only_with_its_key_and_the_next_call_speaks_with_it(c, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(c.d.vendors, "_CONFIG", None)
    got = c.client.post("/voice/voices", json={"mouth": "deepgram:aura-2"})
    assert got.status_code == 409 and got.json()["detail"] == "No Deepgram key is saved. Add one: pointe key deepgram"
    assert c.client.post("/voice/voices", json={"mouth": "azure:neural"}).json()["detail"] == "Pointe cannot speak with that."
    assert not (tmp_path / "config.json").exists()
    monkeypatch.setenv("DEEPGRAM_API_KEY", "synthetic-deepgram")
    assert c.client.post("/voice/voices", json={"mouth": "deepgram:aura-2"}).status_code == 200
    assert json.loads((tmp_path / "config.json").read_text())["mouth"] == "deepgram:aura-2"
    # The ElevenLabs setup is gone: the next look resolves anew (here, with no text key, into no voice, kept as one).
    assert not isinstance(c.d._setup, c.d.vendors.Setup), "the next call resolves its setup anew"
    assert c.d.vendors.pick("CLAUDE_VOICE_MOUTH", c.d.vendors.MOUTH_ORDER) == "deepgram:aura-2"
    c.client.post("/voice/voices", json={"mouth": "auto"})
    assert "mouth" not in json.loads((tmp_path / "config.json").read_text())


def test_cartesia_is_given_a_first_voice_from_its_own_list_when_it_is_chosen(c, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setenv("CARTESIA_API_KEY", "synthetic-cartesia")
    monkeypatch.setattr(c.d.voices, "FETCH", lambda url, headers: {"data": [
        {"id": "0a1b2c3d-0000-4000-8000-000000000002", "name": "Dana", "language": "he"},
        {"id": "0a1b2c3d-0000-4000-8000-000000000001", "name": "Robin", "language": "en"}]})
    assert c.client.post("/voice/voices", json={"mouth": "cartesia:sonic-3.6"}).status_code == 200
    assert c.d.PREFS.get("voices.pointe")["cartesia"] == {"en": "0a1b2c3d-0000-4000-8000-000000000001"}
    assert c.d.voices.mouth_choice("cartesia:sonic-3.6") == "cartesia:sonic-3.6:0a1b2c3d-0000-4000-8000-000000000001"


def test_the_call_puts_the_voice_decider_right_before_the_mouth():
    source = (ROOT / "pointe" / "daemon.py").read_text()
    assert "MuteOut(), voices.voice_out(mouth), mouth," in source
    assert "vendors.build_mouth(voices.mouth_choice(setup().mouth)" in source


def test_the_owners_phone_reaches_everything_its_voices_screens_call():
    """The guard before any route: the phone's key opens the sheet, a preview and All voices, and no other voices path."""
    from guards import phone_path

    assert phone_path("/voice/voices") and phone_path("/voice/voices/preview") and phone_path("/voice/voices/all")
    assert not phone_path("/voice/voices/anything-else")


def test_the_vendor_is_not_changed_from_the_phone(c, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setenv("DEEPGRAM_API_KEY", "synthetic-deepgram")
    monkeypatch.setattr(c.d, "_off_the_mac", lambda request: True)  # the phone app, or a page over the network
    monkeypatch.setattr(c.d.phone_check, "ON_MAC", True)
    got = c.client.post("/voice/voices", json={"mouth": "deepgram:aura-2"})
    assert got.status_code == 403 and got.json()["detail"] == "Change where voices come from on the Mac itself."
    monkeypatch.setattr(c.d.phone_check, "ON_MAC", False)  # a Linux hub, often with no screen: the terminal's way
    got = c.client.post("/voice/voices", json={"mouth": "deepgram:aura-2"})
    assert "on this computer itself" in got.json()["detail"] and "pointe restart" in got.json()["detail"]
    assert not (tmp_path / "config.json").exists()
    assert c.client.post("/voice/voices", json={"who": "mika", "voice": BRIAN}).status_code == 200, "a voice is still chosen from it"
