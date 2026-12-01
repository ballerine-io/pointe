"""An agent's conversation profile (pointe/agent_profile.py): its fields and their checks, the brief the agent receives
(one fixed template), how each framework receives it, and the count of how well the agent follows it."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
import agent_profile as ap  # noqa: E402
from agent_profile import Profile  # noqa: E402


def test_an_untouched_agent_keeps_no_profile_and_gets_the_defaults():
    p = Profile.of(None)
    assert p.saved() == {} and (p.refer, p.language, p.length, p.pipe, p.notes) == ("it", "follow", "concise", "word", True)
    assert not (p.read_back or p.after_pointe) and p.leave_after == 0, "the stricter choices are all present and all off"


def test_a_damaged_field_in_the_file_keeps_its_default_and_the_rest_load():
    p = Profile.of({"refer": "she", "length": "enormous", "speed": "fast", "nonsense": 1, "style": "Dry humour."})
    assert (p.refer, p.length, p.speed, p.style) == ("she", "concise", None, "Dry humour.")
    assert Profile.of(p.saved()) == p


@pytest.mark.parametrize("key,value,stored", [
    ("refer", "she", "she"), ("pronoun", "her", "she"), ("language", "Hebrew", "he"), ("reply-length", "Brief", "brief"),
    ("speed", "1.1", 1.1), ("pipe", "word for word", "word"), ("long replies", "read all", "all"),
    ("notes", "off", False), ("read_back", "on", True), ("leave_after", "120", 120), ("call me", "Dana", "Dana"),
    ("say_as", "he=מיקה en=Mika", {"he": "מיקה", "en": "Mika"}), ("voice", "jessica", "jessica"),
    ("voice_fallback", {"he": "sarah"}, {"he": "sarah"}),
])
def test_each_field_takes_the_words_a_person_would_type(key, value, stored):
    p = Profile()
    p.set(key, value)
    assert getattr(p, ap.ALIASES.get(key.replace("-", "_").replace(" ", "_"), key.replace("-", "_").replace(" ", "_"))) == stored


@pytest.mark.parametrize("key,value", [
    ("refer", "queen"), ("speed", "2"), ("speed", "quick"), ("language", "klingon"), ("style", "x" * 301),
    ("leave_after", "-5"), ("notes", "maybe"), ("say_as", "fr=Mika"), ("colour", "red"), ("pipe", "telepathy"),
])
def test_a_wrong_value_is_refused_with_words_for_the_user(key, value):
    with pytest.raises(ValueError) as refused:
        Profile().set(key, value)
    assert str(refused.value).endswith(".") and "Traceback" not in str(refused.value)


def test_default_puts_a_field_back():
    p = Profile.of({"length": "thorough", "style": "Dry."})
    p.set("length", "default")
    p.set("style", "")
    assert p.saved() == {}


# ---------- the brief ----------

def test_the_brief_is_one_fixed_template_filled_from_the_profile():
    made = ap.brief(Profile.of({"style": "Dry humour, no pleasantries."}), "Dana")
    assert made.text == (
        f"[Pointe voice brief v1 #{made.hash}]\n"
        "Dana is talking to you by voice and hears your reply read aloud. Their name is Dana: use it now and then, not to open every reply.\n"
        "Reply in the language of their message.\n"
        "Aloud: about 30 words, 2 sentences, plain speech, no markdown, lists, links or code.\n"
        'More than that goes after a line "---": they see it on their screen, it is not read.\n'
        "Style they asked for: Dry humour, no pleasantries.")
    assert len(made.hash) == 4 and len(made.text.split()) < 90


def test_the_brief_does_not_tell_the_agent_to_open_every_reply_with_the_name():
    """e2e-0120 judges (Claude and Gemini, English and Hebrew): with "Call them Dana." every agent reply began "Dana,",
    in Hebrew too, an English name opening a Hebrew sentence. The name is given, and when to use it."""
    for profile in (Profile(), Profile.of({"call_me": "Boss", "language": "he"})):
        text = ap.brief(profile, "Dana").text
        assert "Call them" not in text and "now and then, not to open every reply" in text


def test_the_apps_demo_brief_is_the_brief_the_daemon_writes():
    """The demo in apps/PointeKit (AgentProfile.swift) writes the brief for the screens' tests: the same first line."""
    swift = (ROOT / "apps/PointeKit/Sources/PointeUI/AgentProfile.swift").read_text()
    line = ap.brief(Profile(), "Dana").text.split("\n")[1].replace("Dana", "\\(me)")
    assert f'"{line}"' in swift


def test_the_brief_says_what_each_sent_field_says():
    made = ap.brief(Profile.of({"language": "he", "length": "brief", "long_replies": "all", "code": "describe",
                                "call_me": "Boss"}), "Dana")
    assert "Their name is Boss: use it now and then, not to open every reply." in made.text and "Reply in Hebrew." in made.text
    assert "about 12 words, 1 sentence," in made.text and "describe code, tables and links in words" in made.text
    assert "Everything you write is read aloud" in made.text and '"---"' not in made.text and "Style" not in made.text
    assert "The person writing is talking to you by voice" in ap.brief(Profile(), "").text


def test_the_hash_follows_what_is_sent_and_nothing_else():
    base = ap.brief(Profile(), "Dana").hash
    for unsent in ({"voice": "jessica"}, {"refer": "she"}, {"say_as": {"he": "מיקה"}}, {"speed": 1.1}, {"pipe": "brief"},
                   {"notes": False}, {"read_back": True}):
        assert ap.brief(Profile.of(unsent), "Dana").hash == base, unsent
    for sent in ({"language": "he"}, {"length": "brief"}, {"style": "Dry."}, {"call_me": "D"}, {"long_replies": "all"},
                 {"code": "describe"}):
        assert ap.brief(Profile.of(sent), "Dana").hash != base, sent
    assert ap.brief(Profile(), "Erin").hash != base


