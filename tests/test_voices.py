"""Voices (pointe/voices.py, docs/features/voices.md): whose voice says a line, the cast and the vendor's list, far
apart and alike, and previews. Offline: every vendor is a fake, and no audio is played.

uv run --locked pytest -q tests/test_voices.py
"""

import asyncio
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]

from pointe import voice_casts  # noqa: E402
from pointe import voices  # noqa: E402
from pointe.prefs import Prefs  # noqa: E402
from pointe.voice_casts import Voice  # noqa: E402

ERIC, JESSICA, BRIAN, WILL = "cjVigY5qzO86Huf0OWal", "cgSgspJ2msm6clMCkdW9", "nPczCjzI2devNBz1zQrb", "bIHbv24MWmeRgasZH58o"


@pytest.fixture
def v(tmp_path, monkeypatch):
    """The module with a mouth, settings of its own and two agents; no key but ElevenLabs'."""
    monkeypatch.setattr(voices, "PREFS", Prefs(tmp_path / "prefs.json"))
    monkeypatch.setattr(voices, "MOUTH", lambda: "elevenlabs:eleven_v4_turbo")
    monkeypatch.setattr(voices, "AGENTS", lambda: ["mika", "luke"])
    monkeypatch.setattr(voices, "STATE_DIR", tmp_path)
    monkeypatch.setattr(voices, "_library", {})
    for env in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "SONIOX_API_KEY", "CARTESIA_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic-elevenlabs")
    monkeypatch.setenv("CLAUDE_VOICE_LOCAL_ONLY", "0")
    from pointe import vendors
    monkeypatch.setattr(vendors, "_stored", lambda vendor, keep=True: __import__("os").environ.get(vendors.KEYS[vendor][0]))
    return voices


# ---------- the cast ----------

def test_each_cast_is_about_twelve_voices_each_once_and_none_by_gender():
    for vendor, cast in voice_casts.CASTS.items():
        assert len(cast) <= 12 and len({c.id for c in cast}) == len(cast) == len({c.name for c in cast}), vendor
        for voice in cast:
            said = voice.describe().lower()
            assert not {"male", "female", "man", "woman", "masculine", "feminine"} & set(said.replace("·", " ").split()), voice
        if cast:
            assert voice_casts.DEFAULT[vendor] in {c.id for c in cast}, f"{vendor}: the default voice is in its cast"
    assert sum(len(c) == 12 for c in voice_casts.CASTS.values()) >= 4
    assert not set(voice_casts.FIXED["openai"]) & {c.id for c in voice_casts.CASTS["openai"]}
    assert len(voice_casts.CASTS["gemini"]) + len(voice_casts.FIXED["gemini"]) == 30  # Google's fixed list


def test_a_voice_is_described_by_its_character_pitch_and_pace():
    assert Voice("a", "A", "x", character="Warm", hz=214, wps=3.6).describe() == "Warm · higher pitch · quick"
    assert Voice("a", "A", "x", character="Deep", hz=120, wps=2.4).describe() == "Deep · lower pitch · slower"
    assert Voice("a", "A", "x", character="Clear", hz=160, wps=3.0).describe() == "Clear · mid pitch"
    assert Voice("a", "A", "x", character="Clear").describe() == "Clear"  # never measured: nothing is claimed


# ---------- whose voice ----------

def test_pointe_has_a_voice_for_each_language_and_the_mouths_own_until_one_is_chosen(v):
    assert v.voice_for(None, "en").voice == v.voice_for(None, "he").voice == ERIC
    v.choose("pointe", JESSICA, "he")
    assert (v.voice_for(None, "en").voice, v.voice_for(None, "he").voice) == (ERIC, JESSICA)
    assert v.voice_for(None, "he").is_pointe


