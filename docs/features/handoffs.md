# Watch a session

"Tell me when billing is done": Pointe watches that session and tells you once, in its own words, when its turn
finishes, stops with an error, or gets stuck. It sends nothing to any agent. With no call up, the telling goes to the
inbox and to your notifications (ntfy, Telegram, desktop) while you are away.

## Use it

| Surface | How |
|---|---|
| Voice | "Tell me when billing is done", "stop watching billing". Hebrew too: "תגיד לי כש billing מסיים". Only words that name a session Pointe knows: "let me know when dinner is ready" goes to the voice as usual |
| The page | Tell me when done on a session's Working row; the row then says Watching. The home lists each watch with Stop watching |
| The Mac app | Under Working in the menu, "Watching 2 sessions" lists each watch with Stop watching. A watch your voice asked for on the call shows on the call screen with Watch it and No |
| The iPhone | How many sessions Pointe watches, never their names: the list of watches never crosses the phone's connection. A watch your voice asked for on the call, with the voice lock off, shows on the call screen with Watch it and No |
| Command line | `pointe watch billing` asks; you confirm on a screen. `pointe watch list` lists; `pointe watch stop billing` stops. Each needs a terminal. The older names still work: `pointe when billing --tell-me`, `pointe handoffs`, `pointe handoffs cancel billing` |

Pointe answers a new watch with one line: "I will tell you when "billing" finishes, stops with an error, or gets stuck. Keep
the computer awake." Pointe does not keep the Mac awake for you.

## What it tells

| The session | You hear and read |
|---|---|
| Ends its turn, done | "billing" finished. The watch ends |
| Ends its turn asking you something (a request, a prompt at its terminal, a last line that is a question or holds "(y/n)", a "Let me know." after a question, a numbered list of choices) | "billing" asked you something. The watch stays |
| Ends with an error, or its process exits | "billing" stopped with an error. The watch ends |
| Ends its turn with work it started still running | "billing" is not done: it ended its turn with work still running. Once; the watch stays |
| You interrupt it | Nothing. The watch stays |
| Waits for your approval 10 minutes, waits at its own terminal, or works 15 minutes with no record movement | "billing" is stuck, with the reason. Once; the watch stays |
| 12 hours pass | "I stopped watching "billing" after 12 hours. I can't tell whether it finished." In the inbox only, never a notification |
| Leaves (its session ends) for a minute | "billing" left before it finished. The watch ends |
| Pointe restarted, and the session is idle with record movement since the watch began | "I can't tell whether "billing" finished: Pointe was not watching the whole time." The watch ends |
| A program on this Mac stops the watch (`pointe watch stop`, the token) | "A program on this Mac stopped your watch on "billing"." A watch never goes quietly |

Pointe never says "did not finish": it says only what it saw. Every sentence is Pointe's own, from `WORDS` in
`pointe/handoffs.py`, with the session's name cleaned (no control, zero-width, bidi, variation-selector or tag
characters) and in quotes. The file keeps an outcome's end and the session's name, never its words: they are made again
from those each time they are shown. No word of the session's reply is said or shown as Pointe's. Each outcome is an
inbox card on its own session's row; a finished one has Send this to (below).

Two names, by where the words go. A session's name can be set by things that are not you: an agent's
title, and any program with the daemon's token (`POST /voice/register`, `/voice/rename`, `pointe agents add`).

| Where | The session is named |
|---|---|
| The page: the card, the inbox list, "Sent X's reply to Y" | As the sidebar names it, in quotes |
| Speech, notifications (ntfy, Telegram, desktop), what a terminal is told, a relay's read-back and the frame sent to another agent | By Pointe's own facts only (below) |

Pointe's own name for a session is, in order:

1. a name you gave it on a screen (the page, the Mac app, the phone app), renaming a session or adding an agent, or
   by a voice the voice lock was sure is yours, while it keeps that name;
2. else its folder's name, if that reads as a name: at most 3 words, no `.` `!` `?` `:` `;`, and no yes or no word
   (yes, no, ok, sure, approve, allow, deny, go, ...);
3. else "a session started 14:02".

When another session goes by the same, Pointe adds when each joined: "shop" (started 14:02), with the day when not
today. Two that joined in the same minute are "the earlier "shop" session" and "the later "shop" session". A session
that left is told with when it joined. Pointe records when each session joined where it registers, in its signed
`handoffs.json`, so the time survives a restart.

If `handoffs.json` was changed outside Pointe (its hash does not match, or it holds shapes Pointe does not write),
Pointe sets it aside, watches nothing from it, and says so in the inbox. Pointe starts either way. The notice stays,
across saves and restarts, until you dismiss it on a screen.

## Who can start one

Only you. A spoken "tell me when" starts a watch only when both hold:

- the words did not begin while Pointe was speaking or in the moment after (the same window the send gate uses), and
  are not an echo of Pointe's own words. Words in a push-to-talk press on the call's own device count as clean;
- the voice lock is on and confident it is you.

