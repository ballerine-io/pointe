"""What a voice-only control did stays on the screens (voice_lines.py): one line per control, in fixed words, gone
after a while. The daemon's side of each control is tested where the control is: "keep tide quiet" in
test_fleet_scale.py, a busy session and "send it anyway" in test_people_voice.py, the relay in test_agents_daemon.py."""

from pointe import voice_lines
from pointe.voice_lines import Lines


def clock(start: float = 1000.0):
    now = [start]
    return now, (lambda: now[0])


def test_a_line_shows_for_a_while_and_then_goes():
    now, tick = clock()
    lines = Lines(clock=tick)
    lines.add(voice_lines.QUIET, voice_lines.quiet(["tide"], True))
    (shown,) = lines.view()
    assert shown["kind"] == "quiet" and shown["at"] == 1000.0 and shown["line"].startswith("Keeping tide quiet: you asked.")
    now[0] += voice_lines.SHOWN_SECS - 1
    assert len(lines.view()) == 1
    now[0] += 2
    assert lines.view() == []


def test_keep_quiet_says_what_it_does_and_the_words_that_undo_it():
    on = voice_lines.quiet(["tide"], True)
    assert on == ("Keeping tide quiet: you asked. Its finished turns are not read aloud, and wait under "
                  "“updates from other sessions”. Say “stop keeping tide quiet” to hear it again.")
    assert voice_lines.quiet(["tide"], False) == "No longer keeping tide quiet: you asked. Its reports are read aloud again."
    assert voice_lines.quiet(["tide", "harbor"], True).startswith("Keeping tide and harbor quiet: you asked. Their finished turns")
    assert "tide, harbor and reef" in voice_lines.quiet(["tide", "harbor", "reef"], False)


def test_a_newer_line_of_a_kind_replaces_the_older_and_other_kinds_stay():
    now, tick = clock()
    lines = Lines(clock=tick)
    lines.add(voice_lines.RELAY, voice_lines.relay_ask("Send hermes's last reply to openclaw? It begins: The deploy window"), 30)
    lines.add(voice_lines.QUIET, voice_lines.quiet(["tide"], True))
    lines.add(voice_lines.RELAY, voice_lines.relay_done("hermes", "openclaw"))
    kinds = [x["kind"] for x in lines.view()]
    assert kinds == ["quiet", "relay"]
    assert lines.view()[1]["line"] == "Sent hermes's reply to openclaw: you said yes to the read-back."
    assert len({x["id"] for x in lines.view()}) == 2  # an id per line: a screen can tell a new line from the same one


def test_the_relay_lines_say_why_nothing_went():
    assert voice_lines.relay_ask("Send hermes's last reply to openclaw? It begins: Hi.") == \
        "Read back, not sent yet: Send hermes's last reply to openclaw? It begins: Hi. Say yes to send it."
    assert voice_lines.relay_refused("openclaw", True) == "Not sent to openclaw: you said no to the read-back."
    assert voice_lines.relay_refused("openclaw", False) == "Not sent to openclaw: Pointe heard no spoken yes to the read-back."
    assert voice_lines.relay_done("hermes", "openclaw", cut=True).startswith("Sent the first part of hermes's reply")


def test_send_it_anyway_lines():
    assert voice_lines.anyway("shop") == "Sent to shop: you said send it anyway."
    assert voice_lines.anyway_lost("shop", "Not sent. It did not reach shop.") == \
        "Not sent to shop, though you said send it anyway: Not sent. It did not reach shop."


def test_only_known_kinds_and_real_words_are_kept_and_a_kind_can_be_cleared():
    _, tick = clock()
    lines = Lines(clock=tick)
    lines.add("approve", "Approved.")  # nothing here may look like an answer to a request
    lines.add(voice_lines.BUSY, "   ")
    assert lines.view() == []
    lines.add(voice_lines.BUSY, "Not sent. shop is working on Noa's request.\nSay send it anyway, and it goes.")
    lines.add(voice_lines.QUIET, voice_lines.quiet(["tide"], True))
    assert lines.view()[0]["line"] == "Not sent. shop is working on Noa's request. Say send it anyway, and it goes."
    lines.clear(voice_lines.BUSY)
    assert [x["kind"] for x in lines.view()] == ["quiet"]


def test_no_more_than_a_few_lines_show_at_once_and_none_has_an_em_dash():
    _, tick = clock()
    lines = Lines(clock=tick)
    for kind in voice_lines.KINDS:
        lines.add(kind, f"A line about {kind}.")
    assert len(lines.view()) == voice_lines.KEPT
    every = [voice_lines.quiet(["a"], True), voice_lines.quiet(["a", "b"], False), voice_lines.relay_ask("x"),
             voice_lines.relay_done("a", "b"), voice_lines.relay_refused("b", True), voice_lines.relay_refused("b", False),
             voice_lines.anyway("a"), voice_lines.anyway_lost("a", "x"), voice_lines.ANYWAY_GONE]
    assert not any("—" in line for line in every)
