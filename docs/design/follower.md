# The follower: knowing a turn ended with no call up

Code: `pointe/follow.py`. Tests: `tests/test_follow_ends.py`, `tests/test_follow.py`, fixtures in `tests/fixtures/follow/`.
Live behaviour is checked by hand: see "Live check" below.

## What it does

With no call up, Pointe follows a session for three reasons:

| Reason | What runs | Before the follower |
|---|---|---|
| A night shift front | The harness's full watcher: the record and the feed, so reports arrive | `_night_watchers` in `daemon.py` |
| A request that may wait for your screens | The adapter's approvals-only watcher | `_approval_watchers` in `daemon.py` |
| A watch on a session (a handoff) | A light watcher that only says when a turn ends | New |

A night shift beats a hold, because its watcher brings the requests too. A call stops both: the call's own workers
follow from there and are not touched. A handoff's light watcher keeps running during a call, because it only reads.

The light watcher keeps no record, gives nothing to a model, makes no paid call and sends nothing to any agent. For
each turn it gives one event:

```
{"type": "turn_end", "session_id", "turn_id", "harness", "kind", "at", "gate"}
```

`gate` is `send` only on a `done_candidate` whose end the harness itself said: Claude Code's `turn_duration`, Codex's
`turn/completed`, OpenCode's `session.execution.succeeded`. It is `tell_only` on every other event, and on a
`done_candidate` from Claude Code's fallback (`end_turn` and a wait, in a record with no `turn_duration`). A caller fires
a `send` only on `gate: send`. Before a watch starts, `follow.gate(session)` says the same for the session: `send`,
`tell_only`, or `None` when it cannot be followed (`followable` says why). For Claude Code it is `send` when the record
has written a `turn_duration`, or when its first entry names interactive Claude Code (`entrypoint: cli`) from 2.1.205,
which in every local record writes them; `tell_only` for a non-interactive run (`sdk-cli`, the desktop app) that has
written none. A record with nothing in it yet cannot say: it is tell only until its first turn ends, and from then the
event's own `gate` is what counts. `followable` itself still returns only the words, so its callers are
unchanged.

| kind | Means | A `send` fires? |
|---|---|---|
| `done_candidate` | The agent finished its turn. A reader still judges the report. | Only this one, and only after the reader says done |
| `interrupted` | You stopped it. | No. The watch stays. |
| `failed` | An error ended the turn, or the session exited before its turn ended. | No |
| `partial` | The turn ended, but work it started still runs in the background, or it ended with no final answer. | No. The watch stays. |

`partial` is a fourth kind beside the three of the frozen turn-end interface. A turn that
ends while background work runs is not `done_candidate`, and none of the three other kinds is true of it.

## How each agent says a turn ended

Read in each agent's source and, for Claude Code, in the structure of local records. Not run live.

| Agent | The end | Not an end | Failed | Background work |
|---|---|---|---|---|
| Claude Code | A `system` entry with `subtype: turn_duration`, written after the turn's Stop hooks ran. A record with none falls back to `stop_reason: end_turn`, settled for 5 s. A new record is not known to write them or not: its first `end_turn` ends the turn at the next prompt, or after 60 s, so a Stop hook slower than 5 s still gives one end. The next prompt after an end with no `turn_duration` between (also one the 60 s gave) shows the record writes none, and 5 s applies from then. | `end_turn` where the record writes `turn_duration`: one message is split in several entries that each carry it, and a Stop hook can send the agent back to work after it. A subagent's own entries (`isSidechain`). A slash command Claude Code runs itself (`/model`, `/cost`): its `<command-name>` entry opens a turn as any command's does (a skill or prompt command such as `/review` runs as a turn, so a crash after its `end_turn` is failed), and its `<local-command-stdout>` or `system` `local_command` entry closes that turn with no end; its `<local-command-caveat>` is not a turn. Text or tool output that looks like an end. | An API error message (`isApiErrorMessage`); the process gone mid-turn | `pendingBackgroundAgentCount` on `turn_duration`, and launches with `run_in_background` until Claude Code's own `task-notification` says they are over: a user entry with `origin.kind: task-notification`, or (2.1.28 and later, into the running turn) an `attachment` entry of type `queued_command` with `commandMode: task-notification`. A task the agent stopped with `TaskStop` (`KillShell` before) is over once that tool's result is not an error: Claude Code often writes no notification for it. A launch from before the running Claude Code process began is over: background work dies with its process |
| Codex 0.131.0+ | `turn/completed`, its turn's `status`: `completed`, `interrupted` or `failed`. Turn ids are kept per connection: an app server that restarted may give an id again. After a reconnect the turn followed before is read from `thread/turns/list`, also when the thread already runs another. A thread a plain `codex` holds ("active writer") cannot be followed: starting the watch says so in words, and a lock found later drops the handoff and says why (`Follower.refused`), with no retry each round. | Every other notification; a server request (it has an id); another thread | `status: failed`; the thread closed mid-turn | Not read (see below) |
| OpenCode v2.0.4+ | `session.execution.succeeded`, `failed` or `interrupted`: one per run. After the event stream drops, the session's `time.idle` and `outcome` say whether a run ended while it was down; not when `time.busy` is later (a run is on), and not the end the stream already gave: that one is known by its event's `created`, and a later idle time counts only when a run began after it. | `session.step.ended` (also with `finish: stop`), `session.tool.called`, the deprecated `session.idle` (v2.3.2 never sends it), an interrupt with `reason: shutdown` (the run resumes when the service is back) | `session.execution.failed`; the session deleted mid-turn | From v2.3.0, `GET /api/experimental/job?status=running` for the session and its subagents. Cannot be read: not done. |

