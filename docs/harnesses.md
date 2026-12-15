# Harnesses: Claude Code, OpenCode, Codex, and how to add another

Pointe's voice side (ears, brain, mouth, approvals, routing) does not care which coding agent runs a session. It needs
six things from the agent, and each harness adapter in `pointe/harnesses/` provides them:

| Capability | What Pointe needs | Adapter |
|---|---|---|
| Join | a session id, a name, a folder, and a way to tell it is still running | `join(argv)` (for `pointe join <harness>`), `alive(session)`, `probe(session)` |
| Watch | its activity and final messages, to report and keep notes | `watch(session, feed)`, `transcript_path`, `noise`, `title` |
| Send | type the user's request into the running session | `send(session, text)` |
| Approvals | see a permission request, put it to the user, answer it | calls `HOST.hold_permission(session, tool, input, gone, deadline)` |
| Side questions | answer "by the way" from a copy, never touching the live session | `side_question(session, question)` |
| Stop | end the running turn when the user says "stop", "cancel that" or "hold on" | `interrupts`, `interrupt(session)` |

To be added from outside ("connect to the session about the pentest", [features/add-sessions.md](features/add-sessions.md)),
an adapter also lists what its harness runs and ran (`discover(since, cap)`, returning `discovery.Found` records), builds
the register body a session would send itself (`attach_body(found)`), and brings a closed one back (`reopen(found,
start_id)`; by default the same as joining). Design: [design/attach-by-voice.md](design/attach-by-voice.md).