def test_an_agent_gets_the_voice_farthest_from_those_in_use_and_keeps_it(v):
    mika = v.voice_for("mika").voice
    assert mika and mika != ERIC and v.PREFS.get("voices.agents") == {"mika": {"elevenlabs": mika}}
    cast = v.cast("elevenlabs")
    eric = v.find("elevenlabs", ERIC)
    assert v.find("elevenlabs", mika) == max(cast, key=lambda c: v.distance(c, eric))
    luke = v.voice_for("luke").voice
    assert luke not in (ERIC, mika) and not v.alike(v.find("elevenlabs", luke), v.find("elevenlabs", mika))
    assert v.voice_for("mika").voice == mika, "the same voice the next time"
    assert v.alike_pairs() == []


def test_a_voice_chosen_on_a_screen_wins_over_the_profiles(v, monkeypatch):
    monkeypatch.setattr(v, "CONFIGURED", lambda agent, language: BRIAN)
    assert v.voice_for("mika").voice == BRIAN
    v.choose("mika", JESSICA)
    assert v.voice_for("mika").voice == JESSICA


def test_a_profiles_fallback_for_a_language_wins_over_a_voice_picked_before_it(v, monkeypatch):
    """Once Pointe had picked her a voice (her first line, or the Voices screen listing her), a Fallback voice set on
    her profile was never read again."""
    mika = v.voice_for("mika", "en").voice
    monkeypatch.setattr(v, "CONFIGURED", lambda agent, language: {"he": BRIAN}.get(language, ""))
    assert v.agent_voice("mika", "he") == BRIAN and v.voice_for("mika", "en").voice == mika


def test_a_voice_kept_for_one_vendor_is_not_used_with_another(v, monkeypatch):
    v.choose("mika", JESSICA)
    v.choose("pointe", BRIAN, "en")
    monkeypatch.setattr(v, "MOUTH", lambda: "gemini:gemini-3.8-flash-lite-tts")
    assert v.voice_for(None, "en").voice == "Charon"
    assert v.voice_for("mika").voice in {c.id for c in v.cast("gemini")}
    assert v.PREFS.get("voices.agents")["mika"]["elevenlabs"] == JESSICA, "the other vendor's choice is kept"


def test_a_voice_that_does_not_speak_the_language_falls_back_to_pointes_and_says_so(v, monkeypatch):
    monkeypatch.setattr(v, "MOUTH", lambda: "deepgram:aura-2")
    v.choose("mika", "aura-2-helena-en")
    ref = v.voice_for("mika", "he")
    assert ref.owner == "mika" and ref.voice == "aura-2-thalia-en"
    assert ref.fallback == "Helena does not speak Hebrew: Pointe's voice says it."
    assert v.voice_for("mika", "en").voice == "aura-2-helena-en" and not v.voice_for("mika", "en").fallback


def test_a_voice_of_another_vendor_than_the_mouths_is_said_in_the_mouths_own(v):
    class Mouth:
        def __init__(self):
            from pipecat.services.settings import TTSSettings
            self._settings = TTSSettings(voice=ERIC)
    mouth = Mouth()
    frames = v.speak_as(v.VoiceRef(owner="mika", vendor="gemini", voice="Kore"), "Hello.", mouth)
    assert [type(f).__name__ for f in frames] == ["TTSSpeakFrame"]


# ---------- the binding: a real pipeline, a fake mouth ----------

def _fake_mouth(said):
    from pipecat.frames.frames import TTSAudioRawFrame
    from pipecat.services.settings import TTSSettings
    from pipecat.services.tts_service import TTSService

    class FakeMouth(TTSService):
        def __init__(self):
            super().__init__(sample_rate=24000, push_start_frame=True, push_stop_frames=True,
                             settings=TTSSettings(model="fake", voice=ERIC, language=None))

        async def run_tts(self, text, context_id):
            said.append((text, self._settings.voice))
            yield TTSAudioRawFrame(audio=b"\0\0" * 240, sample_rate=24000, num_channels=1, context_id=context_id)

    return FakeMouth()


