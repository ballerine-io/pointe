# A direct conversation with an agent

Say "talk to my personal assistant", or tap her. From then on your words reach the agent exactly as you said them, in Hebrew if you
spoke Hebrew, and her own words are read aloud as she writes them, in her own voice. No model stands in between, so
nothing is reworded and nothing is said twice.

One rule keeps it clear and safe: **an agent's voice says only that agent's own words.** Everything Pointe says (a
request for your yes, "Stopped.", "It is on your screen") is in Pointe's voice. You always know who is talking, and an
agent's text cannot sound like an approval request.

The rules are `pointe/direct.py` (what Pointe catches itself, which part of a reply is said, the reply ledger); the
profile is `pointe/agent_profile.py`; the daemon wires them to the call (`daemon._direct_take`, `_direct_reply`).

## Use it

| | |
|---|---|
| Enter | "talk to my personal assistant", "I want to talk with my personal assistant"; a tap on the agent on any screen |
| Leave | "back", "go back", "orchestrator mode", "חזור", "תחזור לפוינט" |
| On the page | The conversation shows above the sessions while it is open: her reply with the said part marked, what is on screen only, Continue, Again, Stop, Back |
| On the iPhone and the Mac | The conversation is the screen: her name as the header and what she is doing, your words and hers, Stop and Again in the bar, Continue on a reply that was cut, Back at the top (⌘[ on the Mac) |

Entering is matched in code, so it needs no model step. Pointe says her name once, in its own voice, and the first
time it adds "Say back to leave." Nothing is sent to the agent on entry: a turn costs her real tokens.

It is session mode on an agent whose words go word for word (the default for agents). A coding session keeps today's
path, where Pointe writes it a brief. Set an agent's "My words reach it" to "As a brief" to get that path for an agent.

## On the iPhone and the Mac

The call screen becomes the conversation while one is open (`apps/PointeKit`: `Direct.swift`, `DirectView.swift`).

| On screen | |
|---|---|
| Header | Her name, her framework and whether she answers, then her state: "personal assistant, speaking", "personal assistant is working" with the time and what she is doing where her framework says, "personal assistant, listening" |
| Her words | Each reply in a card marked "personal assistant · her words": the sentence being said is heavier and underlined, sentences not heard yet are dimmed. VoiceOver reads "Being said now" before it. A voice is never the only sign of who speaks |
| On screen, not read aloud | The rest of a long reply, under that label, each line in its own direction (Hebrew from the right) |
| Your words | As you said them, above the reply they got |
| Pointe's own | A line of Pointe's (she is offline, she refused) is drawn as Pointe's. A word Pointe caught shows with "Send to personal assistant instead" |
| A request | "Pointe asks · personal assistant needs your yes", with **No** and **Yes, once**. A yes here answers the request only: it is not sent into the conversation. Where the Mac would take a scoped yes the card says the words, "yes for this session": only a voice gives one, so there is no button for it |
| Other sessions | One quiet strip, "2 updates from other sessions", with **Tell me** |
| The bar | Stop, Type, the microphone, Again, Hang up |

### From outside the app

| Way in | What it does |
|---|---|
| A tap on the agent | Its row among the sessions, or **Talk** on its row in Settings, Agents |
| "personal assistant replied" | On a call, a tap opens the conversation and the reply that waited is played in her voice. With no call it opens her replies, with **Talk to personal assistant**: a notification never starts a call |
| Siri, Shortcuts, the Action button (iPhone) | "Talk to personal assistant in Pointe": opens the conversation, calling the Mac first if no call is up |
| `pointe://talk/personal%20assistant` (iPhone) | Asks "Talk to personal assistant?", and enters on a tap. A link never enters or dials by itself: any app or page can open one, and entering changes who hears your next words. The Mac app registers no link |
| The Mac's menu bar item and Call menu | **Talk to personal assistant** |
| The Lock Screen and the Dynamic Island (iPhone) | In a conversation the Live Activity says "With personal assistant" and what she is doing, with **Stop**, the talk button in push to talk, and **Back** |

None of these sends her a word, and none approves anything.

## What Pointe catches itself

Matched in code, on a whole short utterance. Each catch shows on the screen with "Send to personal assistant instead", because a
catch can be wrong. The same words inside a sentence ("go back to the second option") go to her.

| You say | Pointe does |
|---|---|
| "back", "go back", "חזור" | Leaves. Pointe says "Back.", then what the other sessions said meanwhile. A request after that which names no session is asked about ("which session?"), never sent to her |
| "stop", "quiet", "עצרי", "די" | Stops what is happening now: her voice if she is speaking, her work if she is working |
| "again", "say that again", "שוב" | Says her last reply again. No new turn: she is not asked again |
| "go on", "continue", "תמשיכי" | Continues a reply that was cut, from the first sentence you did not hear |
| "yes" or "no" right after an approval was read out | Answers the approval. It is not sent to her. At any other time "yes" is your words to her |
| "talk to luke" | Moves to Luke directly |
| "send that to luke" | Pointe's relay: read back first, sent only on your spoken yes |
| "Pointe, ..." | One turn for Pointe, answered in Pointe's voice. The conversation stays with her |
| "be more concise", "be more detailed" | Steps her reply length (her profile), and Pointe says it with her name. "Speak faster" and "clean up my words" change Pointe's own settings, as outside a conversation |

A lone "mm-hm" or "okay" while she is speaking is not sent, and she goes on.

## What goes through, and how

**Your words.** The recognizer's final text, unchanged, after the tag an agent already reads:
`[Dana, by voice through Pointe #a41c] <your words>`. No translation, no clean-up, no added context. The four letters
are the hash of the brief she was sent. A test compares the bytes.

**Her words.** Her text, to the mouth, in her voice. Before speech, in code only: markdown marks dropped, code names
and file names said as words, anything with a secret withheld.

**Speech and screen.** A reply can have a said part and a shown part. Pointe takes, in order:

1. her own `[[tts:text]]...[[/tts:text]]` block (OpenClaw's directive for a spoken version; the gateway passes it to
   Pointe as she wrote it);
2. else the text before a line `---` (what the brief asks her for);
3. else the leading sentences that fit her reply length.

The rest is shown, marked "On screen, not read aloud", and one soft sound says there is more. A reply with nothing
that can be read (only code, a table, a link) gets one fixed line from Pointe: "It is on your screen."

**No repeats.** Every reply is one record with a state per sentence: waiting, speaking, heard, cut, shown only. A
sentence is marked heard only as the call plays its words, never as the mouth makes them. A sentence goes to the mouth once; a cut one again only on "go on" or after a noise
that was not words; a heard one only on "again". A reply that arrives while you are speaking is never said over you:
after a few words of yours it is played first, after more it waits on the screen with one sound.

**While it arrives.** Where the framework streams, sentences are said as they complete, with one sentence held back so
a correction never changes a sentence already said. The screen shows the final text.

| Framework | Reply as it is written | Words added to a running turn | Stop |
|---|---|---|---|
| OpenClaw | yes (`agent` events) | yes (`chat.send`, `queueMode: steer`) | `chat.abort` |
| Hermes Agent | yes (`/v1/runs/{id}/events`) | yes (`/v1/runs/{id}/steer`) | `/v1/runs/{id}/stop` |
| OpenAI-compatible | yes, where the server streams | no: they wait behind the turn | not supported |
| A2A | yes, where the agent's card says `capabilities.streaming` (`SendStreamingMessage`) | no: they wait behind the turn | `CancelTask`, where the agent takes it |

Speaking while she works adds to the turn or waits behind it. It never cancels.

**Stop.** "Stop" while she works calls the framework's own stop, and Pointe says "Stopped." Where a stop is not
confirmed, Pointe says "I could not stop her. I will not read the answer.", and that answer is shown and never read.

**While she works.** A short sound when she has your words. After four seconds without her voice, one soft sound.
After twelve, one line in Pointe's voice ("personal assistant is still working."), once. Never a filler in her voice.

**Approvals.** Unchanged: read out word for word, answered only by a spoken yes or no bound to that read-out, or a
tap. The read-out is in Pointe's voice. Her own text asking "shall I go ahead?" is conversation, not an approval.

**After you leave.** A turn that is open keeps running. Its reply is kept word for word; Pointe says one line ("personal assistant
replied."), and when you talk to her again it is played in her voice.

**Privacy.** Pointe's own model, its checker and their vendors do not see the turn. The reader keeps notes of the
conversation in the background, so "what did my personal assistant say?" works later; turn "Keep notes" off and no model sees it.
Your voice still goes to your ears' vendor and her words to your mouth's, as in any call.

## The agent's profile

Kept per agent in `agents.json` next to its address; no secret is in it.

    pointe agent show "personal assistant"              the profile, and the exact brief she receives
    pointe agent set "personal assistant" refer she     one field ("default" puts it back)
    pointe agent set "personal assistant" say_as en=Assistant
    pointe agent set "personal assistant" length brief
    pointe agent set "personal assistant" style Dry humour, no pleasantries.

On the page, the iPhone and the Mac: Settings, Agents, the agent's Profile, or the conversation's Profile (the sliders
button in the apps), which opens it there. Every field is saved as it changes, a value the Mac does not take is refused in the Mac's own words, and
the exact brief she receives is shown with **Copy for AGENTS.md**. Her voice is chosen in Voices, where it is heard first.

| Field | Values | Default | Sent to the agent |
|---|---|---|---|
| `say_as` | a spelling per language (he, en) | the agent's name | no: for Pointe's own lines |
| `refer` | she, he, they, it | it | no |
| `voice`, `voice_fallback` | a voice of your mouth; a fallback per language | the mouth's own voice | no |
| `speed` | 0.8 to 1.2 | your device's speed | no |
| `language` | follow, he, en | follow | yes |
| `length` | brief, concise, detailed, thorough | concise | yes, as words and sentences |
| `style` | your own text, up to 300 letters | empty | yes, as written |
| `call_me` | a name | your name | yes |
| `long_replies` | short, summarize, all | short | yes (the `---` rule) |
| `code` | screen, describe | screen | yes |
| `pipe` | word, clean, brief | word | no |
| `read_back`, `after_pointe`, `leave_after`, `notes` | the stricter choices | off, off, never, on | no |

### The brief

One fixed template, filled from the profile, with a short hash of its content:

    [Pointe voice brief v1 #a41c]
    Dana is talking to you by voice and hears your reply read aloud. Their name is Dana: use it now and then, not to open every reply.
    Reply in the language of their message.
    Aloud: about 30 words, 2 sentences, plain speech, no markdown, lists, links or code.
    More than that goes after a line "---": they see it on their screen, it is not read.
    Style they asked for: <your text>

Pointe counts how many of her last replies kept the language and the length ("Followed in 9 of her last 10 replies")
and, after two misses in a row, sends the brief again, once. It also enforces the profile on its own side: the split
between speech and screen is made in code whether she follows the brief or not.

| Framework | How it receives the brief |
|---|---|
| OpenClaw | In front of the first message of the conversation, and again when the brief changes. `chat.send` has no instruction field. It is visible in her history. `pointe agent show` prints the text to paste into her `AGENTS.md` to make it permanent; Pointe never edits her files |
| Hermes Agent | As `instructions` on every run: an ephemeral system prompt, not stored in her conversation |
| OpenAI-compatible | As the system message of every request |
| A2A | In front of the first message, and as message metadata `pointe.voice/v1` for an agent that reads it |

## Limits

- "Again" makes the audio again from her text; it does not replay recorded audio. She is not asked again.
- "Speed", "Read my words back before sending", "Leave after silence", "Summarize long replies" and "Cleaned up" are
  kept in the profile and not acted on yet; every screen marks them "not used yet". Her words are said at your
  device's speed, a summarized reply reads its short part, and "Cleaned up" works as "As a brief".
- An agent's own voice needs a mouth whose voice can change during a call. With one that cannot, her words are said
  in the mouth's one voice; the screen still shows whose words they are.
- An agent on another machine and a person the agent is shared with keep today's path.
- Two agents in one conversation is out of scope: every hop between agents needs your spoken yes.
