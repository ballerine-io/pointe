"""A spoken reply never holds a code block, a diff or a long list of paths (NEXT.md L10, guards.code_in_speech).

Reading code aloud is a top complaint about voice modes (research/voice-complaints, #9). Such a reply is refused and the
model asked again with the reason; a second one with code is said without it, in code, so no third model step stands
between the user and an answer and the code is still never read. Markdown bullets, a session's name ("atlas/main") and
one or two file names are not code. Synthetic replies throughout.

uv run pytest -q tests/test_no_code_spoken.py
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]

import guards  # noqa: E402

FENCED = "Here is the fix:\n```python\ndef retry(n):\n    return n + 1\n```\nIt adds one retry."
TILDES = "The config is now:\n~~~\nretries: 3\n~~~"
DIFF = "The change:\n-    timeout = 30\n+    timeout = 60\nThat doubles the wait."
GIT_DIFF = "diff --git a/billing/retry.py b/billing/retry.py\n@@ -1,3 +1,3 @@\n context"
PATHS = "It touched billing/retry.py, billing/tests/test_retry.py, docs/billing.md and ops/deploy.yaml."
DEEP_PATHS = "It changed src/api/routes, src/api/handlers and src/web/views/pages."


@pytest.mark.parametrize("said, what", [(FENCED, "a code block"), (TILDES, "a code block"), (DIFF, "a diff"),
                                        (GIT_DIFF, "a diff"), (PATHS, "a list of 4 paths"),
                                        (DEEP_PATHS, "a list of 3 paths")])
def test_these_hold_code(said, what):
    assert guards.code_in_speech(said) == what


@pytest.mark.parametrize("said", [
    "Billing is done. The retry fix is in and all checks pass.",
    "Three things:\n- the tests pass\n- the docs are updated\n- the deploy waits on you",  # markdown bullets
    "atlas/main finished, and billing/dev is still running the suite.",  # sessions, by name
    "It changed retry.py and its test.",  # one or two files: said as words (brain.spoken_code)
    "The timeout went from 30 to 60 seconds, a 2-3 minute wait at most.",
    "Cost is -5% this month, +3% last month.",
    "Conversion moved:\n+3% on the checkout page\n-2% on the cart page",  # a list of changes, not a diff
    "It runs on Next.js, Node.js and Vue.js.",  # products, not files
    "It shipped 12/01/2026, the fix 12/03/2026 and the docs 12/05/2026.",  # dates, not paths
    "Votes so far:\n+1 on the retry fix\n-1 on the rename",  # votes, not a diff
])
def test_these_do_not(said):
    assert guards.code_in_speech(said) is None


def test_what_is_left_without_the_code_keeps_its_substance_and_no_dangling_lead_in():
    assert guards.without_code(FENCED) == "The code is in the session.\nIt adds one retry."
    assert guards.without_code(DIFF) == "The change: timeout 30 to 60.\nThat doubles the wait."
    assert guards.without_code("-retries = 2\n+retries = 3\n-backoff(1.5)\n+backoff(2.0)") == \
        "The change: retries 2 to 3; backoff 1.5 to 2.0."
    assert guards.without_code("Here:\n-x = compute(a, b)\n+x = await compute_all(a, b, c)") == \
        "It changes 2 lines; the diff is in the session."
    assert guards.without_code(PATHS) == "That names 4 files; the list is in the session."
    assert guards.without_code("Done. " + PATHS + " All green.") == \
        "Done. That names 4 files; the list is in the session. All green."


def _brain(monkeypatch, replies: list):
    import brain as brain_module

    spoken, steps = [], []

    async def speak(text, request_id=None):
        spoken.append(text)

    async def step(choice, instructions, messages, decls):
        steps.append(messages[-1].get("results") or messages[-1].get("content"))
        return SimpleNamespace(calls=[{"id": f"c{len(steps)}", "name": "speak", "args": {"text": replies.pop(0)}}],
                               said="", raw=None, vendor="fake", usage={})

    monkeypatch.setattr(brain_module.vendors, "step", step)
    b = brain_module.Brain("fake:model", "instructions", [], lambda: "[right now] billing: the retry fix adds one retry, "
                           "the change doubles the wait from 30 to 60", speak, None)
    b.may_stay_silent = lambda: False
    return b, spoken, steps


def test_a_reply_with_a_code_block_is_refused_and_asked_again(monkeypatch):
    b, spoken, steps = _brain(monkeypatch, [FENCED, "The fix adds one retry."])
    asyncio.run(b.turn("What did billing change?"))
    assert spoken == ["The fix adds one retry."] and len(steps) == 2
    refusal = steps[1][0]["result"]["error"]
    assert "a code block" in refusal and "plain words" in refusal


def test_a_second_reply_with_code_is_said_without_it_and_no_third_step_runs(monkeypatch):
    b, spoken, steps = _brain(monkeypatch, [DIFF, DIFF])
    asyncio.run(b.turn("What did billing change?"))
    assert len(steps) == 2 and len(spoken) == 1
    assert "timeout = " not in spoken[0] and "doubles the wait" in spoken[0]


def test_code_and_nothing_else_twice_says_that_it_is_code(monkeypatch):
    only = "```\nretries: 3\n```"
    b, spoken, _ = _brain(monkeypatch, [only, only])
    asyncio.run(b.turn("Show me the config"))
    assert spoken == [guards.CODE_LEFT_OUT] and "retries" not in spoken[0]


def test_a_first_sentence_that_is_a_path_list_is_not_said_ahead_of_the_check(monkeypatch):
    from test_latency import _streaming_brain

    reply = "It touched billing/retry.py, billing/tests/test_retry.py and docs/billing.md. All checks pass."
    b, events, steps = _streaming_brain(monkeypatch, [reply, "The retry fix is in and all checks pass."],
                                        known="The retry fix is in and all checks pass.")
    asyncio.run(b.turn("What did billing change?"))
    assert not [e for e in events if e[0] in ("first", "rest")]  # nothing of the list was heard as words either
    assert events[-1] == ("speak", "The retry fix is in and all checks pass.") and len(steps) == 2



def test_hebrew_code_twice_says_in_hebrew_that_it_is_code(monkeypatch):
    only = "הנה הקוד:\n```\nretries: 3\n```"
    b, spoken, _ = _brain(monkeypatch, [only, only])
    asyncio.run(b.turn("תקריא לי את הקונפיג"))
    assert spoken == [guards.CODE_LEFT_OUT_HE]


def test_in_hebrew_the_code_is_said_to_be_code_once_and_the_prose_stays():
    reply = "הנה התיקון:\n```\nretries: 3\n```\nזה מוסיף ניסיון אחד.\n-timeout = 30\n+timeout = 60"
    assert guards.without_code(reply, hebrew=True) == f"{guards.CODE_LEFT_OUT_HE}\nזה מוסיף ניסיון אחד."



@pytest.mark.parametrize("diff", [
    "-API_KEY = 'oldvalue12'\n+API_KEY = 'newvalue34'",  # named like a credential
    "-db_password: hunter2old\n+db_password: hunter2new",
    "-client.set_key('oldvalue12')\n+client.set_key('newvalue34')",  # named so, in a form the mask does not know
    "-value = sk-proj-abcdefghijklmnopqrstuvwx\n+value = sk-proj-zyxwvutsrqponmlkjihgfedc",  # looks like one (readout.mask)
])
def test_a_diff_that_changes_a_credential_is_never_said_by_value(diff):
    said = guards.without_code(diff)
    assert said == "It changes 2 lines; the diff is in the session.", said


@pytest.mark.parametrize("diff,said", [
    ("-author = old_name\n+author = new_name", "The change: author old_name to new_name."),
    ("-authority = 2\n+authority = 3", "The change: authority 2 to 3."),
    ("-authored_by = ann\n+authored_by = bea", "The change: authored by ann to bea."),
])
def test_a_name_that_only_starts_like_auth_is_said(diff, said):
    """"auth" names a credential (auth_token, oauth, AUTH, authorization); "author" does not."""
    assert guards.without_code(diff) == said


@pytest.mark.parametrize("name", ["auth", "AUTH_HEADER", "oauth", "authToken", "authorization", "Authorisation",
                                  "authorized_pin", "authorize_code", "authorizer_pass", "AUTHORISED_KEYS"])
def test_a_name_that_is_auth_is_never_said_by_value(name):
    assert guards.without_code(f"-{name} = old12\n+{name} = new34") == "It changes 2 lines; the diff is in the session."


def test_in_hebrew_a_path_list_is_said_in_hebrew():
    reply = "נגעתי ב-billing/retry.py, billing/tests/test_retry.py ו-docs/billing.md. הכול עובר."
    said = guards.without_code(reply, hebrew=True)
    assert "files" not in said and "billing/" not in said and said.endswith("הכול עובר.")
