# Memory

Pointe keeps up to 19 short lines in your own words: what matters now, what you are working toward, and how you want
to be told things. The brain reads them to choose what to say first, how long, and in which language. No model and no
agent ever writes a line: each one is a span of something you said or typed.

Memory is on by default. One setting turns it off (`memory.on`); off, nothing is kept and nothing is used.

The rules live in `pointe/memory.py`, the routes in `pointe/api/memory.py`, and the threat model in
[SECURITY.md](../../SECURITY.md) ("Memory").

## Use it

| Say or do | What happens |
|---|---|
| "Remember that release notes go last" | A line in How you work |
| "Remember that my goal is to ship the v2 API by January" | A Goal |
| "My focus today is the billing migration" | A Focus line, until 04:00 tomorrow |
| "My focus this week is the v2 API" | A Focus line, until the end of your last working day |
| "Forget that release notes go last" | Pointe says which line it removed |
| "Undo", within 15 seconds | The last keep or forget is undone |
| "Don't use my memory on this call" | Paused until the call ends |
| "Use my memory again" | Back on, with the same proof a keep needs |
| `pointe memory` | Every line, and what waits for a screen (`--json` for a script) |
| `pointe memory why <id>` | Your exact words, when, how Pointe knew it was you, and what the line replaced |
| `pointe memory add "<text>"` | Proposes a line: it waits for a screen (`--focus today`, `--focus week`, `--goal`) |
| `pointe memory forget <id>`, `pointe memory pause` | Forget a line; pause memory until a screen turns it back on |
| `pointe memory export <file>` | A Markdown copy. Nothing reads one back |

The Hebrew openers work the same: "תזכור ש..." or "תזכרי ש...", "הפוקוס שלי היום ...", "הפוקוס שלי השבוע ...".

On a screen, Memory is on the page: Settings, Memory, then Memory…, with every line, when and how you said it, Forget,
and Pause memory. While memory is paused, the call shows a Memory paused chip on the page and in both apps; in the Mac
app the chip opens the page's Memory, and on the iPhone it says Memory is on your Mac's page. The apps have no Memory
view of their own yet.
Only those openers keep a line, and only at the start of what you say. "From now on", "my goal is" and "note about me"
alone keep nothing: people say them while thinking aloud.

Writes from the command line need a terminal: an agent's shell tool has none on its input, so `pointe memory add`,
`forget` and `pause` refuse to run there. That is a speed bump, not proof that you typed it.

## The three sections

| Section | Holds | How long | At most |
|---|---|---|---|
| Focus | What matters now | "Today" ends at 04:00 the next morning. "This week" ends with your last working day (`week.last_day`, Friday unless you set another). A date set on a screen, a week at most | 3 |
| Goals | Longer outcomes | Until you change it | 4 |
| How you work | How Pointe should brief you, and what it should know about how you work | Until you change it | 12 |

Each line is at most 140 characters. A Focus line that names a session ("my focus today is billing") is linked to that
session, so what billing says can be put first.

When a section is full, Pointe asks which line goes and reads the two oldest; say one of them, "the first", "the
second" or "never mind". A line that says mostly what one already there says is not added: "That is already there:
... Replace it?"

## When Pointe keeps a line at once

| The turn has | What happens |
|---|---|
| Your voiceprint matched, or you held push-to-talk on the phone, the Mac app or the page, or you typed it on a screen | Kept at once. "Kept: ... Say undo to drop it." |
| None of those, and Soniox ears (they have the echo guard) | Read back: "Keep this: ...? Say yes to keep it." Kept on that yes within a minute |
| None of those, and other ears | It waits in Settings, Memory, on the page. "Or hold push-to-talk and say it again." |
| A press through `pointe talk` (the system-wide shortcut route) | Never counts as proof: treated as the rows above without a signal |
| Words heard while Pointe was speaking or a second after | Nothing: no keep, no card, no read-back |
| A meeting, someone else on the call, or memory paused | Nothing is kept or proposed |

