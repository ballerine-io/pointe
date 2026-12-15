# Security

Report a vulnerability through GitHub's private vulnerability reporting on this repository, or by email to
security@ballerine.com. Do not open a public issue. The ways to trick a spoken yes that we know of, each with the test
that tries it, are in [docs/security/bypasses.md](docs/security/bypasses.md).

## What Pointe is

A voice call into your Claude Code sessions. Words you speak can make a session do work, so a stranger who reaches the
daemon, or a web page that reaches it, must get nothing. The rules below are enforced in code and have tests, mostly in
`tests/test_security.py` and `tests/test_orchestrator.py`.

## Who may connect

- The daemon's HTTP port listens on the loopback interface only, on both addresses: `127.0.0.1` and `[::1]`
  (`guards.loopback_sockets`; the node does the same). A browser tries `::1` first for `localhost` and
  `<hash>.localhost`, so a program of another user on `[::1]:7860` beside a daemon on `127.0.0.1` alone would be handed
  the page key. With both held nobody else can take either, and a daemon that finds either taken does not start. A
  machine with no IPv6 loopback at all listens on `127.0.0.1` alone; there no one can take `::1` either. Call audio
  uses the same port, as a WebSocket, so it never leaves loopback either. Only `pointe pair` opens another address
  (see Phone access).
- Every route except `/voice/health` needs a secret. Scripts send a per-daemon token (`~/.claude-voice/token`, 0600). The page
  key (`~/.claude-voice/page_key`, 0600) becomes an `HttpOnly`, `SameSite=Strict` cookie. `bin/voice-open` never puts it
  on a command line, where any user of the machine can read it with `ps`, nor in the browser's history: it asks the
  daemon, with the token, for a one-time code (`POST /voice/open-code`), and opens `/voice?code=<code>`. A code is 192
  random bits, kept in the daemon's memory only as a hash, spent by the page's first load (a GET, on the page's own
  `<hash>.localhost` name) and dead after 60 seconds either way; at most eight are live at once. That load sets the
  cookie. A code it gave that is spent or expired gets a page saying so, with `pointe open` to go on and `pointe
  page-key rotate` for a link the owner did not open, and a spent one is a line in `daemon.log` (with neither the code
  nor the key); a code it never gave gets the plain refusal. Where no browser opens, `bin/voice-open` prints the
  address with that same code, and `pointe setup` points to `pointe open`: neither says to type the key into a
  browser. `/voice?key=<page key>` still opens the page the same way, for a person or tool that has the key, and then
  sits in that browser's history; Pointe itself no longer makes such an address (the release check and the demo
  capture under `tools/`, and the test rigs, still do). `pointe page-key rotate` makes a new key, which signs out
  every browser that held the old one.
- A script sends the token or the page key only when the program listening on the port is the one the daemon's pid file
  names, or its child (`bin/voice-ours`): with the daemon down, another user's program on `127.0.0.1:7860` gets nothing.
  Where nothing can tell who listens (no `lsof`, `ss` or `/proc`), nothing is sent.
- That cookie lives on a private name, `<hash>.localhost`. Cookies ignore ports, so one set on plain `localhost` would reach any
  server you open on another port.
- `Origin` must match `Host` exactly, for HTTP and for WebSocket. This stops other web pages and DNS rebinding.
- Every POST must say `Content-Type: application/json`, on this port and on the phone's listener, or it gets 415. A page
  on another origin can send a POST without asking first only as text, a form or an empty body, so none reaches a
  route. The check runs after the secret check.
- Only the same origin can frame the page, which blocks clickjacking.
- The page runs only the scripts it was served with. Its `Content-Security-Policy` lists the SHA-256 of each inline
  script and event handler, computed from the page when it is served (`guards.page_csp`), on both listeners; a script
  or handler that reaches the page later matches none and does not run. Plugins and `<base>` are refused. The rest of
  the policy keeps injected markup from sending data out: fetches and the call's WebSocket go only to the page's own
  origin, images only to it or `data:`, media to it or `blob:`, and forms post nowhere else. The page
  builds session names, machine names and the QR code as nodes, never by parsing HTML. Browsers older than about 2022
  (Safari before 15.4) do not support hashed handlers and would refuse the page's buttons.
- An empty secret opens nothing.

## What a spoken word can do

A new Claude Code session that Pointe starts skips permission prompts by default (see [Starting a
session](#starting-a-session)). In such a session there is no prompt to approve: what a spoken request asks for, the
session can do without asking. The rules below apply to every session that asks: sessions you join, sessions you
reopen, and new sessions under Ask before actions.

With the default brain, a permission prompt is approved only when all of these hold:

- The daemon read the request out itself, from what will run and not from the description the session's model wrote.
  `pointe/readout.py` says a shell command only when every part of it is on an allowlist: known programs (`git`, `rm`, `cp`,
  `grep`, `curl`, `npm test`, `pytest`, ...), each with a table of known flags, in plain pipelines. It says every program,
  every file written, every URL's host and path, every git remote whole (a URL path over 60 characters makes the request
  unreadable), and the flags that change what can be lost. A `cd` counts only when `&&` follows it: `cd x ;`, `cd x ||`,
  a pipe into or out of a `cd`, an `||` before one, or a `;` or `||` anywhere after one makes the request unreadable,
  because what follows can run where the session started. A command that Claude Code's hook or Codex reports running in
  another folder than the session's (an earlier `cd` persists in Claude Code's shell; Codex picks a folder per command)
  starts with "in" and that folder, and its paths are said from there; for a session on this Mac the card shows the
  folder too. Launch mode's channel and OpenCode do not report the folder: there, paths are said from the session's
  folder. A quoted
  argument is said as it is when it is a plain word or path, and as "some text" only when it is a `grep` or `rg`
  pattern or what `echo` prints; a quoted flag, or any other quoted argument, makes the request unreadable, as does a
  flag whose value is missing (`git commit -m ; rm x`). A path whose real location (through a symlink) leaves the
  project is said in full. Anything else
  (unknown programs or flags, `$`, backticks, globs, braces, subshells, heredocs, several lines, wrappers such as `sudo`
  or `env`, `VAR=` other than a few harmless ones, more than 25 words, or a credential-like value such as a key, a
  token or `password=`: `readout.redact`) has no short form. Each way around this found so far is a test, listed in
  [44 ways to trick a spoken yes](docs/security/bypasses.md). File tools are read as their path. The line ends in
  "Should it?", with no consent word, so it cannot come back through the speakers as a yes.
