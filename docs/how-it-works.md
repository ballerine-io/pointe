# How it works

```
browser tab or phone app (one WebSocket, echo cancel, shows the active session)
  -> ears: speech to text -> echo guard (drops the bot's own voice)
  -> brain: a text model decides, through tools (speak, send_to_claude_code, list_sessions, switch_session,
     ask_about_session). Speech is a tool call, so code checks each reply before you hear it.
  -> mouth: text to speech
  -> one worker per joined session (Claude Code, OpenCode, Codex, or one on another machine)
       in:  through its harness adapter (for Claude Code: its voice channel in launch mode, its inbox socket in attach mode)
       out: its transcript, followed live; a reader model turns each final message into what you must hear
```

Built on [Pipecat](https://github.com/pipecat-ai/pipecat).

## Rules enforced in code

- **Permissions:** the daemon builds the read-out from what will run, and only your own yes and nothing else, right after that
  line, approves a prompt, and only the active session's. No model wording can open this window, and any other speech closes it.
  "Okay, tell me more" does not count. Neither does a yes to any other question, or one older than two minutes. The page shows
  the exact request.
- **Targeting:** a request or a switch goes to another session only if you said its name, or said yes to a question that named
  it. A name counts only as the whole word ("billing", "billing's"), never a word that looks like it ("invoice" is not
  Voice, "remove" is not remote): "nights lantern" finds `river-lantern/main` by "lantern", and a name the ears misheard
  is left to the voice, which knows the names. A full tie means it asks. Generic words like "dev" never select a session,
  and a session named after its Claude Code title ("Slack thread on Dana's offsite") needs two words of that title:
  "ask Omer about it in Slack" names no session. Small words of a title ("it", "for") count only beside another word of it,
  and "set up a podcast session" asks for a kind of session, not the one called Podcast. A follow-up stays with the session
  you are talking with unless you say whom it is for: a word of another session's name inside what you explain never
  moves it, and when the voice's pick and your words disagree it asks. Only words that say whom it is for ("tell X",
  "send it to X", "X, ..." with the whole name) send a request away from the session the voice chose, or move session
  mode's pin; any other mention of a name keeps the voice's choice or asks, and so does "don't send it to X". Two names
  said together ("remote and docs, pull main", "okay, deploy remote") are asked about, unless you say "both", "all" or
  "tell remote and docs to ..."; "everyone but remote" leaves remote out, and "everyone but remote and docs" both.
