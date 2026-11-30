"""The vendor capability matrix (pointe/voice_matrix.py, docs/features/voices.md): one source for what each voice
vendor can do, and it alone decides what is greyed and which key is suggested. Offline: no vendor is called.

uv run --locked pytest -q tests/test_voice_matrix.py
"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]

import voice_matrix as vm  # noqa: E402

ALL = {"elevenlabs", "soniox", "gemini", "openai", "anthropic", "cartesia", "deepgram"}


def _row(rows, feature):
    return next(r for r in rows if r["id"] == feature)


def test_every_row_says_where_its_facts_come_from_and_when():
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", vm.CHECKED)
    for m in vm.MOUTHS:
        assert m.sources and all(s.startswith("https://") for s in m.sources), m.id
        assert m.built or len(m.not_built) > 20, f"{m.id}: say why Pointe does not speak with it"
        assert m.vendor in vm.VENDOR_NAMES
        if m.hebrew_wer is not None:  # measured beats the vendor's list: a mouth nobody could understand is not Hebrew
            assert m.hebrew == (m.hebrew_wer < 0.5), m.id


def test_the_measured_numbers_are_the_benchmarks_own():
    bench = (ROOT / "docs" / "benchmarks.md").read_text()
    for model, row in (("eleven_v4_turbo", "213 / 309 ms"), ("eleven_v3_conversational", "181 / 205 ms"),
                       ("eleven_flash_v2_5", "174 / 182 ms"), ("tts-rt-v2", "301 / 326 ms"),
                       ("gemini-3.8-flash-lite-tts", "441 / 534 ms"), ("gpt-4o-mini-tts", "799 / 1815 ms")):
        m = next(m for m in vm.MOUTHS if m.id.endswith(model))
        assert f"{m.first_audio_ms[0]} / {m.first_audio_ms[1]} ms" == row
        assert re.search(rf"{re.escape(model)}\*{{0,2}} \| {re.escape(row)}", bench), model


def test_the_default_voice_does_everything_but_stay_on_the_mac():
    rows = vm.features("elevenlabs:eleven_v4_turbo", {"elevenlabs", "anthropic", "soniox"})
    assert {r["id"]: r["state"] for r in rows} == {"hebrew": "ok", "speed": "ok", "streaming": "ok", "agentVoices": "ok",
                                                   "previews": "ok", "ownVoices": "ok", "localVoice": "greyed"}
    local = _row(rows, "localVoice")
    assert local["reason"] == "ElevenLabs v4 Turbo is a cloud voice: your words go to it to be spoken."
    assert local["suggest"]["command"] == "pointe local voice"


@pytest.mark.parametrize("choice, greyed", [
    ("gemini:gemini-3.8-flash-lite-tts", {"ownVoices", "localVoice"}),
    ("openai:gpt-4o-mini-tts", {"streaming", "ownVoices", "localVoice"}),
    ("soniox:tts-rt-v2", {"ownVoices", "localVoice"}),
    ("elevenlabs:eleven_flash_v2_5", {"hebrew", "localVoice"}),
    ("deepgram:aura-2:aura-2-thalia-en", {"hebrew", "ownVoices", "localVoice"}),
    ("cartesia:sonic-3.6", {"localVoice"}),
    ("local:kokoro-mlx:af_heart", {"hebrew", "ownVoices"}),
    ("local:kokoro", {"hebrew", "ownVoices"}),
])
def test_the_matrix_decides_what_is_greyed(choice, greyed):
    rows = vm.features(choice, ALL)
    assert {r["id"] for r in rows if r["state"] == "greyed"} == greyed
    for r in rows:
        if r["state"] == "greyed":  # one line of reason, the vendor that does it best, and the step
            assert r["reason"].endswith(".") and "\n" not in r["reason"] and "—" not in r["reason"]
            assert r["suggest"]["line"].startswith(r["title"] + ": ")
            assert vm.does(vm.BY_ID[r["suggest"]["mouth"]], r["id"])
        else:
            assert "reason" not in r and "suggest" not in r


def test_a_missing_key_suggests_the_vendor_that_does_it_best():
    hebrew = _row(vm.features("local:kokoro-mlx", {"anthropic"}), "hebrew")
    assert hebrew["reason"] == "The voice on this Mac speaks English only."
    assert hebrew["suggest"] == {"vendor": "elevenlabs", "mouth": "elevenlabs:eleven_v4_turbo", "command": "pointe key elevenlabs",
                                 "line": "Hebrew voices: add an ElevenLabs key, pointe key elevenlabs"}
    own = _row(vm.features("gemini:gemini-3.8-flash-lite-tts", {"gemini"}), "ownVoices")
    assert own["suggest"]["line"] == "Your own voices: add an ElevenLabs key, pointe key elevenlabs"
    speed = _row(vm.features("gemini:gemini-3.8-flash-lite-tts", {"gemini"}), "speed")
    assert speed["state"] == "ok" and speed["note"] == vm.SPEED_NOTE, "Pointe makes the speed itself: no vendor is needed for it"
    slow = _row(vm.features("openai:gpt-4o-mini-tts", {"openai"}), "streaming")
    assert slow["reason"] == "OpenAI takes 0.8 s to start speaking, so a reply read as it is written would lag."
    assert slow["suggest"]["vendor"] == "elevenlabs"


def test_a_saved_key_is_not_asked_for_again():
    own = _row(vm.features("gemini:gemini-3.8-flash-lite-tts", {"gemini", "elevenlabs"}), "ownVoices")
    assert own["suggest"]["command"] == "" and "pointe key" not in own["suggest"]["line"]
    assert own["suggest"]["line"] == "Your own voices: choose ElevenLabs v4 Turbo in Settings, Voices. Its key is already saved"


def test_the_voice_that_stays_on_the_mac_is_told_how_to_get_hebrew():
    hebrew = _row(vm.features("local:kokoro-mlx", {"anthropic"}, voice_local=True), "hebrew")
    assert hebrew["suggest"]["command"] == "pointe local off"
    assert hebrew["suggest"]["line"] == ("Hebrew voices: needs a cloud voice. Turn Voice stays on your Mac off, pointe local off, "
                                         "then add an ElevenLabs key, pointe key elevenlabs")


def test_a_preview_is_greyed_without_the_vendors_key():
    row = _row(vm.features("elevenlabs:eleven_v4_turbo", {"gemini"}), "previews")
    assert row["state"] == "greyed" and row["suggest"]["command"] == "pointe key elevenlabs"
    assert _row(vm.features("local:kokoro-mlx", set()), "previews")["state"] == "ok"  # made on this Mac: no key


def test_a_vendor_pointe_never_ran_says_so():
    hebrew = _row(vm.features("cartesia:sonic-3.6", ALL), "hebrew")
    assert hebrew["state"] == "ok" and hebrew["note"] == "Cartesia Sonic says so; Pointe has not run it."
    assert vm.best("hebrew").id == "elevenlabs:eleven_v4_turbo"  # a measured mouth is suggested before one that is not


def test_the_doctor_says_each_feature_and_the_fix():
    lines = vm.doctor_lines("gemini:gemini-3.8-flash-lite-tts", {"gemini"})
    assert lines[0] == "Voice (Gemini Flash-Lite):"
    assert "  ok       Hebrew voices" in lines
    at = lines.index("  greyed   Your own voices: Gemini Flash-Lite has no voices of your own to list.")
    assert lines[at + 1] == "           Your own voices: add an ElevenLabs key, pointe key elevenlabs"
    assert f"  ok       Speaking speed ({vm.SPEED_NOTE})" in lines


def test_the_comparison_lists_only_what_pointe_can_speak_with():
    rows = vm.vendors("soniox:tts-rt-v2", {"soniox"})
    assert [r["id"] for r in rows if r["in_use"]] == ["soniox:tts-rt-v2"]
    assert not {"azure", "google-cloud"} & {r["vendor"] for r in rows}
    eleven = next(r for r in rows if r["id"] == "elevenlabs:eleven_v4_turbo")
    assert eleven["key"] is False and eleven["command"] == "pointe key elevenlabs" and eleven["first_audio_ms"] == 213
    assert next(r for r in rows if r["vendor"] == "local")["key"] is True


def test_the_docs_carry_the_table_as_the_code_writes_it():
    from generated import same_as_generated
    doc = (ROOT / "docs" / "features" / "voices.md").read_text()
    block = doc[doc.index("<!-- matrix -->") + len("<!-- matrix -->"):doc.index("<!-- /matrix -->")].strip()
    same_as_generated(block, vm.table(), "python3 -I pointe/voice_matrix.py", "docs/features/voices.md")
