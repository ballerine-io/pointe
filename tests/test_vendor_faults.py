"""A vendor that fails mid-call is said in words, and the page never shows a green Listening over it. From QA runs: after
a network drop Pipecat stopped reconnecting the ears and the call stayed deaf; a Gemini key out of quota got "I lost my
connection... Say that again?" on every turn; a send that went through was followed by "Say that again?"."""

import asyncio
import pytest
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain as brain_mod  # noqa: E402
import vendors  # noqa: E402
from test_orchestrator import _brain, d  # noqa: E402,F401


class ClientError(Exception):
    pass


class ServerError(Exception):
    pass


QUOTA = ClientError("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please "
                    "check your plan and billing details.', 'status': 'RESOURCE_EXHAUSTED'}}")
DOWN = ServerError("500 INTERNAL. {'error': {'code': 500, 'message': 'Internal error encountered.', 'status': 'INTERNAL'}}")


class Tool:
    def __init__(self, name, fn):
        self.name, self.description, self.properties, self.required, self.fn = name, "", {}, [], fn

    async def handler(self, params):
        await params.result_callback(await self.fn())


def _steps(monkeypatch, *answers):
    answers = list(answers)

    async def step(*_a):
        got = answers.pop(0) if answers else TimeoutError("gemini:x timed out")
        if isinstance(got, BaseException):
            raise got
        return got

    monkeypatch.setattr(vendors, "step", step)
    return answers


def test_faults_are_told_apart():
    assert vendors.fault(QUOTA) == ("quota", "")
    assert vendors.fault("GeminiSTTService#0 error: 429 RESOURCE_EXHAUSTED") == ("quota", "gemini")
    assert vendors.fault(DOWN) == ("down", "")
    assert vendors.fault("Error code: 429 - rate_limit_error from anthropic") == ("rate", "anthropic")
    assert vendors.fault(TimeoutError("timed out")) is None
    assert vendors.fault("voice: SonioxSTTService#0 can no longer do its job") is None


def test_an_exhausted_quota_is_named_once_not_say_that_again(monkeypatch):
    _steps(monkeypatch, QUOTA, QUOTA)
    b, spoken = _brain([])
    asyncio.run(b.turn("what is lantern doing"))
    asyncio.run(b.turn("hello?"))
    assert spoken == [vendors.fault_spoken("quota", "gemini")]
    assert "billing" in spoken[0] and brain_mod.LOST_LINE not in spoken


def test_a_vendor_server_error_says_it_is_not_answering(monkeypatch):
    _steps(monkeypatch, DOWN)
    b, spoken = _brain([])
    asyncio.run(b.turn("what is lantern doing"))
    assert spoken == ["Gemini is not answering right now. Try again in a minute."]


def test_a_send_that_went_through_is_never_followed_by_say_that_again(monkeypatch):
    sent = []

    async def do_send():
        sent.append("lighthouse")
        return {"sent_to": "lighthouse/main"}

    _steps(monkeypatch, vendors.Step([{"id": "a", "name": "send_to_claude_code",
                                       "args": {"session": "lighthouse", "message": "read FACT.md"}}]))
    b, spoken = _brain([], tools=[Tool("send_to_claude_code", do_send)])
    asyncio.run(b.turn("Ask lighthouse what the release codename is."))
    assert sent and spoken == [brain_mod.SENT_SLOW_LINE]


def test_a_send_that_went_and_one_refused_say_both_when_the_model_is_slow(monkeypatch):
    """QA round 2: "Switch to lighthouse", then a task for lighthouse and one for harbor: lighthouse's went, harbor's was
    refused (session mode), and the voice said only "The model took too long to answer. Say that again?"."""
    calls = [{"id": "a", "name": "send_to_claude_code", "args": {"session": "lighthouse", "message": "touch both-a.txt"}},
             {"id": "b", "name": "send_to_claude_code", "args": {"session": "harbor", "message": "touch both-b.txt"}}]
    _steps(monkeypatch, vendors.Step(calls))
    results = iter([{"sent_to": ["lighthouse/main"]}, {"error": "Not sent: session mode is pinned to lighthouse/main."}])

    async def send():
        return next(results)
    b, spoken = _brain([], tools=[Tool("send_to_claude_code", send)])
    asyncio.run(b.turn("Tell lighthouse to run touch both-a.txt, and tell harbor to run touch both-b.txt."))
    assert spoken == ["Sent to lighthouse. The part for harbor was not sent, and the model was too slow to say why."]