def _run(mouth, steps, v):
    """Each step is a line for the mouth, or a function that changes a setting between two lines."""
    from pipecat.frames.frames import EndFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask

    async def go():
        task = PipelineTask(Pipeline([v.voice_out(mouth), mouth]), params=PipelineParams(audio_out_sample_rate=24000),
                            enable_rtvi=False, idle_timeout_secs=None)

        async def feed():
            for step in steps:
                if callable(step):
                    await asyncio.sleep(0.2)  # the line before it has reached the mouth
                    step()
                elif isinstance(step, list):
                    await task.queue_frames(step)
                else:
                    await task.queue_frames([TTSSpeakFrame(step, append_to_context=False)])
            await task.queue_frames([EndFrame()])
        await asyncio.gather(PipelineRunner(handle_sigint=False).run(task), feed())
    asyncio.run(asyncio.wait_for(go(), 20))


@pytest.mark.serial
def test_a_new_voice_is_heard_from_the_next_utterance(v):
    said = []
    mouth = _fake_mouth(said)
    _run(mouth, ["One.", lambda: v.choose("pointe", JESSICA, "en"), "Two.", "Three."], v)
    assert said == [("One.", ERIC), ("Two.", JESSICA), ("Three.", JESSICA)]


@pytest.mark.serial
def test_pointe_speaks_each_language_in_its_voice_for_it(v):
    v.choose("pointe", JESSICA, "he")
    said = []
    _run(_fake_mouth(said), ["Sent to billing.", "נשלח.", "Approved."], v)
    assert said == [("Sent to billing.", ERIC), ("נשלח.", JESSICA), ("Approved.", ERIC)]


@pytest.mark.serial
def test_a_line_nobody_gave_a_voice_is_never_said_in_an_agents(v):
    """Her two lines are made before either is said, with a daemon line between them: the worst order for a mouth
    that only remembers the last voice it was asked for."""
    v.choose("mika", BRIAN)
    said = []
    mouth = _fake_mouth(said)
    first = v.speak_as(v.voice_for("mika"), "Friday is clear.", mouth)
    second = v.speak_as(v.voice_for("mika"), "Shall I?", mouth)
    assert len(first) == 2 and len(second) == 1, "made back to back, the second sees the mouth already in her voice"
    _run(mouth, [first, "Mika wants to run a command.", second], v)
    assert said == [("Friday is clear.", BRIAN), ("Mika wants to run a command.", ERIC), ("Shall I?", BRIAN)]


def test_the_call_is_built_with_pointes_chosen_voice(v):
    assert v.mouth_choice("elevenlabs:eleven_v4_turbo") == "elevenlabs:eleven_v4_turbo"
    v.choose("pointe", JESSICA, "en")
    assert v.mouth_choice("elevenlabs:eleven_v4_turbo") == f"elevenlabs:eleven_v4_turbo:{JESSICA}"
    assert v.mouth_choice(f"elevenlabs:eleven_v4_turbo:{BRIAN}") == f"elevenlabs:eleven_v4_turbo:{BRIAN}", "a voice named by hand wins"


@pytest.mark.parametrize("choice", ["elevenlabs:eleven_v4_turbo", "soniox:tts-rt-v2", "openai:gpt-4o-mini-tts",
                                    "gemini:gemini-3.8-flash-lite-tts", "deepgram:aura-2", "cartesia:sonic-3.6:synthetic-voice",
                                    "local:kokoro-mlx"])
