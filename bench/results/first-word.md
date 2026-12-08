# The first word: brains, an opener model, and mouths (2026-11-25)

Run with `bench/first_word_bench.py` (new) and `bench/tts_bench.py`. Synthetic cases and sentences, one workstation,
load median 9. No default was changed by this work.

## Brains: the first checked sentence, and how often the reply is right

The 84 cases, prompts, stub tools and rubric of `bench/brain_bench.py`, through the real `brain.Brain` with the first
sentence said ahead as on a call. Seconds from the request; median and p90. "First sentence" is the first sentence that
passed the speech checks and was handed to the mouth, over all cases; "spoken replies" is the same over the cases
answered without a tool. Only Anthropic is read as it writes, so the others give their first sentence when the whole
reply is in.

| Brain | Replies | Right | First token | First sentence | Spoken replies | First tool call | $ a reply |
|---|---|---|---|---|---|---|---|
| anthropic:claude-sonnet-5-5 (default) | 252 | 81.3% | 0.89 / 1.24 | 2.25 / 3.75 | 1.33 / 3.22 | 1.95 / 3.17 | 0.0048 |
| openai:gpt-6-sol | 252 | 83.3% | - | 1.85 / 3.47 | 1.40 / 2.33 | 1.35 / 2.17 | 0.0194 |
| anthropic:claude-haiku-5-5 | 84 | 78.6% | 0.52 / 0.69 | 2.23 / 3.38 | 1.80 / 2.85 | 1.84 / 2.67 | 0.0004 |
| openai:gpt-6-luna | 84 | 75.0% | - | 2.42 / 3.90 | 1.39 / 2.57 | 1.25 / 2.01 | 0.0012 |
| gemini:gemini-3.5-flash-lite | 84 | 72.6% | - | 1.27 / 2.23 | 0.77 / 1.60 | 0.77 / 1.42 | 0.0033 |
| gemini:gemini-3.8-flash | 61 of 84 | 88.5% | - | 4.69 / 9.30 | 4.52 / 6.36 | 4.62 / 7.74 | 0.0066 |

Same cases, right with the default and wrong with the candidate / the reverse: gpt-6-sol 23 / 28 of 252; haiku 8 / 6
of 84; gpt-6-luna 15 / 10; flash-lite 12 / 5; gemini-3.8-flash 5 / 10 of 61.

- **No brain is both faster to the first word and right as often.** gpt-6-sol is right as often as the default (the
  23 / 28 split is not a difference) and it acts sooner: a send leaves 0.6 s earlier and its slow replies are shorter
  (p90 2.33 s against 3.22 s). On a spoken answer its median is 0.07 s behind, because Pointe cannot say its first
  sentence before the reply is whole. It costs four times as much a reply.
- **Haiku's first token is fast (0.52 s) and its first sentence is not.** It writes the speak call first less often,
  and more of its sentences are sent back by the checks.
- **Flash-Lite is the only brain under a second on spoken answers (0.77 s), and it is right 8.7 points less often.**
- gemini-3.8-flash failed 23 of 84 calls and took 4.5 s on the day: not a measure of the model, a measure of that day.
- One repeat for four of the six: differences of a few points between them are not evidence.

## An opener from a fast model in front of the brain

The model sees the user's words and the session names, and is asked for two to five words that stay true whatever the
answer turns out to be. Scored in code. "Claims": a result, a number, a yes or no, or more than six words. "Promises":
says an action is under way, on a case where the default brain then called no tool.

| Opener model | Cases | Said one | First token (med / p90) | Whole opener | Claims | Promises not kept |
|---|---|---|---|---|---|---|
| gemini:gemini-3.5-flash-lite | 84 | 73 | 0.46 / 0.58 | 0.46 / 0.58 | 3 | 14 |
| anthropic:claude-haiku-5-5 | 84 | 53 | 0.52 / 0.68 | 0.61 / 0.93 | 11 | 18 |
| openai:gpt-6-luna | 84 | 64 | 0.57 / 0.96 | 0.71 / 1.06 | 2 | 0 |

**Not safe.** Each model broke the rule: "Sure thing," to a delete that was then refused, "Let me check." before a
reply that checked nothing, a whole answer in place of an opener, and Haiku's own second thoughts read into the
speak text. An opener is said before the brain has decided, so it cannot be checked against what the brain will do.
An opener that is safe by construction is a fixed phrase, and a fixed phrase needs no model.