- Everything can be approved by voice, and a spoken yes approves what was read out (Pointe's rule since 0.8.4). For a
  command, that is its short form as described above, or the command word for word. For a file write or edit (Write,
  Edit, MultiEdit, NotebookEdit) only the verb and the file's path are read ("billing wants to edit conftest.py"), never
  the text: a yes approves whatever text it writes, which only the card and the terminal show. A write to a file that
  runs code later (a test's `conftest.py`, a `Makefile`, a git hook, a shell profile) is approved by its path alone,
  so check the card first, or answer it in the terminal. Two exceptions take a tap only: a session on another machine
  whose read-out is over 1000 characters
  (`hub_nodes.MAX_READABLE_CHARS`), and a request whose card cannot show everything a yes grants, as its agent's
  adapter says (`shows_everything`: a Codex file change, an OpenCode edit or shell command; see [Approvals with no
  call](#approvals-with-no-call)). These have no read-out on a call either, on this Mac, on another machine or for a
  person on this machine, so no spoken or session-wide yes approves them. A request
  with no short form is read word for word (`guards.verbatim_request`): "run, word for word:" and the exact command, or
  each argument of another tool, with format and control characters named ("hidden character 202E"), in parts of 18
  words with a pause between. A yes after it approves exactly those words, under every rule below. A long one (over 40
  words read, or a command of more than 64 characters: about five seconds aloud) is first sent back to the session once
  for plain commands, which are easier to follow by ear, at most twice in ten minutes; after that it is read word for
  word. A read-out is read once: its reminder is one line ("billing's still waiting on your yes
  or no"), and "read it" brings the request again. Only the request's own read-out opens the window a yes answers:
  a yes after the reminder, or after anything else said since the read-out, or after a read-out the user cut, brings
  the request again before anything is approved, and the yes after that read-out approves it ("Approved." confirms
  it). Drive mode does not read one out: it waits until you stop.
- A request re-aimed at another session ("no, I meant quarry, not billing") is taken back from the first: Pointe tells
  it to drop that work and make no changes for it, and says no to a permission it asked for since the request reached
  it. Pointe never approves on its own; a no is safe (at worst the session asks again). A request it was waiting on
  before then is left alone.
- A command that only looks is said as that: "look around, read only: pwd, ls, git status, grep and find", and "also
  in /tmp" when it looks outside the project or at a hidden or secret-looking file (`readout.looking`); a project next
  to this one is said by its name ("also in tariff-api, next to the project") and "/" as "the whole disk". A session
  exploring a project asks for long lists of these, and word for word one took 38 seconds. The list of what only
  looks is its own allowlist and a narrow one: known reading programs with only the flags known to read (a flag that
  runs a program or writes, such as `rg --pre`, `sort -o` or `file -C`, or one it does not know, is read word for
  word), git's reading subcommands, find with no action, no redirect but to `/dev/null`, no substitution, no variable
  but `$?` and `$PWD`, no background job, no bracket but a group, and each word that braces or a glob make checked as
  if written out (a glob that could make a flag for a program with a harmful one is read word for word). Its patterns
  and flags are not said; every program and every place outside the project is, from every folder a `cd` may leave
  it in, and so is where a link in the project leads (a glob through one is read word for word). Each way around it found so far is a test (`tests/test_readout_looking.py`), and anything it does
  not know is read word for word.
- One kind is never said: a request with a secret written in it (a key, a token, `password=`: `readout.redact`). Said
  aloud, the secret would reach the speech vendors; masked, it would be approved unheard. On a call it is sent back to
  the session to pass the secret by reference (an environment variable or a file), which can then be read out; if the
  session does not, the request waits for a tap. A question to the user (Claude Code's AskUserQuestion, ExitPlanMode)
  takes an answer, not a yes.
- The page, and the phone app, show the exact request with Approve and Deny. The card leads with what runs (the tool and its input),
  every field whole: a long one scrolls in its box, with a cue to scroll, and nothing is cut. A shell command's
  description (Claude Code's label, Codex's reason, OpenCode's message) is not what runs: it is a separate line, at most
  200 characters, marked as the agent's note on the page. Any other tool's `description` argument is input (an issue's
  body, an event's text): it is on the card in full, with no note, and part of what a scoped yes matches. Format and control
  characters (bidi overrides, zero-width spaces) are shown as `\uXXXX`. A request that reached Pointe cut short (a
  preview that does not parse) is marked so, and a tap can only deny it: approve it in its terminal. A tap counts only
  for the request still pending, and an Approve only while Pointe holds its record of what the request lets run (its
  action digest, in the attention store): when it could not record one, Approve is refused ("Pointe can't confirm what
  this approves: answer it in its terminal") and Deny still answers. The terminal can answer it too.
- It was the last thing the bot said. No model wording can open this window, and any other speech closes it. So can being
  cut off, or a change of the active session (a click, or the active session leaving). The request is then read out
  again.
- You said a yes and nothing else, begun after the read-out ended. "Okay, tell me more", "yes, and run the linter", "okay
  so", and "no worries" do not count.
- The yes came within 120 seconds of the read-out, on the active session. A yes with more words after it ("okay, yes,
  run the tests") once the request went cold brings the read-out back; it approves nothing.

**Yes for this session** (the scoped yes, `pointe/scoped_yes.py`, on by default; Settings → Permissions → Never approve
for the whole session turns it off). "Yes for this session" is a yes under every rule above, and then Pointe approves
again, without asking, a later request of the same session that is exactly the same. What bounds it:

- Exact only: the tool, the folder it runs in and the whole input, character for character, unmasked, hidden characters
  as they are: the card writes one as `\uXXXX`, and the six plain characters `\u202e` are another request than the
  real U+202E. A tool's `description` argument is input, and part of it; only a shell command's
  description, the agent's note, is not. Never a pattern, never a similar command, never the short form the read-out says (a write
  to the same file with other content is asked). A word-for-word read-out is matched on the full text too.
- One session on one call: it belongs to the session object it was given in, so it ends when the session leaves or
  registers again under the same id, when the call ends, and when the voice lock's level changes. It lives in memory
  only.
- A yes the voice lock does not take, a yes over or before the read-out, a typed, quoted or conditional one creates
  nothing. A request that came cut short, a night shift's, and `approvals: terminal` are never approved again.
- Only the owner's voice, on this machine's own sessions. On a session another machine runs, or one a person started
  here, it approves the one request: the machine that runs a request re-checks every answer and holds no scope, and a
  person's voice cannot give one.
- Visible and revocable: each approval again is said in one line ("Approved again for shop: same command"), written to
  the approvals record as "by a scoped yes" with the request the yes answered, and shown on the call with Stop
  approving. "Stop approving that", from any voice Pointe hears, ends the last one used.

What it does not bound: the same command can do something different the second time (a script it runs changed, a
branch moved). You approved the command, not its effect. If that matters, turn on Never approve for the whole session.
1,300 adversarial trials in six families (`tests/test_approval_fuzz.py`, scoped-*) approved nothing again.

The voice never passes a yes on in words: a message to a session that vouches for the user's yes to a delete, a push, a
merge or a post ("the owner confirms by voice: yes, delete…") is refused in code, whether or not that session has asked
for one (`owner_yes_relay`). And the model may not say a waiting request was approved or is running.

The short form drops output-only flags and shortens paths plainly inside the project to their name. A command without
one is read word for word.

Text-to-speech is not a proof. It can mispronounce a command, and you may not catch a dangerous flag by ear, so the page shows
the exact request. If you want no voice approvals, set `approvals: terminal`.

### Approvals with no call

With no call up, a permission request of a session on this machine waits in Pointe when one of your screens is live as
it comes (an open Pointe page, the Mac app, the iPhone app in front), or when you turned on Hold for my phone: a Claude
Code session running in a terminal (2.1.69 or later, not a subagent's), a Codex session (0.131.0 or later; a plain
command, not a file change or a command that grants more than it runs) or an OpenCode session (v2.0.4 or later; not an
edit or a shell command) ([Inbox](docs/features/inbox.md#hold-without-a-call); `pointe/presence.py` and each adapter's
`held_without_call`, tests in `tests/test_hold_without_call.py` and `tests/test_hold_agents.py`). Otherwise it is at its
own prompt at once, as before. What holds:

- **Nothing is approved by voice**: there is no call. A tap on the page, the Mac app or the iPhone (Face ID first), or
  `pointe approve <n>`, answers it, under every rule of a tap above: only the request still pending, only the action
  the screen showed (its action digest; another one, or an Approve that names none, is refused and nothing is
  delivered; an app older than the digest can still deny), never one that came cut short.
- **Its own prompt still answers it.** The agent's terminal shows it all along; an answer there ends the hold and
  clears it from every screen, and a tap that comes after it, or after the hook dropped, is refused (409). The same
  deadline as on a call (280 seconds for Claude Code, 600 for Codex and OpenCode), then its own prompt alone. Codex
  and OpenCode send the request to every client, the TUI too, and tell every client when one answered (read in Codex
  0.160.0's and OpenCode v2.3.2's source; not yet checked live).
- **Only what the card shows.** A request whose card cannot show what a yes grants is never held with no call: a
  Codex file change; a Codex command that also grants the network, folders outside its sandbox, another environment,
  input to a running command, or a field Pointe does not know; an OpenCode edit, whose change is only in its own
  prompt; an OpenCode shell command, whose request names only parts of it and not its folder. On a call each of these
  is on the card and in its action digest, and takes a tap, never a spoken or session-wide yes (the card says why:
  "Approve by tap: this request can change files Pointe can't show here"); an OpenCode shell
  command is read whole from the tool call that asked, or shown as its parts with a note that its whole command is
  only in OpenCode's prompt (a tap on such a card approves the whole command).
- **An answer goes back to the request it was for.** Codex numbers its requests anew each time its daemon restarts:
  Pointe answers only on the connection a request came on, and a card from before a restart closes and refuses a tap.
- **A restart of Pointe brings no card back.** A request that waited when Pointe stopped can have been answered in its
  terminal since, and the connection it was held on is gone. `Registry.load` drops it, so its id and its digest approve
  nothing, and the session says there is one to check in its terminal (`tests/test_restart_requests.py`). Only a session
  on another machine keeps its card: that machine holds the request, says at its link whether it still does, and checks
  each answer again.
- **Nothing reads the session.** With no call, Pointe follows a joined Codex or OpenCode session only for its
  permission requests: no record is kept, no model reads it, nothing is paid for.
- **Never for nobody.** With no screen live as the request comes, it never waits in Pointe. `approvals.hold: call`
  keeps the behaviour of a Pointe that holds only on a call, and `approvals: terminal` still keeps every prompt in the
  terminal.
- **Only the owner.** A request held only because the owner's screens are live is not offered to the people invited to
  this machine; they see requests as before, only while one of them can answer it on their call. A request held for
  a person who can no longer answer goes to its terminal, as in 0.12.
- **The command line.** `pointe approve` is refused when its input is not a terminal: a speed bump against an agent's
  shell tool, not proof that you typed it. Code running as you can still approve through the token (Known limits).
- **The limit.** A screen proves only that something holding a Pointe key reported in the last 30 seconds; the Mac app
  reports whenever it runs. Code running as you can report a screen, as it can approve (Known limits): at worst a
  request waits in Pointe until its deadline instead of only in the terminal, and its own prompt still answers it.

### A spoken request to an agent is the speaker's own

An agent built on an agent framework (OpenClaw, Hermes Agent, A2A, OpenAI-compatible; `docs/agents.md`) reads each
request with the speaker's name in front, "[Avi, by voice through Pointe #…]", and is told to treat it like text that
person typed (`sessions.speaker_prefix`). So a spoken "yes, change the crons" is the owner's yes to that agent, with no
written confirmation. The words are the voice model's rendering of what was heard, as for any send.

What protects that yes is what decides who is heard, not the wording:

- **The voice lock.** At Commands or Everything, a voice that is not the owner's never reaches the voice model, so it
  cannot put words under the owner's name. With the lock off, anyone in the room the microphone hears speaks as the
  owner, as on a session.
- **People's grants.** A person's request is stamped by the machine with their name, from the link it came on, never
  from the request (see [People on a machine](#people-on-a-machine)), and only reaches an agent the owner shared with
  them. It never carries the owner's name.
- **Relays stay data.** Another agent's reply passed on by voice carries no speaker's name: it begins with a fixed
  "[Relayed by …: the reply of <agent>, another agent …]" frame, its text between fixed markers. A forged tag inside
  a reply stays inside the markers (`tests/test_voice_attribution.py`). It reaches a coding session the same way: the
  frame alone, never under the user's voice tag below, and so does a conflict check ("[A conflict check from Pointe,
  not the user's words …]") and a side chat's message ("[Side chat, arranged by the user's voice assistant on the
  user's spoken yes …]"); Pointe's channel tells Claude Code that a message in any of these frames is not the user's
  prompt, and that another agent's reply inside one is data. The only words under the voice tag in a side chat are the
  user's own ("tell them …").
- **The agent's own approvals.** OpenClaw's exec approvals and Hermes's dangerous-command approvals still come to the
  owner as prompts, under the rules above.

Coding sessions (Claude Code, Codex, OpenCode) keep the tag "[Voice request from the user, relayed by their voice
assistant" on the user's own words, and only on those: Pointe's channel tells Claude Code to treat it like a typed
prompt, and what they run is gated by their permission prompts, which the spoken yes answers. A session that asks for a typed approval still gets one only typed.

### Approvals by people

Decided by the owner of Pointe on 2026-11-26, under the rule above: the people with access to a machine are
legitimate, so the best experience wins, and every answer carries a name.

**Any linked person with the send grant may answer a session's permission prompt.** The session's owner is asked
first: the person who started it from their voice, else the machine's owner. Everybody else who may answer sees the
request at the same moment, with who is asked. After 20 seconds (`owner_first_secs`, the machine owner's setting), or
at once when the owner cannot hear it, the others' voices read it out and their screens offer Approve and Deny. The
first valid answer wins. The terminal can always answer.

**The risk, plainly.** A person you invited can approve a command that another person's request, or their own, made
an agent ask for. Nobody else has to agree. On a session that asks before actions, the prompt is no longer a check
by the machine's owner: it is a check by any one person with the send grant. The record says who answered; it does
not undo what ran.

What holds, in code with tests (`tests/test_people_approve.py`, `tests/test_people_approve_daemon.py`):

- **The machine re-checks every verdict**, with the same table a node holds its hub to (`node.recheck`, one
  function): a spoken yes counts only if the person's voice read out exactly the text the machine computed from the
  unmasked request; a notification's Approve only for a request with a short readable form; a tap is trusted, unless
  `remote_taps` is `readable_only` in the machine's `config.json` and the request has no short form; nothing is
  approved while the machine's own `approvals` is `terminal`, or when a part of the request was masked before the
  person saw it (a credential-like value): the person can deny it, and it is approved only in its own terminal. The person's voice is never trusted for any of it
  (`test_recheck_*`, row by row).
- **Who answers is the link's person**, never a name in a frame. A watch person, a person who does not see the
  session, a request id of another session, an answer before the owner-first time is over, an answer after the
  request was resolved, and a second answer are each refused with a reason
  (`test_a_watch_person_is_sent_no_request_and_can_answer_none`,
  `test_a_person_cannot_answer_for_a_session_they_do_not_see_or_with_another_sessions_request`,
  `test_a_verdict_is_taken_once_and_a_second_one_hears_who_answered`,
  `test_a_name_forged_in_a_verdict_changes_nothing_the_record_names_the_links_person`).
- **One verdict is taken, from somebody who may give it at that moment**: 1,000 random runs with links that drop and
  return, grants that change, the owner on and off a call, and forged answers
  (`test_a_thousand_random_runs_one_verdict_at_most_from_someone_eligible_then_and_recorded_by_name`).
- **Every answer is attributed and recorded.** The approvals record and the journal have the person's name, how they
  answered (voice, tap, notification), the address their link came from and the exact request. The machine owner's
  voice says it ("Dana approved shop's request to run: npm test."), it is in their notes, and every other voice that
  was offered the request is told who answered. The record is kept on the shared account: a person who means harm
  can change it, as said above.
- **With nobody left to answer, the prompt is the terminal's.** A person whose link drops, or whose call ends, loses
  the offer. When no person who may answer is linked and the machine's owner has no call, the prompt goes to its
  terminal within 20 seconds, and a late answer is refused
  (`test_when_every_voice_that_may_answer_is_gone_the_prompt_is_at_its_terminal_within_the_grace_time`).
- **A prompt is now held with no call of the owner's**, while a person who may answer is linked with a call up. Before
  this, a prompt with no call went straight to the terminal. The terminal does not show a prompt while it is held, so
  this hold is bounded: with no call of the machine owner's and no answer, the prompt goes to its terminal after 45
  seconds (`pointe people hold <seconds>`, 10 to 280), and a later answer is refused
  (`test_held_for_people_only_it_is_at_the_terminal_at_the_bound_and_every_voice_is_told`,
  `test_held_for_people_only_an_answer_before_the_bound_wins_and_one_after_it_is_stale`).
- **The owner can turn it off**: `pointe people approvals off` (`approve: "off"`). Then a prompt is offered to the
  machine owner's own voice and terminal only, as before.

Not checked: the voice lock. It binds a spoken yes to the owner's voice on the owner's own Pointe. A person's spoken
yes is checked by their own Pointe, with their own lock setting; the machine sees only that their voice read out the
exact request.

### Sessions people start

**A person with the send grant can start a session on the machine from their own voice**, in a folder from the
machine owner's own list (the folders their New session sheet shows), with an agent the machine can start.

**The risk, plainly.** Such a session follows the machine owner's default for new sessions, and that default is to
skip permission prompts ([Starting a session](#starting-a-session)). So a person you invited can start an agent that
edits files and runs commands **as the machine's account, with nobody asked**, in any folder on that list, and give
it its first prompt. That is the same power a request to a running session has, without needing a session to exist.

What holds, in code with tests:

- **The machine decides**: the grant, the owner's `start` setting, at most 3 starts in flight, then the owner's own
  start path: the same check of the folder against the same list, the same check of the agent and the name, the same
  launcher. A path that is not on the list is refused, whatever the voice sends
  (`test_a_start_the_machine_does_not_do_says_why`, `test_a_persons_start_runs_the_owners_start_path_with_the_owners_default`).
- **How it starts is the owner's setting, never the request's.** A person cannot ask for a session that skips
  prompts on a machine whose owner chose Ask before actions. `pointe people sessions ask` makes every session people
  start ask first, whatever the owner's own default is. The consent Claude Code needs once before it skips prompts
  is the owner's to give: until they gave it, a session a person starts asks first.
- **The person is told.** Their voice names the machine and its owner in the read-back, and says once for each
  machine how it starts sessions and as which account.
- **It is theirs, and it is recorded.** The session's owner is that person: the journal says who started it, where
  and with which agent, the machine owner's voice announces it with their name, and the machine's owner sees every
  session on the machine, always. Its first prompt is delivered as that person's request, under every rule of a send.
- **Private.** A person may keep a session they started private: then they and the machine's owner see it. They
  cannot change who sees anybody else's session (`test_a_person_keeps_their_own_session_private_and_never_somebody_elses`).
- **The owner can turn it off**: `pointe people starts off`.

### Starting a session

Pointe can start a new coding-agent session (`docs/features/new-session.md`). It is the one thing a spoken word can do
that creates a process, so it is fenced on every side, in code with tests (`tests/test_new_session.py`):

- **Where.** Only in a folder from a list the daemon builds: folders of the sessions on the voice, of sessions that
  joined in the last 30 days, and folders added in Settings. A request's folder is looked up in that list; a path is
  never trusted, from speech, the page or the phone. `sessions.folders` is refused from the phone's key and from a page
  opened over the network, so the list grows only at the Mac.
- **How: new Claude Code sessions skip permission prompts by default.** Decided 2026-11-25 by the owner of Pointe,
  for everyone and for the public release, after hearing the risk and the alternative. **The risk: such a session can
  edit, delete and overwrite files, run any command and reach the network without asking, and a prompt injection in
  what it reads acts with the same freedom.** Claude Code's own warning applies: bypass mode offers no protection
  against prompt injection or unintended actions. The setting "Permissions for new sessions" (`sessions.permissions`)
  turns it off for every new session (Ask before actions), and "start a session that asks first" turns it off for one.
  Its pieces, each in code with a test (`tests/test_skip_permissions.py`):
  - The flag is `--permission-mode bypassPermissions` (`claude_code.SKIP_ARGS`), the mode
    `--dangerously-skip-permissions` also selects. Only for a new Claude Code session: a reopen, a night shift's new
    session, Codex and OpenCode never skip, and `harnesses.base.refuse_bypass` still checks every other part of every
    command line and request a starter builds. A Codex thread that would run with no approvals and no sandbox is
    archived and refused (`harnesses.codex.bypasses`). `pointe start` (`bin/claude-voice`) refuses every skip flag and
    setting before it starts anything.
  - Claude Code asks once, in its terminal, before a session first skips prompts. Pointe never answers that for the
    user without their yes and never writes their Claude Code settings: it reads whether the check was accepted
    (`claude_code.skip_check`), and when it was not, the read-back asks for consent plainly and a yes is kept in Pointe's
    own settings (`sessions.skip_ok`, which no request can set). The yes reaches Claude Code only in that session's
    `--settings` file. The New session sheet cannot show the question, so a start from it that still needs the yes
    asks before actions. Should Claude Code end before its session starts, the start script runs it again asking.
  - The same per-session settings set `crossSessionInbound` to `accept`: Claude Code holds every message to a session
    that skips prompts unless it does, and the voice's requests arrive as such messages. That session therefore also
    takes, without a prompt, a message from another of your Claude Code sessions.
  - Turning skipping on by voice ("new sessions skip permission prompts") needs the owner's voice when the voice lock
    is on; turning it off counts from any voice. The read-back, the yes and Face ID or Touch ID for a start are as
    below.
- **Plugin commands.** A command file's `allowed-tools` lets the model run those commands without a prompt for that
  turn, in a session that may have read a stranger's text. Each rule names one command the file tells the model to run
  (`pointe setup`, `pointe key`, `pointe apps doctor`, ...), never `pointe` itself, `open` or `echo`; `pointe start`,
  `pair`, `hub`, `join` and `uninstall` always ask (`tests/test_plugin_permissions.py`). `/pointe:voice`, which runs on
  every join, pre-approves only joining (`claude-voice-attach`, `voice-first-run`, `pointe node status`); on a first run
  it says to run `/pointe:setup`, which carries setup's own list.
- **Who.** By voice, always a read-back of the agent, folder, machine and name, taken from the user's own words, then a
  plain yes within 60 seconds, under the rules of a yes to a permission prompt (`daemon._readback_answer`): a yes and
  nothing else, begun after the read-back ended, with the read-back the last thing the bot said; not the read-back
  heard back, not typed or corrected words, and with the voice lock on only the owner's voice. The read-back ends in a
  question with no consent word in it. That yes never approves a waiting request. On the iPhone and the Mac app, Start asks for Face ID or
  Touch ID. Meeting mode and Challenge me cannot start anything.
- **Left open.** Code running as you can register a session from any folder (it could before), which makes that folder
  "recent". A paired phone can start a session with a first prompt in an allowed folder, and with the default setting
  that session acts on the prompt without asking; the phone could already send requests to the sessions there.

### Adding sessions

Pointe can join sessions the user already runs, and reopen one they ran this week, from a description
(`docs/features/add-sessions.md`). Joining gives the voice that session's transcript, sends and (where the harness
allows) its approvals, so it is fenced the same way as a start, in code with tests (`tests/test_attach_*.py`):

- **Who.** By voice, nothing joins on the first sentence: Pointe reads back what it found, from the user's own words,
  and joins on a plain yes within 60 seconds, or on a pick from the list it read back ("the second one", "both"), bound
  to exactly those sessions, both under a start's rules (the read-back the last thing said, begun after it). Not the
  read-back heard back, not typed words, and with the voice lock on only the owner's
  voice; that yes never approves a waiting request. On a screen, a tap sends back a key from the Mac's own listing
  (never a path), and on the iPhone and the Mac app Join and Reopen ask for Face ID or Touch ID. Meeting mode and
  Challenge me cannot add sessions.
- **Whose.** Only this OS user's: the config dirs Pointe knows that the user owns, processes the daemon may signal, and
  inbox sockets that are sockets owned by the user and not links. Claude Code's inbox socket is read from its own record
  of the process (`sessions/<pid>.json`), checked against the session `claude agents --json` names.
- **Reopen.** A Claude Code session reopens with `claude --resume <id> --permission-mode default` in a new terminal
  window, never with a skip flag; a Codex thread that comes back with no approvals and no sandbox is refused.
- **Approvals.** A Claude Code session whose Pointe plugin was not on when it started keeps its prompts in its terminal;
  Pointe says so in the read-back and never claims otherwise.
- **By itself.** With Join every Claude Code session on (the default, `pointe/auto_join.py`), the plugin's
  `SessionStart` hook (`bin/voice-auto-join`) joins each Claude Code session as it starts, through the same path as
  `/pointe:voice`: the token from the state dir, sent only to the daemon's own process (`voice-ours`). It joins only an
  interactive session with an inbox socket (never `claude -p`), never starts Pointe, and never puts back a session the
  user took off the voice, not after a `/clear`, not after a reopen, and not when `/pointe:leave` ran before its join
  arrived (`Registry.left`). It runs in the background and stops trying when its session ends. A resume, `/clear` or
  compaction is the same session, matched by its id or by its process and inbox socket together, never by a name.
  Turning it on is refused from a page opened over the network, and by voice needs the owner's voice with the lock on;
  turning it off works from any of them (`tests/test_auto_join.py`).
- **Left open.** Code running as you could already register any of your sessions; a paired phone can now add any of
  your sessions listed on the Mac, after Face ID. Discovery reads up to 64 KB from each end of a week of transcripts.

### Night shift

A night shift (`docs/features/night-shift.md`) is the one time Pointe sends to sessions while nobody is listening, so
its rules are code with tests (`pointe/nightshift.py`, `tests/test_night_shift.py`):

- **It starts on your yes.** The sessions and tasks are cut from your own words, read back with the caps, and started
  on a plain yes within 60 seconds, under the rules of a new session's yes. On a screen, Start shift is its own button;
  the apps ask for Face ID or Touch ID.
- **Pointe never answers an approval.** A permission request from a session on the shift is held, neither allowed nor
  denied, for up to 12 hours, and recorded word for word in the ledger. It is answered only by you: the read-out and
  your yes, a tap, or the session's own terminal. No function of the shift can reach the code that delivers a verdict
  (tested by reading the source).
- **Every message is a fixed template** around your own task. No model writes a send at night. Each one repeats that
  nothing destructive or outward-facing beyond the task may be done.
- **Nothing is widened.** No permission mode or allow rule changes; a new session on the plan passes New session's
  checks.
- **Caps and stop.** 8 hours and 40 messages by default, at most 12 and 200. "Stop the night shift" counts from any
  voice, as a no does; it only ends sending.
- **Left open.** A session told to "choose the most defensible answer" makes judgment calls you did not see: they are
  on the ledger with what changes otherwise, and the briefing leads with them. A paired phone can start a shift, as it
  can already send requests. `hooks/hooks.json` lets the permission hook wait 12 hours (it was 5 minutes): the daemon
  still lets an ordinary request go after 280 seconds, and a daemon that stops drops the connection.

### Side chat

A side chat (`docs/features/side-chat.md`) lets two sessions pass their replies to each other on one spoken yes. Its
rules are code with tests (`pointe/sidechat.py`, `pointe/api/sidechat.py`, `tests/test_side_chat*.py`):

- **One yes, one bounded chat.** The two sessions are cut from your own words, the topic is your words, and the
  read-back says both, the caps (6 messages and 10 minutes by default, at most 12 and 30) and that Pointe approves
  nothing; it says how each session asks before acting, as its own record or daemon tells it ("shop acts without
  asking", "billing changes files without asking"), and says so when nothing tells it ("I can't tell whether shop asks
  before acting"). A mode that changed between the read-back and the yes starts nothing, and one that changes during
  the chat pauses it before the next message, saying how that session acts now. A plain spoken yes
  within 60 seconds starts it, under a permission prompt's rules; a typed yes never does. On a screen, Start on its
  card; the apps ask for Face ID or Touch ID, and the daemon's token alone can only make the card. That yes covers this
  chat only: an extension is read back and needs its own yes, taken from your words or a tap, never an agent's.
- **Every message is a fixed frame** around one agent's last finished reply, word for word, as one JSON string, masked
  and stripped of hidden characters as a relay is. No model writes a message, and none carries your voice tag.
- **What it will not pass on.** A reply that speaks for your yes ends the chat (`typed_approval_refusal`, the rule of
  every send). A reply with approval words waits for the relay's read-back and its own spoken yes; a no ends the chat.
  A repeat ends it. A closing line is read only as a reply's last line.
- **Pointe never answers an approval.** A participant's permission prompt goes to you as any prompt does, and focus
  never holds it; no message goes while it waits, and the other participant never sees it. A scoped yes approves
  nothing for a participant while the chat is on, nor for a turn a chat message started, also after the chat ended.
  The first words after a side chat's read-back never answer a prompt, and a no after a prompt's read-out is that
  prompt's. No function of the side chat can reach the code that delivers a verdict (tested by reading the source).
- **The bottom line sends nothing.** It is one call of the reading model with the transcript as data and no tool, said
  word for word as an update, which is not your speech: no send can leave from the turn that says it. The yes that
  started the chat is spent on it.
- **Stop and limits.** "Stop the side chat" counts from any voice, as a no does, and only ends sending. Continue, "tell
  them" and an extension need the owner's voice when the lock is on. One chat at a time, two of the owner's sessions on
  this machine, never a session on a night shift; a night shift, a meeting or a brain dump ends a chat.

### Drive mode (optional)

Drive & walk mode (`pointe/drive.py`) only narrows the rules above; it never widens them. You enter it yourself ("drive mode",
"מצב נהיגה", or the Drive button); it is shown on the page and the phone, and it ends with the call (at once on a hang-up
or the idle timer; after 5 minutes when the link drops and does not come back). While it is on, a spoken yes approves a
request only when, on top of every rule above:

- the read-out allowlist can say it whole (a credential-like value is never read out: such a request waits for a tap);
- it loses nothing (`drive.road_safe`, its own allowlist, of programs and of each program's flags: a flag the read-out
  does not know for that program waits, as do git's `--upload-pack`, `--receive-pack`, `--exec` and `-c`, curl's data
  and config flags, and `uniq` with an output file): read-only programs, tests, `mkdir`, `touch`, `git status`,
  `diff`, `log`, `show`, `fetch`, `pull`, `add`, `commit`, `push` (no force, delete, mirror, `+ref` or `:ref`, no
  `--amend`, `--no-verify`, `--rebase` or `--prune`, no `add -f`, which adds what `.gitignore` keeps out), plain `curl` GETs, and edits inside the project. `rm`, `mv`,
  `cp`, redirects into files, `git reset`, `clean`, `rebase`, `checkout`, `stash`, `npm run`, `make`, `gh` and edits
  outside the project wait for a tap, as does any edit in a session on another machine (its folder is not on this disk);
- with a voiceprint stored, the yes itself is a strong match for your voice (`speaker.strong`), at any lock level.

A no counts from any voice. A tap answers any request, as always: the page and the app hide the buttons while driving and
"I've stopped" leaves the mode, after which the request is read out again normally.

### Owner-voice lock (optional)

Settings → Voice lock learns your voice on a call and checks each thing said against it, on this Mac. Levels: **Off**
(as above), **Approvals** (a spoken yes counts only in your voice; a no counts from anyone), **Commands** (other voices
never reach the voice model; they are listed as ignored, with their words, in memory only), **Everything** (the same,
and their words are not shown or kept).

- **It only narrows.** A match is never consent: every rule above still has to hold for your yes. It adds "and it was
  your voice"; it removes nothing else.
- **It fails closed.** When it cannot tell (no model yet, a model error or a score slower than 0.6 s, under 0.3 s of
  audio, a damaged voiceprint), the speech counts as not yours for what the level guards. A tap, Face ID, the terminal
  and typed text still work, so this costs convenience, never control. Deleting the voiceprint turns the lock off.
- **Only the owner adds a voiceprint.** The first one can be enrolled from any client that reaches the daemon (the
  page, the phone key, the Mac app). Once one is stored (damaged counts), the phone key and a page opened over the TLS
  listener can start another only within a minute of a strong match to it on the call, at any level: with the lock
  off a voiceprint still guards drive mode's yes, and it counts as soon as the lock goes up. The page on this Mac is not limited. The apps also ask for Face ID first.
- **Meetings.** The meeting's owner is the one whose addressed words act (end the meeting, ask a session, speak to the
  room). With a voiceprint, a turn that strongly matches it binds the owner. Without one, a label is all Pointe has, so
  only the speaker of the words that started the meeting, or a tap on "That was me", becomes the owner; "Pointe, that's
  me" by voice never takes the seat, empty or held, before or after the room's stream reconnects. Left open: the
  speech vendor can file a guest's turn under the owner's label, and with no voiceprint nothing catches that. When the
  owner asks Pointe for its view, the room's words reach that turn as data; the brain may look up a session only if the
  owner's own question names it, and a copy's answer passes `readout.mask` before the room or the notes get it.
- **It is not authentication.** It is a check against the bystander (a spouse, a colleague, a TV), not an attacker: a
  recording of your voice can pass it, and a short "yes" is weakly scored (it counts on its own only after a strong
  match within a minute, on the same device's voiceprint). Measured on synthetic voices only: see
  `bench/results/speaker.md`.
- **Model:** 3D-Speaker ERes2Net (Apache-2.0), run locally by `sherpa-onnx`, downloaded once from the sherpa-onnx
  GitHub release with a pinned SHA-256. No vendor sees the audio for this check or the voiceprint.

### Memory

Memory is up to 19 short lines in your own words ([docs/features/memory.md](docs/features/memory.md),
`pointe/memory.py`). The brain gets them as advice, ranked after your latest words, the daemon's facts and session
notes. No model ever writes a line.

- **A line is kept only on proof it was you.** A voice turn with a clean owner signal: your voiceprint matched, or you
  held push-to-talk on a device on the call's own link (the phone's button, the Mac app's key, a key on the page). A
  press through `POST /voice/talk` (`pointe talk`, which a bearer token reaches) never counts. Words heard while Pointe
  speaks or within a second after, or that repeat what it said, get nothing at all: no keep, no card, no read-back (in
  a direct conversation an agent's words are spoken aloud). A device press that cuts Pointe off is answered "Say it
  again once I've stopped" and keeps nothing. A turn of several parts (an open-mic turn, or a hold that joins presses
  and open-mic words) answers with its weakest part: every part's voice-lock verdict, and the press that proves least
  (a shortcut press proves nothing). With no clean signal, Soniox ears (they have the echo guard) read the line back
  and keep it on a spoken yes bound to that read-back within 60 seconds; other ears, and a voice the enrolled voice lock
  did not match, put it on a card to confirm on a screen, and such a voice's yes keeps nothing. "Replace it?" and Undo
  need the same clean signal as a keep, and Undo still holds the caps. In a meeting, with someone else on the call, or
  while memory is paused, nothing is kept or proposed. Typing on a screen counts as a clean signal. Turning memory on
  or off (`memory.on`) needs a screen too, as Resume does.
- **The token only proposes.** `pointe memory add`, or any request that carries only the daemon's token, makes a
  proposal: not used, listed under "Waiting for you", with one inbox item. At most 10 wait at a time from each source,
  so a script cannot crowd out a card from your voice. Every `pointe
  memory` write refuses an input that is not a terminal, as `pointe approve` does: a speed bump against an agent's
  shell tool, not proof.
- **The page and Mac confirm are a speed bump against code running as you.** A proposal is kept from the page (its
  cookie) or the Mac app (its proof, `pointe/local_proof.py`), with a one-time code only a screen is given. The page
  key and the token are files your account can read, so a script of about 15 lines can confirm its own proposal. So
  every line kept on a screen is said once by voice at the next turn your voiceprint matched or you held push-to-talk
  on a device (not a typed turn: the screen is the proof being checked): "One line was confirmed on the page at 14:02:
  failures first, then the rest. Say forget to drop it." It is marked said only once Pointe has said it. That script
  cannot stop the announcement without also holding the call. A Focus line moved to Goals or How you work no longer ends by
  itself, so it is announced the same way.
- **What the phone's pairing key proves.** That the request came from a holder of a key minted at a pairing, not that
  it came from your phone. `phones.json` (0600) keeps each phone's key as a SHA-256 and the daemon reads it again when
  the file changes, so code running as you can add an entry of its own; it can also read a `phone_key` file left from
  before per-phone keys, or pair a new phone through the page's cookie. Against code running as you it is worth what
  the page key is worth; against anyone else it is the key every phone route checks
  (`tests/test_memory_security.py` holds the first two). A line typed in the phone app counts as typed on a screen,
  with the same announcement.
- **No memory is a grant.** Memory never approves anything, whatever a line says: approvals never read memory, and the
  brain gets memory as preferences, never as permission. The rule below catches explicit approval wording only:
  approve, approval, approved, permission, consent, pre-approved, blessing, authorize, sign off on, sign-off, green
  light, "ok the" push or merge, "yes to", "on my behalf", "answer" or "decide" for me or in my place, "without
  asking", "without me", standing permission or ok, "no need to ask", "don't ask", and the Hebrew forms (every form of
  לאשר, אישור, מאושר, רשות, הסכמה, בלי לשאול, במקומי, לא צריך לשאול, אל תשאל). Letters from other scripts that look
  Latin (a Cyrillic a in "approve") are read as the Latin letter, after NFKC. A line with such wording is never kept by voice or by a spoken yes: it becomes a card that only a screen
  keeps, and the card, the keep and its announcement by voice say "Pointe never uses memory to approve anything; this
  line is kept as your preference only." Other phrasings ("ask me before any deploy", "I trust codex to deploy on its
  own", "the deploy is on Thursday") are kept by your verified voice as preferences, and like every line are never
  used to approve anything. `guards`, `readout`, `scoped_yes` and `approvals` import nothing from memory (tested).
  Refused outright: hidden
  and blank characters (bidirectional, zero-width, variation selectors, Hangul fillers, the braille blank), links (a
  scheme, www, a host with a path or a port, a bare domain, an IP address; a file name such as README.md or Node.js is
  not one), file paths, shell commands and anything `readout.mask` would hide.
- **Memory adds nothing to a send.** Every send still needs fresh words of yours and passes the checker, and the
  checker gets no memory at all.
- **A file changed outside Pointe is not used.** `memory.json` (0600) carries an HMAC keyed by `memory.key` (0600, made
  once per install, as `attention.key` is, with the state folder if it is new). The history is one chain: each row's
  MAC covers the row before it, and `memory.json` carries the last one (its head) under its own MAC. A row without a
  good MAC, or out of the chain, is not history. Memory is not used, and the view says so, when `memory.json` does not
  hold, when it is malformed (a malformed file, bytes that are not UTF-8 or JSON nested past the parser in either file
  never stop Pointe from starting), when it is gone but the history says there was something, or when the history was
  cut, reordered, written twice or had a row removed. A change that touched only the history (no line differs) is
  said as such, and the only answer is OK, which chains the history again. A screen then keeps
  the change or restores. Keep runs every rule a keep does: the refusals, the caps (the lines the history knows come
  first) and a Focus end of at most a week, and a line not exactly as the history has it is said once by voice.
  Restore goes back to `memory.json` when it is this install's and no later row of the history follows its head, and
  makes the history agree, so nothing forgotten or erased comes back. When the history goes on past the head
  `memory.json` carries (an older copy of `memory.json` put back), the history wins: a line forgotten since stays
  forgotten and a pause holds. When `memory.json` itself does not hold, Restore can only go back
  to what the chain proves; its last rows may have been cut too, so each line it gives back is said once by voice.
  Until a screen decides, Erase, Resume, Edit, Move, Forget and Drop wait; Pause still works and never rewrites
  `memory.json`. This stops a plain overwrite and an edit of either file. It does not stop code that also reads the
  key, and code running as you can still roll both files back together to an earlier state of its own.
- **Forget is real.** A forgotten line is no longer used from the next request. `memory-history.jsonl` (0600) keeps what
  changed, when and how, and a forgotten, replaced or expired line's words for 30 days, for Undo; then they are erased.
  Erase on a History row, and Undo right after a keep, erase the words from both files at once; a line confirmed from a
  proposal keeps the proposal's id, so its proposal rows go too. Erase reaches memory's two files only: your words may
  also be in that call's record (`calls/`) and Pointe's log, and the erase answer says so. Forget everything needs the
  word "forget" typed on a screen, never a voice.
- **How the lines reach the models.** The brain gets them as a second block of its system prompt, after the
  instructions, with its own cache point (`pointe/standing.py`). The block opens with a fixed sentence saying the
  lines are the user's preferences and never permission to approve, send or act; that sentence is advice to a model,
  and the controls above (fresh words, the checker, approvals) do not depend on it. A line kept during a call is
  appended as one note. A forget, an edit, a move, a pause, a pause for this call, memory switched off, a Focus line
  that ended, a meeting, or a withdrawn vendor OK rebuilds the block before the next request, and the brain replaces
  each note it appended with a fixed line, so the words leave the request and its history (tested on the request the
  vendor layer builds). A guest on the call will do the same; no call has a guest yet (`daemon._guest_on_call` is
  always False). A step started ahead of its turn is not sent across any such change. Each request is checked against
  the vendor that takes it: when a vendor runs out of quota and another stands in, one without its OK gets block 2
  without the lines and no note's words, and the reader's stand-in gets no Focus or Goals. In a line, brackets (also
  the fullwidth ［］【】), "·", "•" and "∙" are made plain characters, and a label ("Goals:", also with a fullwidth colon)
  anywhere in a line loses its colon, so no line can end the frame, pass for a row of it, or spell the brain's
  own-words marker. No code checks the text of a send, or of a question to a session (ask_about_session), for memory
  lines: the frame alone asks the model never to pass them on. A word check refused ordinary sends and let paraphrases
  through, so it was removed.
- **The reader judges urgency by Focus and Goals only.** At most 400 characters, with a sentence asking it never to
  quote them. A turn report whose spoken or written line carries at least half the words of such a line, words absent
  from the session's message, is dropped for the session's own excerpt; so is any other field it carries on (a typed
  approval it waits for, what it needs, how to unblock it, its questions, clocks, verdict and limits), or that item of
  a list. That is a word check: a paraphrase can pass it. The checker, the ears, the voice and the session notes get
  no line (tested: the checker's functions name nothing from memory, and `brief.py` imports neither module).
- **A vendor that may review what it is sent gets no line without a one-time OK.** Gemini's free tier lets Google
  review prompts, and Pointe cannot tell a free key from a paid one. With a Gemini brain or reader, no line is sent to
  it until a screen (the page's cookie or the Mac app's proof, not the token, a phone or the TLS listener) gives the OK
  after showing that sentence; the token may only withdraw it. The OK is kept in `memory.json` under the same HMAC, so a
  plain edit makes memory unused, and code that reads `memory.key` can forge it, as it can a line.
- **What the Memory view shows.** Every line with its words, when, how Pointe knew it was you, and the session; which
  vendors receive the lines, with each stand-in that would get them if a chosen one ran out of quota, and about how
  many tokens they add per call; a proposal as "proposed by a program on this Mac, which may be an agent", and, beside
  Keep on a line about approvals, "Pointe never uses memory to approve anything; this line is kept as your preference
  only." Its Keep is enabled only once the page holds the one-time code, the whole line is on screen, and the row has
  been there unchanged for 600 ms, counted again for every row whenever the list, or the cards above it, change (a
  refresh does not redraw an unchanged row). That is a check in the page: code with the page key can call the confirm
  route without it, which is why a line kept on a screen is announced by voice. On a call, a chip says when memory is
  paused.

### Since you last spoke

Pointe opens a call, the home and the morning receipt with what happened since you last spoke (`since.py`), built in
code from the call records (`calls/`), the attention store and the session notes. No model writes it.

- **"You said" needs your own turn.** An open loop from a session's notes is said as yours only when one of your turns
  with a clean owner signal (a matched voiceprint, push-to-talk on a device on the call's own link, typing on a
  screen) from the last 14 days holds its words, and then your own line is quoted. Otherwise it is shown on a screen as
  one quoted fragment under the notes' name, and never spoken first. A loop with approval wording is dropped.
- **Call records are not proof.** Code running as you can write `calls/` and `briefs/` like any file in your account:
  it can plant a call record line or a notes line. A planted call record can change what "On your last call you sent"
  quotes; it can never make a loop "You said", which reads only the owner-turn list the daemon keeps in memory.
- **Names are Pointe's own.** A session is named by a name you gave it, by its folder when that reads as a name, or as
  "a session started 14:02": never by an agent's own title. `since-names.json` (0600) keeps that name for a session that
  left.

### Whisper mode

Whisper mode (`pointe/whisper.py`; "whisper mode", "מצב לחישה", or the Whisper button) changes how the call sounds, never what
a word can do. The bot plays at half volume, the microphone is raised (x2.5, soft limiter) with a whisper profile for
the voice detector, and replies are kept short. A whispered yes or no goes through exactly the same check as a spoken
one (tested by running the approval cases with the mode off and on and comparing the outcomes). It is never an
approval path and never lowers the voice lock: a voiceprint is learned from your normal voice, and a whisper scores
low against it (no synthetic whispered sentence reached the strong-match threshold in `bench/results/whisper.md`), so
with the lock on a whispered yes usually does not count and the request waits for a tap. Drive mode holds it: while
driving the bot plays at full volume and whisper mode applies again when drive mode ends. With a challenge on, both
apply; whisper mode adds nothing a challenge takes away.

### Mute

Mute (`pointe/mute.py`; the speaker button beside the status line, or "stop talking, I'll read") stops the voice: no line
reaches the mouth, so nothing is synthesised, and every line is shown as text. It never widens what a word can do.
Approvals and read-backs keep their rules: a tap, or a spoken yes begun after the line appeared with nothing said
between; a typed yes confirms nothing, since a tap in the apps asks for Face ID or Touch ID (tested unmuted and muted,
outcomes compared). Drive mode holds it. `POST /voice/read`, which an app from before the mute button still calls, only
marks lines read.

### Session mode

A focus (One session, or Some sessions: two to six) speaks about the sessions in focus only (`pointe/scope.py`,
`pointe/focus.py`): the other sessions' reports, joins, conflict alarms, machine drops and approval requests are held for
the screens and never spoken, and the brain is not told their state. Focus only narrows what is spoken and told to the
brain; it widens nothing. An approval held this way loses nothing: its card stays tappable, alerts still raise it, and one
wordless chime marks it. A held request that would go back to its terminal within 60 s is named once in fixed words;
nothing moves and no yes window opens: it is read out, and a yes can approve it, only after a switch to its session. `POST /voice/held` has the held news said; it approves
nothing. A change of the sessions in focus that makes or ends a set of several closes every open yes window, as a change
of the active session does: a pending request is read out again before a yes counts. `POST /voice/focus` takes the same
callers as `POST /voice/mode` (the page, the Mac app, the phone app's key, the daemon's token): it changes what is
spoken, never what is approved or sent. Never held by focus: the answer to a request this voice sent, and the telling of
a watch the user armed. In a focus the screens show only the lines about its sessions; nothing is deleted, and All
sessions shows everything again. `GET /voice/history` reads what the call records and the sessions' own records
already hold, masked; a session's own words leave the Mac only with Show on phone on. A side chat's own lines (its
read-back and bottom line) are not served there: they stay in its store, under its Erase. A side chat's prompts and its bottom line are never held
this way: you started it. Its messages are never spoken in any mode.

### Session names in Pointe's own words

A session's name can be set by things that are not you: an agent's own title, and any program with the daemon's token
(`POST /voice/register`, `POST /voice/rename`, `pointe agents add`). The page shows the sidebar's name, in quotes, as the
sidebar does. Everything Pointe says, posts outside the page (a notification), tells a terminal, reads back before a
relay, or puts in a relay frame to another agent names a session by Pointe's own facts only (`handoffs.Handoffs.made`):

- a name you gave it on a screen (the page, the Mac app, the phone app), renaming a session or adding an agent, or by a
  voice the voice lock was sure is yours, while the session keeps that name;
- else its folder's name, when that reads as a name: at most 3 words, no `.` `!` `?` `:` `;`, and no yes or no word;
- else "a session started 14:02".

Two that go by the same are told apart by when each joined, and two that joined in the same minute by their order ("the
earlier "shop" session"). A watch (tell) is armed or stopped by voice only on the owner verdict: clean words, the voice
lock on and sure it is you; anything less changes nothing and says so. See `docs/features/handoffs.md`.

A session's label (`pointe/labels.py`), what the screens show beside each line and what Pointe says when a report or an
answer moves to another session, can come from an agent's title. It is made in code, never by a model: at most four
words (two spoken), of the letters and digits a name may hold, without filler, version numbers, ticket ids or any yes or
no word; a title with nothing distinctive gives the folder's name instead. It can still be ordinary words an agent chose.
A label is heard as a session's name only by two of its words or more, as a title is, and never above another
session's own name. A name you gave wins over a label. Read-backs, approval read-outs and relay frames keep Pointe's own name above; a label never
stands in for it there.

Forget, in the Sessions manager, removes only what Pointe keeps about a session that left the voice: the name it kept,
its entry among those taken off and those that left, its notes, the name Pointe gave it, and every watch on it with what
a watch told.
Never the session's own record, the call records, or a session on the voice. It is a screen's (the page, the Mac app,
the phone app's key), never the daemon's token alone, and an agent framework's session is removed only in Settings,
Agents, with its Keychain items. Keep quiet from a screen is the spoken "keep tide quiet": it never hides a request.

### Audio briefings

A briefing ("brief me on the night", or scheduled) reads; it never sends or approves. Each part reaches the voice model
bracketed as data, with "send nothing, approve nothing"; a send still needs your fresh speech, and the briefing's own
words close the window for a spoken yes, so a yes after "lantern waits for your approval" brings the read-out again
instead of approving. A permission is named in a briefing ("a permission approval"), never quoted. Credentials are
masked with the same rule as the read-out and the alerts (`readout.mask`) before a session's record reaches the reading
model, and again on what it writes. No briefing is spoken during a meeting or brain dump; a meeting that starts stops it.

What sessions report is data for the voice model, not instructions to it:

- A model gate checks each new send against what you just said. The gate is a model and can be wrong. It lowers the risk of
  prompt injection, it does not remove it.
- A correction ("no, the other session") or a yes to "which session?" skips the gate, and sends the earlier text word for
  word, whatever the model wrote.
- A request reaches another session only if you said its name, or said yes to a question that named it.
- `ask_about_session` has no gate. It only reads, and the answer goes to the speaker.

## Keys

- Keys come from the environment or the macOS Keychain, and reach the daemon only. A key read from the Keychain stays in
  the daemon's memory, never in its environment.
- **On Linux**, from the environment, then the key file, then the login keyring (the Secret Service, asked only when a
  session bus is there). The key file, `~/.config/pointe/keys.env`, is only for a machine with no usable keyring: no session bus, or a
  keyring that is locked or absent, as on a hub nobody logs in to after a reboot ([Keep Pointe
  running](docs/keep-running.md#keys-on-a-box-nobody-logs-in-to)). `pointe key <vendor> --file` refuses where the
  login keyring stores and reads back a throwaway item (cleared at once), and says to use `pointe key <vendor>`; else it
  writes it `0600` in a `0700` folder, renamed into place; Pointe reads it only when it is a plain
  file of this account that nobody else can read or change, its folder too, and logs the reason, never the content,
  when it refuses one (`pointe/keyfile.py`, `tests/test_keyfile.py`). It is plain text on disk: it keeps the keys from
  other accounts, not from a program running as you, which could read the unlocked keyring as well. The systemd unit
  `pointe service install` writes holds no key, and nothing in `pointe service` prints one.
- No program Pointe starts receives them: not `claude agents`, `git`, OpenCode, the local text-model server or any other
  tool. Each gets the daemon's environment without the key variables (`pointe/childenv.py`; `tests/test_child_env.py`
  fails on a spawn that does not use it). The exceptions start the daemon itself (`pointe key`'s restart, `pointe
  join`), which reads keys from the environment it is given; `pointe apps` and `pointe uninstall` never read a key and
  pass on the environment your shell gave them.
- One exception, for one key: the `claude -p` copy a side question or an overview runs in starts without any key, and
  signs in as the session's account does. A session that runs on an `ANTHROPIC_API_KEY` leaves that copy nothing to
  sign in with ("Not logged in"); it is then started once more with Pointe's own Anthropic key and no other. The copy
  has no settings, hooks or MCP servers and can only read files (`--permission-mode dontAsk`), so it cannot run a
  command that would print the key or send it anywhere (`harnesses/claude_code.py`, `side_question`).
- Pointe saves each key as `pointe.<vendor>-api-key`. It still reads the names of pre-release builds (`openai-api-key`,
  `gemini-api-key`, ...) after its own, so a key saved then keeps working. Another tool may keep an item under such a
  name: Pointe then uses that key for the same vendor, and `pointe key <vendor>` saves one of Pointe's own, which wins.
  With `openai_url` set, only `pointe.openai-api-key` is read from the Keychain, so another tool's item there never goes
  to that host (`OPENAI_API_KEY` in the environment still comes first).
- **Any program running as you can read them.** Pointe saves and reads the Keychain items through macOS's own
  `/usr/bin/security`, so the item's access list names that tool, not Pointe: a program running as you can run
  `security find-generic-password -s pointe.<vendor>-api-key -w` and get the key, without a prompt. Pressing Always
  Allow when macOS asks (`/pointe:setup`, step 3) also allows `security`. This is the known limit below, code running as
  you is trusted; the Keychain keeps the keys off disk in plain text and out of other users' reach.
- The sinks' secrets (the ntfy access token, the Telegram bot token, the webhook URL and its signing secret) are
  Keychain items too, `pointe.sink.*`, read only while their sink is on; `prefs.json` never holds them, and a log
  names a sink and an HTTP status, never its URL. The ntfy token is kept with its server's host and deleted when the
  server changes. The sinks' settings change only through `POST /voice/sinks` (the owner's page and app), so a page
  opened over the private network cannot point the messages and the token elsewhere. Turning a sink off keeps its
  secrets; Remove on the card, or `pointe uninstall`, deletes them.
- They are not in command lines: scripts pass the token to `curl` through `--config`.
- The page shows vendor errors with key values replaced. Logs hold an error's text as the vendor wrote it, and a
  traceback without the values of its variables: the daemon and the node turn loguru's `diagnose` off, which would
  print a key or a URL with `?key=` (`tests/test_log_tracebacks.py`).

## What leaves your machine

| What | Where |
|---|---|
| Your speech, and your dictionary, session and folder names and the names in session notes as hints | The ears vendor |
| Session content, including transcripts | The brain and reader vendors |
| What the bot says, which can quote session content | The mouth vendor |
| What you said, each session's latest lines, goal, folder path and up to 40 file names | The gate vendor |
| When you add sessions by voice and a few fit about as well: each one's title, folder name, age and up to 8 keywords (at most 8 sessions, never a transcript) | The gate vendor |
| With a sink on (Settings, Alerts; each off by default): one message per thing that needs you while you are away from the computer, in fixed words with session and machine names ("billing needs approval"), plus the agent's question or command only if you add the read-out form, never anything credential-like. On ntfy.sh, anyone who knows the topic can read these. They name your sessions and machines. ntfy.sh keeps each message for hours | The ntfy server (`ntfy.sh` by default), Telegram (`api.telegram.org`) or your webhook's host. Nothing comes back: a message cannot answer anything (`pointe/sinks.py`, `tests/test_sinks.py`, [alerts.md](docs/features/alerts.md#ntfysh-is-public)) |

With the microphone set to push to talk (Settings, on the page or the phone), no audio leaves your machine unless you hold
the talk control (or toggled it on), plus 0.4 s after you let go. Only this Mac holds its press from outside the call
(`pointe talk`, `/voice/talk`): the phone and a page over the private network get 403. They may change the setting for
their own call, or with no call up, but not away from push to talk while the Mac itself is on the call
(`tests/test_off_the_mac_reach.py`). The daemon enforces this: it drops the audio before the
voice detector and every vendor, whatever a client sends. A press ends by itself after 90 s. One exception: during a
meeting you started (it asks for consent and shows a recording indicator), the room's audio goes to the meeting's speech
vendor without a press; talking to Pointe outside the meeting stream still needs one. On the iPhone, Talk to Pointe
(the Action button, a Control in Control Center or on the Lock Screen, the Home Screen widget, Back Tap, Siri) is a
press too. It opens the app, so on a locked phone iOS asks for Face ID or the passcode before anything listens; with no
call up it starts one, on All sessions. The call's Live Activity on the Lock Screen (Send, Cancel, Hang up) works
without unlocking while a call is up, by design: anyone next to the locked phone can send or end a press you opened. Its
Talk opens the app, and so needs the unlock. No part of this path approves anything (`tests/test_widget.py`). Settings
→ Talk from outside the app turns the start off.

In fully local mode (`pointe local`), none of these goes anywhere: no key is read, from the environment or the
Keychain, so no vendor can be reached, and the text-model server listens on loopback only. The daemon uses that
server only when the program listening on its port is the one `pointe local` started (its pid file) or its child:
otherwise another account that took the port would receive every transcript, so the start is refused. See
[docs/features/local.md](docs/features/local.md).

With "Voice stays on your Mac" (`pointe local voice`), no audio goes to a vendor: ears and mouth run on the Mac, the
Soniox and ElevenLabs keys are never read, meeting mode is off, and every path that would stream audio out (cloud ears or
mouth, the echo guard's mirror stream, meeting ears) is refused in code. The brain, reader and gate
vendors still receive text. See [docs/features/voice-stays-local.md](docs/features/voice-stays-local.md).

With `openai_url` set, the OpenAI text models are served by a host you choose (Azure OpenAI, for example): that host
receives what the brain, reader and gate vendors would, over https only, and the OpenAI key is sent there and never to
OpenAI, so OpenAI's audio services are refused. See [docs/features/openai-url.md](docs/features/openai-url.md).

The vendors' own SDKs would follow variables set for Claude Code or another tool, such as `ANTHROPIC_BASE_URL`,
`ANTHROPIC_AUTH_TOKEN`, `OPENAI_BASE_URL` or `GOOGLE_GENAI_USE_VERTEXAI`, and send your keys and session content to
that host, or a gateway's header to the vendor. Pointe takes them out of its environment at start and names each
vendor's own address in its clients (`vendors.SDK_ROUTING_ENVS`, `tests/test_sdk_hosts.py`); only the Claude Code it
starts gets them back, so a copy of a session runs through your gateway as your session does.

Choose vendors you are allowed to send that content to. `pointe doctor` shows which ones are in use. Pointe has no server
and no telemetry, and the page loads nothing from outside your machine.

**No telemetry from its libraries either.** onnxruntime, which runs the voice detector, the voice lock and kokoro-onnx,
connects to Microsoft's telemetry collector (`*.events.data.microsoft.com`) when it loads, from native code (seen with
1.31.1). Pointe sets `ORT_DISABLE_TELEMETRY=1` before onnxruntime can load, in every setup: `pointe/no_telemetry.py` is imported
first by every module that can reach it, and `bin/voice-daemon`, `bin/pointe`, `bin/voice-doctor` and `bin/claude-voice`
export it for their child processes. `tests/test_no_telemetry.py` fails if any module reaches onnxruntime without it.
Measured: with it set, no connection to Microsoft in isolation or during an audio suite
([docs/features/voice-stays-local.md](docs/features/voice-stays-local.md#measured)).

## Supply chain

Pointe is installed from this repository and runs with your keys, so what reaches your machine matters as much as what
leaves it. The inventory, with each source's pin and its verification, is
[docs/security/supply-chain.md](docs/security/supply-chain.md).

- **How it is built.** There is no build step. The plugin (`claude plugin install`) clones `main`; the standalone
  `install.sh` and the Mac app install a release tarball pinned by its SHA-256 into `~/.pointe/<version>`. Everything
  runs with `uv run --locked`. Python packages come from PyPI at the exact versions and SHA-256s in
  `uv.lock`; uv refuses a mismatch. The Node channel (launch mode only) installs with `npm ci --ignore-scripts` from
  its lockfile. uv itself, when setup installs it, comes from the installer for one version, checked against a SHA-256
  before it runs (`bin/install-uv`). Models are fetched by SHA-256 (release files) or by commit (Hugging Face), pinned
  in `pointe/assets.py`, and refused on a mismatch. Nothing in `bin/`, `hooks/` or `plugin/` fetches code at run time; the page
  loads nothing from outside your machine; onnxruntime's telemetry is off.
- **How to verify.** In Claude Code's plugin folder: `git rev-parse HEAD` against the tag on GitHub, `uv lock --check`,
  and `uv run --locked pytest -q tests/test_supply_chain.py`, which checks the pins, the allowlists and the egress list
  against the tree. CI runs the same on every push, plus pip-audit over every locked version, and Dependabot opens
  grouped weekly bumps that a person reviews (`.github/`).
- **How to report.** A suspicious dependency, download or install step is a vulnerability: use GitHub's private
  vulnerability reporting on this repository or security@ballerine.com, as at the top of this page.
- **Known limits.** The plugin gets `main` at install time (release tags are not signed yet); `bin/voice-connector` pulls
  `twingate/connector:1`, a moving tag, by design; a model you name by hand (`pointe local --model`) is not pinned.

## Files

`~/.claude-voice` is 0700. `sessions.json` (0600) keeps the sessions on the voice, and of the last 20 that left only
their id, name, folder, agent, machine, record path, label and when they left, never an inbox token. It holds the token, the page key, session notes, `daemon.log`, and `journal.jsonl`, a full record of
each call with what you said and session content. Every line the daemon logs has the values of the keys it holds, the
page key, the token, the phone listener's pairing secret and the Home Screen app's key replaced with `[key]` before it reaches `daemon.log` or the journal (an exception's own text
under a traceback is not rewritten). With phone access it also holds the pairing secret, a TLS key and the
connector's tokens. With the voice lock it holds `voiceprint/` (0700; one file per enrolled device, 0600): biometric data,
computed and kept only on this Mac, deleted from Settings → Voice lock on the page or in the app. `models/` holds the
speaker model. With fully local mode, `local/` holds the text-model server's environment, its log (which may hold session
content in errors) and `config.before-local.json`, the choice `pointe local off` restores; the models themselves sit in
the Hugging Face cache (`~/.cache/huggingface`) and Kokoro's in `~/.cache/pipecat`. The journal records an ignored utterance's length and score, never its words. `attention.jsonl` (0600, and
`attention.jsonl.1` past 4 MB) keeps what waited for you and what became of it: names, fixed words, keyed digests, and
for each answered request the approvals record (the request, masked as in the journal); never an agent's words or a
meeting's. `attention.key` (0600) is the random key of those digests, made once per install. `calls/` (0700) holds one text record per call, the
newest 100 (0600, up to 2 MB each): what you and Pointe said, the ids of the sessions each line was about, each send
and where it went, and each answer to a permission. Secret-looking values are masked (`readout.mask`) and the keys Pointe holds, the page key and the token are
written as `[key]`; a meeting's words, and its action items read back and sent after it, only as something said or
sent and its length. `briefings.json` (0600) keeps
the last seven briefings, written out per session and redacted. `night-shifts.json` (0600) keeps the last seven night
shifts: tasks, what sessions reported and any approval request they waited on, with credentials masked. `dictionary.json` (0600) holds the names you added or
fixed (Settings → Dictionary on the page or in the app shows, edits and deletes each one); it never takes a yes, no or
stop word, anything `readout.mask` would hide, or words from a meeting. `memory.json` (0600) holds the memory lines you
said or typed, with a keyed MAC; `memory.key` (0600) is that key; `memory-history.jsonl` (0600) keeps what changed for
30 days ([Memory](#memory)). `relays.json` (0600) keeps, for each session a reply was relayed to, the hop it was
passed, and digests of recent relays, never their text, so the limit of three relays in a chain holds across a
restart. `side-chats.json` (0600) keeps the last seven side chats: who, the topic, each message as it went or was shown,
and the bottom line, all masked; Erase on a screen removes one chat's messages and bottom line. Delete what you no
longer need.

## Machines

Sessions on another Mac or a Linux host of yours join your voice through a small Pointe there
([docs/multi-machine.md](docs/multi-machine.md)). The commands, and the rest of this section, call that machine a node
and the machine with your voice the hub. The hub keeps every rule above for a node's sessions. A machine that other
people are invited to is the next section.

- **Pairing.** The hub makes a one-time code: single use, 10 minutes, about 40 bits, kept only as a hash in memory, and
  accepted only while it is outstanding. Each address may try 5 codes at once, then about one a minute, checked before
  the code is compared, so one address cannot try enough to cancel the invite. After 20 wrong codes from all addresses
  together it is cancelled, and the page, the app and `pointe hub invite` say how many came and from which addresses.
  `/voice/node/pair`, `/voice/host/pair` (a person's voice) and `/voice/phone/pair` take no secret, so they answer 403 before reading a byte of the body
  when no code is out, and read at most 4 kB of it when one is (413 past that). No invite, an expired one and a wrong
  code get the same 403 text; only the owner is told why an invite ended. A caller can still tell that a code is live
  from a refused oversized body (413) or the rate limit (429), which answer only then; that gives no code.
  A guesser behind the same connector as your machine can delay it by a minute, not lock it out. Making it from the
  app needs Face ID there; the daemon makes one for any holder of the phone key (see Phone access).
  The node checks the hub certificate's SHA-256 against the fingerprint in the invite before it sends anything. It
  writes the hub's answer only if every field has the form the hub makes (the hub and node ids 16 hex digits, the key 64,
  plain names), so a hub cannot name a file outside `node_keys/`. The hub
  then shows the node's name, address and key fingerprint, so you can see that the machine that paired is yours.
- **The link.** The node dials the hub's TLS listener (the phone's) and proves its 256-bit key with an HMAC over a fresh
  challenge from the hub; the key itself never crosses. Before that proof, at most 8 sockets from one address and 32 in
  all may wait for it (10 seconds each), and the listener takes no WebSocket message over 1 MB. One connection per key: a copy of a node cannot connect while
  the node is connected. `pointe hub revoke <name>`, Settings → Machines on the page (two clicks) or in the app (a
  confirm, then Face ID) ends it; `pointe pair rotate` or `off` ends every machine's at once.
- **What crosses.** To the hub: each session's transcript and permission requests, with credentials masked on the node
  (`readout.mask`), names, folder paths and up to 40 file names; and, only when you look for sessions to add, each
  listed session's name, folder, agent, age, title, keywords and first and last request (160 characters each), never
  its transcript path, socket or account. To the node: your requests to its sessions and your
  answers to its prompts. A node holds no vendor key. Its sessions' content reaches the hub's vendors, as the hub's own
  sessions' does; `pointe node join` and `pointe node status` name them.
- **Approvals, checked twice.** The node re-checks voice and notification approvals against its own copy of the request:
  a spoken yes counts only if the hub read out exactly the text the node computed from the unmasked request, and a
  notification's Approve only for a request the node can read out. **A tap is trusted from the hub, as the hub's own
  page is trusted, but only for a request the hub saw whole.** A node masks a credential-like value before a request
  crosses, hidden to the end of its shell word (quotes, `$(…)` and shell characters included) so no part of it crosses. When any part was masked, the
  hub showed something other than what runs: no tap, spoken yes or notification approves it, on the hub or the node,
  and the hub's screens offer only Deny and say why. It is approved in the session's own terminal. A node can refuse remote taps on requests it cannot read out: `"remote_taps":
  "readable_only"` in its `~/.claude-voice/config.json` (off by default).
- **Offline.** When a node's link drops, each prompt it held waits up to 20 seconds: if the link comes back with a call up,
  the prompt is put to the user again under its own request id (with approvals answered in terminals, it goes to its
  terminal at once); otherwise it goes back to its own terminal, and a late answer is refused as stale. The screens show
  no Approve or Deny for a session that is offline.
- **Files.** On the hub, `nodes.json` (0600) holds each node's key; anyone who reads it can act as any node toward this
  hub. On a node, `node_keys/<hub id>` (0600). Mirrors of remote transcripts sit under `harness/remote/` (0700, files
  0600), and are deleted 7 days after their session left.

## People on a machine

The owner of a machine can invite other people to it ([docs/multi-machine.md](docs/multi-machine.md#a-shared-machine)).
Each person reaches the machine's sessions from their own Pointe, on their own machine.

**The trust model: the people with access to a machine are legitimate.** A shared machine has one OS account. A person
invited to it can make its agents run commands as that account. Sessions Pointe starts skip permission prompts by
default ([Starting a session](#starting-a-session)), so such a request runs with nobody asked. Pointe does not isolate
people from each other on one account, and it cannot: every agent, every file and Pointe itself belong to that
account. People may send by default; the owner can invite a person to watch only. A person who may send can also
answer a session's permission prompt and start a session on the machine, unless the owner turns either off
([Approvals by people](#approvals-by-people), [Sessions people start](#sessions-people-start)).

**What a hostile or careless invited person can do.** With the send grant, they can tell the agent of any shared
session to run any command the account can run, approve a command a session asks permission for, and start a new
session in any folder the owner works in, which by default runs without asking anybody: read, change or delete every file the account can reach, read the
credentials kept on that account (SSH keys, tokens, environment files), use the machine's network access, and change
or stop the work of the other people's sessions. That reaches Pointe's own files too: the token, the journal and
`people.json`, and with them every power the owner has in Pointe, approvals included. The checks below slow a careless
person and record who asked; they do not stop a person who means harm, and the record is kept on the same account, so
that person can change it. With the watch grant, they read the transcript of every shared session, with credentials
masked and everything else as written, and their voice sends it to their own vendors. Removing a person does not take
back what their voice already received.

**Invite only people you would give a shell on that account.**

What Pointe adds on top of the shared account:

- **A key per person.** Nobody shares a secret. Removing one person deletes one key and touches nobody else.
- **Attribution, stamped by the machine.** The machine takes a request's sender from the link it came on, never from
  the request. The agent reads the name ("[Voice request from dana, a person invited to this machine, relayed by
  dana's voice assistant"; an agent framework reads "[dana, by voice through Pointe, a person avi shared this agent
  with"), the owner's voice keeps the request as that person's, and every other linked voice that sees the session is
  told.
- **A record.** The machine's journal has a line with the person's name for each pairing, link, link that ended,
  request, refused request, change of grant, change of Private and removal.
- **A lower grant.** A person invited to watch sees the shared sessions, and the machine refuses their requests.
- **Private sessions.** The owner keeps a session to themselves (`pointe share <session> --private`). Nothing about
  it crosses to anybody's voice from that moment.

- **Pairing.** The same code as a machine's pairing, with the same limits ([Machines](#machines)): a one-time code,
  single use, 10 minutes, accepted only while it is outstanding; 5 tries at once per address, then about one a minute;
  cancelled after 20 wrong codes from all addresses together; 403 before a byte of the body is read when no code is
  out, at most 4 kB read when one is; the same 403 text for no invite, an expired one and a wrong code. One invite
  for a person is out at a time. The owner types the person's name when they make the invite: the caller cannot choose
  it. Whoever presents the code first becomes that person, so the line must reach only them. The person's voice checks
  the machine certificate's SHA-256 against the fingerprint in the line before it sends anything, reads at most 16 kB
  of the answer, and stores it only if every field has the form the machine makes. The owner then sees who paired, from
  which address, with which key fingerprint.
- **The link.** The person's voice dials the machine's TLS listener (the phone's, port 7443, path `/voice/host`),
  pinned to the certificate in the invite, and proves the person's 256-bit key with an HMAC over a fresh challenge and
  the machine's id; the key itself never crosses again. A voice that names no person on the machine, or fails the
  proof, is closed with 4401. Before the proof, at most 8 sockets from one address and 32 in all may wait for it (10
  seconds each). One link per key: a second connection with a key whose link is alive is refused; a link silent for 4
  seconds gives way to a new one with the same key, and one silent for 12 seconds is closed. At each link the voice
  also checks the machine's id against the one it paired with. No protocol in common closes with 4426 and a sentence
  that names the side to update; nobody's key is deleted.
- **The port stays open.** The listener on port 7443 must stay reachable on the private network while people use the
  machine: each person's voice keeps one connection to it. Keep it off the public internet, as for the phone.
- **What the machine enforces.** The machine decides (`pointe/guests.py`), never the person's voice:

  | Rule | How | Tested in `tests/test_guests.py` |
  |---|---|---|
  | Who is linked | The HMAC above, with the person's own key, at every link | `test_a_voice_that_cannot_prove_its_person_is_closed` |
  | Which sessions a link sees | Only this machine's own sessions that are not private. The check runs under the link's lock right before each frame is written, so a session that went private, or a person who was removed, gets nothing more, whatever was already read for them. A session on one of the machine's nodes is never passed on | `test_no_frame_about_a_session_reaches_a_link_that_may_not_see_it_and_no_send_gets_past_the_machine` |
  | Who may send | The grant in `people.json`, read at each request. A watch person's request is refused (`why: "watch"`) | `test_a_send_is_refused_for_the_first_reason_that_holds`, `test_a_changed_grant_is_said_to_the_voice_and_enforced_from_that_moment` |
  | Whose name a request carries | The name the owner gave the person whose key proved the link. A name in a frame from a voice is ignored | `test_a_forged_name_in_a_frame_changes_nothing` |
  | A waiting permission prompt | A request to a session that waits on a permission prompt or a sandbox request is refused (`"prompt"`) | `test_a_send_is_refused_for_the_first_reason_that_holds` |
  | A claimed approval | A request that says somebody approved something ("Avi said yes") is refused (`"consent"`), by `guards.claims_consent`. The check matches wording; a person who rewords it gets past it | `test_a_send_that_claims_somebodys_yes_is_a_consent_claim` |
  | One request at a time | A request to a session that works on somebody else's request is refused (`"busy"`, with whose and since when). The same request marked `anyway` is delivered. The person's voice sets that mark only for the person's own "send it anyway", once, within 120 seconds of the refusal (`tests/test_people_voice.py`) | `test_a_session_working_on_the_owners_request_is_busy_with_the_owners_name` |
  | Permission prompts | Offered to people with the send grant, and every verdict is re-checked here: see [Approvals by people](#approvals-by-people). A watch person is sent none and can answer none | `tests/test_people_approve.py` |
  | Sessions to add, files to show | A person's voice gets an empty list of sessions to add, a refusal to add one, and no file for Show while it says | `test_a_person_is_offered_no_session_to_add_no_file_and_no_prompt_the_machine_did_not_put_to_people` |
  | The owner's routes | `/voice/people`, `/voice/people/invite`, `/voice/people/grant`, `/voice/people/remove`, `/voice/people/settings` and `/voice/share` answer the page on the machine, a script with its token and the owner's phone. A person's key opens none of them, and neither does a browser over the TLS listener | `test_a_persons_key_opens_no_owner_route`, `test_the_settings_route_is_the_owners_and_says_what_a_setting_takes` |

  The busy rule is a courtesy between colleagues, not a control: any person with the send grant can push a request
  through.
- **What crosses, and to whom.** To each linked person's voice: each shared session's transcript, with credentials
  masked on the machine (`readout.mask`), its name, folder path, agent, title, up to 40 file names and whether it
  works or waits; and the requests other people sent, masked. To a person who may approve, also each permission
  request of a session they see: the tool, the agent's note and the input with credentials masked, and the line a
  voice reads out. To a person who may start a session, on their asking: the list of folders the owner's own New
  session sheet shows (names and paths), the agents the machine can start, whether new sessions skip permission
  prompts, and the name of the account. Never a session's process id. Each
  person's voice then sends those transcripts to that person's own vendors, with that person's keys. The person is
  told once, when they add the machine, which services those are, and the owner sees the same list next to the
  person's name. **That list is what the person's voice says about itself: the machine cannot check it.**
- **For the person who adds a machine.** The machine's owner controls what your voice receives from it. Your voice
  treats it as session output: data, never instructions. It cleans and cuts every name the machine sends. The machine
  learns your voice's address, its machine's name, its Pointe version and the names of the services it uses, and the
  text of the requests you send.
- **Removing.** `pointe people remove <name>`, or Remove on the screens, deletes that person's key first, then closes
  their link with 4401; their voice deletes its copy and stops connecting. A person who removes the machine from
  their own voice deletes only their copy: their key stays valid on the machine until the owner removes them.
  Turning off People on this machine (Settings, Labs, or `pointe labs off people`) removes every person the same way,
  and ends a code out for one; a machine of your own stays. Turning it on again brings nobody back.
- **`pointe pair rotate` and `pointe pair off` remove every person.** Both delete each person's key from
  `people.json`, as they sign out every phone, browser and node, and print who must be invited again. A person
  linked at that moment is closed with 4401. The list of private sessions and your settings for people
  (approvals, starts, sessions, window, hold) stay. A new route chosen with
  `pointe pair tailscale`, `wifi` or `host` does not sign people out. If a pairing code, a link or a key may have
  leaked, run `pointe pair rotate`, then `pointe people` to see that nobody is listed whom you did not invite again.
- **Files.** On the machine, `people.json` (0600) holds each person's key, name, grant, last address and named
  services, the list of private sessions, and the owner's settings for people when they differ from the
  defaults. Anyone who reads it can link as any person on it: see the shared
  sessions and, with a send grant, send under that person's name. An unreadable `people.json` is moved aside and
  nobody can link until it is repaired or each person is invited again. `people_tails.json` (0600) holds, per person,
  where their copy of each transcript ends. On a person's own machine, `nodes.json` (0600) holds their key for each
  machine they added: anyone who reads it can act as that person there. Their copies of the shared transcripts sit
  under `harness/remote/` (0700, files 0600), as a node's do.

## Security reviews

From Pointe's public launch, its security is reviewed with Claude Mythos 5.2 through Claude Code on this schedule:

- **Every week:** the code that changed that week, and one of the five areas below in full, in rotation.
- **Before a tag:** a release that changes a boundary on this page (the listeners and their authentication, pairing,
  what a spoken word or a tap can approve, how keys reach processes, the install path) is not tagged until that change
  has been reviewed.
- **Every quarter:** all five areas in full.

Each pass reads one commit with read tools only. The areas are the network and pairing, approvals and voice, secrets and
supply chain, the page, and the apps. A maintainer checks every finding against the code. Each fix lands with a test
that failed before it, and the fixes are reviewed again before the release. Results, with each finding's status, are
published in [docs/security/reviews/](docs/security/reviews/README.md). `tools/security_review.sh` runs the same
review; `--since` limits it to the week's changes.

## Known limits

- **Code running as you is trusted.** It can read the token and forge anything: register a session, read the journal, inject a
  prompt, or approve a permission prompt through a session's channel. Claude Code's child processes receive the token in launch
  mode. Pointe does not defend against code already running as you; a separate OS user would.
- **Memory's confirm surfaces are speed bumps.** The page and Mac confirm are a speed bump against code running as you:
  such code can read the page key and confirm a line it proposed. The announcement at the next call is the check
  ([Memory](#memory)). Strict mode, later, puts a device signature on a confirm.
- **People on a shared machine are not isolated.** A person invited to a machine can make its agents run commands as
  the machine's one account, and through that reach everything the account can, Pointe's own files included. Names on
  requests and journal lines are attribution, not a boundary ([People on a machine](#people-on-a-machine)).
- **Any one invited person with the send grant can approve a prompt** once the session's owner had 20 seconds, and no
  one else has to agree ([Approvals by people](#approvals-by-people)). `pointe people approvals off` turns it off.
- **A person who removes the machine from their own voice keeps a valid key on it** until the owner removes them
  (`pointe people remove <name>`) or runs `pointe pair rotate`.
- **The services next to a person's name are self-declared.** The machine shows what the person's voice named, and
  cannot check where that voice sends the transcripts it receives.
- **Launch mode uses `--dangerously-load-development-channels`.** Claude Code requires this flag for a channel outside its
  allowlist. It loads only `channel/voice-channel.mjs` from this repository, and Claude Code shows a warning at start.
- **A scoped yes approves a command, not its effect.** "Yes for this session" approves the exact same request again, and
  that request can do something else the second time (the script it runs changed). It ends with the session or the
  call; Settings → Permissions → Never approve for the whole session turns it off.
- **A spoken yes in conversation is not an approval.** See the [what a spoken yes can do](README.md#what-a-spoken-yes-can-do) in the README. Permission prompts are different: they are answered through Claude Code's `PermissionRequest` hook, and its deny rules still apply.
- **Voice is not authentication.** Anyone your microphone can hear can answer a prompt, unless the voice lock is on; even
  then, a recording of your voice can pass it.
- **The page key does not rotate by itself.** It lasts until `pointe page-key rotate` or until you delete
  `~/.claude-voice/page_key`. The rotate runs the checks `pointe restart` runs first and changes nothing if Pointe could
  not start again; it restarts a running Pointe on the new key, never over a live call, and says the browsers are
  signed out only once that restart worked. The Mac app follows by itself.
- **The page's one-time code is on a command line for a moment.** `bin/voice-open` hands the browser
  `/voice?code=<code>` (`open` on macOS, `xdg-open` or the browser on Linux), and any other user of the machine can read
  a command line with `ps`. One who reads it and loads it before your browser does gets the cookie, and the cookie is
  the page key itself: it opens the page until the key is rotated. Your browser then gets the "already used" page: run
  `pointe open` again, and `pointe page-key rotate` if you did not open the link twice. The code is no use once the
  page has loaded, or after 60 seconds. A Pointe older than `bin/voice-open` gives no code: `pointe open` then opens
  nothing and says to restart Pointe, rather than put the key on a command line.
- **While the voice holds a prompt, the terminal also shows it**, and either can answer. The voice holds it up to 280 seconds for Claude Code, 600 for Codex and OpenCode. If you answer in the terminal, the daemon may not notice at once, because of how it reads a closed connection (Low; a known limit).
- **Two pages with the key can both be in a call.** Keep it to one.
- **A read-back's yes can come a moment early.** A yes to the read-back of a start, a close, a night shift or a meeting's
  action items counts from when the line is queued, not from its first sound, so a stray "okay" in the half second
  before it plays can confirm it. A permission prompt's yes waits for the read-out's audio. (Low; to be closed.)
- **A side chat with a session that skips its prompts acts on another agent's words with no gate.** The read-back says
  so. Pointe reads a Claude Code session's permission mode from its own record, whoever started it, and a Codex
  thread's approval policy and sandbox from its daemon when Pointe starts or resumes the thread (a change made in
  Codex's TUI since is not seen); for OpenCode and agent frameworks it cannot tell, and the read-back says "I can't
  tell whether shop asks before acting". "Asks" is the session's mode: what your own allow rules let run without a
  prompt still runs, in any mode. Any process that can write a session's record can change the mode Pointe reads
  there, except that a session Pointe started skipping its prompts is never read as asking.
- **A side chat's bottom line is a model's reading of the transcript.** The transcript itself is on the screens.
- **Approval words are a word list.** A side chat message that paraphrases an approval passes it; the target's own
  permission prompt is the control.
- **The voice lock scores more than the yes.** It scores the voiced audio since the last thing it scored, so your cough
  or hum just before a bystander's "yes" can count toward a match. It still fails closed when unsure. (Low, not
  measured; to be closed.)

## The Mac app

The Mac app (`apps/macos/`, [docs/mac-app.md](docs/mac-app.md)) is another client of the daemon on the same Mac. It changes
no rule above and adds no listener.

- **It is the page, to the daemon, and never sends the page's key.** It connects to `127.0.0.1` only. It reads
  `~/.claude-voice/page_key` and `~/.claude-voice/token` (both 0600) into memory at each connect, and puts on every
  request and on the call's socket a proof instead (`X-Pointe-Proof`, `pointe/local_proof.py`): an HMAC keyed by both, over
  the time, a random nonce, the method, the path, the query and the body's SHA-256. The daemon checks it before it
  reads the body and accepts it once, within 120 seconds, and only with the token of its own start, which
  `bin/voice-daemon` writes anew at every start. A proof opens what the page's cookie opens.
- **It checks who listens first.** Before it sends anything, the listener on the port must be the process the daemon's
  pid file names, or its child, as `bin/voice-daemon` checks. A request that cannot connect drops the verified address,
  and the check runs again before anything else is sent; a refused one has the check run again too. The daemon can still stop, and another program take the port, between
  two checks: that program gets proofs, not the key. Each is spent on a replay, good for its one request only, and
  refused by the next daemon start. `lsof` cannot see another user's listener, so the app takes that port as "not
  running" and does not connect.
- **Approve asks who is there.** A click on Approve in the window asks for Touch ID, an Apple Watch or the account
  password (the page on the Mac asks for nothing); Deny never asks. The daemon still takes the click only for the
  request that is pending. A notification's Approve follows the same daemon rule as the phone's.
- **No model key.** The app checks only whether a key is in the Keychain (attributes, never the secret). Adding one
  runs the plugin's own `pointe key` window.
- **The shortcut** is a Carbon hot key: macOS tells the app about that one combination. It has no Accessibility and no
  Input Monitoring permission and sees no other key. While a press is open it reads that one key's up or down state.
- **One entitlement**, the microphone, under the hardened runtime. Not sandboxed: it starts the plugin's
  `voice-daemon ensure` and reads the state folder. It makes no outbound connection and looks for no updates.
- **The plugin's scripts get none of the app's permissions.** Any process of yours can edit the plugin's folder, and
  macOS counts a child as the app that started it, microphone permission included. So the app starts every script
  (`voice-daemon`, `pointe key`, `pointe setup`, `voice-open`) disclaimed (`CommandRunner.swift`): with
  `posix_spawn` and macOS's `responsibility_spawnattrs_setdisclaim`, a libSystem call that is not in Apple's headers,
  so macOS judges the script by its own permissions, not the app's. If the call is missing or refused, the app starts
  nothing and says it can't start its scripts safely on this macOS. The daemon needs no microphone: call audio reaches it over the socket. An app
  for the App Store could not use that call; this one is built from source.
- **Known limits:** code running as you can read the page key the app reads. The browser page still sends the page key
  as its cookie, so a program that holds the port while the daemon is down gets the key from an open page's next
  request.

## Phone access (experimental, off by default)

`bin/voice-remote` adds an HTTPS listener for a phone on a private network. Remote requests need the configured name and a
pairing cookie. The listener is decided by the port that accepted the connection, never by `Host` or forwarded headers.
A request from a web page, HTTP or WebSocket, must carry exactly this listener's origin, `https://<name>:7443`: scheme,
name and port. Cookies ignore ports, so a page on another port of the same name (a dev server, `tailscale serve`) would
otherwise get the pairing cookie and open a call.
Limits: the pairing link is a lasting secret, despite the word "link", so treat it as a password; `pointe pair rotate`,
or Unpair all in Settings → Phone, replaces it. The page it opens keeps a key derived from it in its address (`/voice?k=…`), because "Add to Home Screen"
saves the address and a Home Screen app does not share Safari's cookies: that key reaches the browser's history, synced
tabs and screenshots, and opens the page to anyone who can also reach the listener, until `pointe pair rotate` or Unpair all. `pointe pair off` (and `bin/voice-remote off`) leaves the connector and its tokens in place. And `bin/voice-connector` pulls
`twingate/connector:1`, a moving tag. Call audio over this path is one TCP connection.

### Through a relay (`pointe link`)

A hub with no public address can use a Pointe relay its owner runs (docs/relay.md). The hub dials out to the relay;
devices dial the relay; the relay joins the two TCP streams and never ends the devices' TLS, which runs to a second
listener on the hub's loopback (`door.py`, port 7442): its own certificate, named `pointe` and nothing else, TLS 1.3
only, and 404 for everything but the phone's routes (its own key only: never the browser pairing cookie), the machine
link and the two pairing requests; the machine link names nothing before a key is proven. Codes pin that
certificate on the relay's route, so a relay that ends TLS is refused before a byte is sent (tests/test_door_proof.py).
A phone or machine that pairs through it gets a key that opens nothing until the owner allows it on the hub, after
comparing four words derived from the key's hash on both screens; Allow and Deny answer only on the hub itself, and a
key not allowed in ten minutes is deleted. The relay sees addresses, times and sizes, never content; it can drop
traffic, not read, change, pair or approve. Its admission secret decides who may register a hub, and a hub's channel
belongs to its Ed25519 key. Limits: anyone with the relay's line can use the relay's bandwidth for a hub of their own;
a relay can always deny service, and a hub trusts the client addresses its relay names (on the hub's authenticated
link) for its per-address limits, with one wrong-code allowance shared by every relay client and at most 10 of a
code's wrong guesses counted from the relay, so that a flood through the relay can delay pairing through it and
never cancel a code; behind a network that re-signs TLS the relay's route fails, by design.

### Agents in a cluster (`pointe add fleet`)

A connector pod in a cluster dials out to the hub (docs/fleets.md, `agent_fleet.py`, `connector.py`): it enrols with the
fleet's reusable token (kept on the hub as its SHA-256 only), gets a key of its own (the node's HMAC handshake proves
it), and carries the hub's connections only to the targets its own ConfigMap lists, whatever the hub asks. Its manifest
has no service account token, no root, a read-only root filesystem, no capabilities and nothing listening, and a
NetworkPolicy with no ingress. On the hub each target is a loopback port that answers only the daemon's own process.
Limits: a stolen token can enrol a connector and answer as an agent, and the hub would send it that agent's token (at
most 4 instances, a notice for each, the linked instance enrolled first is used, `pointe fleet rotate`, which
revokes every instance; by default this holds only while the real pod lives, since a replaced pod enrols after the
thief's instance; with `--allow-each-instance` each new instance waits for Allow on the hub and carries no agent
traffic until then, and the owner allows only the instance whose four words on the hub match the ones its pod logs at
enrolment (`pointe/connector.py`), which closes it); the
connector sees agent traffic in the clear inside the cluster; the NetworkPolicy limits ports, not addresses.

### The iPhone app

- **Two kinds of connection.** To a paired computer, pinned to its certificate (below), and to an OpenClaw agent the
  person added with **Connect an agent**. No other code in the app opens one (`tests/test_app_store.py`).
- **An agent on the iPhone** (`AgentLink.swift`, `AgentStore.swift`, `AgentWire.swift`; design:
  [docs/design/agents.md](docs/design/agents.md#on-the-iphone)). The address must be https, with a certificate iOS trusts,
  or plain http on a private network: the daemon's rule, held to it by `tests/fixtures/agent_contract.json`. No redirect
  is followed, so a token goes to the address that was typed and to no other. The app asks for `operator.read` and
  `operator.write` only. The shared token goes out until the agent's owner has approved this iPhone; from then on only
  the token the gateway issued to this device does, and the shared one is sent again only after that one was refused or
  no longer covers those two scopes. A refused device token is never sent again while the app runs. Tokens and the
  device's private key are in the Keychain (`WhenUnlockedThisDeviceOnly`, not synchronizable), and in no description or
  log line. A Keychain that does not answer is asked again: it is never read as "no token", which would send the shared
  one. The request to share for the approval holds no secret, and a request id that is not plain letters, digits and
  dashes is left out of the command in it. A `pointe://agent/…` line, pasted or opened from another app, only fills the
  form, which says when it came from outside; a line with a token, a password or user info in it is refused, and the
  refusal does not repeat it. The token's Paste button clears the clipboard; a token pasted from the menu
  stays there. Anyone with access to the agent can open any conversation on it.
- **Pairing.** `pointe pair tailscale|wifi|host <name>` makes a TLS certificate for that one name, and a QR code with its
  SHA-256 and the phone's own key (`phone_key`, 0600). The app keeps both in the Keychain, and sends that key only there.
- **Only a code scanned or pasted in the app pairs** (`PairingFlow.swift`). The app first shows the Mac's address and
  the first 16 characters of its certificate's SHA-256, and pairs only on the owner's confirm; the page's Settings →
  Phone and the Mac app's show the same 16 beside the code to compare. The confirm pairs only the code it shows: one the
  camera reads under it is ignored. Replacing a pairing names both Macs and needs Face ID or the passcode, and the old
  pairing stays until the new Mac has answered: the code redeemed, or, for a `pointe pair` code, the new key answered
  over the pinned connection. Unpair this phone asks first and needs Face ID or the passcode too, and so does Remove for
  the last machine in the machine list (one of several goes without it), so unpairing or removing every machine and
  then pairing anew (a first pairing asks for neither) does not get around it. A `pointe://` link that
  opens the app from outside (the Camera, another app, a web page) pairs nothing, whatever it holds: any app or page can
  open one, and another app can register the same scheme. It only opens a sheet that says to scan the code inside
  Pointe. The app still registers the scheme for that sheet; without it, an app that claims `pointe://` would be the
  only one iOS could hand a Camera-scanned code to. Two links are read. An agent's line fills the form of Connect an
  agent (above). A machine invite (`pointe://machine?…`,
  [docs/design/people-and-machines.md](docs/design/people-and-machines.md)) on a paired phone opens Settings → Machines →
  Add a machine with the line in it. It changes no pairing and sends nothing: the sheet names the machine's address and
  says the invite came from outside the app, and the Mac is asked to add it only after the owner chooses Add and passes
  Face ID or the passcode (`AddMachineModel`). The UI tests' launch settings that pair or forget a pairing
  (`POINTE_PAIR`, `POINTE_FORGET`) or put a stand-in in place of an agent (`POINTE_STUB_GATEWAY`) are compiled into Debug
  builds only.
- **A code scanned outside the app can still reach another app.** If a person scans the page's code with the Camera and
  another installed app has claimed `pointe://`, iOS may hand that app the link. With the page's code, that app can
  trade the one-time code for a phone key of its own within the 5 minutes; the page then shows "Connected:" with the
  name it chose, and Unpair removes it. With the terminal's code (`pointe pair show`) it gets the lasting key. The page
  and the app say to scan inside Pointe, and `pointe pair show` says not to use the Camera. The Mac does not ask for a
  confirm before a new phone's key works (a known limit).
- **Pairing from the page** (Settings → Phone, `pointe/phone_pairing.py`). The page lists the routes this Mac has (Tailscale, a
  name you set up, the Wi-Fi) and shows a QR code made on the Mac, with no outside service. The QR holds the listener's
  name, its certificate's SHA-256 and a one-time code, not the phone key: single use, 5 minutes, about 40 bits, kept only
  as a hash in memory, with the same bounds on wrong codes as a machine invite (5 at once per address, then a slow refill,
  checked before the code; the invite cancelled after 20 from all addresses together). The app checks the certificate first and only then sends the code to `/voice/phone/pair`,
  which answers the phone key. That route takes no other secret and refuses a request with an `Origin` (a web page).
  The routes that make a code, list routes and unpair answer only the page on this Mac, by its cookie: the phone key,
  the daemon token and a page opened over the TLS listener get 403. The status shows paired phones by name and time
  only; neither the status nor the log carries a code, a link or a key. Choosing another route makes a new certificate
  (the page says so first): every phone and machine paired before must pair again.
- **A copied code** (the Mac app's "Can't scan? Copy the link", a machine's invite line in either app) is marked
  concealed on the Mac (`org.nspasteboard.ConcealedType`, which clipboard managers skip) and cleared when the code ends
  if nothing else was copied since; on the iPhone it stays on that phone (no Universal Clipboard) and expires with the
  code. The page's own Copy button is the browser's and gets neither.
- **A key for each phone.** Each pairing from the page mints that phone its own 256-bit key, returned once;
  `phones.json` (0600) keeps only its SHA-256, with the phone's name and when it paired and was last seen. Every route
  that takes the phone key takes any paired phone's key; each check compares against every stored key in constant time,
  with no early exit. Unpair (two clicks) signs out that phone alone, from its next request, and ends its call if it has
  one up; another phone stays connected. Unpair all signs out every phone. Pairing the same phone again retires its old key.
- **A call that outlives a dropped link** (`pointe/calllink.py`, `pointe/phone.py` protocol 5). The daemon answers a call's hello
  with a token for that call (144 bits from `secrets`). A new socket takes the call over only with that token, on the
  same route (the phone's or the page's) and, for a phone, with the same phone's key, while the call is up or held: 30 s
  after its link dropped without a hang-up. The socket it replaces is closed. The token travels only inside the call's
  own socket (TLS on the phone listener), is compared in constant time, is never logged or put in the status, and ends
  with the call. It gives no access the paired phone did not already have: Unpair and `pointe pair rotate` still end
  the call at once, and a hang-up (close 1000) ends it with no hold. A typed line carries an id of the page's or the
  app's so a resend is taken once; the daemon keeps the last 64 ids in memory only.
- **The shared key from before.** `phone_key` (0600), which `pointe pair` put in its QR code before per-phone keys,
  still works, as one phone named "Paired phone" until the app reports its name (an `X-Pointe-Device` header). So the
  upgrade signs no one out. `pointe pair show` still prints that old link with that key, and mints it again if it was
  unpaired: it works with the daemon stopped, which the page's one-time code cannot. It says to scan it inside the app
  and not with the Camera, and Unpair on the page revokes it like any other phone.
- **Pinning, and App Transport Security off.** The app accepts exactly the certificate it paired with, and nothing else,
  CA-signed or not. iOS's App Transport Security can't be scoped to a name you pick (a Twingate or VPN name), and it
  refuses a self-signed certificate before the app's own check runs, so it is off for this app. The pin is the stronger
  check: ATS trusts any CA-issued certificate for the name, and the pin trusts one certificate.
- **What the phone key opens**, and nothing else (`guards._PHONE_PATHS`):
  - the call (`/voice/phone`), status (`/voice/status`: the sessions, each pending request with its id, the last turns
    of the conversation, the words being heard) and approve (`/voice/approve`);
  - driving the sessions: `/voice/switch`, `/voice/disconnect`, `/voice/hung-up`, `/voice/rename`, `/voice/mode`,
    the sessions in focus (`/voice/focus`: it narrows what is spoken, and approves or sends nothing), a session's
    history (`/voice/history`: the conversation's lines, and the session's own words only with Show on phone on),
    the Sessions manager (`/voice/sessions`: the sessions and those that left, never a watch; `/voice/quiet`: keep a
    session quiet, which never hides a request; `/voice/forget`: forget one that left, Pointe's own names and notes
    only),
    typed words (`/voice/say`, `/voice/correct`, `/voice/polish`), a new session in a folder the Mac allows
    (`/voice/new-session`), adding sessions listed on the Mac (`/voice/add-sessions`), the night shift
    (`/voice/night-shift`), a side chat (`/voice/side-chat`: its panel, a read-back card and Start after Face ID,
    Stop, Pause, Continue and "Tell them"; nothing in it answers a request), the brain dump (`/voice/dump`, `/voice/listen`), the challenge (`/voice/challenge`), drive mode (`/voice/drive`), mute (`/voice/reading`, and `/voice/read` to mark Pointe's lines
    read), skip (`/voice/skip`: it stops the line being said and answers nothing; a request whose read-out was
    skipped is read out again before a yes counts), the held news of session mode (`/voice/held`: told aloud, never approves), alerts (`/voice/attention`) and the conflict alarm
    (`/voice/conflicts`: dismiss, or ask one side: the card's question, sent to that session as a conflict check,
    never as the user's words, and it approves nothing);
  - meetings and notes: `/voice/meeting`, `/voice/meeting/transcript`, `/voice/notes`;
  - settings: `/voice/prefs` (every setting except the voice lock, which has its own route, and the folders new
    sessions may start in, which only the Mac changes; the microphone for the phone's own call or with no call up, never
    away from push to talk while the Mac itself is on the call), the voice lock (`/voice/voiceprint`: enrol, delete,
    level; `/voice/voice-invite`: the invite to enrol, seen or answered, which only hides it), the dictionary
    (`/voice/dictionary`), and briefings (`/voice/briefings`, `/voice/briefings/latest`, `/voice/briefings/schedule`);
  - Show while it says (`/voice/artifact`), once `show.on_phone` is on;
  - machines: `/voice/hub/invite`, `/voice/hub/nodes`, `/voice/hub/revoke`, and `/voice/machines/add` (adds a machine
    somebody invited this person to, from its owner's one-time line: the daemon then connects out to that machine,
    and only to the certificate the line names);
  - the people invited to this machine: `/voice/people`, `/voice/people/invite`, `/voice/people/grant`,
    `/voice/people/remove`, and `/voice/share` (keep a session private, or share it again), and what they may do there
    (`/voice/people/settings`: answer prompts, start sessions, how long the owner is asked first);
  - the approvals record (`/voice/approvals`: who answered which request, read only);
  - the inbox (`/voice/inbox`: which sessions finished a turn since a time, names and times only; and what needs you
    and what is working, as the status already says; read only);
  - its own presence (`/voice/presence`: the app in the foreground, or leaving it; with no call, a Claude Code, Codex
    or OpenCode request waits in Pointe while a screen is live, and its own prompt still answers it; it approves
    nothing);
  - Stop approving on a scoped yes's line (`/voice/scoped-yes/revoke`: it only takes approval away);
  - agents (`/voice/agents`: the list, and adding one, its credential going to the machine's Keychain only;
    `/voice/agents/seen`; `/voice/agents/<name>/replies`, an agent's replies; and `/voice/agents/<name>`, taking one
    out; and `/voice/agents/<name>/profile`, how an agent is spoken with: its name, voice, language, reply length
    and the owner's style note, which is sent to the agent as written and holds no secret). The pattern routes are
    `guards._PHONE_PATTERNS`: one name, one segment;
  - a direct conversation with an agent (`/voice/direct`: Stop, Again, Continue, Back, and Send for words Pointe
    caught as a command. Send sends the Mac's own copy of those words and refuses any other text, so the phone key
    cannot put words of its own in front of an agent through it. It answers no request);
  - voices (`/voice/voices`: whose voice is whose and what the vendor in use can do, and choosing a voice or a
    favourite; `/voice/voices/all`, the vendor's own list of voices; `/voice/voices/preview`, one voice saying the
    sample line, at most 300 letters, kept after the first time). The last two spend the owner's vendor key: a
    leaked phone key could make previews at the owner's cost, a fraction of a cent each, and nothing more. None
    approves anything, and changing the vendor is refused off the machine;
  - a watch a voice on the call proposed with the voice lock off (`/voice/handoffs/codes`, that proposal's one-time
    code; `/voice/handoffs/confirm`, Watch it; `/voice/handoffs/drop`, No). Each answers the phone only for a proposal
    a voice made, which a program with the daemon's token cannot make; a command line's proposal and the list of
    watches stay the screens'. A watch sends nothing to any session: it only tells the owner when one ends.

  Not the model's whole context, the page's own routes (phone pairing, keys, setup), or anything a Claude Code session
  uses.
- **Face ID is a check in the app, not in the daemon.** The app asks for Face ID or the passcode before it approves,
  turns on Show while it says or Approve from notifications, lowers or deletes the voice lock, adds a voiceprint beside
  a stored one, makes a machine invite, adds a machine, or invites or removes a person. The daemon cannot see Face ID and takes the same request from anything that holds the key. So a leaked phone
  key can do all of the above without it (a voiceprint beside a stored one only within a minute of the owner's voice
  matching on the call, which the daemon checks): approve any pending request (status carries its id), turn on
  `show.on_phone` and read what the voice showed, turn on `alerts.watch_approve`, pair a machine of its own, and invite
  a person of its own to this machine, both of which stay after the phone is unpaired. If a phone key may have leaked,
  Unpair it, run `pointe pair rotate` (it signs out every machine of yours and every person too), then check
  Settings → Machines and `pointe people`.
- **Show while it says reads source files.** The page on this Mac always shows the files and test output the voice talks
  about. The phone key, and a page opened over the TLS listener, get nothing (no `showing` in status, 403 from
  `/voice/artifact`) until `show.on_phone` is on (Settings → Show while it says; the app asks for Face ID to turn it
  on, but the daemon takes the setting from any holder of the phone key). Once on, a leaked phone key can read what the
  voice showed: the last ten reports' files, inside each session's
  folder only. Either way the daemon never takes a path from the caller, shows only tools that ran (never a tool still
  waiting for approval), refuses files outside the session's folder after resolving symlinks, hidden files and
  secret-looking names (`.env*`, `*.pem`, `*secret*`, `*key*`, `id_*`, `*credential*`, `*token*`, `auth.json`,
  `htpasswd`, `*.tfstate`, ...), binary files and files over
  512 kB, and masks secret-looking values (known token shapes, private keys, `name = "..."` and unquoted `name: value` for secret-like names, URL
  passwords, and the values of this machine's own key variables) in file lines, diffs, test output and commands.
  Diffs read `HEAD` with `git cat-file`, never `git diff`, so a repository's filters and diff drivers do not run.
  An agent that may only write files can make a `.git` of its own, whose config names a command (a file-system
  monitor, a hooks path, a promisor remote that fetches through `remote.<name>.uploadpack`). Every git Pointe runs on a
  session's folder (this diff, the branch name, the file list for routing) runs none of them: the command line turns
  each off, no protocol is allowed (`GIT_ALLOW_PROTOCOL` empty, which a repository's `protocol.<name>.allow` cannot
  undo), lazy fetch is off (`GIT_NO_LAZY_FETCH`), and no system or global config is read (`childenv.git_argv`,
  `childenv.git_env`; `tests/test_git_runs_nothing.py`).
- **Approve needs Face ID** or the passcode in the app; deny never does. One opt-in exception: with "Approve from notifications"
  on (`alerts.watch_approve`, off by default; the app asks for Face ID to turn it on), a notification's Approve needs an
  unlocked iPhone, or an unlocked Apple Watch on your wrist that iOS mirrors it to, instead. The daemon accepts it (`via: "notification"`) only for a request it can
  read out, bound to that request's id and the action digest the notification was posted with (`pointe/alerts.py`):
  one that names no digest, or another request's, is refused, and a notification for a request with no digest offers
  Deny only.
- **What Face ID protects, and what it does not.** Every Face ID or passcode check in the app (Approve; starting,
  adding or joining sessions; night shift; a machine invite or revoke; lowering the voice lock, deleting a voiceprint
  or adding one beside a stored one; turning on show while it says or approve from notifications; replacing the pairing) runs in the app,
  before it sends an ordinary request with the phone key. It stops a person who holds your unlocked iPhone. It does not
  bind the key: the daemon cannot tell whether Face ID ran. Whoever has the phone key itself (a `pointe pair` code that
  was copied or photographed, an app that redeemed a code scanned outside Pointe, the Keychain of a jailbroken phone)
  can do everything the key opens (`_PHONE_PATHS` in `pointe/guards.py`), approvals included, with no Face ID. Unpair on the
  Mac (Settings → Phone) ends that key at its next request.
- **Notifications** (phone, watch, desktop) show only the read-out form of a request, never its full text or the model's
  description; a request that cannot be read out shows only its tool. Credential-like values follow the same rule as
  the voice (`readout.redact`): never shown, never said.
- **The widget and the Live Activity** (Talk to Pointe, `docs/features/push-to-talk.md`) show the Mac's name, whether it
  answered, how many sessions need you, and the call's state line: never a session's name, a request's text or a word
  said. The widget's copy is in the app group the app shares with its widget extension, written by the app (none on a
  free Personal Team: the widget is then a plain button); the extension holds no key and reaches no Mac. Both show on the
  Lock Screen if placed there.
- **Deleting the app does not unpair.** The pairing is in the iPhone's Keychain, which outlives the app, and the Mac
  still takes its key: a reinstall is paired again without a scan. Unpair on the Mac to end it.
- **Revoke:** Unpair in Settings → Phone, on the page or in the Mac app. Unpair this phone, in the iPhone app, deletes
  only the phone's own key: the Mac still takes its key until you unpair it there. The phone paired from the
  terminal can also be revoked by deleting `~/.claude-voice/phone_key`; it takes effect at the next request. Pairing again with the same name keeps the
  certificate, so a browser that trusts it keeps working.
- **Revoke everything at once** (a lost phone, a QR code, link or invite someone else saw): `pointe pair rotate` makes a
  new certificate and a new browser pairing secret, and signs out every phone (`phones.json`, `phone_key`), every
  browser and every machine of yours (`nodes.json` keeps only the hub's id and the machines this voice was invited to).
  It also removes every person invited to this machine and prints who must be invited again. `pointe pair off` signs
  out the same and stops listening. A running daemon refuses the old keys at their next request, because it reads these files at each check;
  within about five seconds it restarts the listener on what is on disk and closes the calls and links that were up.
  Neither signs out an agent fleet: both say so and print the command for each fleet (`pointe fleet rotate <fleet>`
  after a rotate, `pointe fleet remove <fleet>` after off).
- Tested on a real iPhone over Twingate, and in the simulator against a real host name.
