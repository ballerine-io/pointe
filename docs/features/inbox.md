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
| Needs you | Each thing that waits, oldest first, requests Pointe holds before anything else. Each card names its session, its agent when more than one kind runs, how long it has waited, and its state in words |
| Working | Each session at work, as a word ("Working"), never a coloured dot. Idle and offline sessions are listed on one quiet line under it |
| Done since | Each session that finished a turn since you last looked: "Finished at 10:42", or "3 turns, last at 10:42". Names and times only |

"Since you last looked" is per screen: on the page, the time you last left the tab (switched away or closed it); in
the Mac menu, the time the menu last closed. A first look shows the last twelve hours. Clear, on the page, counts from
now.

## Held and reported never share a card

| Card | When | States | Answers |
|---|---|---|---|
| Held | A permission request Pointe holds: its answer is the gate | Needs approval | **Deny** and **Approve** |
| Reported | Something an agent told us: a question, a prompt waiting in its own terminal, a reply | Asks you · Waiting at its terminal · Replied | **Reply** (a question) or **Hear it** (a reply), and **Dismiss** |

- A held card shows the exact request, the tool and its input, word for word: what Approve lets run. A request that
  came cut short offers Deny only; approve it in its terminal.
- A reported card never says "approve" and never has an Approve button. When the agent's own words ask for approval,
  the card adds: "Pointe does not hold this request. A reply goes to the agent as words."
- Reply and Hear it put the session in focus and start a call, so you answer by voice. Dismiss takes the item out of
  view on every screen until it changes.
- A prompt waiting in its own terminal has no answer here: answer it there.

## The answer names what it answers

Approve and Deny send the request's action digest, the one the card was drawn from. When the request changed in the
meantime, the Mac refuses the answer and nothing reaches the session; the card says "That request changed. Look at it
again before you answer." and the screen reads the status again, so the new request is what you see next.

## Keys

| Key | Page | Mac menu |
|---|---|---|
| ⌘↩ (Ctrl+Enter off a Mac) | Approves the first held request | Approves the first held request, while the menu is open |
| ⌘⌫ (Ctrl+Backspace off a Mac) | Denies the first held request | Denies the first held request, while the menu is open |
| Esc | Closes a sheet. Never answers | Closes the menu. Never answers |

Esc is pressed by reflex to close things, so it never answers a request; ⌘⌫ is the Mac's chord for "delete" and needs
two keys. A new card's Approve ignores clicks and ⌘↩ for 0.7 seconds, so a click meant for the card before it does not
approve a request nobody read.

## Mac menu specifics

- Approve asks for Touch ID or your password, as the window's Approve does. Deny never asks.
- The first held request is shown inline: its session, each line of the request, then Approve (⌘↩) and Deny (⌘⌫).
  Every other item is a submenu with the same parts. Click a line of the request to open Pointe on it.
- A menu cannot scroll a long request: past 8 lines, or a line over 120 characters, the menu offers Deny only and says
  "Too long for the menu. Open Pointe to read all of it before you approve." The window shows all of it.
- When an answer from the menu is refused, the reason is the first line of the menu the next time you open it.