Per setup: the two setups with Soniox ears read a line back and take a spoken yes. Free start, One OpenAI key, Voice
stays on your Mac and Fully local put it on a card, and keep it at once with push-to-talk. Whether the voice lock works
with those four setups' ears is not verified yet.

A line typed or confirmed on a screen is said once by voice at your next turn where your voiceprint matched or you held
push-to-talk: "One line was confirmed on the page at 14:02: failures first, then the rest. Say forget to drop it." A
screen is a weaker proof than your voice or your hand on the button (SECURITY.md says why), so you hear about it.

Words Pointe heard while it was speaking, or that repeat what it said, are not memory's at all: no keep, no card, no
read-back. If you hold push-to-talk and cut Pointe off, it answers "Say it again once I've stopped." "Undo" and "yes" to "Replace it?" need the same proof as a keep. With the voice lock set up, a voice it did
not match gets a card on the screen, never a read-back.

## Lines about approvals

A line with explicit approval wording ("pushes need my approval", "deploys are preapproved", "don't ask me before
pushing", "merge without asking") is never kept by voice. It waits on your screen, and only a screen keeps it. Pointe
says: "Pointe never uses memory to approve anything; this line is kept as your preference only." Approvals stay in
Settings, Approvals. Other phrasings, such as "ask me before any deploy" or "the deploy is on Thursday", keep by voice
as your preferences. Memory never approves anything, whatever a line says.

## What is never kept

- Links, file paths, shell commands, anything that looks like a password or a key, and hidden characters. A file name
  such as README.md or Node.js is not a link.
- Anything a session, an agent, a tool, an MCP question or a meeting said. Only your own turns are read.

These still keep: "update the changelog for the release", "let me know failures first", "never allow more than one
sentence", "release notes go last".

## Where it is kept

`memory.json` in Pointe's folder (0600), with a check that only this install can make. If another program changes the
file, memory is not used, and the view says "Memory was changed outside Pointe": keep the change or go back, on a
screen. `memory-history.jsonl` keeps what changed, when and how, for 30 days after a line leaves; then its words are
erased. Erase on a History row removes a line's words from both files at once. Your words may also be in that call's
record and Pointe's log: Erase does not reach those, and says so. "Forget everything" needs the word "forget" typed on
a screen.

## The Memory view

Settings, then Memory (the page). It shows every line in its section, with when you said it, how Pointe knew it was
you, and the session it came from. On a line's menu: Edit, Move to another section, Forget. Add a line there, or Keep
or No a line that waits for a screen: Keep works only once the whole line is on the screen. History puts a line back or
erases its words now. Pause, and Turn memory back on, are at the top. The view says how many tokens the lines add to
each call and which vendors receive them. The apps get the view later.

## How it reaches the models

The brain gets the lines as a second block of its system prompt, after the instructions, with its own cache point
(`pointe/standing.py`). The dictionary line, the reply-length rule and the machines line moved into that block too: they
change rarely, so they no longer ride in each changed `[right now]` message.

- A line kept during a call is one note in the conversation; the block stays as it was, so the cache holds.
- A forget, an edit, a move, a pause, a Focus line that ended, a meeting, a guest on the call, or a withdrawn vendor OK
  rebuilds the block before the next request, and the notes in the conversation are blanked: the words leave both.
- The reader that writes session reports gets your Focus and Goal lines only (at most 400 characters), to judge
  urgency. A report that repeats one of them anyway is not spoken: Pointe says the session's own words instead.
- The checker, the ears, the voice and the session notes get nothing.
- When a vendor runs out of quota and another stands in, the lines go to the stand-in only if it may have them (the
  Gemini OK below); the view lists every stand-in that may.
- Nothing checks the words of a message to a session for your lines: the brain is told never to pass them on, and
  that instruction is all there is.

Gemini's free tier lets Google review what it is sent, and Pointe cannot tell a free key from a paid one. With a
Gemini brain or reader, the lines are not sent until you give a one-time OK on a screen; "Stop sending" withdraws it.