def test_a_rename_that_went_through_says_done(monkeypatch):
    async def rename():
        return {"renamed": "payments"}

    _steps(monkeypatch, vendors.Step([{"id": "a", "name": "rename_session", "args": {"session": "birch", "name": "payments"}}]))
    b, spoken = _brain([], tools=[Tool("rename_session", rename)])
    asyncio.run(b.turn("Rename birch to payments."))
    assert spoken == [brain_mod.DONE_SLOW_LINE]


def test_a_report_whose_turn_timed_out_is_tried_once_more(monkeypatch):
    monkeypatch.setattr(brain_mod, "UNASKED_RETRY_SECS", 0.0)
    _steps(monkeypatch, TimeoutError("gemini:x timed out"),
           vendors.Step([{"id": "s", "name": "speak", "args": {"text": "Lighthouse says the codename is Juniper."}}]))
    b, spoken = _brain([])

    async def go():
        await b.turn("[lighthouse finished its turn] The release codename is Juniper.")
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert spoken == ["Lighthouse says the codename is Juniper."]


def test_a_report_is_not_retried_after_the_user_spoke(monkeypatch):
    monkeypatch.setattr(brain_mod, "UNASKED_RETRY_SECS", 0.02)
    left = _steps(monkeypatch, TimeoutError("gemini:x timed out"))
    b, spoken = _brain([])

    async def go():
        await b.turn("[lighthouse finished its turn] The release codename is Juniper.")
        b.interrupt()  # the user started talking
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert spoken == [] and left == []


def note(d, text, name=""):
    d._note_problem(SimpleNamespace(record={"message": text, "name": name}))


def test_the_page_names_an_exhausted_quota_and_keeps_it_over_the_raw_errors_that_follow(d, monkeypatch):
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, f"brain failed: ClientError: {QUOTA}")
    note(d, "GeminiTTSService#0 error: TTS context 1b3e completed with no audio")
    shown = d.current_problem()
    assert shown == vendors.fault_help("quota", "gemini") and "RESOURCE_EXHAUSTED" not in shown
    assert d.vendor_fault() == {"vendor": "gemini", "ears": False, "kind": "quota"}


def test_ears_that_gave_up_reconnecting_say_so_and_stay_cannot_hear_until_a_new_call(d, monkeypatch):
    from pipecat.services.stt_service import STTService

    said = []

    async def say_exactly(line, tag):
        said.append(line)

    monkeypatch.setattr(d, "_say_exactly", say_exactly)
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    monkeypatch.setattr(d, "LOST_SETTLE_SECS", 0.0)
    # The second loss below waits its turn in this list: the next test's revived ears would take it up as their own.
    monkeypatch.setattr(d, "_lost_waiting", [])
    class GaveUp(STTService):
        is_usable = False

        async def run_stt(self, audio):
            yield None

    ears = GaveUp.__new__(GaveUp)
    ears._name = "SonioxSTTService#0"
    asyncio.run(d._service_lost(ears))
    note(d, "voice: SonioxSTTService#0 can no longer do its job")
    assert said == ["I can't hear you: the connection to Soniox dropped. I'm reconnecting; typing still works."]
    assert d.vendor_fault() == {"vendor": "soniox", "ears": True, "kind": "lost"}
    assert d.current_problem() == said[0]
    monkeypatch.setattr(d, "PROBLEM_SHOWN_SECS", 0.0)  # it lasts past the 90 s of an ordinary line
    assert d.current_problem() == said[0]
    asyncio.run(d._service_lost(ears))
    assert len(said) == 1  # once