def test_every_mouth_takes_a_voice_for_the_next_line(choice, monkeypatch):
    """What the table calls "a voice for each agent": a settings change that the mouth's next request reads."""
    from pointe import vendors
    for env in ("ELEVENLABS_API_KEY", "SONIOX_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY", "DEEPGRAM_API_KEY", "CARTESIA_API_KEY"):
        monkeypatch.setenv(env, "synthetic")
    if choice.startswith("local"):
        pytest.importorskip("mlx_audio")
    mouth = vendors.build_mouth(choice, 24000, None)
    frames = voices.speak_as(voices.VoiceRef(owner="mika", voice="another-voice"), "Hello.", mouth)
    assert type(frames[0]).__name__ == "TTSUpdateSettingsFrame" and frames[0].service is mouth
    asyncio.run(mouth._update_settings(frames[0].delta))
    assert mouth._settings.voice == "another-voice"


# ---------- alike ----------

def test_two_who_share_a_voice_or_nearly_do_are_named_and_nothing_is_blocked(v):
    v.choose("mika", BRIAN)
    v.choose("luke", BRIAN)
    assert v.alike_pairs() == [{"a": "mika", "b": "luke", "line": "mika and luke sound alike. In one call you may not tell them apart."}]
    v.choose("luke", WILL)  # 128 Hz against 132 Hz, the same pace: measured, and close
    assert [p["a"] + "+" + p["b"] for p in v.alike_pairs()] == ["mika+luke"]
    v.choose("luke", JESSICA)
    assert v.alike_pairs() == []
    v.choose("mika", ERIC)  # Pointe's own voice: an agent would sound like an approval
    assert v.alike_pairs() == [{"a": "mika", "b": "Pointe", "line": "mika and Pointe sound alike. In one call you may not tell them apart."}]


def test_pick_for_me_moves_one_of_them_far_from_everybody(v):
    v.choose("mika", BRIAN)
    v.choose("luke", BRIAN)
    picked = v.pick_for("luke")
    assert picked not in (BRIAN, ERIC) and v.alike_pairs() == []
    assert v.PREFS.get("voices.agents")["luke"]["elevenlabs"] == picked


def test_voices_nobody_measured_are_alike_only_when_they_are_one_voice():
    a, b = Voice("a", "A", "cartesia", character="Warm"), Voice("b", "B", "cartesia", character="Warm")
    assert voices.alike(a, a) and not voices.alike(a, b)
    near, far = Voice("n", "N", "x", hz=200, wps=3.0), Voice("f", "F", "x", hz=100, wps=3.0)
    base = Voice("o", "O", "x", hz=205, wps=3.1)
    assert voices.alike(base, near) and not voices.alike(base, far)
    assert not voices.alike(base, Voice("s", "S", "x", hz=205, wps=2.2)), "the same pitch at another pace is told apart"
    assert voices.farthest([base], [near, far]) is far


# ---------- the vendor's list ----------

ELEVEN_PAGE = {"voices": [
    {"voice_id": "synthVoiceOwn0000001", "name": "Robin at the desk", "category": "cloned", "is_owner": True, "labels": {}},
    {"voice_id": JESSICA, "name": "Jessica - Playful, Bright, Warm", "category": "premade", "labels": {"descriptive": "cute"}},
    {"voice_id": "synthVoicePremade002", "name": "Quinn - Dry, Level", "category": "premade", "labels": {}},
    {"voice_id": "bad id with spaces", "name": "Nobody", "category": "premade"},
], "has_more": False}


def test_all_voices_puts_the_persons_own_first_after_the_cast_and_each_voice_once(v, monkeypatch):
    asked = []

    def fetch(url, headers):
        asked.append((url, headers))
        return ELEVEN_PAGE
    monkeypatch.setattr(v, "FETCH", fetch)
    listed = asyncio.run(v.library())
    assert [x.id for x in listed[:12]] == [c.id for c in v.cast("elevenlabs")]
    assert [(x.name, x.own, x.character) for x in listed[12:]] == [("Robin at the desk", True, ""), ("Quinn", False, "Dry")]
    assert len(asked) == 1 and asked[0][0].startswith("https://api.elevenlabs.io/v2/voices?") \
        and asked[0][1] == {"xi-api-key": "synthetic-elevenlabs"}
    asyncio.run(v.library())
    assert len(asked) == 1, "kept for ten minutes: the list is not asked for on every look"
    assert v.find("elevenlabs", "synthVoiceOwn0000001").name == "Robin at the desk"