- **Corrections:** "I meant quarry" after a request went somewhere the voice did not aim it sends the same request to
  the right session. Only the first words after a send, soon after it, do this, and only when they say nothing but
  where it goes ("no, quarry", "I meant quarry", "quarry.") and the voice aims it there too: the request just sent goes
  to the session they name. "Why did you send it there?" or "wrong session", naming none, sends nothing: Pointe asks
  "I sent it to billing. Should it go to quarry?", and only a yes or the name sends it. A question ("what did quarry
  say?") or any other follow-up is checked as a request of its own. The session that got it by mistake is told to
  ignore it only if you say yes when asked, and if that message does not reach it, Pointe says so.
- **Delivery:** a request that reaches only some of the sessions it was for says which ones it did not reach. Only the
  sessions it reached count as asked: their open questions are answered, and a later report is read against it.
- **One yes, one delivery:** nothing is sent unless you spoke since that session's last request, so reconnects never replay
  history and the model cannot chain tasks on its own.
- **Echo:** with Soniox as ears, the bot's own voice through the speakers is not taken as your words and does not answer
  a permission, apart from the cases listed in [Echo](#echo). Other ears have no such guard: use headphones.
- **Who may connect:** localhost, with a secret on every route, and `Origin` checked against `Host`. After you pair, a
  separate TLS listener on 7443 also takes phones, your other machines and invited people.
- **A quiet start:** a call says nothing when it opens unless something waits on you. A permission the active session
  holds opens the call with its read-out, read again in each new call, and anything else that waits is said in one
  line when the voice next speaks. Otherwise a session waiting on your answer, an item open in your inbox (an agent's reply you have not heard,
  a conflict, a briefing), or an answer you are waiting for is said as the greeting. The first call on a Mac asks you to
  say hello, to check that it hears you (`pointe/quiet_open.py`). An agent's question or message that waits is named
  there in its own words, quoted: "Codex in billing asks: ..."; with several, how many and the first.
- **No code read aloud:** a reply that holds a code block, a diff or a list of three or more paths is sent back to the
  model once with the reason; if the next one has code too, it is said without it: "The change: timeout 30 to 60",
  "That names 4 files; the list is in the session", or "That part is code, so I left it out" (`guards.code_in_speech`). A first sentence is not said ahead of the rest while the reply so far holds code.
- **Permissions before news:** when a permission and finished reports wait for the same gap, the read-out goes first.
  One or two finished sessions are then each said in a short line; three or more at once are one line of names
  ("Three finished: docs, search and atlas."), and their results wait for you to ask.

Background sessions stay quiet except for a one-line "finished" or "needs approval". A report you talk over comes back once
your question is answered.

When you start talking over the voice it steps back at once, before any of your words are recognized (about 10 dB
quieter: `daemon._duck_voice`). Your words then decide: "mm-hm", "okay" or a cough bring it back to full volume and it
goes on; anything else cuts it. Short lines it says often ("Sent to billing.", "Asking quarry.", "Approved.") are kept
as audio and played from memory, so a turn the daemon answers itself does not wait on the voice vendor
(`pointe/phrases.py`).

## Which session a line is about

Each session has a short label, made in code from its name (`pointe/labels.py`): a title "Unified API reports hardening"
is "unified api hardening" on the screens and "hardening" in speech, or "unified hardening" when another session's label
also has "hardening". A Claude Code title is kept to its first 40 characters, and the label is made from those. A name you gave a session wins; a session named by its folder keeps that
name. A label stays once given: a newer title does not change it, and two of its words are heard as the session's name
("tell unified hardening to ..."), as two words of a title are; one word of it is an ordinary word. On the screens every line about one session carries its label. In speech, with several sessions on the voice,
Pointe starts a report or an answer with the spoken label only when the line before was about another session.

## The Sessions manager

The sessions list on the page and in both apps grows into a manager (`GET /voice/sessions`): each session with its
machine, agent, state, when it last moved, whether it is in focus, kept quiet or on hold, and on the Mac whether you
watch it; and the sessions that left the voice, each with Reopen when its agent can reopen it. From it you focus on one
or several, keep one quiet (`POST /voice/quiet`, the same as saying "keep tide quiet"), and forget one that left
(`POST /voice/forget`): Pointe drops the name it kept, its notes and its watches' outcomes, never the session's own
record. Forget is on the screens only, and an agent is removed in Settings, Agents.

## A focus speaks about its sessions

All sessions mode speaks for every session. A focus speaks only about the sessions in it, in code (`pointe/scope.py`,
`daemon._out_of_focus`), on every path that could bring up another session. A focus is a set of sessions
(`pointe/focus.py`), and its size names it on every screen:

| In focus | Shown as | How |
|---|---|---|
| none | All sessions | "all sessions", "back to all sessions", the mode switch |
| one | One session (session mode) | "let's focus on billing", "only billing", "pin billing", "switch to billing", or a tap on a session |
| two to six | Some sessions | "focus on billing and shop", "add docs to the focus", "drop shop from the focus"; Hebrew too ("תתמקד ב-billing וב-shop", "תוסיף את docs לפוקוס") |

"Focus on billing" with a set chosen replaces it with billing alone; "also" or "add" keeps the others. "Only billing"
and "pin billing" count only when the rest of the words name sessions by their whole names ("only billing failed" is
news, not a focus). After a change Pointe says one fixed line ("Added docs. In focus: billing, shop and docs."), and
"what am I focused on?" says the set. A focus holds six: a seventh is refused with "That would be 7. A focus holds 6:
drop one first." The apps and the API keep two wire modes: `mode` is `session` only for One session, and the set is in
`focus` (`/voice/status`, `POST /voice/focus`).

| Path | With a focus |
|---|---|
| A finished turn, an urgent one too, or a "joined" or "closed" of a session out of focus | held, and not told to the brain either |
| A report queued before you focused, or held by a meeting, a hold or a brain dump | held when it would be said |
| An approval request from a session out of focus | not said; its card stays on every screen and stays tappable (Face ID or Touch ID in the apps), phone and desktop alerts still raise it, and one short chime with no words marks its arrival. With under a minute before it goes back to its terminal, Pointe says so once ("billing's request goes back to its terminal in under a minute. Tap its card, or say switch to billing to hear it."); nothing moves, and it is read out only when you switch to it |
| A conflict alarm, a machine dropping with another session's approval | held; the conflict's card stays |
| A scheduled briefing that is ready | held; a briefing playing when you focus stops, and stays in Briefing |
| What the brain is told before each reply, and when a call starts | the sessions in focus and the count of what is held, never the others' state or needs |

Never held: the answer to a request you sent a session (also one out of focus), and the telling of a watch you armed
("tell me when billing is done"). A request of a session out of focus waits on its card even when you sent it the work.
Putting a session in focus puts its waiting request to you and tells its held news; the session Pointe treats as
active is always one of the set.

**Where requests go in One session.** To the session in focus, unless you name another one ("tell quarry to ...", "No, quarry."), or
say yes to Pointe's question about one ("Send it to quarry instead?"): then it goes there, the focus moves to it, and
Pointe says so ("Sent to quarry. You're on quarry now, not atlas."). When the voice model aims a request at another
session and nothing you said picks it, Pointe asks which one; it never sends it to the session in focus instead. A tap on
Session says which session it focuses on, and a session you start, reopen or add while in session mode takes the focus.

**Where requests go in Some sessions.** As in all sessions, among the set only: to the session your words are about,
else the one the conversation is on when it is in the set, else the active session when it is in the set. When that is
not clear Pointe asks, never guesses: "billing or shop?". A request whose words say it is for a session out of the set
("tell quarry to ...") goes there, the set stays, and Pointe says "Sent to quarry, outside your focus."; a name out of
the set only mentioned is asked about. "Tell everyone" means everyone in the set ("Sent to the 3 in focus."). A session
you start, reopen or add joins the set when there is room, and Pointe says so; a member that leaves the voice leaves the
set ("shop left. In focus: billing only."). Every session in focus is in the foreground of a big fleet, and putting a
quiet session in focus ends its quiet.

**What a focus shows.** Every line of the conversation carries the sessions it is about (`about`, `pointe/history.py`):
a line of yours, where it was sent, else in One session the pinned session, else the sessions it names; Pointe's update,
the session it reports; Pointe's answer, its question's. In a focus the screens show the lines about the sessions in it,
and the session's own words beside them: each finished reply and each prompt typed in its terminal (Claude Code
sessions). A line about nothing stays while it is the newest exchange; Pointe's one line about several sessions shows
only when all of them are in focus; Pointe's report of a reply is folded under the reply. Older history loads as you
scroll back (`GET /voice/history`), from earlier calls too. Nothing is deleted: All sessions shows everything again.
A session's own words leave the Mac only with Show on phone on.

Held news shows on the page, in the iPhone app and in the Mac app as one quiet line, "2 updates from other sessions";
a tap lists them, and Tell me has them said. They are said, waits first, when you go back to all sessions by any
path (the mode switch, "all sessions", or the last session in focus leaving), or when you ask: "anything from the
others?", "what about the other sessions?", "what did I miss", "מה עם האחרים". Putting a session in focus drops its own
held news: the switch says where it stands. An approval answered meanwhile is no longer listed.

**Why a chime for an approval.** A request blocks its agent, and goes back to its terminal when its harness's time runs
out. Nothing spoken would break the focus; nothing at all could leave an agent blocked while you look at another
session's work. One wordless cue, once per request (the brain dump's cue for the same case), tells you something needs a
tap without naming another session. It does not repeat; the card and the alerts carry it from there. A meeting's room
hears no chime.

