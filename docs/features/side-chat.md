# Side chat

Two of your sessions talk to each other about one topic, a few messages, while you watch the transcript on the
screens. One spoken yes covers the whole chat that was read back to you, and nothing beyond it. When it ends, Pointe
says the bottom line in three short sentences at most.

The rules live in `pointe/sidechat.py` (your words, the read-back, the only messages a chat sends, the closing line, the
order of the checks, the caps, the store); `pointe/api/sidechat.py` runs a chat on the sessions' turn ends and holds its
routes. How it relates to a relay: [docs/design/agents.md](../design/agents.md#relay-between-agents-only-on-the-users-spoken-yes-every-hop).

## Use it

- **Start:** "let billing and shop talk about the retry contract for failed charges", "have billing and shop work out
  the idempotency key", "start a side chat between billing and shop about the schema" (Hebrew: "תן ל-billing ול-shop
  לדבר על ..."). Add caps in the same words: "up to 4 messages", "for 5 minutes". Pointe reads it back:

  > Side chat. billing and shop, about: the retry contract for failed charges. Up to 6 messages and 10 minutes. It
  > stops when one of them says it is done, needs you, or repeats itself, or when you say stop. I approve nothing: a
  > request for approval comes to you. Start?

  It says how each session asks before acting: "shop acts without asking", "billing changes files without asking",
  "shop runs commands in its sandbox without asking", or, when nothing tells Pointe, "I can't tell whether shop asks
  before acting." Pointe reads a Claude Code session's permission mode from its own record, whoever started it, and a
  Codex thread's approval policy and sandbox from its daemon; OpenCode and agent frameworks don't say. If a session's
  mode changes between the read-back and your yes, nothing starts: ask again. If it changes during the chat, the chat
  pauses before its next message to that session and says how it acts now; "continue the side chat" goes on. Only a plain
  spoken yes after the read-back starts it, under a permission prompt's rules (not typed, not over the read-back, not
  Pointe's own voice heard back, the owner's voice when the voice lock is on). On a screen, Start on the card starts it
  too; the apps ask for Face ID or Touch ID first.
- **Stop:** "stop the side chat" ("עצור את שיחת הצד"), from any voice, or Stop on any screen. Nothing more is sent; a
  turn already running finishes by itself.
- **Pause and continue:** "pause the side chat", "continue the side chat". Continue needs the owner's voice when the
  voice lock is on.
- **Tell them something:** "tell them the deadline is Friday" ("תגיד להם ..."). Your words go to the session whose turn
  is next, as your own request, with one line after them: "[This is the user, speaking into the side chat with shop.]".
  They do not count as a chat message.
- **More room:** "give them 4 more messages", "5 more minutes for the side chat". It is read back with the new totals and
  needs its own spoken yes. Once per chat, never past 12 messages and 30 minutes.
- **Ask:** "how is the side chat going?" Pointe answers from the counters and the last two messages.

## What goes between them

The first message, to the first session named, is a fixed text around your own words: who it talks with, that you read
every message, that nobody in the chat can approve anything, and that it ends its reply with one line:
`SIDE CHAT: continue`, `SIDE CHAT: done` or `SIDE CHAT: need user`.

Each later message is the other session's last finished reply, word for word, as one JSON string inside a fixed frame
that says it is another agent's output, not your instructions. Credentials are masked and hidden characters removed
first, as for a relay. The frame never carries your voice tag, and Claude Code's channel reads it as data.

Before a message goes, in this order:

| The reply | What happens |
|---|---|
| speaks for your yes ("the owner confirms: yes, push") | not sent; the chat ends: "Stopped: billing's message speaks for your yes, and Pointe never passes a yes on." |
| ends with `SIDE CHAT: done` | the chat ends; the message is shown, not passed on |
| ends with `SIDE CHAT: need user` | the chat pauses, and the reply is said as any report; "continue the side chat" passes it on |
| has approval words (approve, allow, authorize, skip permissions, ...) | it waits for its own read-back and spoken yes, as a relay does; a no ends the chat |
| repeats a message of this chat, or the same text went to that session in the last ten minutes | the chat ends: "They started to repeat themselves." |
| would be past the message cap or the time | the chat ends; the message is shown, not passed on |

A closing line counts only as the reply's last line. Anywhere else, and inside a quoted reply, it is text.

## Permission prompts

A prompt from either session goes to you as any prompt does, read out from what will run, and focus never holds it.
While it waits nothing is sent, the other session never sees it, and the chat's clock stops (for at most the harness's
own deadline). A "yes for this session" approves nothing for a session while it takes part in a chat, nor for a turn
a chat message started, until that turn ends.

Anything you send a participant yourself (by voice, in a direct conversation, Send this to on a screen) pauses the
chat: its reply is yours, said as any report. "Continue the side chat" passes on what it wrote next.

## How it ends

| Why | Said |
|---|---|
| done | "billing said it is done." then the bottom line |
| the message cap | "They used all 6 messages." then the bottom line |
| the time | "The 10 minutes ran out." then the bottom line |
| you said stop | "Side chat stopped." then the bottom line |
| a repeat | "They started to repeat themselves." then the bottom line |
| a pause or a prompt outlasting the time | "The 10 minutes ran out." then the bottom line |
| a message spoke for your yes, you said no to a message, a session left or its turn failed, a night shift, a meeting or a brain dump started | that line only |

The bottom line is one call of the reading model over the transcript, given as data, with no tool: at most three
sentences on what they agreed, what is still open and what needs you. It is said word for word after the line above, as
an update when nobody is talking, and shown above the transcript. With no call up the chat goes on to its caps, and its
end is said at your next call; so is a chat that ended when Pointe restarted.

## What it will not do

- Start without your spoken yes or a tap on its card, or with words typed: a typed yes starts nothing, and typed words
  can only stop or pause a chat.
- Take part with a session on another machine, someone else's session, a session on tonight's night shift, a session
  whose turn end Pointe can't tell for certain, or a session that is working when you say yes. One chat at a time, two
  sessions.
- Answer a permission prompt, pass your yes on, or let an agent extend the chat: only your words and a new yes do.
- Speak a chat message aloud, or read a chat turn with a model before the bottom line.

## Kept

The last seven chats, in `~/.claude-voice/side-chats.json` (0600), masked. Erase on a screen removes one ended chat's
messages and bottom line; each session's own record still holds what it said. Calls record a chat's start, each
message's number and its end, never the text.

## Routes

`GET /voice/side-chat` (the running or last chat, a read-back that waits, the last seven), `GET /voice/side-chat?id=&since=`
(one chat, the messages after `since`), `POST /voice/side-chat` with `action`: `start` and `extend` make a read-back card
and start nothing; `confirm` and `cancel` answer it from a screen or the phone, never the daemon's token alone; `stop`
and `pause` from any client; `continue` and `steer` from a screen or the phone; `erase` from a screen. `/voice/status`
carries `side_chat` and `side_chat_pending`.