def test_the_quota_line_ends_when_the_brain_answers_again(d, monkeypatch):
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, f"brain failed: ClientError: {QUOTA}")
    assert d.vendor_fault()["kind"] == "quota"
    d._brain_answered()
    assert d.vendor_fault() is None and d.current_problem() is None


def test_a_service_still_reconnecting_changes_nothing(d, monkeypatch):
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    asyncio.run(d._service_lost(SimpleNamespace(is_usable=True)))
    assert d.state.lost is None and d.vendor_fault() is None


def test_a_brain_error_logged_with_no_setup_names_no_vendor_and_raises_nothing(monkeypatch):
    """The log sink asks which vendor the brain is. With no key at all, setup() raises SystemExit (for the daemon's
    start); from a log line it ended the test run on CI's keyless machine."""
    import daemon

    def no_setup(front):
        raise vendors.MissingKey("CLAUDE_VOICE_READER: no key found")
    monkeypatch.setattr(vendors, "resolve", no_setup)
    monkeypatch.setattr(daemon, "_setup", None)
    assert daemon._brain_vendor() == ""


def test_a_fault_or_a_refused_key_shown_with_no_setup_still_answers_the_status(monkeypatch, tmp_path):
    """/voice/status reads both while their line is shown. With no key at all, setup() raised SystemExit there: on CI's
    keyless machine a fault an earlier test left within its 90 s made test_http's status calls answer 500 (v0.11.0's tag)."""
    import daemon

    def no_setup(front):
        raise vendors.MissingKey("CLAUDE_VOICE_READER: no key found")
    monkeypatch.setattr(vendors, "resolve", no_setup)
    monkeypatch.setattr(daemon, "_setup", None)
    monkeypatch.setattr(daemon.state, "lost", None)
    monkeypatch.setattr(daemon, "_fault", (daemon.time.time(), "quota", "gemini"))
    assert daemon.vendor_fault() == {"vendor": "gemini", "ears": False, "kind": "quota"}
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    vendors.note_refused("gemini")
    monkeypatch.setattr(daemon, "_problem", (0.0, ""))
    monkeypatch.setattr(daemon, "_fault", (0.0, "", ""))
    monkeypatch.setattr(daemon, "_refusal", (daemon.time.time(), "gemini"))
    assert daemon.key_refused() == {"vendor": "gemini", "ears": False}