## Echo

On laptop speakers the bot's voice reaches the microphone. The ears hear its words, and sound alone cannot tell them from
yours. Words and their timing can. The rules are in `pointe/echo.py`. `SonioxEars` in `pointe/daemon.py` applies them.

**What counts as the bot's words.** Three accounts of what it said:
- its written text, from the start of the reply that was playing. Its voice can stop and start inside one reply.
- the same text as the voice reads it (`spoken_form`): `README.md` is "readme dot md", `python3` is "python three".
- the mirror: a second Soniox stream on the bot's own audio. It spells words as the ears do, but it trails the audio
  by seconds.

Your transcript and the bot's text both pass through `echo.words`. Numbers are spelled out, including Hebrew number
words. "1,000" is 1000, and "%" is "percent". The same speech then compares equal, however each side wrote it.

**When words are judged.** By when they were said, not by when their transcript came. Soniox sends the final for an echoed
sentence about 3 s after the bot stops. `AudioClock` counts the audio Soniox really receives, so the word offsets in a
transcript map to wall time.
- Words said over the bot, or up to 1 s after it: the echo rules apply, however late the transcript is.
- One or two words said over the bot: compared only with what it was saying then. Against two whole replies, near
  spellings match any short phrase ("this" for "is").
- A yes or no the bot said at all stays its own: an echoed answer never counts.

**Cutting the bot off.** Two of your words in a row cut the bot off, or one stop word ("stop", "wait", "no", "רגע").
- Half of one of the bot's words proves nothing, first or last: "hold" of "holding", "on" of "python".
- A final that is only a stop word cuts in at once. Whether it is yours, and so whether it answers a permission, still
  waits for the mirror.
- Your voice well above the echo level cuts in, judged on fresh audio only.

**Permissions.** An echoed yes or no never answers (`EchoGuard.repeats_bot`, and words said over the bot). A read-out
that sounds like a switch command is still echo. A yes begun over the bot never approves. The bot asks for it again in
one line. After two of these on one request, it waits for a fresh yes or a tap.

