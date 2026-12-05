# Attention items: the schema and the event stream

**Frozen 2026-12-06** (Track B0, launch release item L1). Tracks C (sinks), D (`pointe mcp`), G2 (first screen) and
B1/B2 (hold without a call, the inbox on the page, the Mac and the CLI) code against this page. A field is added, never
renamed or removed; a change to a field's meaning needs the owner's yes and a new date here.

One item per thing that waits for the user. Every change to an item is an event appended to `attention.jsonl` in the
state folder, with a sequence number, at the moment it happens. The items are a view rebuilt from those events at start.
The code is `pointe/attention.py`; the tests are `tests/test_attention.py`.

## The three rules (enforced in code)

1. **`held` and `reported` are different types.** `attention.Held` is a request Pointe holds: its answer is the gate,
   and it takes `allow` or `deny`. `attention.Reported` is something an agent told us: it takes `reply` (with words) or
   `dismiss`, and never `allow`. `Store.answer` refuses a decision of the other type. A client never shows a
   `reported` item with the word "approve" or an Approve button, and never reads it out as a request to approve.
2. **An answer names the action digest it answers** (`action_digest`, the one the client showed). `Store.answer`
   refuses a mismatch with `attention.Refused("that answer is for another action")`.
3. **Ingest creates, clients answer, sinks never answer.** Ingest calls `Store.open`. A client (voice, page, Mac app,
   CLI, phone) calls `Store.answer`. A sink gets `Store.reader()`, an `attention.Reader`, which has no `open`,
   `answer`, `close` or `snooze`.

## Item

| Field | Type | Meaning |
|---|---|---|
| `id` | str | 12 hex characters, random. Stable for the item's life, across restarts. |
| `kind` | str | `permission`, `question`, `terminal`, `agent_reply`, `conflict`, `hand`, `briefing` (`attention.KINDS`). |
| `source` | str | `session` (a coding session on this machine), `agent` (an agent framework such as OpenClaw or Hermes, or an agent asking through `pointe mcp`), `machine` (a session on another machine, named in `machine`; or Pointe itself, with no session). |
| `trust` | str | `held` or `reported`. Follows from the type; written in every item's JSON. |
| `action_digest` | str | 64 hex: SHA-256 of exactly what an answer would allow (`attention.digest`). For a permission: the session's id, the request's id, the tool, its input as the agent sent it, and the folder it runs in. |
| `key` | str | Ingest's own name for the thing that waits. While an item with this key waits, opening it again returns that item: it opens once. |
| `state` | str | `open`, `answered`, `expired`, `handed_back`, `snoozed` (`attention.STATES`). |
| `opened_at` | float | Epoch seconds: when it began to wait. |
| `closed_at` | float or null | When it was answered, expired or handed back. |
| `snoozed_until` | float or null | A snoozed item waits again from this time. |
| `session` | str | The session's name as the user sees it; empty when there is none. |
| `machine` | str | The other machine's name; empty on this machine. |
| `title` | str | Fixed words: "billing needs approval", "billing needs you". |
| `body` | str | Words safe on a lock screen: never a request's text, never a credential. For a permission, "Bash: open Pointe to see the exact request". |
| `answer` | Answer or null | Set when `state` is `answered`. |

The states: `open` waits. `snoozed` waits, out of view until `snoozed_until`. `answered`: an answer came through
Pointe. `expired`: it stopped waiting with no answer through Pointe (answered in its terminal, heard, gone). An expired
item seen again opens again under the same id (event `reopened`). `handed_back`: a held request is no longer held by
Pointe with no answer from it (back to the agent's own prompt at the deadline, answered there, its turn ended, answered
on its own machine).

## Answer