def test_a_refused_ears_key_is_still_said_ten_minutes_on_and_after_the_call(d, monkeypatch, tmp_path):
    """The line lasted 90 s; then the page went back to Listening over ears that could not hear, and no later error
    renewed it (a refusal brings no reconnect)."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, "SonioxSTTService#0 error: Invalid API key")
    assert d.key_refused() == {"vendor": "soniox", "ears": True}
    monkeypatch.setattr(d, "_problem", (d._problem[0] - 600, d._problem[1]))  # ten minutes later
    assert d.key_refused() == {"vendor": "soniox", "ears": True}
    assert d.current_problem() == vendors.refused_help("soniox")
    d._call_ended()  # the next call would be as deaf: said until the key is saved again (tests/test_refused_key_start.py)
    assert d.key_refused() == {"vendor": "soniox", "ears": True} and d.current_problem() == vendors.refused_help("soniox")
    vendors.clear_refused("soniox")
    assert d.key_refused() is None and d.current_problem() is None


def test_a_refused_key_line_ends_when_a_new_key_is_saved(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    note(d, "SonioxSTTService#0 error: Invalid API key")
    monkeypatch.setattr(d, "_problem", (d._problem[0] - 600, d._problem[1]))
    vendors.clear_refused("soniox")  # pointe key soniox saved a new one
    assert d.key_refused() is None


@pytest.mark.parametrize("logged, shown", [
    ("brain failed: APITimeoutError: Request timed out.", "Gemini took too long to answer. Say it again."),
    ("brain failed: APIConnectionError: Connection error.",
     "Gemini could not be reached: check this computer's network, then say it again."),
    ("brain failed: KeyError: 'choices'", "Gemini could not answer. Say it again in a moment."),
    ("notes on lantern failed: TimeoutError",
     "The notes on lantern could not be updated (it took too long): Pointe tries again when the session changes."),
    ("inbox post to lantern failed: [Errno 61] Connection refused",
     "A message to lantern did not arrive. Send it again, or check that the session still runs."),
    ("the call could not start: there is no Soniox key on this computer (pointe key soniox saves one)",
     "The call could not start: there is no Soniox key on this computer (pointe key soniox saves one)"),
])
def test_known_errors_are_shown_in_words_never_the_librarys_text(d, monkeypatch, logged, shown):
    """The page showed "brain failed: APITimeoutError: …" as its problem line."""
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, logged)
    assert d.current_problem() == shown


@pytest.mark.parametrize("logged", ["relevance check failed; refusing", "tool send_to_claude_code failed: KeyError: 'x'",
                                    "night shift keeper failed: ValueError: bad entry", "housekeeping: the sweep failed; tried again in 5 s"])
def test_an_internal_error_is_not_a_line_for_a_person(d, monkeypatch, logged):
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, logged)
    assert d.current_problem() is None


class InternalServerError(Exception):  # anthropic's and openai's SDK name for a 500
    pass


class OverloadedError(Exception):  # anthropic's for a 529
    pass


@pytest.mark.parametrize("error, want", [
    (DOWN, ("down", "")),  # google-genai: "{code} {STATUS}. {...}"
    (InternalServerError("Error code: 500 - {'type': 'error', 'error': {'type': 'api_error', 'message': 'Internal server "
                         "error'}}"), ("down", "")),
    (OverloadedError("Error code: 529 - {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}"),
     ("down", "")),
    ("GeminiSTTService#0 error: 503 UNAVAILABLE. The model is overloaded.", ("down", "gemini")),
    ('DeepgramHttpTTSService#0 error: Error getting audio: HTTP 500: {"err_code":"INTERNAL"}', ("down", "deepgram")),
    ("CartesiaHttpTTSService#0 error: Cartesia API error (status 502): bad gateway", ("down", "cartesia")),
    ("HTTP 503 soniox", ("down", "soniox")),  # keys.check's own line for an audio vendor's answer
], ids=["gemini-sdk", "anthropic-500", "anthropic-529", "gemini-ears", "deepgram", "cartesia", "key-check"])
def test_a_vendors_own_server_error_is_a_fault(error, want):
    assert vendors.fault(error) == want


@pytest.mark.parametrize("line", [
    "channel lantern/send -> 500: <html><title>500 Internal Server Error</title></html>",  # a session's own channel
    "inbox post to gemini-docs failed: 500",  # a session named after a vendor is still not the vendor
    "tool send_to_claude_code failed: ValueError: expected 503 items",
    "night shift: the report of harbor was not handled: RuntimeError: exit status 500",
])
def test_pointes_own_lines_with_a_5xx_in_them_are_not_a_vendor_outage(d, monkeypatch, line):
    """Any line with "500" in it was called a vendor outage: a session's channel answering 500 showed "The model is not
    answering (an error on its side)" on the page."""
    assert vendors.fault(line) is None
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, line)
    assert d.vendor_fault() is None and "not answering" not in (d.current_problem() or "")


class RateLimitError(Exception):  # anthropic's and openai's SDK name for a 429
    pass