def test_no_list_is_asked_for_without_the_vendors_key(v, monkeypatch):
    monkeypatch.setattr(v, "MOUTH", lambda: "soniox:tts-rt-v2")
    monkeypatch.setattr(v, "FETCH", lambda url, headers: pytest.fail("a vendor was asked with no key"))
    with pytest.raises(v.NoKey):
        asyncio.run(v.library())


def test_a_fixed_list_and_the_voice_on_this_mac_ask_nobody(v, monkeypatch):
    monkeypatch.setattr(v, "FETCH", lambda url, headers: pytest.fail("a fixed list needs no request"))
    monkeypatch.setattr(v, "MOUTH", lambda: "openai:gpt-4o-mini-tts")
    assert [x.id for x in asyncio.run(v.library())][-1] == voice_casts.FIXED["openai"][-1] and len(asyncio.run(v.library())) == 13
    monkeypatch.setattr(v, "MOUTH", lambda: "local:kokoro-mlx")
    assert len(asyncio.run(v.library())) == 7


def test_the_other_vendors_lists_are_read_as_they_answer():
    soniox = voices.parse_soniox({"models": [{"id": "tts-rt-v2", "voices": [
        {"id": "Robin", "description": "A level voice for lessons.", "gender": "neutral"}, {"id": "not ok!"}]}]}, "tts-rt-v2")
    assert [(x.id, x.about) for x in soniox] == [("Robin", "A level voice for lessons.")]
    cartesia = voices.parse_cartesia({"data": [{"id": "0a1b2c3d-0000-4000-8000-000000000001", "name": "Dana", "language": "he",
                                                "description": "Calm."}], "has_more": False})
    assert [(x.name, x.languages, x.speaks("he"), x.speaks("en")) for x in cartesia] == [("Dana", ("he",), True, False)]


# ---------- previews ----------

def _synth(calls):
    async def synth(choice, text, speed):
        calls.append((choice, text, speed))
        return b"\1\0" * 2400
    return synth


def test_a_preview_is_made_once_and_kept_so_hearing_it_again_asks_nobody(v, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(v, "SYNTH", _synth(calls))
    first, kept = asyncio.run(v.preview(JESSICA, "Hi Dana, this is Robin."))
    assert not kept and first[:4] == b"RIFF" and calls == [(f"elevenlabs:eleven_v4_turbo:{JESSICA}", "Hi Dana, this is Robin.", 1.0)]
    again, kept = asyncio.run(v.preview(JESSICA, "Hi  Dana, this is Robin. "))
    assert kept and again == first and len(calls) == 1
    asyncio.run(v.preview(JESSICA, "Hi Dana, this is Robin.", speed=1.2))
    asyncio.run(v.preview(BRIAN, "Hi Dana, this is Robin."))
    assert len(calls) == 3, "another speed or another voice is another preview"
    files = list((tmp_path / "voice-previews").glob("*.wav"))
    assert len(files) == 3 and all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in files)
    assert "Dana" not in "".join(f.name for f in files)


def test_a_preview_is_never_sent_without_the_vendors_key(v, monkeypatch):
    calls = []
    monkeypatch.setattr(v, "SYNTH", _synth(calls))
    monkeypatch.delenv("ELEVENLABS_API_KEY")
    with pytest.raises(v.NoKey):
        asyncio.run(v.preview(JESSICA, "Hi Dana, this is Robin."))
    monkeypatch.setattr(v, "MOUTH", lambda: "gemini:gemini-3.8-flash-lite-tts")
    with pytest.raises(v.NoKey):
        asyncio.run(v.preview("Kore", "Hi Dana, this is Robin."))
    assert calls == []