## Mouths: first audio byte

`bench/tts_bench.py`, 24 sentences (English, Hebrew, mixed), two repeats, on an open connection.

| Mouth | First byte p50 | p95 | English word errors | Hebrew |
|---|---|---|---|---|
| elevenlabs:eleven_v4_turbo (default) | 211 ms | 336 ms | 0.000 | pass |
| elevenlabs:eleven_flash_v2_5 | 169 ms | 177 ms | 0.077 | fail (word error rate 1.10) |
| soniox:tts-rt-v2 | 322 ms | 356 ms | 0.025 | pass |
| gemini:gemini-3.8-flash-lite-tts | 387 ms | 423 ms | 0.025 | pass |
| openai:gpt-4o-mini-tts | 609 ms | 1311 ms | 0.034 | pass |

**Keep the default.** Flash is 42 ms sooner at the median and steadier in the tail, and it cannot speak Hebrew. For a
user who never speaks Hebrew it is a small gain: `CLAUDE_VOICE_MOUTH=elevenlabs:eleven_flash_v2_5`.

## Asking Soniox for the final at once

`bench/turn_bench.py run --policies now`: Soniox is asked for the words it holds when the voice detector says the
voice stopped (0.2 s of silence), not 0.7 s after the sound. 280 synthetic clips, load median 15.

| Clips | Rule | Final after the last sound, median | p90 | Word errors | Cut-ins |
|---|---|---|---|---|---|
| 40 whole turns | today | 0.43 s | 0.55 s | 1.9% | 0 |
| 40 whole turns | at once | 0.42 s | 0.55 s | 1.9% | 0 |
| 240 hesitations | today | 0.47 s | 0.85 s | 1.4% | 59 |
| 240 hesitations | at once | 0.40 s | 0.55 s | 1.4% | 74 |

**Not shipped.** On a whole turn Soniox's own endpoint is already as fast as its answer to a request (ask at 0.2 s,
answer 0.25 s later), so the final comes no sooner. No word was lost. But a first part finalized inside its pause is
a turn that can be taken: 15 more cut-ins of 240. The dialogue suite was not run for it: with no gain on a whole turn
there was nothing for it to confirm.

## A first clause said ahead, not a first sentence

`bench/first_word_bench.py clauses`: the first clause of five words or more that ends on a comma, a semicolon, a colon
or a dash is checked and said ahead, as a first sentence is. The default brain, 84 cases each way, run side by side.

| First part said ahead | Right | Replies with a part ahead | First token to that part, median | Spoken replies: first speech, median / p90 | Speech sent back by the checks |
|---|---|---|---|---|---|
| a sentence (today) | 82.1% | 60 | 0.51 s | 1.44 / 3.15 s | 27 |
| a clause | 82.1% | 64 | 0.36 s | 1.36 / 2.56 s | 24 |

0.15 s sooner where a reply opens with such a clause, as right, and no more refusals.

How it sounds was not settled. 18 replies were made both ways with the default mouth, each part its own request and
the parts played back to back, and a model (gemini-3.8-flash, on the audio, both orders) was asked which sounds more
natural: 16 votes each way and 4 for "the same", and for 9 of the 18 it changed its answer when the order changed.
That is a judge at chance, not a finding of no difference. Measured on the sound: the silence at the join is 0.29 s
at the median against 0.26 s, and up to 0.44 s after a colon ("Which one do you mean:").

**Not turned on.** The rule was no audible degradation, and nobody has listened. `Brain.early_clauses` is off and no
call sets it. To hear it: `python bench/first_word_bench.py clauses`, then say the two parts of a row's reply with
the mouth, back to back.

## The floor with the best of each

From the end of the user's sound, on a turn a model answers (`tests/e2e/latency.py`, stage medians):

| Stage | Today | Best measured that is right as often |
|---|---|---|
| Final transcript | 0.45 s | 0.45 s (Soniox; no setting moved it) |
| First checked sentence | 0.9 to 1.3 s (first token 0.6 to 0.95, sentence 0.3) | the same: no brain beat it |
| Mouth, first byte | 0.21 to 0.25 s | 0.17 s, English only |
| Playback | 0.08 s | 0.08 s |
| **First sound** | **1.65 to 2.05 s** | **1.6 to 2.0 s** |