@pytest.mark.parametrize("error, want", [
    (RateLimitError("Error code: 429 - {'type': 'error', 'error': {'type': 'rate_limit_error', 'message': 'Number of "
                    "request tokens has exceeded your per-minute rate limit'}}"), ("rate", "")),
    (RateLimitError("Error code: 429 - {'error': {'message': 'Rate limit reached for gpt-6-sol', 'type': 'requests', "
                    "'code': 'rate_limit_exceeded'}}"), ("rate", "")),
    ("Error code: 429 - rate_limit_error from anthropic", ("rate", "anthropic")),
    ('DeepgramHttpTTSService#0 error: Error getting audio: HTTP 429: {"err_code":"TOO_MANY_REQUESTS"}', ("rate", "deepgram")),
    ("CartesiaHttpTTSService#0 error: Cartesia API error (status 429): slow down", ("rate", "cartesia")),
    ("SonioxSTTService#0 error: Error: 429 (_receive_messages) - Too many requests.", ("rate", "soniox")),
    ("HTTP 429 elevenlabs", ("rate", "elevenlabs")),  # keys.check's own line for an audio vendor's answer
], ids=["anthropic", "openai", "anthropic-line", "deepgram", "cartesia", "soniox", "key-check"])
def test_a_vendors_own_rate_limit_is_a_fault(error, want):
    assert vendors.fault(error) == want


@pytest.mark.parametrize("line", [
    "channel lantern/send -> 429: <html><title>429 Too Many Requests</title></html>",  # a session's own channel
    "inbox post to gemini-docs failed: 429",  # a session named after a vendor is still not the vendor
    "tool send_to_claude_code failed: RuntimeError: GitHub API rate limit exceeded for 203.0.113.7",
    "night shift: the report of harbor was not handled: ValueError: expected 429 lines",
])
def test_pointes_own_lines_with_a_429_in_them_are_not_a_vendor_rate_limit(d, monkeypatch, line):
    """Any line with "429", "rate limit" or "too many requests" in it was a vendor limiting the key: the page said "The
    model is limiting how often this key may call it" over a session's own error."""
    assert vendors.fault(line) is None
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, line)
    assert d.vendor_fault() is None and "limiting" not in (d.current_problem() or "")


class BadRequestError(Exception):  # anthropic's SDK name for a 400, which its out-of-credit answer is
    pass


@pytest.mark.parametrize("error, want", [
    (QUOTA, ("quota", "")),  # google-genai: "429 RESOURCE_EXHAUSTED. ... quota ... billing details"
    ("GeminiSTTService#0 error: 429 RESOURCE_EXHAUSTED", ("quota", "gemini")),
    (RateLimitError("Error code: 429 - {'error': {'message': 'You exceeded your current quota, please check your plan and "
                    "billing details.', 'type': 'insufficient_quota', 'code': 'insufficient_quota'}}"), ("quota", "")),
    (BadRequestError("Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': 'Your "
                     "credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or "
                     "purchase credits.'}}"), ("quota", "anthropic")),  # its own words name it
    ('ElevenLabsHttpTTSService#0 error: ElevenLabs API error: {"detail":{"status":"quota_exceeded","message":"This request '
     'exceeds your quota of 10000."}}', ("quota", "elevenlabs")),
    ("HTTP 402 deepgram", ("quota", "deepgram")),  # keys.check's line for Payment Required
], ids=["gemini-sdk", "gemini-ears", "openai", "anthropic-credit", "elevenlabs", "key-check-402"])
def test_a_vendors_own_quota_or_credit_answer_is_a_fault(error, want):
    assert vendors.fault(error) == want


@pytest.mark.parametrize("line", [
    "tool send_to_claude_code failed: OSError: [Errno 122] Disk quota exceeded",
    "inbox post to billing-api failed: [Errno 61] Connection refused",  # a session named billing
    "notes on credit-balance-report failed: TimeoutError",
    "night shift: the report of harbor was not handled: RuntimeError: the GitHub billing plan has no seats left",
    "inbox post to gemini-quota failed: 402",  # a session named after a vendor is still not the vendor
])
def test_pointes_own_lines_about_quota_or_billing_are_not_a_vendor_quota(d, monkeypatch, line):
    """Any line with "quota", "billing" or "credit balance" in it was a vendor's quota used up: a session named billing,
    or a tool's disk quota, made the page say to turn on billing for the key."""
    assert vendors.fault(line) is None
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, line)
    assert d.vendor_fault() is None and "turn on billing" not in (d.current_problem() or "")