def test_a_preview_is_a_short_line_in_a_voice_that_could_be_one(v, monkeypatch):
    monkeypatch.setattr(v, "SYNTH", _synth([]))
    for voice, text in ((JESSICA, "x" * 301), (JESSICA, " "), ("../../etc", "Hello."), ("", "Hello.")):
        with pytest.raises(ValueError):
            asyncio.run(v.preview(voice, text))


def test_only_so_many_previews_are_kept(v, monkeypatch, tmp_path):
    monkeypatch.setattr(v, "SYNTH", _synth([]))
    monkeypatch.setattr(v, "PREVIEWS_KEPT", 3)
    for n in range(5):
        asyncio.run(v.preview(JESSICA, f"Line {n}."))
    assert len(list((tmp_path / "voice-previews").glob("*.wav"))) == 3


def test_a_preview_costs_less_than_a_cent_and_the_cost_is_the_tables():
    line = voices.sample_line("en", "Mika", "Dana")
    assert line == "Hi Dana, this is Mika. I finished, and two things are waiting for you."
    assert 0 < voices.preview_cost("elevenlabs:eleven_v4_turbo", line) < voices.NOTABLE_USD
    assert voices.preview_cost("local:kokoro-mlx", line) == 0
    assert voices.sample_line("he", "מיקה", "") == "היי, כאן מיקה. סיימתי, ושני דברים מחכים לך."
    assert voices.sample_line("en") == "Hi, this is Pointe. I finished, and two things are waiting for you."


# ---------- the settings ----------

def test_the_settings_take_only_what_a_voice_choice_looks_like(tmp_path):
    prefs = Prefs(tmp_path / "prefs.json")
    prefs.update({"voices.pointe": {"elevenlabs": {"he": JESSICA}}, "voices.agents": {"mika": {"gemini": "Kore"}},
                  "voices.favourites": {"elevenlabs": [JESSICA]}, "voices.sample": {"he": "שלום, כאן {name}."}})
    for bad in ({"voices.pointe": {"elevenlabs": {"fr": JESSICA}}}, {"voices.pointe": {"elevenlabs": JESSICA}},
                {"voices.agents": {"mika": {"gemini": "a voice; rm"}}}, {"voices.favourites": {"elevenlabs": "x"}},
                {"voices.sample": {"en": "x" * 161}}, {"voices.sample": {"en": "two\nlines"}}):
        with pytest.raises(ValueError):
            prefs.update(bad)
    assert Prefs(tmp_path / "prefs.json").get("voices.agents") == {"mika": {"gemini": "Kore"}}


# ---------- what the screen gets ----------

def test_the_screen_gets_one_answer_with_what_is_greyed_whose_voice_is_whose_and_who_is_alike(v):
    v.choose("mika", BRIAN)
    v.choose("luke", BRIAN)
    v.favourite(JESSICA, True)
    got = v.status({"elevenlabs"}, owner="Dana")
    assert got["vendor"] == "elevenlabs" and got["name"] == "ElevenLabs v4 Turbo"
    assert [f["id"] for f in got["features"] if f["state"] == "greyed"] == ["localVoice"]
    assert got["pointe"]["en"]["name"] == "Eric" and got["pointe"]["he"]["name"] == "Eric"
    assert [(a["name"], a["voice"]["name"]) for a in got["agents"]] == [("mika", "Brian"), ("luke", "Brian")]
    assert len(got["alike"]) == 1 and got["favourites"] == [JESSICA]
    brian = next(x for x in got["voices"] if x["id"] == BRIAN)
    assert brian["used_by"] == ["mika", "luke"] and brian["describe"] == "Deep · lower pitch" and brian["hebrew"] is True
    assert next(x for x in got["voices"] if x["id"] == ERIC)["used_by"] == ["Pointe, English", "Pointe, Hebrew"]
    assert got["sample"]["en"].startswith("Hi Dana, this is Pointe.") and got["all"] is True
