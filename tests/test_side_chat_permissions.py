"""A permission prompt during a side chat (docs/features/side-chat.md, 1.3): it goes to the user, the chat sends nothing
while it waits, the other participant never sees it, a scoped yes approves nothing in it, focus never holds it, and no
side chat code can answer one. The bottom line's turn can send nothing.

    uv run pytest -q tests/test_side_chat_permissions.py
"""

import asyncio
import inspect
import re
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe.api import sidechat as sidechat_api  # noqa: E402
from test_orchestrator import Params, d, model_says  # noqa: E402,F401
from test_side_chat_daemon import START, answer, ask, rig, started, to, turn  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]
REQUEST = "Bash: git push origin main\n{\"command\": \"git push origin main\"}"


def _prompt(session, rid="p1"):
    session.permission_id, session.permission_full, session.permission_text = rid, REQUEST, REQUEST


def test_no_message_goes_while_a_participants_prompt_waits_and_the_other_never_sees_it(rig):
    async def go():
        await started(rig)
        _prompt(rig.shop)
        await rig.side.tick()
        assert rig.side.current.state == "waiting_user"
        await turn(rig, rig.billing, "Here is the plan.")
        assert to(rig, "s1") == [], "nothing goes while shop's prompt waits"
        rig.shop.permission_id = None
        await rig.side.tick()

    asyncio.run(go())
    (sent,) = to(rig, "s1")
    assert '"Here is the plan."' in sent
    for _, text in rig.sent:
        assert "git push origin main" not in text, "a prompt's text never travels in the chat"


def test_a_turn_held_for_a_prompt_costs_no_reader_call(rig):
    async def go():
        await started(rig)
        _prompt(rig.shop)
        await rig.side.tick()
        await turn(rig, rig.billing, "Here is the plan.")

    asyncio.run(go())
    assert rig.digested == [] and to(rig, "s1") == []


def test_with_the_voice_lock_on_a_held_messages_yes_must_be_the_owners(rig, monkeypatch):
    d = rig.d

    async def go():
        await started(rig)
        await turn(rig, rig.billing, "Approve the migration, please.")
        monkeypatch.setattr(d, "lock_level", lambda: "approvals")
        monkeypatch.setattr(d.VOICE, "confident", lambda verdict: False)
        await answer(rig)

    asyncio.run(go())
    assert to(rig, "s1") == [] and rig.side.current.state == "waiting_yes"


def test_the_clock_stops_while_a_prompt_waits(rig):
    async def go():
        chat = await started(rig)
        _prompt(rig.billing)
        await rig.side.tick()
        chat.prompt_since -= 200  # it waited 200 s
        rig.billing.permission_id = None
        await rig.side.tick()
        return chat

    chat = asyncio.run(go())
    assert chat.elapsed(rig.side.host.clock()) < 5


def test_a_participants_prompt_is_never_held_by_focus(rig, monkeypatch):
    d = rig.d
    held, said = [], []
    monkeypatch.setattr(d, "_hold_approval", lambda s: held.append(s.name))
    monkeypatch.setattr(d, "say", lambda text: said.append(str(text)) or asyncio.sleep(0))
    d.REGISTRY.mode = "session"
    d.REGISTRY.set_active("b1")
    _prompt(rig.shop)
    asyncio.run(d._announce_permission(rig.shop))
    assert held == ["shop"], "out of focus and not in a chat: held, as before"

    async def go():
        held.clear()
        await started(rig)
        await d._announce_permission(rig.shop)

    asyncio.run(go())
    assert held == [] and any("shop is waiting for a permission" in t for t in said)


def test_a_scoped_yes_approves_nothing_for_a_participant(rig, monkeypatch):
    d = rig.d
    applied = []

    async def apply(*a, **k):
        applied.append(a)
        return True

    monkeypatch.setattr(d, "_apply_answer", apply)
    monkeypatch.setattr(d, "SCOPES", d.scoped_yes.Scopes())
    _prompt(rig.shop)
    rig.shop.permission_exact = REQUEST
    d.SCOPES.grant(rig.shop, REQUEST, "p0", d.lock_level(), REQUEST)  # "yes for this session" to the same request
    assert asyncio.run(d._approved_again(rig.shop, "p1", "Bash")) is True and len(applied) == 1  # with no chat
    applied.clear()

    async def go():
        await started(rig)
        return await d._approved_again(rig.shop, "p1", "Bash")

    assert asyncio.run(go()) is False and applied == []


def test_no_side_chat_code_can_answer_a_request(rig):
    d = rig.d
    forbidden = ("_apply_answer", "_deliver_verdict", "_deliver_remote", "permission_answer.set_result", "/verdict",
                 "/voice/approve", "SCOPES.grant")
    ours = {n: inspect.getsource(f) for n, f in vars(d).items() if inspect.isfunction(f) and f.__module__ == d.__name__
            and re.match(r"_?side_", n)}
    assert len(ours) >= 10, sorted(ours)
    api_source = (ROOT / "pointe" / "api" / "sidechat.py").read_text()
    for name, source in [*ours.items(), ("api/sidechat.py", api_source)]:
        for word in forbidden:
            assert word not in source, (name, word)
    assert not re.search(r"^\s*from pointe(?:\.\w+)* import .*\b(?:guards|approvals|scoped_yes)\b", api_source, re.M)
    assert inspect.getsource(sidechat_api).count("import ") < 20