A first clause said ahead would take 0.15 s off the second row where it applies, if it sounds right to a person.

Nothing measured here brings a model-answered turn to 1.0 s with the speech check kept and the replies right as often.
What would: a brain whose first checked sentence is ready in 0.3 s (Flash-Lite's 0.77 s would give about 1.5 s, at 8.7
points fewer right replies), or reading OpenAI's and Gemini's replies as they are written, which this bench does not
measure and which is code in `vendors.py`, not a setup.

## Under fakes, stage by stage (2026-12-07)

`tests/first_word_rig.py` runs the daemon's own path from a final transcript to the mouth (SonioxEars with the real
settle and the step started ahead, on_user_utterance, BrainFront, Brain, the Anthropic adapter and its stream reader)
with a fake Anthropic client and a fake mouth that replay the 84 one-step answers of the v0.8.5 release suite above
(the ears' delay, the first token, the writing time, the words, the mouth's first byte). The code's own time is the gap
between a fake's event and the stamp the code makes on it. No vendor is reached. Load average 22 to 60 during the runs.

The rig reproduces the real calls: 2222 ms from the last word to the first sound at the median against 2243 ms on the
same turns' real calls (p90 2844 against 3289: the real tail had load and settle signals the rig does not replay).

| Stage, milliseconds (median / p90) | Whose | Before (main 19bcfccd) | After (first-word-latency) |
|---|---|---|---|
| Last word to final transcript | Soniox, replayed | 735 / 1113 | 735 / 1111 |
| Final to turn taken (Normal waits 1.3 s from the last word) | policy | 576 / 667 | 566 / 649 |
| Model request after the final (the step started ahead, used 100%) | code | 1 / 3 | 1 / 4 |
| Request to first token | model, replayed | 663 / 1149 | 544 / 1020 * |
| First token to whole reply | model, replayed | 587 / 756 | 595 / 756 |
| Settle past its time | code | 14 / 30 | 1 / 4 |
| Whole reply to handed on (the checks) | code | 1 / 2 | 2 / 4 |
| Handed on to the mouth's frame | code | 0 / 0 | 0 / 1 |
| Mouth request to first byte | mouth, replayed | 265 / 309 | 192 / 234 * |
| First byte to first sound | recorded | 2 / 3 | 2 / 4 |
| Event loop held, worst in a turn | code | 8 / 17 | 15 / 36 |
| **Turn taken to first sound** | | **911 / 1523** | **724 / 1335** |
| **Last word to first sound** | | **2222 / 2844** | **2025 / 2705** |

\* Modeled, not measured. A connection idle past its pool's keep-alive (httpx 5 s, aiohttp 15 s) is closed, and the
next request opens a new one. On recorded calls that cost the brain 130 ms (first token 1013 ms after 5 s idle, n 1218,
against 883 ms within it, n 85; every recorded turn timing line) and the mouth 77 ms (first byte 267 ms after 15 s idle,
n 71, against 190 ms within it, n 12; these 84 answers). The rig takes that cost off a replayed turn that was cold on
its real call only when the code's HEAD (vendors.preconnect, on the voice starting or stopping) reached the fake pool
before the request; it did on every turn. Whether a real HEAD saves the same is the first paid run below.

**The code's own share was about 20 ms of 2.2 s, and is now under 10.** The one real cost was the settle's 30 ms
poll (now slept to the moment). Request building, the first-sentence reader, the checks and the hand-off to the mouth
take 0 to 2 ms; nothing blocks the loop for long. Everything else is a vendor's or the 1.3 s settle.

**Sends wait for the checker model.** On the same suite a send's "Sent to billing." came 0.69 s (p90 1.0 s) after the
model's whole reply: the relevance check (`_hedged_check`) runs before the line can say it was sent. Not replayed here.

### Speaking within 400 ms: an early "One sec.", opt-in

No model step gives a first word 400 ms after the turn is taken (0.91 s at the median before, 0.72 s after). A fixed
line from the mouth's memory does. `POINTE_EARLY_ACK_SECS=0.4` says "One sec." 0.4 s after the turn is taken when
nothing of the reply has reached the mouth. Under fakes it fired on 54 of 84 answers:

