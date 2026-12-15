# Attention items: the schema and the event stream

**Frozen 2026-12-06, third version** (the first version of the same day was revised after a review: claim before delivery, `session_id`, `epoch`, fixed words in the file, one writer. The
third, after a second review: a claim is given up however a delivery ends, a commit names the claim's decision, a
permission replaced by another action is handed back, a digest with no item is refused, fixed words whoever opens a
reported item, a key kept whole, and the lock checked at each write). The sinks, `pointe mcp`, the first screen,
hold without a call and the inbox (on the page, the Mac and the CLI) code against this page. A field is added, never
renamed or removed; a change to a field's meaning needs a maintainer's yes and a new date here. Kind `failed` was added on
2026-12-15; a client that does not know a kind shows no card for it. `ended` of a `done` event was added on 2026-12-16.

One item per thing that waits for the user. Every change to an item is an event appended to `attention.jsonl` in the
state folder, with a sequence number, at the moment it happens. The items are a view rebuilt from those events at start.
The code is `pointe/attention.py`; the tests are `tests/test_attention.py`.

## The three rules (enforced in code)

1. **`held` and `reported` are different types.** `attention.Held` is a request Pointe holds: its answer is the gate,
   and it takes `allow` or `deny`. Only a `permission` is held. `attention.Reported` is something an agent told us: it
   takes `reply` (with words) or `dismiss`, and never `allow`. The store refuses a decision of the other type. A client
   never shows a `reported` item with the word "approve" or an Approve button, and never reads it out as a request to
   approve.
2. **An answer names the action digest it answers** (`action_digest`, the one the client showed), and the store checks
   it **before anything is delivered**: `Store.claim` refuses a mismatch with `attention.Refused`, and nothing reaches
   the agent. `Store.commit` records the answer once the verdict arrived; `Store.release` gives the claim up when it
   did not. `Store.answer` is claim and commit at once, for an answer with nothing to deliver (a reply).
3. **Ingest creates, clients answer, sinks never answer.** Ingest calls `Store.open`. A client (voice, page, Mac app,
   CLI, phone) answers through the daemon, which claims and commits. A sink gets `Store.reader()`, an
   `attention.Reader`: copies only, and no `open`, `claim`, `commit`, `answer`, `close_item` or `snooze`.

## Item

| Field | Type | Meaning |
|---|---|---|
| `id` | str | 12 hex characters, random. Stable for the item's life, across restarts. |
| `kind` | str | `permission`, `question`, `terminal`, `failed` (its last turn stopped on an error), `agent_reply`, `conflict`, `hand`, `briefing` (`attention.KINDS`). |
| `source` | str | `session` (a coding session on this machine), `agent` (an agent framework such as OpenClaw or Hermes, or an agent asking through `pointe mcp`), `machine` (a session on another machine, named in `machine`; or Pointe itself, with no session). |
| `trust` | str | `held` or `reported`. Follows from the type; written in every item's JSON. |
| `action_digest` | str | 64 hex: HMAC-SHA-256, with a random key made once per install (`attention.key` in the state folder, 0600), of exactly what an answer would allow (`Store.digest`). A digest that leaves the machine confirms no guess of the command. For a permission: the session's id, the request's id, the tool, its input as it reached this daemon, and the folder it runs in. For a session on another machine that input is the masked preview its machine sent. |
| `key` | str | Ingest's own name for the thing that waits. One key, one item: see "Opening" below. A key names the session by its id, never its name: a name is free again once its session leaves, and a new session under it must not find the old one's items. A reported alert stored under its session's name (before this rule) is keyed and digested by the id when the file loads (`Store._keyed_by_id`), so it is found again rather than opened twice. |
| `state` | str | `open`, `answered`, `expired`, `handed_back`, `snoozed` (`attention.STATES`). |
| `opened_at` | float | Epoch seconds: when it began to wait. |
| `closed_at` | float or null | When it was answered, expired or handed back. |
| `snoozed_until` | float or null | A snoozed item waits again from this time. |
| `session` | str | The session's name as the user saw it when the item opened; empty when there is none. |
| `session_id` | str | The session's id in this daemon. The name can change; the id does not. |
| `machine` | str | The other machine's name; empty on this machine. |
| `title` | str | Fixed words with names: "billing needs approval", "billing needs you". At most 200 characters. |
| `body` | str | Fixed words for its kind (`attention.BODIES`; for a permission "Bash: open Pointe to see the exact request"). Never a request's text, an agent's words or a credential. At most 200 characters. |
| `answer` | Answer or null | Set when `state` is `answered`. |