# ---------- a refusal of one vendor's key never hides another vendor's trouble ----------

def _another_refused(d, monkeypatch, tmp_path):
    """A Gemini checker key refused earlier in the call; the ears are Soniox (the fixture's setup)."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    d._note_problem(SimpleNamespace(record={"message": vendors.refused_help("gemini"), "name": "vendors"}))
    assert d.key_refused() == {"vendor": "gemini", "ears": False}


def test_ears_that_drop_while_another_vendors_refusal_is_shown_are_still_said_and_revived(d, monkeypatch, tmp_path):
    from pipecat.services.stt_service import STTService

    _another_refused(d, monkeypatch, tmp_path)
    said = []

    async def say_exactly(line, tag):
        said.append(line)

    monkeypatch.setattr(d, "_say_exactly", say_exactly)
    monkeypatch.setattr(d, "LOST_SETTLE_SECS", 0.0)
    monkeypatch.setattr(d, "REVIVE_WAITS", (0.01,))
    monkeypatch.setattr(d, "REVIVE_SETTLE_SECS", 0.01)
    monkeypatch.setattr(d, "_lost_waiting", [])
    monkeypatch.setattr(d.state, "conn", SimpleNamespace())

    class Ears(STTService):
        is_usable = property(lambda self: self._usable)

        async def set_usable(self, value):
            self._usable = value

        async def _do_reconnect(self):
            self.tries += 1

        async def run_stt(self, audio):
            yield None

    ears = Ears.__new__(Ears)
    ears._name, ears._usable, ears.tries = "SonioxSTTService#0", False, 0

    async def call():
        await d._service_lost(ears)
        assert d.current_problem() == said[0] and d.vendor_fault()["vendor"] == "soniox"
        assert d.key_refused() is None, "the screen says Cannot hear you, not Fix the Gemini key"
        for _ in range(200):
            if d.state.lost is None:
                break
            await asyncio.sleep(0.01)

    asyncio.run(call())
    assert said == ["I can't hear you: the connection to Soniox dropped. I'm reconnecting; typing still works.",
                    "I can hear you again."]
    assert ears.tries >= 1 and ears.is_usable
    assert d.current_problem() == vendors.refused_help("gemini"), "back to the refusal, which no reconnect fixes"
    assert d.key_refused() == {"vendor": "gemini", "ears": False}


def test_another_vendors_fault_is_said_over_a_refusal_then_the_refusal_comes_back(d, monkeypatch, tmp_path):
    _another_refused(d, monkeypatch, tmp_path)
    note(d, "ElevenLabsHttpTTSService#0 error: ElevenLabs API error: HTTP 500 internal")
    assert d.current_problem() == vendors.fault_help("down", "elevenlabs")
    assert d.vendor_fault()["vendor"] == "elevenlabs" and d.key_refused() is None
    monkeypatch.setattr(d, "_problem", (d._problem[0] - 600, d._problem[1]))
    monkeypatch.setattr(d, "_fault", (d._fault[0] - 600, *d._fault[1:]))
    assert d.current_problem() == vendors.refused_help("gemini") and d.key_refused()["vendor"] == "gemini"


def test_the_refused_vendors_own_follow_on_errors_do_not_replace_its_line(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    note(d, "SonioxSTTService#0 error: Invalid API key")
    note(d, "SonioxSTTService#0 error: HTTP 500 after the refusal")
    assert d.current_problem() == vendors.refused_help("soniox") and d.vendor_fault() is None


def test_ears_whose_own_key_is_refused_while_they_come_back_stop_trying_and_say_the_refusal(d, monkeypatch, tmp_path):
    from pipecat.services.stt_service import STTService

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "_fault", (0.0, "", ""))
    monkeypatch.setattr(d, "_say_exactly", lambda line, tag: asyncio.sleep(0))
    monkeypatch.setattr(d, "LOST_SETTLE_SECS", 0.0)
    monkeypatch.setattr(d, "REVIVE_WAITS", (0.01,))
    monkeypatch.setattr(d, "_lost_waiting", [])
    monkeypatch.setattr(d.state, "conn", SimpleNamespace())

    class Ears(STTService):
        is_usable = False
        tries = 0

        async def set_usable(self, value):
            pass

        async def _do_reconnect(self):
            self.tries += 1
            raise ConnectionError("cannot connect")

        async def run_stt(self, audio):
            yield None

    ears = Ears.__new__(Ears)
    ears._name = "SonioxSTTService#0"

    async def call():
        await d._service_lost(ears)
        await asyncio.sleep(0.05)
        note(d, "SonioxSTTService#0 error: Invalid API key")
        await asyncio.sleep(0.05)
        tries = ears.tries
        await asyncio.sleep(0.05)
        return tries

    tries = asyncio.run(call())
    assert ears.tries == tries, "no reconnect can fix a refused key"
    assert d.state.lost is None and d.current_problem() == vendors.refused_help("soniox")
    assert d.key_refused() == {"vendor": "soniox", "ears": True}


# ---------- why a call ended or never started, in words: never Python's own text ----------

@pytest.mark.parametrize("error", [
    KeyError("'transcript_path'"),
    AttributeError("'NoneType' object has no attribute 'push_frame'"),
    RuntimeError("Task <Task pending name='Task-12' coro=<run_call() running at /Users/someone/pointe/daemon.py:14890>>"),
])
def test_an_unexpected_error_never_reaches_the_screen_word_for_word(d, monkeypatch, error):
    """The handler wraps the whole call, so a crash mid-call read "The call did not connect: 'NoneType' object has no
    attribute 'push_frame'", path and all."""
    monkeypatch.setattr(vendors, "has", lambda v: True)
    why = d._call_failed(error)
    assert str(error).strip("'\"")[:12] not in why and "/Users" not in why
    assert "pointe log" in why