**Measured.** The rig leaks the bot's audio into the mic at `POINTE_ECHO_GAIN`. `tests/e2e/page_challenge.py`,
`scenarios.py` and `page_call.py` take it. At 0.3, one `scenarios.py brain` run on the code before these rules (a pre-release
build, 2026-11) had 10 echoes taken as your words and 10 cut-offs by the bot's own echo. At 0.5 it had 1 and 7. With
all the rules, two runs at 0.3 had 0 echoes taken as your words and 1 cut-off (case below). `page_challenge` at 0.3 and
0.5 took no echo as your words. `page_call` passed at 0, 0.3 and 0.5.

**Not solved.**
- A stop word inside the echo can cut the bot off: "לא" is "no" and also "not", and "against" was once heard as
  "enough". Words cannot tell this from your own stop.
- When Soniox gives "stop" late, the bot stops about 1.7 to 2 s after you start talking.
- The rig's echo is instant, clean and linear. Real speakers add playback lag and echo-cancel distortion. The tolerances
  are 0.3 s for words over the bot and 1 s of tail.
- The loudness rule can still cut the bot off when a meeting opens the room over a reply.
- Hebrew teens ("אחת עשרה") are not mapped to numbers.
- Saying the exact words the bot is saying, while it says them, is dropped as echo. Wait for it to finish.

## Channel mode

`bin/pointe start` starts a session with a Claude Code channel instead of `/pointe:voice`. It needs Node.js and a restart, and uses
`--dangerously-load-development-channels`, which Claude Code requires for a channel outside its allowlist. Pick "I am using this for
local development" at its warning. [SECURITY.md](../SECURITY.md) says what it loads.

On a Claude Team or Enterprise plan, channels are off unless an administrator sets `channelsEnabled: true` in managed
settings. Without it, Claude Code starts but silently drops every message to the session. Use `/pointe:voice` there.

## Approvals, exactly

When a session in the voice needs permission, the daemon reads the command out, and your yes or no goes to Claude Code through its
`PermissionRequest` hook. A yes to a question the session asks in conversation is different: Claude Code sees those words as a message
from another session, not as you typing, and can ask you to type before it sends a message, merges or deletes. Any process on the
machine could write such a message, so do not add a rule that trusts it.

A new Claude Code session that Pointe starts skips permission prompts by default, so it keeps moving and almost nothing in
it asks; [one setting makes it ask](features/new-session.md#permissions-for-new-sessions). Sessions you join keep their own
prompts.

Mute: tap your AirPods, or click the mic button. A falling tone means muted, a rising one live.

## What the voice knows and says

A reading model (`pointe/brief.py`, `CLAUDE_VOICE_READER`) does what the voice model cannot do fast:

- **Notes on each session:** goal, state, decisions, what was ruled out, what is open. Read from the whole record when a
  session registers, updated as it works, and kept in `~/.claude-voice/briefs` (0600), so they survive a restart.
- **Reports:** when a session ends its turn, the whole final message is read and turned into what you must hear: the
  outcome, what limits it, and the one decision or next move. Its open questions and clocks are tracked in code until
  something settles them, and "what do I need to do" is answered from that record.

Harness text (system reminders, task notifications) is not treated as you typing; a background agent's finding is kept.


## Investigating a call

`bin/voice-log` reads `~/.claude-voice/journal.jsonl` (0600): what the user said, what the bot said, every tool
call with its result, routing, gate refusals, echo drops, barge-ins, permissions. Any Claude Code session can run
it: `bin/voice-log --call` (the latest call, with everything the model was given), `bin/voice-log --session NAME`,
`bin/voice-log --since 14:20`, `bin/voice-log --grep 'refused|blocked'`. `bin/voice-context notes` shows the notes, and
`/pointe:voice-review` in a session investigates a call from there.
`daemon.log` keeps the full library-level detail.

Each call also writes its own text record, `~/.claude-voice/calls/<start time, UTC>.jsonl` (0600, the newest 100 calls,
up to 2 MB each): every utterance, yours and Pointe's, each send with the sessions it went to (or why it did not go), and
each answer to a permission, with the person's name when an invited person gave it and whether it reached the session,
one JSON line each, written as it happens (`pointe/callrecord.py`). Secret-looking values are masked and the keys
Pointe holds are written as `[key]`; a meeting's words, and its action items read back and sent after it, are noted
as said or sent with their length, never what. A call that says nothing leaves no file. The conversation on the page shows
under your words where they were sent: "➜ shop (Codex)".

## Tests

The offline suite, the end-to-end suites that drive real Claude Code sessions through a fake browser speaking
synthesized utterances (`tests/e2e/rig.py`), and the voice evals: [Running the tests](../CONTRIBUTING.md#running-the-tests).