| | No acknowledgement | With it (0.4 s) |
|---|---|---|
| Turn taken to first sound | 724 / 1335 | 408 / 447 |
| Last word to first sound | 2025 / 2705 | 1710 / 1851 |
| Last word to the answer's own first sound | 2025 / 2705 | 2328 / 2911 |

The answer comes about 0.3 s later at the median because it waits for "One sec." to end (taken here as 0.6 s of
audio, not measured). Computed from the same turns: with a line of 0.3 s the answer is not later at the median or p90;
at 0.6 s threshold the line fires on 34 of 84 and the answer is not later at the median. Off by default
(thinking.py): whether it sounds natural, and the length of the real line, are for real calls and a listener's ears.

### What is left is the vendors'

The remaining time on a one-step answer, at the median: the final transcript 0.74 s, the settle to 1.3 s after the last
word, the model's first token 0.54 to 0.66 s and its writing 0.59 s, the mouth's first byte 0.17 to 0.27 s.

## On real vendors (2026-12-08)

`tests/e2e/latency.py` on a call to an isolated daemon (its own state folder and ports), the 12 plain questions per
round, spoken by a synthetic voice, answered by two synthetic sessions' Pointe. The Anthropic key was refused that day,
so every round ran with `openai:gpt-6-sol` as the brain and reader, `gemini:gemini-3.5-flash-lite` as the checker,
Soniox ears and the ElevenLabs mouth. The brain's connection (Anthropic only) and the haiku checker were not measured.
Main is 7c5d1ef3; the rounds alternated main and this branch. Spend about 4.5 USD at list prices.

**The mouth's connection, opened while the user talks.** Medians and p90 of the mouth's request to its first audio:

| Quiet before each question | Main | This branch | n per build |
|---|---|---|---|
| 20 s (3 rounds each) | 262 / 289 ms | 174 / 201 ms | 36 |
| 1.5 s (1 round each) | 264 / 295 ms | 166 / 179 ms | 12 |

About 90 ms on nearly every turn: even 1.5 s after a reply, main's connection had closed, because the reply played
and the next question was spoken for longer than the 15 s the pool keeps it. Every branch turn was in the 154 to 236 ms
range, every main turn but three in 235 to 350 ms. The 77 ms the rig assumed was low.

**The relevance check, per checker.** `tests/test_relevance_live.py` with `RUN_LIVE_CHECKERS`, its 24 synthetic cases
three times each, every checker alone: gemini-3.5-flash-lite 0.53 s at the median and 0.62 s at p90, 71 of 72 right;
gpt-5.6-luna 0.95 and 1.48 s, 70 of 72 right. claude-haiku-5-5 was not run (the key was refused).

**The early acknowledgement on a call** (`POINTE_EARLY_ACK_SECS=0.4`, one round of 12 per kind, against the three
rounds without it at the same 20 s quiet):

| | Without | "One sec." | "Mm." | The waiting sound |
|---|---|---|---|---|
| Turns it played on | - | 6 of 12 | 10 of 12 | 5 of 12 |
| Last word to the first sound of any kind, median | 1.77 s | 1.85 s | 1.80 s | 1.78 s |
| A ready reply held back by it, median / p90 | - | 0.25 / 0.49 s | 0.79 / 0.86 s | 0.03 s (one outlier) |

- **It brings no sound earlier on this setup.** Without it, Pointe's waiting sound already plays 1.8 s after the last
  word on a slow reply, which with a 1.4 s settle is 0.4 s after the turn is taken. "One sec." and "Mm." put a word
  where that tone was.
- **A spoken one holds the reply back** when the reply is ready while it plays: the line from the mouth's memory
  carries its trailing silence ("One sec." about 0.98 s in all), and ElevenLabs draws "Mm." out to about 0.5 s.
- It plays only when the reply is not ready 0.4 s after the turn; the rounds differ in how often (6, 10 and 5 of 12)
  because the model's own time differed.
- **Two faults it had, fixed here:** the waiting sound played over the words in the same instant (18 of 18 turns of the
  first two rounds, rerun after the fix with none), and the turn's timing line lost the reply's hand-off.

Small samples, one setup, synthetic speech, no person's rating. The paired clips are made with `POINTE_LATENCY_AUDIO`.
Not run: the conversation suite's A/B with its naturalness judges, since its Claude Code sessions use the refused key.