def test_pointes_own_reasons_and_a_network_failure_are_said(d, monkeypatch):
    monkeypatch.setattr(vendors, "has", lambda v: True)
    assert d._call_failed(SystemExit("CLAUDE_VOICE_EARS=cartesia: unknown vendor. Choose from: soniox")) == \
        "CLAUDE_VOICE_EARS=cartesia: unknown vendor. Choose from: soniox"  # Pointe's own words for a setting
    assert "network" in d._call_failed(ConnectionError("[Errno 61] Connect call failed ('api.soniox.com', 443)"))


@pytest.mark.parametrize("phone, hello, device", [(True, {}, "the iPhone"), (False, {"device": "Mac"}, "the Mac app"),
                                                  (False, {}, "a page")])
def test_a_second_client_is_told_where_the_call_is(d, monkeypatch, phone, hello, device):
    monkeypatch.setattr(d.state, "phone_socket", object() if phone else None)
    monkeypatch.setattr(d.state, "call_socket", object())
    monkeypatch.setattr(d.state, "call_client", SimpleNamespace(client=hello))
    assert d._busy_reason() == f"a call is already up on {device}"


def test_a_refusal_said_again_does_not_take_the_line_back_from_another_vendors_newer_fault(d, monkeypatch, tmp_path):
    """Each step of the brain says its refusal again: the line went back to it while another vendor's fault was new."""
    _another_refused(d, monkeypatch, tmp_path)  # the Gemini key
    note(d, "ElevenLabsHttpTTSService#0 error: ElevenLabs API error: HTTP 500 internal")
    d._note_problem(SimpleNamespace(record={"message": vendors.refused_help("gemini"), "name": "vendors"}))
    assert d.current_problem() == vendors.fault_help("down", "elevenlabs")