def test_the_bottom_lines_turn_cannot_send(rig, monkeypatch):
    """The brain, on the bottom line's update, tries a send. The last words of the user's were the yes to the read-back:
    spent on it, they authorize no send. The same send after new words of the user's goes (the check is not blind)."""
    d = rig.d

    async def relevant(*a, **k):
        return True

    monkeypatch.setattr(d, "_is_current_request", relevant)

    async def go():
        await d.on_user_utterance(START)
        p = Params()
        await d.side_chat_tool(p)
        await model_says(d)
        d.state.last_user_speech_at = time.time()  # the spoken yes, heard
        d.state.last_utterance = "yes"
        assert await answer(rig)
        await turn(rig, rig.billing, "Agreed.\nSIDE CHAT: done")
        before = list(rig.sent)
        p = Params(message="Push the branch to main.", session="shop")
        await d.send_to_claude_code(p)
        refused = (p.results[0], list(rig.sent) == before)
        await d.on_user_utterance("push the branch to main in shop")
        p = Params(message="Push the branch to main.", session="shop")
        await d.send_to_claude_code(p)
        return refused, p.results[0]

    (first, nothing_sent), second = asyncio.run(go())
    assert first["error"].startswith("Not sent, because the user has not asked for anything new") and nothing_sent, first
    assert "sent_to" in second, second


def test_a_turn_a_chat_message_started_keeps_its_prompts_from_a_scoped_yes_after_the_chat_ends(rig, monkeypatch):
    d = rig.d
    applied = []

    async def apply(*a, **k):
        applied.append(a)
        return True

    monkeypatch.setattr(d, "_apply_answer", apply)
    monkeypatch.setattr(d, "SCOPES", d.scoped_yes.Scopes())

    async def go():
        await started(rig)
        await turn(rig, rig.billing, "Please run the migration on your side.")  # shop's turn: started by the chat
        await rig.side.stop("voice")
        _prompt(rig.shop)
        rig.shop.permission_exact = REQUEST
        d.SCOPES.grant(rig.shop, REQUEST, "p0", d.lock_level(), REQUEST)
        during = await d._approved_again(rig.shop, "p1", "Bash")
        rig.shop.permission_id = None
        await turn(rig, rig.shop, "Done with the migration.")  # that turn ended: the next ones are not the chat's
        _prompt(rig.shop)
        return during, await d._approved_again(rig.shop, "p1", "Bash")

    during, after = asyncio.run(go())
    assert during is False and after is True and len(applied) == 1


def test_a_participants_prompt_holds_the_message_at_once_not_a_second_later(rig):
    async def go():
        await started(rig)
        _prompt(rig.shop)  # no tick since
        await turn(rig, rig.billing, "Here is the plan.")
        assert to(rig, "s1") == []
        rig.side.current.prompt_since -= 10_000  # past every deadline, and the prompt still waits
        await rig.side.tick()
        assert to(rig, "s1") == [], "nothing goes while the prompt waits, however long"

    asyncio.run(go())


def test_the_first_words_after_a_side_chat_read_back_never_answer_a_prompt(rig, monkeypatch):
    d = rig.d
    answered = []

    async def apply(*a, **k):
        answered.append(a)
        return True

    monkeypatch.setattr(d, "_apply_answer", apply)

    async def go():
        await ask(rig)
        d.REGISTRY.set_active("s1")
        _prompt(rig.shop)
        rig.shop.permission_delivered_at = 0.0
        d.state.recent_said.append((time.time(), "yes"))
        await d._answer_permission("yes")

    asyncio.run(go())
    assert answered == []


def test_a_no_after_a_prompts_read_out_is_the_prompts_not_the_side_chats(rig):
    d = rig.d

    async def go():
        await ask(rig)
        d.state.bot_lines += 1  # a permission prompt was read out after the read-back
        return await answer(rig, "no")

    assert asyncio.run(go()) is False and rig.side.pending is not None


def test_a_prompt_read_out_after_a_side_chat_read_back_gets_its_own_no(rig, monkeypatch):
    d = rig.d
    answered = []

    async def apply(session, request_id, verdict, *a, **k):
        answered.append(verdict)
        return True

    monkeypatch.setattr(d, "_apply_answer", apply)

    async def go():
        await ask(rig)
        d.REGISTRY.set_active("s1")
        _prompt(rig.shop)
        rig.shop.permission_delivered_at = 0.0
        d.state.bot_lines += 1  # the prompt was read out after the read-back
        d.state.recent_said.append((time.time(), "no"))
        assert d._side_pending() is None
        assert not await answer(rig, "no")
        await d._answer_permission("no")

    asyncio.run(go())
    assert answered == ["deny"] and rig.side.pending is not None


def test_a_card_made_on_a_screen_never_holds_back_a_prompts_answer(rig):
    d = rig.d

    async def go():
        got = rig.side.propose([rig.billing, rig.shop], "the schema", None, None, "token")
        assert not isinstance(got, str)
        return d._side_pending()

    assert asyncio.run(go()) is None


def test_the_mark_stays_until_the_chat_started_turn_ends(rig):
    async def go():
        await started(rig)
        await turn(rig, rig.billing, "Please run the migration.")  # it reached shop: shop's turn is the chat's
        await rig.side.stop("voice")
        rig.shop.busy = False
        await rig.d.feed(rig.shop, f"[claude-code {rig.d.FINISHED_MARK} an earlier turn", True)  # no newer reply
        kept = rig.side.participant(rig.shop)
        await turn(rig, rig.shop, "Migration done.")
        return kept, rig.side.participant(rig.shop)

    assert asyncio.run(go()) == (True, False)


def test_a_restart_keeps_the_running_chat_turn_the_chats(rig):
    async def go():
        await started(rig)  # the opening reached billing: billing's turn is the chat's

    asyncio.run(go())
    restarted = sidechat_api.Driver(rig.side.host)
    assert restarted.current is None and restarted.participant(rig.billing) and not restarted.participant(rig.shop)
