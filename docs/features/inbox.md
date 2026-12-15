# Inbox

When no call is up, Pointe's home is the inbox: what needs you, what is working, and what finished since you last
looked. It is the same list on the page, in the Mac menu bar and on the iPhone, with the same words.

The words live in `pointe/inbox.py` (`COPY`); the page draws the inbox in `pointe/ui_inbox.html`, the Mac menu in
`apps/PointeKit/Sources/PointeUI/InboxMenu.swift`, both from `Inbox.swift`'s rules on the Mac side. "Needs you" and
"Working" come from `GET /voice/status`; "Done since" from `GET /voice/inbox?since=<epoch seconds>`, read from the
attention store ([attention items](../design/attention-items.md)).

`pointe inbox` prints the same list on the command line, and `pointe approve <n>` answers from there (below). With no
call, a Claude Code, Codex or OpenCode request waits in the inbox while one of your screens is live
([Hold without a call](#hold-without-a-call); `pointe/presence.py`).

## Use it

| Surface | Where |
|---|---|
| The page | The home, whenever no call is up. A call takes the screen back; hang up and the inbox returns |
| Mac | Click the Pointe item in the menu bar |
| iPhone | The app's home, whenever no call is up ([The iPhone app](../iphone-app.md#the-home-the-inbox)). Approve asks for Face ID |
| Command line | `pointe inbox`, then `pointe approve <n>` or `pointe deny <n>` ([below](#on-the-command-line)) |

## What it shows

| Part | What is in it |
|---|---|
| Needs you | Each thing that waits, oldest first, requests Pointe holds before anything else (one from an older Mac, with no item, last). Each card names its session, its agent when more than one kind runs, how long it has waited, and its state in words |
| Working | Each session at work, as a word ("Working"), never a coloured dot. Idle and offline sessions are listed on one quiet line under it |
| Done since | Each session Pointe heard finish a turn since you last looked: "Finished at 10:42", or "3 turns, last at 10:42". Names and times only. With or without a call ([which turns](#which-turns-are-listed)) |

"Since you last looked" is per screen: on the page, the time you last left the tab (switched away or closed it), read
again each time you come back; in the Mac menu, the time the menu last closed. A first look shows "Done in the last 12
hours". Clear, on the page, counts from now.

Every count is of items, as Needs you lists them, and the same on every screen: "3 need you" on the page's line under
the state, in the tab's title, in the Mac's menu bar item and its menu, and on the window's line. A request on a machine
that is down, or one somebody else is asked first, is listed but not counted. One function counts (inboxCount on the
page, MachineView.needingYou from InboxModel.items in the apps), so no screen counts what the inbox does not list. The tagline "One voice for all your
coding agents" shows only on an empty home.

## Since you were last here

Above the inbox, the page shows Since you were last here: what you sent and approved, and what your sessions did. It
starts at the later of the end of your last call and your last look at a Pointe screen. It lists what you sent and
approved on that call, which sessions finished, failed or are stuck, your open loops (what you said you would do, each with Done and Not mine), and the sessions Pointe
watches ([Watch a session](handoffs.md)). Pointe builds it in code from its own records; no model writes it
(`pointe/since.py`, `GET /voice/since`).

| Surface | Where |
|---|---|
| Voice | "What happened?", "What did I promise?": the call reads it in short words |
| The page | The top of the home, with no call up |
| Mac | The top of the menu bar item's menu, with the page's words, as text: Done and Not mine are on the page |
| iPhone | Not yet: the call reads it to you, and the page shows it |
| Command line | `pointe since`. It takes no time: for what finished since a time, `pointe inbox --since HH:MM` |

## Held and reported never share a card

| Card | When | States | Answers |
|---|---|---|---|
| Held | A permission request Pointe holds: its answer is the gate | Needs approval | **Deny** and **Approve** |
| Reported | Something an agent told us: a question, a prompt waiting in its own terminal, a turn that failed, a reply | Asks you · Waiting at its terminal · Its last turn failed · Replied | **Reply** (a question, a failed turn) or **Hear it** (a reply), and **Dismiss** |

- A held card first says the tool and where it runs, in normal weight: "Tool: Bash", or "Tool: Bash in
  /other/folder" when it runs outside the session's folder (a line break in either is written as `\n`, so it stays one
  line). Then everything Approve allows: the command, or else the file's path, first, then every other field of the
  tool's input as "name: value", sorted (`content` of a Write, `old_string` and `new_string` of an Edit,
  `dangerouslyDisableSandbox`, any field of an MCP tool). A known-harmless field (`timeout`) comes last and smaller,
  never hidden. Each further line of a value starts with "↳ ", so a line inside a value never passes for a field of its
  own. Then the agent's description as "Agent's note (not what runs)". The window's card and the Mac menu follow the
  same rule.
  A long request scrolls in its box with "More below: scroll the box to read all of it before you approve.", and
  Approve waits until the box was read to its end; a redraw keeps where the box was scrolled and that it was read. A
  request that came cut short offers Deny only; approve it in its terminal.
- A reported card never says "approve" and never has an Approve button. When the agent's own words ask for approval,
  the card adds: "Pointe does not hold this request. A reply goes to the agent as words."
- An agent's question or message through `pointe mcp` ([harnesses.md](../harnesses.md#any-agent-pointe-mcp)) has no
  session: its card names the agent ("Asks you", or "Tells you" for a message), quotes its words, and is counted.
  Its Reply goes to the question's own card on the page (on the Mac, it starts a call), and its Dismiss answers it as
  dismissed, so the agent hears so.
- Reply and Hear it put the session in focus and start a call, so you answer by voice. Dismiss takes the item out of
  view on every screen until it changes. Only an item on the screens now can be dismissed: a dismiss for any other id
  is a no-op, so none can hide a request before it is held. A held card has no Dismiss, and Pointe refuses one that
  names a held request: it stays on every screen until you approve or deny it here or in its terminal.
- A prompt waiting in its own terminal has no answer here: answer it there.
- A session whose turn failed shows "Its last turn failed" and "Stopped on an error at 10:42". It is no request: no tap,
  key or spoken yes approves anything there. The card goes when a new turn begins, when you dismiss it, or when the
  session closes; the next failure is a new card.

## When your agents rarely ask

Claude Code 2.1.283 and later starts a terminal session in `auto` mode, where a second model reviews most actions
instead of asking you ([Claude Code's permission modes](https://code.claude.com/docs/en/permission-modes)). In that mode,
and in `bypassPermissions`, a session asks less often. This is what still reaches the inbox, and what does not. The two modes give the same result: Pointe does not read the mode here. The table
says what `tests/test_inbox_auto_mode.py` shows with made-up sessions, not with a live agent. "Screen" is a screen that
is live ([Hold without a call](#hold-without-a-call)).

| Event | Agent | No call, no screen | No call, a screen | On a call |
|---|---|---|---|---|
| A permission it still asks for | Claude Code | Waiting at its terminal | Needs approval | Needs approval |
| | Codex, a command | Waiting at its terminal | Needs approval | Needs approval |
| | Codex, a file change | Waiting at its terminal | Waiting at its terminal | Needs approval |
| | OpenCode, a read outside the project | Waiting at its terminal | Needs approval | Needs approval |
| | OpenCode, an edit | Waiting at its terminal | Waiting at its terminal | Needs approval |
| The same, asked by a subagent | Claude Code | Waiting at its terminal | Waiting at its terminal | Needs approval |
| A question with choices, or a plan to accept | Claude Code | Waiting at its terminal | Needs approval | Needs approval |
| A question with choices | Codex, OpenCode | No | No | No |
| A turn that finished | All three | Done since | Done since | Done since |
| A turn that ended on an error | All three | Its last turn failed | Its last turn failed | Its last turn failed |
| A command auto mode refused | Claude Code | No | No | No |

- "Waiting at its terminal", "Needs approval" and "Its last turn failed" are under Needs you. A Claude Code prompt that goes back to its terminal
  is listed only once Claude Code says the session waits there and has waited 15 seconds. A session idle at its own empty
  prompt is not listed.
- A held question or plan has Approve, but Approve sends only "allow". Claude Code's hooks reference says these two need
  the answer itself as well: answer them in the terminal.
- A request that goes back to its terminal shows as "Waiting at its terminal" after about 20 to 40 seconds, by the
  timers in the code: the 15 seconds above, and how often Pointe asks Claude Code. Not timed with a live agent.
- A session whose turn ended on an error is no longer under Working. An app older than this card does not list it, and
  alerts you to it all the same. Closing a terminal in the middle of a turn is not an error, and nothing is listed.
- [Watch a session](handoffs.md) to be told when its turn ends: Needs you then says "billing finished" or "billing
  stopped with an error", for all three agents. That card then stands for "Its last turn failed": one failure, one card.
- A plan in Codex or OpenCode is not covered by the tests.

How each agent's events reach Pointe: [harnesses.md](../harnesses.md#what-reaches-the-inbox).

### Which turns are listed

Pointe follows the turn ends of every joined session, with or without a call, and lists each turn once. It reads no
words for this, and asks no model. It looks about every 1.5 seconds.

| The turn | Under Done since |
|---|---|
| Ended with the agent's answer | Yes |
| Ended, and a command it started still runs in the background | Yes. A dev server runs until you stop it. A long build can still be running when its session shows as finished |
| Ended, and an agent it started still runs in the background | When a turn ends with no agent running, as after the agent's report. At most an hour: an hour after the first turn held back, the last one is listed, and from then on each turn as it ends, until one ends with no agent running. Each is listed with the time it ended. So a session whose agents work longer than an hour is listed while they still work |
| Ended like that, and its session then exited | Yes, at the exit, with the time it ended |
| Stopped on an error | No: under Needs you, as "Its last turn failed" |
| Was interrupted, or its terminal was closed in the middle of it | No |
| Is the one that ran `/pointe:voice` | No, for a session on this machine. On another machine that turn is listed too |

Not listed:

- A turn that ended while Pointe was not running, or in the first seconds after it started.
- A turn still held for a background agent when you take its session off Pointe, or when Pointe restarts.
- A failed turn after Pointe restarts. "Since you were last here" still says it.
- A turn of a Codex session started with a plain `codex`, which keeps its thread to itself.
- With no call up: a turn of an agent from a framework ([harnesses.md](../harnesses.md)), or of Codex or OpenCode on
  another machine. On a call these are listed.

Codex does not tell Pointe about work left in the background, so its turn is listed when it ends.

## The answer names what it answers

Approve and Deny send the request's action digest, taken when the card was drawn, never when it is clicked. When the
request changed in the meantime, the Mac refuses the answer and nothing reaches the session; the card says "The request
changed. Review it again." and the screen reads the status again, so the new request is what you see next. A card whose
request changed under the same id is drawn again and armed again. The same holds for the card shown during a call, on
the page and in the iPhone and Mac windows.

## How an answer ends, in the apps

Only an answer the Mac took takes the request away and plays the success haptic. Every other ending keeps it, with one
line under its buttons (in the Mac menu, over the list), which VoiceOver says once:

| What happened | The line |
|---|---|
| You cancelled Face ID, Touch ID or the passcode | "Cancelled. No answer sent." The Mac menu says it when you open it again; no window opens |
| The check did not pass, Pointe refused the answer, or the Mac could not be reached | Why, starting "Not approved:" or "Not answered:", or that the Mac is not reachable |
| Another request took its place | "The request changed. Review it again." |
| The answer went out, and no reply came or Pointe could not confirm the session got it (a session on another machine) | "Not confirmed: your answer may have arrived." The request stays until the next status says it was answered |

While the check or the answer runs, Approve and Deny are off and a second tap or key does nothing. An action on a
notification ends the same way: "Already answered" only when it was, and a request that still waits is posted again.

## Keys

| Key | Page | Mac menu |
|---|---|---|
| ⌘↩ (Ctrl+Enter off a Mac) | Approves the request whose card has focus; with focus on no card, the first held request | ⌘Y approves the first held request, while the menu is open, with no call up (⌘↩ is Connect and Hang up in the Call menu) |
| ⌘⌫ (Ctrl+Backspace off a Mac) | Denies it, the same way | ⌘D denies the first held request, the same way |
| Esc | Closes a sheet. Never answers | Closes the menu. Never answers |

Esc is pressed by reflex to close things, so it never answers a request; ⌘⌫ is the Mac's chord for "delete" and needs
two keys. With focus in what an agent reported, the keys answer nothing. A key held down (repeating) answers nothing.
Approve, by click or key, waits 0.7 seconds after its request was first drawn, and again after its card became the
first one, so a hand meant for the card before it does not approve a request nobody read; ⌘↩ in that moment says
"Read it first." A request with no digest (an older Mac) is answered with a click only.

## Mac menu specifics

- With no call up the inbox comes first in the menu, then the call's controls. During a call the window's card owns
  the answer: the menu lists what waits after the call's controls, without Approve or Deny, and a held request offers
  "Open Pointe to answer it".
- Approve asks for Touch ID or your password, as the window's Approve does, and the prompt names the session and the
  first line of what runs. After the check the request must still be the one the menu showed, by its action, or the
  menu says it changed. Deny never asks.
- The first held request is shown inline: its session, then "Tool: Bash" (and its folder), then what runs, line by
  line, then "Approve api's request" (⌘Y) and "Deny api's request" (⌘D), the Call menu's keys. Every other item is a
  submenu with the same parts.
- Every line an agent wrote, a request's input included, starts with "│ ", so none reads as Pointe's words or as a
  button, even one that says "Approve". A held request's lines are at full contrast and open Pointe on it; what an
  agent reported is greyed. Text is broken at every line break a screen breaks at (U+2028 and U+2029 too), and the Mac
  writes those two as `\u2028`, `\u2029`, so no part of an agent's text starts a line without the mark.
- ⌘Y in the moment after a request appears or becomes the first says "Read it first." and approves nothing.
- A menu cannot scroll a long request: past 8 lines, or a line over 120 characters, the menu offers Deny only and says
  "Too long for the menu. Open Pointe to read all of it before you approve." The window shows all of it.
- When an answer from the menu is refused, the window opens on the request, and the reason is the first line of the
  menu until the menu closes or the item leaves. A Dismiss the Mac refused keeps the item, and says why.
- "Done since" and Since you were last here are read when the menu opens, and every few seconds while it is open;
  never with the menu closed. Since you were last here shows only when it has something, and only for this Mac: a
  paired machine does not serve it. A read that fails keeps what it showed. A line too long for the menu is cut, as an
  agent's line is. When it comes or goes, the list below it moves, so Approve waits again.

## On the command line

```
pointe inbox [--since HH:MM]
pointe approve <n>
pointe deny <n>
```

`pointe inbox` prints the same three groups, in the same words:

```
Needs you
  1. billing asks to run this:
     Bash
     {"command": "rm -rf build"}
     Its note: Remove the old build
     Answer: pointe approve 1, or pointe deny 1
  2. docs needs you
     Which branch should I use?
     Answer it in its session, or on a call.

Working
  shop

Done since 09:40
  ledger: 2 turns, last at 10:12
  atlas on devbox: Finished at 09:52
```

- **Needs you**: oldest first. A request Pointe holds shows the exact request, as the card on the page does (hidden and
  control characters written as escapes), and how to answer it. Anything an agent only told Pointe about (a question,
  a prompt in its own terminal, a failed turn, a reply) says where it is answered, and never offers approve.
- **Working**: sessions running a turn that wait for nothing.
- **Done since**: each session that finished a turn since the time. Without `--since`, the last 8 hours.

`pointe approve <n>` and `pointe deny <n>` answer item `n` of the list `pointe inbox` printed last. `pointe approve` is
refused when its input is not a terminal (an agent's shell tool has none): type it in a terminal yourself, or approve
on a screen. That is a speed bump against code running as you, not proof that you typed it (SECURITY.md).
`pointe deny` and `pointe inbox` need none. They take the same
path and the same checks as a tap on the page, and the approvals record says the answer came from the command line
(`via: cli`). The list names each request by its id and its action digest: if the request changed or was answered
meanwhile, Pointe refuses ("that request changed" or "no longer pending") and nothing reaches the session. Run
`pointe inbox` again and answer what it shows. A request that reached Pointe cut short can be denied here, never
approved: approve it in its terminal.

Both need a running Pointe. The list is kept in `inbox-shown.json` in Pointe's folder (0600), with no request text.

## Hold without a call

With no call up, a permission request of a session on this machine waits in Pointe when one of your screens is live:
an open Pointe page, the Mac app, or the iPhone app in the foreground. That is a Claude Code session running in a
terminal, a Codex session (0.131.0 or later) or an OpenCode session (v2.0.4 or later). Each screen reports itself every
10 seconds (`POST /voice/presence`) and counts for 30 seconds after its last report. The request then shows on the page,
in the Mac menu and in `pointe inbox`, and any of them answers it. Its own prompt in the agent's terminal still shows it
and still answers it; an answer there clears it from Pointe within about a second.

Otherwise it goes to its own prompt at once, as before:

- no screen is live (and "hold for my phone" is off);
- `approvals.hold` is `call`;
- `approvals: terminal` is set;
- the session is a Claude Code in an IDE (VS Code, JetBrains) or the desktop app, or of a kind it did not say (it is
  recorded at join, from `CLAUDE_CODE_ENTRYPOINT`, or from Claude Code's record of the process for a session Pointe
  found and added itself; only `cli` is a terminal), runs on another machine, or is an agent
  built on an agent framework. IDE sessions may follow after a check of their own dialog;
- its Claude Code is older than 2.1.69 (read from its transcript): before that its hook does not say which requests
  are a subagent's (below);
- its Codex is older than 0.131.0, its OpenCode older than v2.0.4, or Pointe cannot read the version;
- the card could not show what a yes grants: a Codex file change, a Codex command whose request grants more than it
  runs, an OpenCode edit, or an OpenCode shell command (below).

When Pointe sees a Codex or OpenCode request it does not hold, the screens list it as "Waiting at its terminal" (a
permission prompt in its terminal; answer it there) until it is answered there. They never offer to approve it.

Whether a screen is live decides only when the request comes. Once held, it keeps the same deadline as on a call (280
seconds) even if your screens go (a reload, an app switch, the phone locked): its own dialog is drawn all along, and
handing it back would only take Pointe away from you. A call that ends leaves a request held while a screen is live.
During a call nothing changes.

**If Pointe stops while a request waits**, the request is at its agent's own prompt, where you can answer it meanwhile.
So Pointe never offers it again after it starts: the card, and `pointe inbox`, take no answer for a request from before
the restart, and an Approve still open on a screen is refused. Until Pointe knows better, the session says "A request
from before the restart, to check in its terminal". Claude Code's own list of sessions (`claude agents --json`) settles
it: it still waits ("A permission prompt in its terminal") or it is gone. Where Pointe cannot read that list (no `claude`
on its path, a Claude Code without that command, no answer in time), the line stays until the session goes on, asks
again, or is resumed in a new process: Pointe does not guess. On a call it reminds you of it once, and not again after
another restart. While the line is there, a request from a person you invited is not sent to that session. Codex and
OpenCode send what still waits again, as a new request. A request on another machine is that machine's to hold: its card comes back only while the
machine still holds it.

Only you are offered it: the people you invited to this machine see a request with no call of yours only as before
(when one of them can answer it on a call of theirs). A request held for a person who then can no longer answer goes
to its terminal, as in 0.12, even with a screen of yours live.

What counts as live:

- The Mac app reports at most every 10 seconds (it checks every 0.7) while it runs, in the menu bar too, so with the
  Mac app running a request is always held: it says "Pointe is running", not "you are looking". "Hold for my phone"
  matters only without it.
- The page reports while its tab is open, in view or not.
- The iPhone app reports while it is in front, including while Face ID, the passcode, Notification Center or a banner
  covers it for a moment; it stops when it goes to the background.

| Setting (`prefs.json`) | Values | Default |
|---|---|---|
| `approvals.hold` | `present`: held when a screen is live as the request comes. `call`: held only on a call, as before | `present` |
| `approvals.hold_for_phone` | Hold for my phone: with no live screen a request still waits for you, until its deadline | off |

Set them on the page or in the apps once those show them, or with `POST /voice/prefs`.

### Which agents, and why

| Agent | Held with no call | Why |
|---|---|---|
| Claude Code (terminal) | yes | Its dialog is drawn while its PermissionRequest hook waits on Pointe, and answers the request. Claude Code does not end the hook when its dialog is answered, so Pointe watches the session's transcript: the answer writes the tool's result, and the request leaves Pointe within about a second. Checked live, 2.1.337 (`tests/e2e/hold_no_call.py`) |
| Codex 0.131.0+ | yes, a plain command | Codex's daemon sends an approval request to every client of the thread, so its TUI draws its own prompt while Pointe has it; the first answer wins and every client hears `serverRequest/resolved`, which ends Pointe's hold. A pending request has no timeout. Read in Codex 0.160.0's source, not yet checked live |
| Codex: a file change, or a command that grants more than it runs | no: its TUI | A file change names a folder, not the change. A command may also grant the network, folders to write outside the sandbox, another environment, or input to a command that already runs (or a field this Pointe does not know): the card shows each, but Approve would allow more than the command, so its TUI keeps it. On a call such a request takes a tap, never a spoken yes |
| Codex: no plain accept offered | no: its TUI | Approve would send nothing Codex takes |
| OpenCode v2.0.4+ | yes: reads, searches, fetches and other tools | Its service sends `permission.asked` to every client, so its TUI draws its own prompt; `permission.replied` ends Pointe's hold, and so does the request leaving its pending list (an interrupt sends no event). A pending request has no timeout. Read in OpenCode v2.3.2's source, not yet checked live |
| OpenCode: an edit | no: its prompt | The request names the file, not the change. Its prompt shows the change. On a call it takes a tap, never a spoken yes |
| OpenCode: a shell command | no: its prompt | The request names only the parts OpenCode checks (`export`, `cd` and the like are left out), and not its folder. On a call Pointe reads the whole command and folder from the tool call that asked; without it the parts are shown as parts and the card says the whole command is only in OpenCode's prompt. A tap there still approves the whole command, so look at OpenCode's prompt first, or answer there. That read is not yet checked live, so with no call its prompt keeps it, and on a call it takes a tap, never a spoken yes |

With no call, nothing else reads the requests of a Codex or OpenCode session, so Pointe runs a watcher for each joined one that only
brings its permission requests (`watch_approvals` in `pointe/harnesses/codex.py` and `opencode.py`): no record, no
report, nothing a model reads, no paid call. It runs while `approvals.hold` is `present` and `approvals` is not
`terminal`, and stops when a call or a night shift follows the session; a request it already brought stays held. A
request Pointe let go (no screen, or its deadline) is not offered again until a call starts. The deadline is 600
seconds for both, as on a call. When Codex's daemon restarts (it updates itself), its requests are numbered anew: a
card from before closes ("that request is gone: Codex restarted"), a tap on it is refused, and an answer only ever goes
back on the connection its request came on.

For Codex this keeps Pointe subscribed to the thread while it is joined, as a call did: Codex then names Pointe as the
thread's client in its own hooks and plugin checks for later turns ([harnesses](../harnesses.md#codex-cli-pointeharnessescodexpy)).

For Claude Code, Pointe watches the file the hook names (Claude Code moves a session to a new file on `/clear` and
`/resume`), with or without a call: an answer in its own dialog lets Pointe go at once. Pointe finds the request's own
tool call in that file, and only that tool's result counts as the answer. For every agent, a tap that comes after an answer at its own prompt, before Pointe looked again, is refused
("it was answered in its terminal") and nothing is delivered. The same holds for a tap after Claude Code's hook
dropped, on a call too: 0.12 tried to deliver it, now it gets 409.

A subagent's request (the Task or Agent tool) is not held with no call: the subagent runs in the background, and its
dialog is not drawn in the main view (it is under "↓ to manage"), so it stays with its terminal, as before. Claude
Code names such a request in its hook (`agent_id`) from 2.1.69; an older Claude Code is not held at all.

Limits:

- When Pointe cannot find the request's own tool call in the file (an input written differently there), any change
  counts: a step of the same turn, or a subagent's result, written while the request waits then lets it leave Pointe
  early, and it is answered in its terminal.
- Several requests at once (tools run in parallel): the second waits its turn behind the first, and is held and shown
  once the first is answered; the first tool's result is not its answer. A Codex or OpenCode request that waits its
  turn stays at its own prompt meanwhile, and an answer there takes it out of the line.
- An OpenCode TUI in auto-accept (`opencode --auto`) answers each request itself as it comes: Pointe lets go at once.
- A No from Pointe to an OpenCode request also rejects the other requests of the same step that wait at OpenCode's
  prompt (OpenCode does this itself).

## For screens and scripts

| Route | What |
|---|---|
| `POST /voice/presence` | `{surface: "page" \| "mac" \| "phone", foreground: true \| false, id}`. Returns `{live, hold, hold_for_phone}` |
| `GET /voice/inbox?since=<epoch seconds>` | `since`, `done` (`[{session, machine, source, turns, first_at, last_at}]`), `epoch`, `seq`; and, for `pointe inbox`, `needs_you` (each with `n`, `kind`, `trust`, `item`, `action_digest`, `session`, `title`, `at`; a held one adds `request_id`, `request`, `note`, `can_approve`, `can_deny`, `why`; a reported one `words`, and an agent's question through `pointe mcp` also `question` and `notice`), `working` (`[{session}]`) and `presence` |
| `GET /voice/status` | gains `presence` `{live, hold, hold_for_phone}` |

Answer a held item with `POST /voice/approve {session, request_id, decision, action_digest}`, as a tap does.
