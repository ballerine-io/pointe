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
The after run's build also held 050afb14 (reverted in 870970de); no send in it took that path (every delivery was
routed "brain" or "session mode").