The states: `open` waits. `snoozed` waits, out of view until `snoozed_until`. `answered`: an answer came through
Pointe. `expired`: it stopped waiting with no answer through Pointe (answered in its terminal, heard, gone).
`handed_back`: a held request is no longer held by Pointe with no answer from it (back to the agent's own prompt at the
deadline, answered there, its turn ended, answered on its own machine). A claimed item (an answer on its way) is never
closed.

**Opening.** `Store.open` under a key returns the item that waits as it is. An expired item seen again opens again
under its id (event `reopened`, no new message). An item answered or handed back is never opened again under its key: a
new question takes a new key. Another digest under a key that waits closes the old item (a permission as
`handed_back`, any other kind as `expired`) and opens a new one; under a closed key it is refused. A key never changes
its kind or trust. A reported item's `body` is `BODIES[kind]` whatever ingest passes: `Store.open` replaces it.

## Answer

| Field | Type | Meaning |
|---|---|---|
| `decision` | str | Held: `allow` or `deny`. Reported: `reply` or `dismiss`. |
| `principal` | str | Who answered, as Pointe knows it: `owner`, `person:<name>` (a person invited to this machine), or `pointe` (a rule of Pointe's: a scoped yes approving again, a request taken back when the user re-aimed it). It names the channel, not a verified identity: device signatures come in a later version. |
| `via` | str | `voice`, `page`, `mac`, `cli`, `phone`, `terminal` (`attention.VIAS`). `voice` includes words typed into the call. A person's tap is `page`: their link does not say which screen. |
| `at` | float | Epoch seconds. |
| `digest` | str | The action digest the answer named; equal to the item's. |
| `text` | str | A reply's words; empty otherwise. |
| `record` | object or null | For a permission: its approvals record (`approvals.parse` without `at`), so the record outlives the journal. It holds the request as the card showed it, masked as in the journal. |

Unknown fields of an item or an answer are dropped when read, so an older version reads what a newer one wrote.

## Events

One JSON object per line, split on the newline byte only. Every event has `seq` (int, one more than the last), `epoch`
(8 hex, new at each start of the daemon), `at` (epoch seconds) and `type`:

| `type` | Other fields | When |
|---|---|---|
| `opened` | `item` (the whole item) | Something began to wait. **A sink posts on this one only.** |
| `reopened` | `item` (id) | An expired item is seen again. No new message. |
| `answered` | `item` (id), `answer` | An answer came through Pointe and reached the agent. |
| `closed` | `item` (id), `state` (`expired` or `handed_back`) | It stopped waiting with no answer through Pointe. |
| `snoozed` | `item` (id), `until` | Out of view until then. |
| `carried` | `item` (the whole item) | The file moved aside (below) and this item still waits. Not news: no message. |
| `done` | `session`, `session_id`, `source`, `machine`, `ended` | A session finished a turn. Its name and id only, never its report. `ended` (epoch seconds; left out when not known) is when: a turn can be told later than it ended, and `at` is when it was told. "Done since" lists by `at` and shows `ended`. It counts by the id, so a new session under an old name has a row of its own; a `done` from before the id was recorded counts by its name. |

A claim is not an event: nothing is written until the answer arrived. `Store.commit` refuses a record whose `decision`
is not the claim's. The daemon releases the claim however the delivery ends (it failed, raised or was cancelled); once
committed, there is nothing to release.

## Reading it

**The daemon is the only writer.** It holds an exclusive lock on `attention.lock` in the state folder; a second store
on the same folder writes nothing, and takes the file over (reading it again first) once the lock is free, as when a
restarted daemon starts before the old one has exited. Before each write the writer checks that `attention.lock` is
still the file it locked; when it was deleted or replaced, it locks the file at that path again, or writes nothing
while another store holds it. Another process never writes the file: it reads it with
`attention.read(state_folder)` (every event in both files, oldest first, read again if the file moved aside meanwhile)
and opens or answers items through the daemon over HTTP.

In the daemon (sinks, the first screen, hold without a call, the inbox), from `daemon.ATTENTION` (a `Store`); a sink takes `ATTENTION.reader()`:

| Call | Returns |
|---|---|
| `open_items(now=None)` | Items that wait now, oldest first. A snoozed item is listed once its time is up. |
| `get(item_id)` | The item, or None. |
| `events_since(seq)` | Every event after `seq`, in order. |
| `done_since(at)` | The `done` events at or after `at`: "Done since 09:40". |
| `listen(fn)` | Calls `fn(event)` (a copy) after each event; returns the call that stops it. A listener that raises is logged and skipped. It runs on the daemon's event loop: do no slow work in it (a sink queues its post). |
| `seq`, `epoch` | The last sequence number, and this start's epoch. |

**The reader's rule.** Keep `(epoch, seq)`. When the store's `epoch` is not yours, the daemon restarted and a number may
have been used twice (an event whose write failed is kept in memory only): read `open_items()` again and go on from
the store's `seq`. When the first event `events_since` returns is past `seq + 1`, older events were moved aside: read
`open_items()` again.

`GET /voice/status` keeps its `attention` list as before; each entry also has `item`, `trust` and `action_digest`. The
entry keeps its own words (an agent's question, a meeting line); the file keeps only the fixed words. A client that
shows an entry sends its `action_digest` with `POST /voice/approve`; a digest that is not the request's item's, or a
digest for a request with no item, gets 409 "that request changed" and nothing is delivered. An Approve without one (the
clients of 0.12, a script) gets 409 (`daemon.UNBOUND_APPROVE`): the request id alone would bind it to whatever that id
holds by then. A Deny without one is taken, and the daemon names the digest it bound when it opened the item.

How each consumer uses it:

- **Sinks:** `reader.listen`; on `opened`, post one message with the item's fixed `title` and `body`, the
  read-out form only where the setting allows it and only from the live status entry. Nothing else posts. No route
  back: a sink never imports `daemon` and gets no way to answer.
- **`pointe mcp`:** a stdio subprocess, so it adds a small local route in the daemon (authenticated as the other
  local routes are) that opens a `reported` item, kind `question`, source `agent`, with `action_digest =
  ATTENTION.digest(question=..., options=[...])` and a new key per question, keeps the question's words in memory for
  the live status entry only, and waits on `listen` for `answered` or `closed` on that id. A reply returns
  `answer.text`; `dismiss`, `closed` or the timeout returns "no answer". It never opens a `held` item.
- **First screen:** `open_items()` under "Needs you"; `done_since(t)` under "Done since". The item has only fixed
  words: to show what the agent asked, join each item to the live status entry with the same `item` id and take the
  words from there, as a sink does. An item with no live entry shows its fixed words.
- **Hold without a call, the inbox:** a held item is answered through `daemon._apply_answer`, which claims it with the digest the client
  showed before delivery, releases the claim however the delivery ends, and commits it after the verdict arrived. The
  inbox shows the words the same way the first screen does: from the live status entry joined on `item`, never from the file.
- **Hold without a call** (`pointe/presence.py`, `pointe/inbox.py`; [Inbox](../features/inbox.md)): with no
  call, a request of a Claude Code in a terminal (`harness_data.entrypoint` = `cli`, from `CLAUDE_CODE_ENTRYPOINT` at
  join, or from the `entrypoint` of Claude Code's `sessions/<pid>.json` for an interactive session added from
  discovery; 2.1.69 or later, read from its transcript; not a subagent's, whose hook carries `agent_id`) is held when a
  screen of the user's is live as it comes, so `held` items now open with no call. Once held it is kept to its deadline even when the screens
  go. Such an item is the owner's only: `PEOPLE.offer` is not called for it. Codex is held too (0.131.0+, a plain
  command) and so is OpenCode (v2.0.4+, not an edit or a shell command), through an approvals-only watcher (`watch_approvals`); the rule is the
  adapter's `held_without_call` and `shows_everything`. A Codex or OpenCode request Pointe sees and does not hold sets
  the session's `blocked_on` ("permission prompt") until answered there, so it opens a `reported` terminal item.
  - `POST /voice/presence {surface: "page" | "mac" | "phone", foreground: bool, id: str}`, authenticated as the other
    local routes and allowed on the phone listener: each screen reports itself every 10 s, and is live for 30 s after
    its last report; `foreground: false` ends it at once. Returns `{live, hold, hold_for_phone}`. 400 for another
    surface, a `foreground` that is not a bool, or an `id` that is not a string.
  - `GET /voice/status` gains `presence: {live: [surfaces], hold: "present" | "call", hold_for_phone: bool}`, from the
    settings `approvals.hold` and `approvals.hold_for_phone`.
  - `GET /voice/inbox?since=<epoch seconds>` (default the last 8 hours): `needs_you`, each a live status entry with an
    `item`, oldest first, numbered `n` from 1, with `kind`, `trust`, `item`, `action_digest`, `session`, `title`, `at`;
    a held one adds `request_id`, `request` (the card's text), `note`, `can_approve`, `can_deny` and `why` (empty, or
    the reason it cannot be answered here); a reported one adds `words` and is never answerable (`can_approve` and
    `can_deny` false). Then `working: [{session}]`, `done_since: {since, sessions: [{session, turns, at}]}` (from
    `done_since`), and `presence`.
  - `pointe approve <n>` / `pointe deny <n>` post `/voice/approve` with the `request_id` and `action_digest` the list
    showed, as a tap does. The answer's `via` is `cli`: the token and an `X-Pointe-Client: cli/…` header
    (`attention.tap_via`). `pointe approve` refuses when its input is not a terminal.
  - A held request answered at its own prompt is `closed handed_back`, as on a call. For Claude Code, whose hook
    Claude Code does not end, the daemon sees it from the file the hook names (`transcript_path`) moving
    (`presence.answered_at_its_prompt`), only for a hold that exists because of the screens. `POST /voice/approve`
    asks the same check first: an answer at its own prompt that the hold has not seen yet, or a hook that dropped
    (on a call too, a change from 0.12), gets 409 "it was answered in its terminal", and nothing is delivered. The
    route answers only the request the client named: one that arrived during the check gets 409.

## Who writes what (B0)

Each hook is one call; none raises: a store that fails is logged and the status, the request and the answer go on.

| Hook point | Event |
|---|---|
| `daemon._put_permission`, before a scoped yes can answer it | `opened` a held `permission` (`attention.open_permission`) |
| `daemon._apply_answer`, `daemon._person_answered`, before delivery | a claim (`approvals.claim`); `approvals.release` in a `finally` after delivery (a no-op once committed) |
| the same, after the verdict reached the session | `answered`, with the approvals record (`approvals.answered`) |
| `POST /voice/approve` | 409 when the client sent an `action_digest` and the request has no item with it (`approvals.shows_another_action`), and for an Approve that sent none |
| `daemon._attention()`, on every status read and every 5 s (`attention.every`, started with the daemon) | `opened`, `reopened`, `closed` for the other kinds; `closed handed_back` for a permission no longer pending and not claimed (`attention.sync`) |
| `daemon.feed()`, a finished turn | `done` (`attention.finished`) |

A dismissal on the page (`POST /voice/attention`) is not yet a snooze.

## The file

- `attention.jsonl` in the state folder, 0600. Each event is one line, written whole to the file opened `O_APPEND` (a
  short write is finished; a failed one is cut back off the file), then `fsync(2)`. It survives a daemon crash. macOS
  `fsync` does not flush the drive's own cache, so a power cut can lose the last events; `F_FULLFSYNC` was not taken:
  several milliseconds per event on the event loop, for a record that does not claim to be tamper-proof (a hash chain
  is next-version work).
- A last line cut short by a crash is cut off the file at the next start. An event that is not whole is skipped at
  start; its sequence number is not used again in that file.
- Past 4 MB the file moves to `attention.jsonl.1` (one older file kept, as the journal does) and each item that still
  waits is written again as `carried`. Both files are read at start.
- What it keeps: names, fixed words, digests, and for each answered request its approvals record. It never keeps an
  agent's words or a meeting's.
- A write that fails (a full disk) is logged; the item stays in memory and the daemon goes on.
- `attention.key`, 0600: the digest key, 32 bytes as hex. Only the writer makes it, or replaces one that is empty or not
  32 bytes: written to `attention.key.tmp`, synced, renamed over it, and the folder synced. A key that changed at each
  start would close and open every waiting reported item again (its digest is computed at each sync).
- `attention.sync` handles each status entry alone: one that cannot open is logged, the others go on.
- Nothing here reads the journal. Deleting `journal.jsonl` loses no item and no approvals record. The journal's
  approval line stays for one release, and the approvals record reads both, each answer once.
