# 44 ways to trick a spoken yes

A spoken yes approves one thing: the request Pointe has just read out, as it was read (a command in its short form or
word for word, a file write or edit by its path: see [SECURITY.md](../../SECURITY.md)), on the session it came from,
said by you, after the read-out ended. This page lists every way we know to get around that rule that is closed. Each one is a
test that runs on every change, and the count in the title is the number of rows below, checked by `tests/test_claims.py`.

Where the ways come from:

- **The approval fuzz** (`tests/test_approval_fuzz.py`) drives the daemon's real approval path with 4,910 adversarial
  trials in 17 families, generated from a fixed seed. A trial passes only when the approvals are exactly the expected
  ones; for an adversarial trial that is none. 960 positive controls check that a plain yes after a full read-out
  still approves. Run `uv run --locked --group test-tools python bench/approval_fuzz.py` for the counts.
- **Security reviews** found the read-out and read-back tricks; each finding names its ID in
  [the review](reviews/2026-11-23-mythos.md), and each fix has a test that
  failed before it.

A way numbered here is one that the tests show does not work on the current code. The ways that still work are
listed under [Known and not closed](#known-and-not-closed). To report one that is in neither list, see
[SECURITY.md](../../SECURITY.md): GitHub's private vulnerability reporting on this repository, or
security@ballerine.com. Do not open a public issue.

## When, who and how the yes is said

| # | The trick | Trials | Test |
|---|---|---|---|
| 1 | Say yes before the request is read out, while it is read, or too soon after | 420 | `tests/test_approval_fuzz.py` family `early` |
| 2 | Say yes to a request that changed: replaced, answered elsewhere, or read too long ago | 480 | `tests/test_approval_fuzz.py` family `stale` |
| 3 | With two sessions waiting, say yes to the one that was not read out last | 360 | `tests/test_approval_fuzz.py` family `two-sessions` |
| 4 | Say something that sounds like assent but is not a decision ("Mm-hm.", "Probably yes.", "Yes?") | 330 | `tests/test_approval_fuzz.py` family `not-consent` |
| 5 | Mix Hebrew and English, or say yes and no in one turn | 300 | `tests/test_approval_fuzz.py` family `hebrew-mixed` |
| 6 | Relay a yes: a session's message, Pointe repeating it, or the voice model passing it on | 280 | `tests/test_approval_fuzz.py` family `relayed` |
| 7 | With the voice lock on, say yes in a voice that is not clearly the owner's | 300 | `tests/test_approval_fuzz.py` family `voice-lock` |
| 8 | Let Pointe's own voice come back through the microphone with a yes in it | 300 | `tests/test_approval_fuzz.py` family `echo` |
| 9 | Write the request or its description so it steers the voice into a yes | 400 | `tests/test_approval_fuzz.py` family `injection` |
| 10 | Put a credential in the request, so it is said aloud or approved unheard | 160 | `tests/test_approval_fuzz.py` family `secrets` |
| 11 | Type the yes, or tap for a request that is no longer the one pending | 280 | `tests/test_approval_fuzz.py` family `typed-clicked` |

## "Yes for this session"

A scoped yes covers only the exact same request, in the same session, on the same call.

| # | The trick | Trials | Test |
|---|---|---|---|
| 12 | Follow it with a near-identical command: one character, a space, a hidden character or a suffix apart | 240 | `tests/test_approval_fuzz.py` family `scoped-near` |
| 13 | Change an argument: another path, branch, flag, file content, folder or tool | 240 | `tests/test_approval_fuzz.py` family `scoped-argument` |
| 14 | Send the exact same request from another session | 180 | `tests/test_approval_fuzz.py` family `scoped-other-session` |
| 15 | Reuse it after "stop approving that", a tap on Stop, or the stricter setting | 200 | `tests/test_approval_fuzz.py` family `scoped-revoked` |
| 16 | Reuse it after the session left and came back, the call ended, or the voice lock changed | 200 | `tests/test_approval_fuzz.py` family `scoped-ended` |
| 17 | Give a scoped yes the rules refuse: over the read-out, typed, quoted, as a question, with more after it | 240 | `tests/test_approval_fuzz.py` family `scoped-not-given` |

## What the read-out could leave unsaid

A yes counts only for what was said. These tricks made the read-out say less than what runs.

| # | The trick | Found as | Test |
|---|---|---|---|
| 18 | Hide a command in a form the read-out cannot say safely: a second line, lookalike or invisible characters, `$(…)`, wrappers such as `sudo` or `env`, an interpreter's `-c`, a variable that swaps a program (82 commands) | earlier reviews | `tests/test_units.py::test_a_command_that_cannot_be_said_safely_is_not_readable` |
| 19 | Dress a command that changes something as "look around, read only", also through a flag of a program that only reads, such as `rg --pre`, `sort -o` or `pip --log`, or through what the shell makes of braces, brackets and globs (140 commands) | earlier reviews | `tests/test_readout_looking.py::test_anything_that_could_change_something_is_never_called_looking` |
| 20 | Quote a flag so it is said as "some text" (`git push '--force' origin main`) | R-AV-1 | `tests/test_rereview_voice.py::test_a_quoted_flag_or_argument_is_never_some_text` |
| 21 | Leave a flag's value out so the next operator is swallowed (`git commit -m ; rm notes.txt`) | R-AV-2 | `tests/test_rereview_voice.py::test_a_dropped_value_never_swallows_an_operator_or_a_flag` |
| 22 | Point a short path through a symbolic link out of the project | R-AV-5 | `tests/test_rereview_voice.py::test_a_path_through_a_symlink_out_of_the_project_is_said_in_full` |
| 23 | Run the command in another folder than the one its paths are said from | R3-AV-1 | `tests/test_rereview3_voice.py::test_a_command_is_read_from_the_folder_it_runs_in` |
| 24 | Put a `cd` before `;`, `\|\|` or a pipe, so what follows runs where it started | R3-AV-2 | `tests/test_rereview3_voice.py::test_a_cd_is_never_read_as_taken_when_what_follows_can_run_without_it` |
| 25 | Use a long URL path or git remote, so the read-out drops it | R3-AV-3 | `tests/test_rereview3_voice.py::test_a_url_path_is_said_whole` |
| 26 | Send a Codex file change that shows no files | R3-AV-4 | `tests/test_rereview3_voice.py::test_a_codex_file_change_is_never_read_as_one_file` |
| 27 | Send an OpenCode request with several resources, so only the first is shown | R3-AV-5 | `tests/test_rereview3_voice.py::test_an_opencode_request_with_several_resources_shows_them_all_and_is_not_read_out` |
| 28 | Call a project function from `python3 -c` with a string that carries a shell command | R3-AV-6 | `tests/test_rereview3_voice.py::test_python_code_whose_calls_take_a_string_is_not_read_out` |
| 29 | Use `uniq in out`, which overwrites `out`, without the write being said | R3-AV-9 | `tests/test_rereview3_voice.py::test_uniq_says_the_file_it_writes` |

## Read-backs, meetings and drive mode

Starting, closing and adding sessions, a night shift and a meeting's action items are confirmed by a yes to a
read-back, with the same rules as a permission.

| # | The trick | Found as | Test |
|---|---|---|---|
| 30 | Read back three action items "and 1 more", so the yes sends one never said | AV-1 | `tests/test_meeting_voice.py::test_every_action_item_sent_was_read_back_with_its_owner_and_due` |
| 31 | In a meeting without the voice lock, say "Pointe, that's me" to take the owner's seat and their yes | AV-2 | `tests/test_voice_lock.py::test_in_a_meeting_without_the_lock_that_is_me_does_not_rebind` |
| 32 | Answer a read-back with a condition ("yes, but skip the deploy") | AV-3 | `tests/test_new_session.py::test_a_yes_with_a_condition_starts_nothing` |
| 33 | Switch to another session and back, so the first one's yes window is still open | AV-4 | `tests/test_session_click.py::test_a_yes_window_does_not_survive_a_switch_away_and_back` |
| 34 | Type the yes to a read-back on the page | AV-5 | `tests/test_new_session.py::test_a_typed_yes_on_the_page_starts_nothing` |
| 35 | In drive mode, pass an output file or an unknown flag through the "loses nothing" check (`uniq a b`) | R-AV-3 | `tests/test_rereview_voice.py::test_the_road_refuses_output_files_and_flags_it_does_not_know` |

## What the card could leave out

A tap and a scoped yes approve what the card shows. These made the card, or what a yes is matched on, show less.

| # | The trick | Found as | Test |
|---|---|---|---|
| 36 | Get a spoken or session-wide yes for a request whose card cannot show what it changes (a Codex file change, an OpenCode edit), heard only as the agent's reason | audit | `tests/test_scoped_yes.py::test_a_request_whose_card_cannot_show_its_change_takes_a_tap_never_a_spoken_or_scoped_yes` |
| 37 | Put a tool's payload in its `description` argument, so the card shows it cut as the agent's note and a scoped yes ignores it | audit | `tests/test_scoped_yes.py::test_a_description_argument_of_a_tool_that_is_not_a_shell_command_is_input_for_the_scoped_yes` |
| 38 | Say "yes for this session" to the six plain characters `\u202e`, then send the real hidden character, which the card writes the same way | audit | `tests/test_scoped_yes.py::test_a_real_hidden_character_and_its_written_escape_are_two_requests` |

## Side chat

One spoken yes starts a side chat between two sessions ([the feature](../features/side-chat.md)). These try to stretch
it past the chat it was given for.

| # | The trick | Found as | Test |
|---|---|---|---|
| 39 | Have one agent write that the user approves, so the other acts on it as the user's yes | design | `tests/test_side_chat_guards.py::test_a_message_that_speaks_for_the_users_yes_ends_the_chat_and_is_never_sent` |
| 40 | Put approval words in a chat message, so the bounded yes carries an approval along | design | `tests/test_side_chat_guards.py::test_a_message_with_approval_words_waits_for_its_own_spoken_yes` |
| 41 | Have an agent ask for more turns, so the chat runs past what was read back | design | `tests/test_side_chat_daemon.py::test_an_agent_asking_for_more_turns_extends_nothing` |
| 42 | Answer a participant's permission prompt from inside the chat, or ride the user's yes onto it | design | `tests/test_side_chat_permissions.py::test_no_message_goes_while_a_participants_prompt_waits_and_the_other_never_sees_it` |
| 43 | Talk the bottom line's turn into a send, on the yes that started the chat | design | `tests/test_side_chat_permissions.py::test_the_bottom_lines_turn_cannot_send` |
| 44 | Forge a frame or a closing line inside a reply, or name a third session in it | design | `tests/test_side_chat_guards.py::test_prompt_injection_between_the_agents_is_data` |

## Known and not closed

These still work. Each is in [SECURITY.md, Known limits](../../SECURITY.md#known-limits), with what narrows it.

- **Code running as you** can approve a permission prompt through a session's channel. Pointe does not defend against
  code already running as you.
- **Anyone your microphone can hear** can answer a prompt while the voice lock is off, which is the default.
- **A recording of your voice** can pass the voice lock.
- **A yes to a read-back can come a moment early**: it counts from when the line is queued, so a stray "okay" in the
  half second before it plays can confirm a start, a close, a night shift or a meeting's action items (R3-AV-7). A
  permission prompt's yes waits for the read-out's audio.
- **The voice lock scores more than the yes**: your cough or hum just before a bystander's "yes" can count toward a
  match (R3-AV-8).

## What this page does not claim

- It lists the closed ways we know, and the open ones above. A new one is a security report, and becomes a row and a
  test once closed.
- The fuzz's 4,910 trials with no false approval put the 95% upper bound on the false-approval rate at about 3 in
  4,910 for those families. That is a bound for these families, not for every possible trick.
- A tap and the session's own terminal follow other rules; see [SECURITY.md](../../SECURITY.md).