Stopping a watch by voice ("stop watching billing") needs the same: anything less changes nothing, and Pointe says
it needs your own voice or a screen.

With the voice lock off, Pointe cannot tell your voice from another, so a spoken "tell me when" only proposes, and you confirm it
on Pointe's page, where the card also shows during a call, or on the call screen of the Mac or iPhone app: "I will watch
"billing" once you confirm it on Pointe's page or in the app." The apps' card has the page's words and its Watch it and No,
and, like an approval's buttons, they take a tap only 0.7 s after the card came on screen. A session's reply, a relayed text and an
agent's `ask_human` never start a watch; an agent that wants a watch proposes it in its question, and you start it.

A request with only the daemon's token (`pointe watch`, `curl`, an agent's shell tool) only proposes. The proposal shows
on the page as "A command line asks Pointe to watch docs" (one by voice, "A voice on the call") with Watch it and No; Watch it sends the proposal's one-time
code, which only a screen can read; a paired phone's key can read it only for a proposal by voice. `pointe watch` is refused outright when its input is not a terminal. At most 6
proposals an hour from one client (its `x-pointe-client` header) and 20 from all; an ask refused for another reason
does not count, and neither does a proposal by your own voice. Dismissing a watch's outcome needs a screen or the phone, not the token.

These are speed bumps, not proof. Code running as you can read the page key and the file's key; the screens (the page on
this machine and the Mac app) are where the line is drawn. Over the phone's TLS listener only the phone app's key gets an
answer, and only for a proposal a voice made on a call: it reads that proposal's code and confirms it, or says No to it. A
command line's proposal and the list of watches stay the screens'.

## Send this to

A handoff sends only when the session's end is certain. `follow.gate(session)` is send for Codex, OpenCode, and Claude
Code records that write turn_duration or whose first entry names interactive Claude Code (`entrypoint: cli`) from
2.1.205; tell_only for a non-interactive Claude Code run (`sdk-cli`, the desktop app) that has written none, where
Pointe tells you but never sends. A record with nothing in it yet is tell only until its first turn ends; from then each
turn_end event's own gate counts. Only gate send can let a send fire, and only after the reader says done. A background
dev server keeps every turn partial: no send fires while it runs.

A finished session's card has Send this to, when its end was certain (gate send above; a card without it says the
turn finished, and Pointe sends nothing from it). It opens the whole last reply as it would go, labelled as that agent's
words, with what code found in it ("about 300 words, with 2 commands and one file path", and approval words when there
are any; never quoted). Characters that show nothing or reorder text (tag characters, bidi overrides, zero-width
marks) are taken out of what is shown, described and sent, and the card says "This reply had hidden characters; Pointe
removed 20." You pick the target; Send waits until the start and the end of the reply have each been in view on the
screen, not merely scrolled to. A second tap while the first send is on its way is refused. The send names the
reply's digest: a record entry written after the card opened changes it, and the send is refused with "That reply
changed since it was shown." It goes through the relay's own frame, hop limit (3) and same-text guard. By voice, the
live-screen rule on `main` (038c82ea) already keeps a long reply from going on a spoken yes.

The rules of a spoken relay hold for the card too. A key, token or password in the reply is masked (`readout.mask`) on
the card and in what goes. A reply that vouches for your yes, or carries the approval the target accepts only typed in
its terminal, is refused with the voice's line: "Not sent to docs: billing's reply speaks for your yes, and Pointe never
passes a yes on." The card never offers a session on another machine, and a send that names one is refused with the
voice's line too: "Not sent: docs is on devbox, and relays to or from another machine aren't supported yet."

## Per agent

Following is the follower's (`docs/design/follower.md`). In short:

| Agent | Tell |
|---|---|
| Claude Code | Yes, also on another machine (read from the hub's copy of its record while the link is up). On a record with no `turn_duration`, a slow Stop hook can make one turn look like two: tell only, never `send` |
| Codex | Yes. Watching names Pointe as the thread's client for hooks and plugin gating; the line that starts the watch says so |
| OpenCode | Yes |
| Older versions, Codex or OpenCode on another machine, agent frameworks | "I can only watch that one during a call." |

## Not yet

- A turn that ended while Pointe was not running is not told as finished after a restart: Pointe says it cannot tell.
  An outcome already written is told once.
- Claude Code's `notify_when_idle` (checked in its 2.1.337 binary) is a tool parameter for a Claude conversation about
  sessions on its machine; Pointe is not a Claude conversation, so tell does not use it. Not relied on.

## Files

`pointe/handoffs.py` (the store, the words, the voice parser), `pointe/api/handoffs.py` (the routes and the screen
rule), `pointe/handoffs_cli.py`, `pointe/ui_handoffs.html`, `pointe/agent_relay.py` (`describe`, `card_digest`). State:
`handoffs.json` and its key `handoffs.key` in the state folder, mode 0600. Tests: `tests/test_handoffs*.py`,
`tests/test_relay_describe.py`, and in the patch `tests/test_tell_daemon.py` and `tests/test_tell_page.py`.