Two facts the plan did not have:

- **Claude Code's `end_turn` is not one per turn.** In 428 local records, one message wrote its `end_turn` in two
  entries in about half the turns, and a Stop hook sent the agent back to work after `end_turn` 2,444 times. The
  `turn_duration` entry is written once per turn, after the hooks. The existing call follower
  (`sessions.follow_transcript`) fires on every `end_turn` text entry, so it reports such a turn twice.
- **OpenCode's `session.idle` is never sent in v2.3.2.** The end is `session.execution.*` (one per busy period, in
  `core/src/session/execution.ts`). The session also keeps `time.idle` and `outcome`, which the follower reads after
  its event stream drops, because the stream does not replay.

## Per-harness gate for `send`

A harness may be a `send` source only after "exactly one end per turn, none on an interrupt, none on a step"
passes on its real adapter. On recorded shapes with fakes:

| Agent | Result | `send`? |
|---|---|---|
| Claude Code, a record that writes `turn_duration` | Passes | Yes |
| Claude Code, a record with no `turn_duration` (older versions, some non-interactive runs) | A Stop hook that sends the agent back after more than 5 s gives two ends | **Tell only.** Reason: the end is `end_turn` plus a wait, and a slow Stop hook defeats the wait. |
| Codex | Passes | Yes, with two notes: following names Pointe as the thread's client for hooks and plugin gating, and background terminals (`thread/backgroundTerminals/list`) are not read. Whether Codex starts a turn by itself when one ends is unverified. |
| OpenCode | Passes, on `session.execution.*` | Yes |

An old or unknown version is not followed, for any reason: "I can only watch that one during a call." The agent
frameworks (OpenClaw, Hermes, A2A, OpenAI-compatible) are not followed either. On another machine only Claude Code is:
its node ships the record to the hub's mirror whenever the link is up, and the hub reads the ends there. While the link
is down nothing is known of the turn, so no end is given; an exit counts only when the node, online, stops listing the
session. A link down past its grace takes the session off the hub, and a watch on it ends "I can't tell whether it
finished". A node's pid is never read as a process on the hub, so background work launched before its Claude Code
last started is not known to have died with it: a later end with such work in its record is told as not done. Codex
and OpenCode on a node are not followed: their ends come on a local link to the agent, which the node does not carry.

## Background work keeps a turn partial

A turn that ends while work it started in the background still runs is `partial`, never `done_candidate`. A dev
server or a watcher started with `run_in_background` runs until it is stopped, so every turn after it is `partial`
while it runs, and a handoff on that session tells "not done: work still running" and never fires a `send`. Stop the
server, or start it outside the session, to let a turn be done.

Replayed on the 80 newest local records (counts only): before reading the `attachment` form and `TaskStop`, 723 turns
were `done_candidate` and 6,254 `partial`, 2,606 of those only from launches whose end the follower did not read. With
both read: 2,574 and 4,395, and 747. Those 747 are launches the record never ends: still running, or their process
gone (the live watcher drops a launch from before the running Claude Code process began; a replay has no process).
3,610 `partial` ends come from Claude Code's own `pendingBackgroundAgentCount`, which the follower trusts.

For the inbox ("Done since") the rule is different: only a background agent holds a turn back, because a dev server
would keep its session out of the list for good. In a record that writes `turn_duration` the count in it decides, not
the launches. In 389 local records (4,633 turn ends, counts only) it was never zero while a launched agent was open. Of
1,327 turns it held, the agent's report came next after 1,087, something else after 237, and nothing after 3. 20 of the
1,324 waits were longer than an hour, the time after which a held turn is listed (`HELD_SECS`). In an older record the
launches decide. Both can name an agent that died, so a session has one hour for all its held turns, from the first of
them, whichever agents run: a later turn or another agent does not restart it. After it the last held turn is listed,
and each later one as it ends, until one ends with no agent running. A turn still held when the process exits is listed
then. A watch on the session still hears "not done" for those turns.

## A forged end

Claude Code's end is a line in a file your user account can write, so another process can append one. Where
the record writes `turn_duration`, an appended `end_turn` alone is not an end; an appended `turn_duration` is, and its
event carries `gate: send`. The event carries no text, and the follower sends nothing: at most it moves the time of a `tell`, and a `send` still
needs the reader's done. `tests/test_follow.py` pins this.

The same holds for the other lines the follower reads: an appended API error line (`isApiErrorMessage`) or
"[Request interrupted by user" line can close a handoff as failed, or hold it as interrupted, before the turn really
ended. Neither carries words to anyone; the cost is a wrong or missing tell.

## Live check

Not run: it would use your own Codex, OpenCode and Claude Code logins. To run it yourself, on an isolated daemon:

```
uv run --locked python -u -I tests/e2e/follow_live.py cc,cx,oc
```

Each agent gets one short turn, one interrupted turn and one turn with background work. The script prints each event
and whether it matches. Until it runs, every live row above is unverified.