To let a request wait for the user's screens with no call while its own prompt still answers it
([Hold without a call](features/inbox.md#hold-without-a-call)), an adapter says so (`held_without_call(session)`),
says which requests a card can show in full (`shows_everything(tool, input)`: one that cannot is never held with no
call, and on a call it is never read out, so only a tap approves it), and, when its requests reach Pointe only
through a follower, gives one for its permission requests alone (`watch_approvals(session)`).

Each adapter also declares what it can do, and `/voice/status` shows it per session (`capabilities`), so the brain and
the screens never promise a missing feature: `approvals`, `side_questions`, `attach` (joins a session the user already
runs), `spawn` (drives only sessions Pointe starts), `interrupt` (`now`: the harness cuts the turn, a running command
included; `next_step`: the turn ends after the tool call that runs; null: no supported way, and the voice says so). An adapter with `starts` can also start a new session in a
folder (`start(cwd, name, start_id)`, below, and [features/new-session.md](features/new-session.md)). Plus `label` (how the feed names it: `claude-code`, `opencode`, `codex`),
`agent` (what the voice calls it: "Claude", "OpenCode"), `joins_mid_turn`, and `permission_deadline`.

Everything else (the brain, consent rules, the read-out allowlist, Face ID taps, reports, notes, routing, the apps)
is shared. The feed lines an adapter produces are the bracketed lines `sessions.follow_transcript` writes, labelled
with the harness; a turn end is `harnesses.finished_tag(label)`, read back by the daemon through one constant.

## What reaches the inbox

What each adapter reads for the inbox when an agent rarely asks for permission, as `tests/test_inbox_auto_mode.py` shows
it. What you see for each: [When your agents rarely ask](features/inbox.md#when-your-agents-rarely-ask).

| Event | Claude Code | Codex | OpenCode |
|---|---|---|---|
| A permission request | Yes: the `PermissionRequest` hook | Yes: `item/.../requestApproval` | Yes: `permission.asked` |
| A question with choices | Yes: the same hook, for `AskUserQuestion` | No: `item/tool/requestUserInput` is not read | No: `form.created` is not read |
| A plan to accept | Yes: the same hook, for `ExitPlanMode` | Not covered | Not covered |
| A prompt at its terminal | Yes: `waitingFor` in `claude agents --json` | Yes: a request Pointe does not hold | Yes: a request Pointe does not hold |
| A finished turn | Only on a call or in a watched session: the transcript | Only on a call or in a watched session: `turn/completed` | Only on a call or in a watched session: `session.execution.succeeded` |
| A turn that ended on an error | Only in a watched session: `isApiErrorMessage` | Only in a watched session: `turn/completed`, status `failed` | Only in a watched session: `session.execution.failed` |
| A command auto mode refused | No: Pointe has no `PermissionDenied` hook | Does not apply | Does not apply |

## One call, several harnesses and accounts

Sessions of different harnesses, and Claude Code sessions of different accounts, sit side by side: routing, status,
reports and approvals work per session. In practice:

- **Names:** the same folder in two harnesses registers as "shop" and "shop opencode". "The opencode one" picks a
  session by its harness (Claude Code is never matched by "Claude": every "ask Claude Code to …" would). An unnamed
  "ask Claude Code to …" still never goes to another harness's session the conversation was with: with one Claude
  Code session, it goes there.
- **Approvals:** each session holds its own prompt; one answer never answers another session's (tested with a Claude
  Code and an OpenCode prompt at once).
- **The voice names each agent:** reports and notes about an OpenCode session call it OpenCode, not Claude
  (`brief.for_agent`).
- **Several Claude accounts:** a session registers its config dir (`CLAUDE_CONFIG_DIR`), so its transcripts, title and
  "by the way" copy come from that account's folder. The daemon itself does not inherit the starting session's account.

## Sessions on other machines

An adapter always runs on the session's own machine. A session on another Mac or a Linux host joins through the Pointe
node there ([multi-machine.md](multi-machine.md)): the node runs the same adapter (join, watch, send, approvals), and the
hub sees the session through one wrapper, `pointe/harnesses/remote.py`, that reads a mirror of its transcript and passes sends
and verdicts over the link. Badges, feed labels and `capabilities` still come from the real adapter, with one change:
`side_questions` is false, because a forked copy would have to run on the node. "By the way" questions about a remote
session are answered by the transcript reader, as for a harness that cannot fork.

## Claude Code (`pointe/harnesses/claude_code.py`)

| Capability | How |
|---|---|
| Join | `/pointe:voice` in the session registers it: its id, folder, process id, transcript path, config dir, inbox socket. `/pointe:leave` takes it off. |
| Watch | the transcript under the session's config dir (`projects/`), followed live; a `/clear` or `/resume` re-points it (`transcript_path`) |
| Send | the session's inbox socket (Claude Code 2.1.224+), or its voice channel in launch mode; with a reply address where Claude Code could hold or refuse it (below) |
| Approvals | the plugin's `PermissionRequest` hook posts to `/voice/permission-hook`, which goes through the same `hold_permission` as any harness (280 s, under the hook's own timeout) |
| Side questions | `claude -p --resume <id> --fork-session`, locked down, in the session's own account; a session signed in by an `ANTHROPIC_API_KEY` gets its copy started again on Pointe's Anthropic key (SECURITY.md, Keys) |
| Start | a new terminal window (`open -a Terminal` on a `.command` script; iTerm when it is running) with `claude --permission-mode default --name <name> --settings <file>`; the settings file's `SessionStart` hook runs `bin/register-session --start <id>`, so it joins in attach mode. On a Linux hub: a window of the tmux session `pointe` (`tmux attach -t pointe`), the same command ([Linux](linux.md)). |
| Discover | open: `claude agents --json` for each account Pointe knows (`pid`, `cwd`, `kind`, `sessionId`, `name`, `status`), with the inbox socket from Claude Code's own record of the process (`sessions/<pid>.json`, `messagingSocketPath`: not a documented interface, checked against the roster and the socket's owner); recent: transcripts under `projects/` from the last 7 days, head and tail only |
| Attach | the same body `/pointe:voice` registers (id, folder, pid, transcript, config dir, inbox socket), from outside. Approvals reach the voice only where the plugin's hook runs in that session (enabled in its settings when it started, or `--plugin-dir`): otherwise the read-back says they stay in its terminal |
| Reopen | Start's terminal window with `claude --resume <id> --permission-mode default`, its `SessionStart` hook on matcher `resume`, in the session's folder and account. Mac only: a Linux hub does not offer its own recent sessions to reopen. |
| Stop | No supported way exists for another process to interrupt a running turn: an inbox message is read between tool calls, Escape is a key in its terminal, and `claude stop` stops a background session whole. The plugin's `PreToolUse` and `PostToolUse` hook, `bin/voice-stop-hook`, returns `"continue": false`, which the hooks reference documents as ending the turn after the hook runs. The daemon leaves a file named by the session id in `<state>/stop/`; the hook takes it, so the turn ends at its next tool step. A command that already runs finishes first. Without a stop waiting the hook reads nothing and prints nothing. Like approvals, it works only where the plugin's hooks run in that session. |
| A prompt in its terminal | `claude agents --json` (Claude Code's supported way to read session state), read when a session's tool call has gone quiet: `status: waiting` with its `waitingFor` (`permission prompt`, `input needed`, `sandbox request`, `dialog open`) |

A prompt the voice does not hold (no call was up, the hold ran out, approvals are left to the terminal, a question, a
dialog) can only be answered in the terminal. The transcript cannot tell it from a tool that runs, so the session used
to count as working. Now `/voice/status` gives it `working: false`, `needs` ("A permission prompt in its terminal.") and
`blocked_on`; the voice is told it stopped there and that a yes does not reach it. The words are fixed ones, never the
string Claude Code sent. At most one read per account every 15 seconds, and none while every session is idle or its
record is moving. With no call up the hub follows no transcript, so the adapter reads the end of it when the file
changes to tell whether a turn is open. A node reads it for its own sessions and ships it in its `sessions`
snapshot (since a pre-release build), so a session on another machine shows the same way.

A send can be held. Claude Code holds an inbox message to a session that bypasses permission prompts (plan mode can
count) for approval in its terminal, unless that session sets `crossSessionInbound` to `accept`; `hold` holds every
message and `refuse` drops it. Nothing comes back on the inbox connection. Claude Code reports a held, refused or
dropped message in a `peer_message_status` line to the reply address in the message's `from`, within a fraction of a
second, and the user's answer in the terminal later (`delivered`, `denied`, `expired`); an accepted message gets no
answer. A session given a reply address also tries to answer through it, which costs tool calls and adds words to its
reply, so `may_hold` offers one only where Claude Code could hold or refuse the message: a `crossSessionInbound` of
`hold` or `refuse` in the settings Pointe can read (managed, the account's, the repository's), or none and a bypassing
permission mode on the transcript's last turn, or no turn yet to tell by (Claude Code also holds when it cannot tell its
own mode). The transcript's `permission-mode` entries are not read: Claude Code saves them for resuming and records
`auto` there as `bypassPermissions`. A `--settings` flag cannot be seen from outside. The address is a socket beside the
session's own (Claude Code answers no other) that lives for one message, or until a held one is answered (at most 10
minutes). A held or refused send is not delivered: the voice says so and names the setting, and `/voice/status` gives
the session `needs` with the same words; a held one is also a wait in its terminal, so it alerts like one.

