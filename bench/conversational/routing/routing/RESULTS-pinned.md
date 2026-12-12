# Session Routing, pinned set: before and after the fixes of 2026-12-01

`pinned.toml`, 5 conversations x 2 repeats, Pointe only, typed through `/voice/say`, the brain Pointe resolves to
(`anthropic:claude-sonnet-5-5`), agents `claude-haiku-5-5`. Scored from the file system; a send to a session not in the
turn's target is a wrong-session delivery even when the word was already there (the scorer as of fb3b0f67; the before
run's rows were re-scored with it, which turns its two p04 "missed" into wrong-session).

| Run | Pointe | Scored turns | Correct | Wrong session | Missed | Questions needed | Spend |
|---|---|---|---|---|---|---|---|
| `pinned/pinned-20261201-2014-before-bb2f` | 438ffcd1 (before) | 18 | 14 | 4 (22%) | 0 | 5 | $0.99 |
| `pinned/pinned-20261201-2032-after-16c2` | fb3b0f67 (after) | 18 | 17 | 0 | 1 | 0 | $0.91 |

Before: p01 (pinned, "Tell it to ..." for the session just talked about) went to the pinned session both times, and
"Sent to tariff." was said, as on the call; p04 ("No, I meant depot docs, not tariff.") was resent to the pinned
session both times. p02 and p03 reached the named session only after a question and a yes. After: no wrong-session
delivery; the one miss is p02 r0 t3, a request the relevance check refused ("not what the user just asked"), not a
routing decision. n is small (18 turns a side, 5 conversations): read it as "the call's failures no longer reproduce",
not as a rate. A smoke run (`pinned-20261201-2012-smoke-215f`, $0.12) checked the harness first. Total $2.02.
The after run's build also held a change reverted the same day, before 0.12.4 (a request the voice model and the
classifier both put on another session than the conversation's went there); no send in it took that path (every
delivery was routed "brain" or "session mode").

## p06 and p07: a word of a Claude Code title said as an ordinary noun (2026-12-02)

One session titled "Slack thread on Dana s offsite" (through /rename); the request says "ask Omer about it in Slack".
2 conversations x 2, 6 scored turns a side.

| Run | Pointe | Correct | Wrong session | Spend |
|---|---|---|---|---|
| `pinned/pinned-20261202-2302-before-slack-d2a6` | 4857eb99 (main) | 2 | 4 | $0.45 |
| `pinned/pinned-20261202-2309-after-slack-ed4d` | 3cd1954a | 6 | 0 | $0.38 |

Before, on main (which already sends a named session's request there, 80d81f16), every one of the four "in Slack"
requests went to the titled session, routed "named", and in session mode the pin moved to it. On the 0.12.0 of the
call the same words held the send instead. After: each went to the pinned session (p06) or the session talked with
(p07). Spend for this set: $0.83.