def test_a_loss_whose_vendor_cannot_be_named_is_still_said(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d.state, "lost", {"vendor": "", "ears": True, "kind": "lost", "line": "I can't hear you."})
    assert d.current_problem() == "I can't hear you." and d.vendor_fault()["kind"] == "lost"


def test_a_loss_already_shown_gives_way_when_its_own_key_is_then_refused(d, monkeypatch, tmp_path):
    """The ears dropped and were being brought back; then their vendor refused the key: the screen says the refusal
    and Fix the key, not that the link dropped."""
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d.state, "lost", {"vendor": "soniox", "ears": True, "kind": "lost", "line": "I can't hear you."})
    note(d, "SonioxSTTService#0 error: Invalid API key")
    assert d.current_problem() == vendors.refused_help("soniox") and d.vendor_fault() is None
    assert d.key_refused() == {"vendor": "soniox", "ears": True}


def test_ears_whose_own_key_was_refused_are_not_called_dropped(d, monkeypatch, tmp_path):
    from pipecat.services.stt_service import STTService

    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    monkeypatch.setattr(d, "LOST_SETTLE_SECS", 0.0)
    monkeypatch.setattr(d, "_lost_waiting", [])
    said = []
    monkeypatch.setattr(d, "_say_exactly", lambda line, tag: said.append(line) or asyncio.sleep(0))
    note(d, "SonioxSTTService#0 error: Invalid API key")

    class GaveUp(STTService):
        is_usable = False

        async def run_stt(self, audio):
            yield None

    ears = GaveUp.__new__(GaveUp)
    ears._name = "SonioxSTTService#0"
    asyncio.run(d._service_lost(ears))
    assert said == [] and d.state.lost is None and d.current_problem() == vendors.refused_help("soniox")


@pytest.mark.parametrize("line, name, vendor", [
    ("WebsocketTTSService#0 exception: server rejected WebSocket connection: HTTP 401", "pipecat.services.elevenlabs.tts",
     "elevenlabs"),  # only the module names the vendor
    ("STTService#0 error: invalid api key", "pipecat.services.stt_service", "soniox"),  # the call's ears (the fixture's)
    ("TTSService#0 error: invalid api key", "pipecat.services.tts_service", "elevenlabs"),  # the call's voice
])
def test_a_vendor_refusal_whose_line_names_no_vendor_is_its_services(d, monkeypatch, tmp_path, line, name, vendor):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    note(d, line, name=name)
    assert set(vendors.refused()) == {vendor} and d.key_refused()["vendor"] == vendor


def test_a_call_that_could_not_start_on_a_refused_key_remembers_it(d, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(vendors, "has", lambda v: True)
    why = d._call_failed(RuntimeError("SonioxSTTService: Error: 401 - Incorrect API key provided"))
    assert why == "the Soniox key was refused (pointe key soniox)" and set(vendors.refused()) == {"soniox"}


def test_an_unreadable_key_and_a_local_file_error_are_not_called_the_network(d, monkeypatch):
    monkeypatch.setattr(vendors, "has", lambda v: True)
    locked = vendors.KeyUnreadable("Pointe: Soniox", "the Keychain is locked")
    locked.vendor = "soniox"
    assert d._call_failed(locked) == vendors.unreadable_voice(locked)["line"][:123]
    assert "network" not in d._call_failed(FileNotFoundError(2, "No such file or directory", "/tmp/model.bin"))
    assert "network" not in d._call_failed(OSError(28, "No space left on device", "/tmp/model.bin"))
    assert "network" in d._call_failed(TimeoutError())


def test_a_machine_that_is_offline_is_told_to_check_its_network(d, monkeypatch):
    import errno

    import aiohttp

    monkeypatch.setattr(vendors, "has", lambda v: True)
    for error in (OSError(errno.ENETUNREACH, "Network is unreachable"), OSError(errno.EHOSTUNREACH, "No route to host"),
                  aiohttp.ClientConnectionError("Cannot connect to host api.soniox.com:443"), ConnectionResetError()):
        assert "network" in d._call_failed(error), error