## OpenCode v2 (`pointe/harnesses/opencode.py`)

OpenCode's TUI is a client of a local background service (unless started with `--standalone`), so the voice drives
the same session the user is typing in.

| Capability | How |
|---|---|
| Join | `pointe join opencode` in the session's folder picks its running (or latest) session; `--session ses_…` picks one; `pointe leave opencode` takes it off. `pointe join opencode --install-command` adds `/voice` to OpenCode (restart OpenCode after installing; not yet loaded in a real OpenCode). |
| Watch | one SSE connection to `/api/event`; an event naming the session triggers a re-read of `/api/session/{id}/message` (the stream has no replay), plus a 5-second poll. New, finished messages go to a mirror transcript under `~/.claude-voice/harness/opencode/`. With no call up, the daemon's liveness loop probes `/api/session/{id}`: a deleted session drops off, and its OpenCode title is followed. |
| Send | `POST /api/session/{id}/prompt` with `delivery: "steer"` |
| Stop | `POST /api/session/{id}/interrupt` (the service's `session.interrupt`, v2.3): it cuts the running execution, a running command included, and says whether one ran |
| Approvals | `permission.asked` (or a pending request listed by `/api/session/{id}/permission`) goes through `hold_permission`; the answer is `POST …/permission/{id}/reply` with `once` or `reject` (a `reject` also rejects the other requests of the same step that wait, as OpenCode does). A shell request names only the parts OpenCode checks (`resources`, without `export`, `cd` and the like) and not its folder: its whole command and folder are read from the tool call that asked (the request's `source`), only if that command holds every part; else the card shows the parts as parts and a tap answers. If the user answers in OpenCode first (`permission.replied`), or the request leaves the pending list (an interrupt drops it with no event), the voice lets go. A request the voice let go is not put to the user again until a call starts. |
| With no call | `watch_approvals`: the event stream and the pending list only, for its permission requests (no mirror, no feed), while holding is on ([Hold without a call](features/inbox.md#hold-without-a-call)). Held from v2.0.4 (the reply route's `decision`), its version read from `GET /api/info` or `/api/status`; an edit (its request names the file, not the change) and a shell command (the tool-call read is not yet checked live) are never held so. While the service is down, `opencode service status` runs at most once per backoff (up to a minute), not once per watcher. OpenCode sends `permission.asked` to every client and `permission.replied` to all, so the TUI keeps its own prompt (read in v2.3.2's source). |
| Side questions | `POST /api/session/{id}/fork`, a prompt to the fork, its answer, then the fork is deleted |
| Start | `POST /api/session {location: {directory}, title}`; no agent, model or permission rules are sent |
| Discover | `GET /api/session?limit=` and `GET /api/session/active`: active sessions and ones touched in the last 2 hours are open, older ones recent; both join the same way (the service keeps them all) |
| Auth | the service URL from `opencode service status` (random localhost port) and HTTP Basic (`opencode` and the password in `~/.config/opencode/service.json`), read when needed and never logged |

Verified against OpenCode v2.0.27's OpenAPI spec and live, read-only (sessions, mirror, event stream). End to end on
2026-12-02, Pointe 0.12.4 with OpenCode v2.3.2 (a real model, `bash` set to `ask`), with no microphone: a call with
replies shown as text, a request typed through `/voice/say`, and yes and no handed to the daemon as the ears hand a
final transcript. "Ask calc to add a subtract function … then run python3 -m unittest" was sent ("Sent to calc."), the
session made the edits, its permission request was read out ("calc wants to run: python3 unittest. Should it?"), a
spoken yes approved it ("Approved."), the result came back ("python3 -m unittest ran 1 test and passed (OK).") and so
did the answer to "What did calc do?". A tap on the request (`/voice/approve`) approved it the same way, and a spoken no
denied it in OpenCode ("Denied.", then the session's own "the unittest run was denied"). A typed yes approved nothing
and the question was asked again, as for every harness. Not checked: `/voice` installed by `--install-command`.

## Codex CLI (`pointe/harnesses/codex.py`)

Codex 0.160+ runs a shared app-server daemon. A TUI started with `codex --remote unix:// -C "$PWD"` is a client of
it, so the voice drives the thread the user is typing in. A plain `codex` runs its app-server inside its own process
and holds the thread's writer lock: it cannot be joined, and Pointe says how to start it instead (alias `codex` to the
command above; `pointe setup codex` starts the app-server and offers the alias, [install.md](install.md#codex)). Protocol: JSON-RPC over a WebSocket on the Unix socket `~/.codex/app-server-control/app-server-control.sock`.

| Capability | How |
|---|---|
| Join | `pointe join codex` in the folder picks the newest thread there that the daemon has loaded (`thread/list {cwd}` and `thread/loaded/list`); `--thread <id>` picks one; `pointe leave codex` takes it off. Then `thread/resume {excludeTurns}` subscribes. It fails with "no rollout found" before the thread's first turn (retried) and "active writer" for a plain TUI (told to the user). |
| Watch | `turn/started`, `turn/completed`, `thread/closed`, `thread/name/updated` for the thread; on each turn end, `thread/turns/list {itemsView: full}` is read, and finished turns go to a mirror transcript under `~/.claude-voice/harness/codex/` (user message, commands as `Bash` tool uses, file changes as `Edit` with their paths, the final answer as the end of the turn). |
| Send | `turn/start` when idle; `turn/steer {expectedTurnId}` during a turn (a steer to a turn that just ended falls back to `turn/start`) |
| Stop | `turn/interrupt {threadId, turnId}` on the running turn (app-server protocol v2, checked against `codex app-server generate-json-schema` of 0.160) |
| Approvals | the server's `item/commandExecution/requestApproval` and `item/fileChange/requestApproval` go through `hold_permission`, with the command unwrapped from Codex's `/bin/zsh -lc '…'` so the read-out applies, and read from the folder Codex runs it in (`cwd`). Whatever else a yes grants is on the card and in the action digest, and the request then takes a tap: a network grant (`networkApprovalContext`: `network`), input to a running command (`kind: writeStdin`), a sandbox grant (`additionalPermissions`: `permissions`), an environment other than this Mac's (`environmentId` other than `local`, which Codex sends on every command), and any field this adapter does not know, by its own name. Pointe asks for Codex's experimental API: without it Codex still asks for such grants but leaves those fields out, so a card would show less than a yes allows. A request that offers no plain `accept` stays with the TUI. Each request is named by the connection it came on: Codex numbers them anew when its daemon restarts, so an answer goes only on that connection, and a card from before closes. A file change names no file: it is read word for word as what Codex sent (its grant root), and a yes or a tap answers it. The answer is a decision Codex offered: `accept`; `decline` if offered, else `cancel`. `serverRequest/resolved` means the TUI answered first (or an interrupt ended it), and the voice lets go. A resume sends the requests still pending again: each is put to the user once. Permission-grant requests (`item/permissions/requestApproval`) stay with the TUI. |
| With no call | `watch_approvals`: `thread/resume` subscribes for the approval requests only (no mirror, no feed), while holding is on ([Hold without a call](features/inbox.md#hold-without-a-call)). Held from 0.131.0, read from `initialize`'s `userAgent`; only a plain command is held so (a file change, or a command that grants more than it runs, stays with the TUI). A thread inside a plain `codex` is tried again each minute; it is not unsubscribed when the watcher stops, since a call's watcher may be subscribed on the same connection. Codex sends an approval request to every subscribed client with one id and `serverRequest/resolved` to all, so the TUI keeps its own prompt (read in 0.160.0's source). |
| Side questions | `thread/fork {ephemeral, sandbox: read-only, approvalPolicy: never}`, a turn on the fork, its final answer; nothing is kept |
| Start | `thread/start {cwd}` and `thread/name/set`; no approval policy or sandbox is sent, and an answer with approvals `never` and sandbox `dangerFullAccess` is archived and refused |
| Discover | `thread/loaded/list` (open) and `thread/list {sortKey: updated_at}` (recent), sub-agent and ephemeral threads left out |
| Reopen | `thread/resume` on the shared daemon, then joined as an open thread; one that comes back with approvals `never` and sandbox `dangerFullAccess` is refused |
| Liveness | `thread/closed`, or status `notLoaded` (the TUI closed it); the daemon unreachable for a minute. With no call up, the liveness loop reads `thread/read`. |

The daemon updates itself and restarts when idle: the link reconnects and resumes every joined thread, and turns that
finished meanwhile are read from `thread/turns/list`. Resuming a thread from Pointe makes Pointe the thread's client in
Codex's records: later turns, the TUI's too, carry Pointe's client name to Codex hooks (`client`) and plugin checks
(0.160.0's source). With holding on, that happens from the join, not only at a call. Each Codex turn costs Codex about
95k input tokens.

## Agents built on agent frameworks

OpenClaw, Hermes Agent and any A2A or OpenAI-compatible agent join as sessions of four more harnesses (`openclaw`,
`hermes`, `a2a`, `openai`, in `pointe/harnesses/`, sharing `agent.py`), while Settings, Agents is on. They are configured
with `pointe agent add`, not joined from a folder; their record is a mirror Pointe writes as turns finish in the
background. How-to: [agents.md](agents.md). Design: [design/agents.md](design/agents.md).

## Any agent: `pointe mcp`

Any agent that speaks MCP (Model Context Protocol) can ask you something through Pointe without joining the voice:
`pointe mcp` is an MCP server on stdin and stdout with two tools.

- `ask_human(question, options?, timeout_seconds?)` opens the question in Pointe and waits for your answer. With a
  call up, Pointe says it ("Codex in billing asks, in its own words: ..."), but never while a permission waits for
  your yes: it waits until that is answered, and while you hold the reports or in a meeting it is not said. With no
  call, it waits on your screens. Answer on Pointe's page (type words, pick one of its choices, or Skip), or by voice
  ("tell Codex eu-west"). The iPhone app has no place to answer it: its notification and a sink (ntfy, Telegram, a
  webhook) show only "Codex in billing asks you something", and a tap opens the app; answer on the page or by voice.
  The inbox (the page's and the Mac menu's) lists it under Needs you, its words quoted: Reply goes to its card on the
  page (on the Mac, it starts a call), and Dismiss answers it as dismissed. `pointe inbox` shows its words and says
  where to answer. A question that asks for an approval is refused at the door: a permission is the agent's own
  prompt, which Pointe holds on its own. The agent gets your words back, tagged as relayed by Pointe (a spoken answer keeps the voice's own
  tag, `[Voice request from the user, relayed by their voice assistant`). Nobody answering in time (600 seconds by
  default, at most 3,600) or Skip returns a line that starts "No answer"; with Pointe not running, the call says so as
  an error, and nobody was asked.
- `notify_human(text)` tells you something. It is shown for 2 minutes and, with a call up, said; nothing waits.

An agent in a loop cannot bury you: each agent has at most one question and three messages waiting (a fourth message
replaces its oldest), all agents together at most 20, and past that the agent is told to wait and ask again. The same
words from the same agent within a minute are the same question, so a retried call opens no second card, until the
agent has read its answer: then the same words are a new question, so in a loop the first step's answer never answers
the next. With 20 waiting, a question takes the place of the oldest message.

Add it to an agent once. If `pointe` is not on the agent's PATH, use the full path `~/.claude-voice/bin/pointe`
(spelled out: `/Users/<you>/.claude-voice/bin/pointe`), which Pointe writes at each start and which survives updates:

| Agent | How |
|---|---|
| Claude Code | `claude mcp add --scope user pointe -- pointe mcp` |
| Codex | `codex mcp add pointe -- pointe mcp`, then in `~/.codex/config.toml` under `[mcp_servers.pointe]`: `tool_timeout_sec = 900` and `default_tools_approval_mode = "approve"` |
| OpenCode | in `opencode.json`: `"mcp": {"servers": {"pointe": {"type": "local", "command": ["pointe", "mcp"]}}}`. An OpenCode that reads the older shape takes the server under `mcp` itself: `"mcp": {"pointe": {"type": "local", "command": ["pointe", "mcp"], "enabled": true}}` |
| Cursor | in `~/.cursor/mcp.json` (every project) or `.cursor/mcp.json` (one project): the snippet below |
| Any other MCP client | many read this `mcpServers` shape (Claude Desktop, Cursor); see the client's own docs for where |

```json
{"mcpServers": {"pointe": {"command": "pointe", "args": ["mcp"]}}}
```

Why the Codex lines: Codex stops waiting for a tool after 60 seconds by default, sooner than a person answers; and in
`codex exec` it refuses an MCP tool call that needs its approval. Asking you a question changes nothing in the
project, so it needs none (the tools are marked read-only). Claude Code waits about 28 hours for a tool by default
(`MCP_TOOL_TIMEOUT`), OpenCode 12 hours (`timeout.execution`).

What keeps it safe:

- **Questions, never approvals.** Each question is a `reported` item in the attention store
  ([design/attention-items.md](design/attention-items.md)): it takes words or Skip, never Approve. A question with
  the held card's words (approve, approval, allow, deny, permit), also spelled with look-alike letters, single spaced
  letters or hidden characters, is refused, and the refusal names the word, so the agent asks it another way; "Was it
  approved?" or "Is that allowed?" is a question and is asked. A choice with any form of those words (approved,
  allowed, permitted, denied) is refused; an agent or folder name with one as a whole word is shown as "An agent" (a
  folder named "allowlist" keeps its name), and so is a name that starts as "Pointe". The same holds in Hebrew: "to
  approve", "will you approve", "to allow" and their kin are refused in a question; the words for "possible",
  "confirmation", "which" and "postpone" are not, as ordinary questions use them, but any form is refused in a choice
  or a name. A question (or a message) is never a session's permission read-out: one in that read-out's own words
  ("Should it?", "word for word", "wants to run:", the Hebrew "לבצע?", or a session's name on the voice followed by
  "wants to") is refused, and an agent named only as a session on the voice is shown as "An agent", so Pointe never
  says "billing wants to run … Should it?" for a question. A permission to run something
  stays the agent's own prompt, which Pointe holds for you as before. The card says your answer goes back as words and
  Pointe does not check what the agent does next.
- **The agent's words are data.** A question is at most 500 characters and up to 6 choices of 80. The voice model
  gets it, and the agent's name, only as JSON strings marked as the agent's words, never as instructions or as your words, and the daemon
  says it word for word around fixed words. Control characters and text-direction overrides are removed when it
  arrives. A spoken answer is your own latest words, as heard, spoken after the question opened and not already used
  to answer a permission: the model cannot word an answer for you, and one sentence answers one question. A choice is
  sent as picked only when your answer is that choice, word for word. A question with a credential-like value or
  hidden characters is not read aloud. The question's words stay in memory; `attention.jsonl` keeps fixed words, and
  your answer masked (`readout.mask`).
- **Only this machine asks.** Opening a question and reading its answer take the CLI token on loopback, never
  through an HTTP proxy; a phone, a page or a paired device can answer, never ask. Like every local route, any program
  running as you can read that token.
- **Who asks.** The card names the agent from its MCP client name and the folder it runs in ("Codex in billing").
  That name is the agent's own claim.

When the agent stops (it ends, or cancels the call), its question stops waiting; questions left from before Pointe
restarted are closed when it starts. On a Mac without the Command Line Tools, `python3` is Apple's placeholder:
`pointe mcp` says to run `xcode-select --install`. `pointe footprint` and `pointe uninstall` list each agent entry that
runs `pointe mcp`, with how to remove it. Code: `pointe/mcp_server.py` (the
protocol: standard library only, the 2026-07-28 revision and the `initialize` revisions back to 2024-11-05) and
`pointe/asks.py` (the daemon side). Tests: `tests/test_mcp_server.py`, `tests/test_asks.py`, `tests/test_mcp_live.py`.

## Adding a harness

1. Subclass `Harness` in `pointe/harnesses/<name>.py`; set `name`, `label`, `agent` and the capability flags truthfully.
2. `join(argv)` returns the `/voice/register` body for `pointe join <name>` (id, name, cwd, and `transcript` if it
   has one; per-session data goes in `harness_data`, and `pid` may be 0).
3. `watch` produces the feed: either follow a transcript in the shape `sessions.follow_transcript` reads (what
   OpenCode does through its mirror), or call `feed(session, text, respond)` with the same bracketed lines, ending a
   turn with `finished_tag(label)`. The follower reads: `type` user/assistant, `message.content` (text or blocks with
   `tool_use`), `stop_reason == "end_turn"` for a final message, and skips `isSidechain`, `isMeta`. Override `noise`
   if the harness injects text into user turns. For Show while it says, give each `tool_use` an `id` and write its
   outcome as a `tool_result` block (`tool_use_id`, `content`, `is_error`) in a `user` entry, only once the tool ran:
   a shell command as `Bash` with `command` (test runs show their output), a file change as `Edit` with `file_path`
   (or `files: [...]`), a read as `Read`. A tool with no result is never shown.
4. `send`, `alive` (never blocking), and `probe` if liveness needs a network check.
5. Approvals: call `HOST.hold_permission(session, tool_name, tool_input, gone, deadline)` and send its answer back. If
   the harness has no approvals, leave `approvals = False`: do not make Pointe its permission policy. To hold its
   requests with no call, return True from `held_without_call` only once its own prompt is shown to stay drawn and
   answerable while Pointe holds one, and `gone()` to end the hold when it is answered there; return False from
   `shows_everything` for a request whose card cannot show what a yes grants (it is then never read out, on a call
   or not: a tap answers it); and, if its requests reach Pointe only
   through a follower, give `watch_approvals` (permission requests only: no record, no feed). Never through a hook or
   plugin that runs before the agent draws its prompt: one that waits hides that prompt.
6. `side_question` if it can fork; otherwise the transcript reader answers.
7. To let Pointe start its sessions: set `starts = True`; `can_start()` says why not in fixed words (not installed)
   or returns None; `start(cwd, name, start_id, skip=False)` starts one in the harness's default permission mode and
   returns its register body, or None when the session registers itself with `start_id`; pass every command line or
   request through `refuse_bypass`; raise `StartError` with words for the user. Leave `skips` False and refuse
   `skip=True`: only Claude Code starts a session that skips its prompts, by the user's setting. `open_hint(session)` says how to open it in a
   terminal. The daemon picks the folder and the name and does the read-back: an adapter never takes a path from
   anywhere else.
8. To be added from outside: `discover(since, cap)` with only the harness's supported interfaces and only this user's
   sessions, `attach_body(found)` (the body step 2 returns), and `reopen(found, start_id)` if a closed session needs
   more than joining (set `reopens_in_terminal` when it opens a window). Pass anything it starts through `refuse_bypass`.
9. Register it in `pointe/harnesses/__init__._load`, and add a fake-service test like `tests/test_opencode.py` plus a case
   in `tests/test_mixed_harnesses.py`.

## Next: Pi

**Pi.** Pi has no server: a small extension inside Pi opens a 0600 unix socket and streams its events; the Python
adapter mirrors them. Pi has no built-in approvals, and the adapter declares `approvals = False` rather than gating
every tool call through the voice.

**Spawn-only agents (Gemini CLI, Cursor CLI)** can use `start(cwd, name, start_id)`, and still do not fit
"it keeps running in its terminal; join it again there". Deferred.

## Cloud sessions hosted by the vendors

Claude Code on the web and Codex Cloud cannot be joined: neither vendor has a public read or approvals interface for them. What works, what doesn't, and why: [cloud-sessions.md](cloud-sessions.md).