| Field | Type | Meaning |
|---|---|---|
| `decision` | str | Held: `allow` or `deny`. Reported: `reply` or `dismiss`. |
| `principal` | str | Who answered, as Pointe knows it: `owner`, `person:<name>` (a person invited to this machine), or `pointe` (a rule of Pointe's, such as a request taken back when the user re-aimed it). It names the channel, not a verified identity: device signatures come in a later version. |
| `via` | str | `voice`, `page`, `mac`, `cli`, `phone`, `terminal` (`attention.VIAS`). `voice` includes words typed into the call. |
| `at` | float | Epoch seconds. |
| `digest` | str | The action digest the answer named; equal to the item's. |
| `text` | str | A reply's words; empty otherwise. |
| `record` | object or null | For a permission: its approvals record (`approvals.parse` without `at`), so the record outlives the journal. |

## Events

One JSON object per line. Every event has `seq` (int, from 1, one more than the last), `at` (epoch seconds) and `type`:

| `type` | Other fields | When |
|---|---|---|
| `opened` | `item` (the whole item) | Something began to wait. **A sink posts on this one only.** |
| `reopened` | `item` (id) | An expired item is seen again. No new message. |
| `answered` | `item` (id), `answer` | An answer came through Pointe. |
| `closed` | `item` (id), `state` (`expired` or `handed_back`) | It stopped waiting with no answer through Pointe. |
| `snoozed` | `item` (id), `until` | Out of view until then. |
| `carried` | `item` (the whole item) | The file moved aside (below) and this item still waits. Not news: no message. |
| `done` | `session`, `source`, `machine` | A session finished a turn. Names only, never its report. |

## Reading it

In the daemon (C, D, B1, B2, G2), from `daemon.ATTENTION` (a `Store`); a sink takes `ATTENTION.reader()`:

| Call | Returns |
|---|---|
| `open_items(now=None)` | Items that wait now, oldest first. A snoozed item is listed once its time is up. |
| `get(item_id)` | The item, or None. |
| `events_since(seq)` | Every event after `seq`, in order. When the first one returned is past `seq + 1`, older events were moved aside: read `open_items()` again. When the store's `seq` is below yours, its files were deleted: start again from 0. |
| `done_since(at)` | The `done` events at or after `at`: "Done since 09:40". |
| `listen(fn)` | Calls `fn(event)` after each event is written; returns the call that stops it. A listener that raises is logged and skipped. It runs on the daemon's event loop: do no slow work in it (a sink queues its post). |
| `seq` | The last sequence number. |

From another process: `attention.read(state_folder)` returns every event in both files, oldest first.

`GET /voice/status` keeps its `attention` list as before; each entry now also has `item`, `trust` and
`action_digest`. An answer from a client that shows such an entry names that digest (B2 sends it with
`/voice/approve`).

How each consumer uses it:

- **C, sinks:** `reader.listen`; on `opened`, post one message with the item's fixed `title` (and `body` only where the
  setting allows). Nothing else posts. No route back: a sink never imports `daemon` or calls `answer`.
- **D, `pointe mcp`:** `ask_human` opens a `reported` item, kind `question`, source `agent`, with
  `action_digest = attention.digest(question=..., options=[...])` and its own key; then waits on `listen` for
  `answered` or `closed` on that id. A reply returns `answer.text`; `dismiss`, `closed` or the timeout returns "no
  answer". It never opens a `held` item.
- **G2, first screen:** `open_items()` under "Needs you"; `done_since(t)` under "Done since".
- **B1, B2:** a held item is answered only through the daemon's existing checks, then `Store.answer` with the digest
  the client showed.

## Who writes what today (B0)

| Hook point | Event |
|---|---|
| `daemon._put_permission`, before a scoped yes can answer it | `opened` a held `permission` (`attention.open_permission`) |
| `daemon._apply_answer`, `daemon._person_answered`, after the verdict reached the session | `answered`, with the approvals record (`approvals.answered`) |
| `daemon._attention()` (every status read) | `opened`, `reopened`, `closed` for the other kinds; `closed handed_back` for a permission no longer pending (`attention.sync`) |
| `daemon.feed()`, a finished turn | `done` |

A permission is not taken for handed back while its answer travels to the session (`_apply_answer` clears the request
id before it delivers and the start time after). Nothing in B0 is answered except held permissions: no client sends a
digest yet, so the daemon names the digest it bound at open. A dismissal on the page (`POST /voice/attention`) is not
yet a snooze.

## The file

- `attention.jsonl` in the state folder, 0600. Each event is one `write(2)` of one line to the file opened `O_APPEND`,
  then `fsync(2)`. It survives a daemon crash. macOS `fsync` does not flush the drive's own cache, so a power cut can
  lose the last events; `F_FULLFSYNC` was not taken: several milliseconds per event on the event loop, for a record
  that does not claim to be tamper-proof (a hash chain is next-version work).
- A last line cut short by a crash is cut off the file at the next start, so the next event stands on its own line.
  An event that is not whole is skipped at start; its sequence number is not used again.
- Past 4 MB the file moves to `attention.jsonl.1` (one older file kept, as the journal does) and each item that still
  waits is written again as `carried`. Both files are read at start.
- A write that fails (a full disk) is logged; the item stays in memory and the daemon goes on.
- Nothing here reads the journal. Deleting `journal.jsonl` loses no item and no approvals record. The journal's
  approval line stays for one release, and the approvals record reads both, each answer once.
