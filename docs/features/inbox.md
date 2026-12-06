# Inbox

When no call is up, Pointe's home is the inbox: what needs you, what is working, and what finished since you last
looked. It is the same list on the page and in the Mac menu bar, with the same words.

The words live in `pointe/inbox.py` (`COPY`); the page draws the inbox in `pointe/ui_inbox.html`, the Mac menu in
`apps/PointeKit/Sources/PointeUI/InboxMenu.swift`, both from `Inbox.swift`'s rules on the Mac side. "Needs you" and
"Working" come from `GET /voice/status`; "Done since" from `GET /voice/inbox?since=<epoch seconds>`, read from the
attention store ([attention items](../design/attention-items.md)).

## Use it

| Surface | Where |
|---|---|
| The page | The home, whenever no call is up. A call takes the screen back; hang up and the inbox returns |
| Mac | Click the Pointe item in the menu bar |

## What it shows

| Part | What is in it |
|---|---|
| Needs you | Each thing that waits, oldest first, requests Pointe holds before anything else (one from an older Mac, with no item, last). Each card names its session, its agent when more than one kind runs, how long it has waited, and its state in words |
| Working | Each session at work, as a word ("Working"), never a coloured dot. Idle and offline sessions are listed on one quiet line under it |
| Done since | Each session that finished a turn since you last looked: "Finished at 10:42", or "3 turns, last at 10:42". Names and times only |

"Since you last looked" is per screen: on the page, the time you last left the tab (switched away or closed it), read
again each time you come back; in the Mac menu, the time the menu last closed. A first look shows "Done in the last 12
hours". Clear, on the page, counts from now.

Every count is of items, as Needs you lists them, and the same on every screen: "3 need you" on the page's line under
the state, in the tab's title, in the Mac's menu bar item and its menu, and on the window's line. A request on a machine
that is down, or one somebody else is asked first, is listed but not counted. One function counts (inboxCount on the
page, MachineView.needingYou from InboxModel.items in the apps), so no screen counts what the inbox does not list. The tagline "One voice for all your
coding agents" shows only on an empty home.

## Held and reported never share a card

| Card | When | States | Answers |
|---|---|---|---|
| Held | A permission request Pointe holds: its answer is the gate | Needs approval | **Deny** and **Approve** |
| Reported | Something an agent told us: a question, a prompt waiting in its own terminal, a reply | Asks you · Waiting at its terminal · Replied | **Reply** (a question) or **Hear it** (a reply), and **Dismiss** |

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
- Reply and Hear it put the session in focus and start a call, so you answer by voice. Dismiss takes the item out of
  view on every screen until it changes.
- A prompt waiting in its own terminal has no answer here: answer it there.

## The answer names what it answers

Approve and Deny send the request's action digest, taken when the card was drawn, never when it is clicked. When the
request changed in the meantime, the Mac refuses the answer and nothing reaches the session; the card says "That request
changed. Look at it again before you answer." and the screen reads the status again, so the new request is what you see
next. A card whose request changed under the same id is drawn again and armed again. The same holds for the card shown
during a call, on the page and in the iPhone and Mac windows.

## Keys

| Key | Page | Mac menu |
|---|---|---|
| ⌘↩ (Ctrl+Enter off a Mac) | Approves the request whose card has focus; with focus on no card, the first held request | Approves the first held request, while the menu is open, with no call up |
| ⌘⌫ (Ctrl+Backspace off a Mac) | Denies it, the same way | Denies the first held request, the same way |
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
  line, then "Approve api's request" (⌘↩) and "Deny api's request" (⌘⌫). Every other item is a submenu with the same parts.
- Every line an agent wrote, a request's input included, starts with "│ ", so none reads as Pointe's words or as a
  button, even one that says "Approve". A held request's lines are at full contrast and open Pointe on it; what an
  agent reported is greyed. Text is broken at every line break a screen breaks at (U+2028 and U+2029 too), and the Mac
  writes those two as `\u2028`, `\u2029`, so no part of an agent's text starts a line without the mark.
- ⌘↩ in the moment after a request appears or becomes the first says "Read it first." and approves nothing.
- A menu cannot scroll a long request: past 8 lines, or a line over 120 characters, the menu offers Deny only and says
  "Too long for the menu. Open Pointe to read all of it before you approve." The window shows all of it.
- When an answer from the menu is refused, the reason is the first line of the menu until the menu closes or the
  item leaves. A Dismiss the Mac refused keeps the item, and says why.
- "Done since" is read when the menu opens, and every few seconds while it is open; never with the menu closed.