def test_the_message_is_the_tag_then_the_words_exactly_as_said():
    said = "  תזמיני שולחן ל-7,  בבקשה…  and CC   luke "
    message = ap.tagged("[Dana, by voice through Pointe", "a41c", said)
    assert message == "[Dana, by voice through Pointe #a41c] " + said
    assert message.split("] ", 1)[1].encode() == said.encode(), "byte for byte: no clean-up, no translation"


# ---------- how each framework receives it ----------

MESSAGE = "[Dana, by voice through Pointe #a41c] book a table for seven"


def test_openclaw_gets_it_in_front_of_the_first_message_and_then_only_the_tag():
    made = ap.brief(Profile(), "Dana")
    first = ap.deliver("openclaw", made, MESSAGE, due=True)
    assert first == {"message": f"{made.text}\n\n{MESSAGE}"}, "chat.send has no system field: nothing but the message"
    assert ap.deliver("openclaw", made, MESSAGE, due=False) == {"message": MESSAGE}


def test_hermes_gets_it_as_the_runs_instructions_every_time_and_never_in_the_message():
    made = ap.brief(Profile(), "Dana")
    for due in (True, False):
        assert ap.deliver("hermes", made, MESSAGE, due) == {"message": MESSAGE, "instructions": made.text}


def test_an_openai_compatible_agent_gets_it_as_the_system_message():
    made = ap.brief(Profile(), "Dana")
    assert ap.deliver("openai", made, MESSAGE, False) == {"message": MESSAGE, "system": made.text}


def test_an_a2a_agent_gets_it_in_front_of_the_first_message_and_as_metadata():
    profile = Profile.of({"length": "brief"})
    made = ap.brief(profile, "Dana")
    first = ap.deliver("a2a", made, MESSAGE, True, profile)
    assert first["message"] == f"{made.text}\n\n{MESSAGE}"
    meta = first["metadata"]["pointe.voice/v1"]
    assert meta["hash"] == made.hash and meta["brief"] == made.text and meta["length"] == "brief"
    assert set(meta) == {"brief", "hash", *ap.SENT}, "only what is sent: never the voice or how the words are routed"
    assert ap.deliver("a2a", made, MESSAGE, False, profile)["message"] == MESSAGE


def test_the_text_for_agents_md_is_the_brief_without_its_hash_line():
    made = ap.brief(Profile(), "Dana")
    text = ap.for_agents_md(made, "Dana")
    assert text.startswith("## Voice (Pointe)") and "#" + made.hash not in text and "Their name is Dana: use it now and then" in text
    assert '"[Dana, by voice through Pointe"' in text


# ---------- does the agent follow it ----------

def test_a_reply_follows_the_brief_when_its_language_and_said_length_do():
    p = Profile()
    assert ap.followed(p, "מה בלוח שלי?", "יום שישי פנוי.", 3)
    assert not ap.followed(p, "מה בלוח שלי?", "Friday is clear.", 3), "Hebrew in, English out"
    assert not ap.followed(p, "what is on?", "Friday is clear.", 200), "far over its length"
    assert ap.followed(Profile.of({"language": "en"}), "מה בלוח שלי?", "Friday is clear.", 3)


def test_after_two_misses_in_a_row_the_brief_is_sent_again_once():
    data: dict = {}
    assert ap.adherence_line(data) == ""
    assert not ap.note(data, True) and not ap.note(data, False)
    assert ap.note(data, False), "the second miss in a row"
    assert not ap.note(data, False), "once: not at every miss after it"
    assert not ap.note(data, True) and not ap.note(data, False)
    assert ap.note(data, False), "a reply that kept it armed the resend again"
    assert ap.adherence_line(data, "she") == "Followed in 2 of her last 7 replies"
    for _ in range(20):
        ap.note(data, True)
    assert ap.adherence_line(data, "it") == "Followed in 10 of its last 10 replies" and len(data["adherence"]) == 10


def test_what_the_screens_get_names_every_field_and_shows_the_exact_brief():
    seen = ap.public(Profile.of({"refer": "she"}), "hermes", "Dana", {"adherence": [True, False]})
    assert set(seen["fields"]) == set(seen["profile"]) and seen["brief"].startswith("[Pointe voice brief v1 #")
    assert seen["how"] == ap.HOW["hermes"] and seen["adherence"] == "Followed in 1 of her last 2 replies"
    assert "—" not in " ".join([*seen["fields"].values(), *ap.HOW.values(), *ap.LONG.values(), *ap.PIPES.values()])
    # Kept but not acted on yet (docs/features/direct-conversation.md, Limits): every screen says so, not a live control.
    assert all(seen["fields"][k].endswith(ap.NOT_YET) for k in ("speed", "read_back", "leave_after"))
    assert "(not used yet" in seen["choices"]["long_replies"]["summarize"] and "(not used yet" in seen["choices"]["pipe"]["clean"]
    assert seen["fields"]["notes"] == ap.FIELDS["notes"] and seen["choices"]["pipe"]["word"] == ap.PIPES["word"]


def test_the_voice_seam_reads_the_profiles_voice_and_its_fallback_per_language():
    p = Profile.of({"voice": "jessica", "voice_fallback": {"he": "sarah"}, "say_as": {"he": "מיקה"}})
    assert (ap.voice_id(p), ap.voice_id(p, "he"), ap.voice_id(p, "en")) == ("jessica", "sarah", "jessica")
    assert ap.spoken_name(p, "mika", he=True) == "מיקה" and ap.spoken_name(p, "mika") == "mika"
