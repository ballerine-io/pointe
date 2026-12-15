# Are you sure?

A Claude Code session that Pointe starts [skips permission prompts](new-session.md#permissions-for-new-sessions). Before
a few commands that are hard to undo, Pointe still asks you once:

> Are you sure? It rewrites or deletes a branch on the remote. billing wants to run: git push --force-with-lease origin retry-fix. Should it?

Say yes or no on a call, tap the request's card, or use `pointe inbox`, then `pointe approve 1` or `pointe deny 1`.

It checks common cases. It is not a sandbox: a command that the list does not know runs with no question.

## What it asks about

| The command | It … |
|---|---|
| `rm -r` of something outside the project and the temp folders, such as `~` or `../other` | deletes files outside the project |
| `rm -r` of the project's own folder | deletes the whole project |
| `rm -r .git` | deletes the project's Git history |
| `git push` with `--force`, `--force-with-lease`, `--delete`, `--mirror`, `+branch` or `:branch`, and `--prune` together with `--all` | rewrites or deletes a branch on the remote |
| `git reset --hard`, `git clean -f`, `git checkout .` and `git restore .` (not with `--ours` or `--theirs`), and `git checkout` or `git switch` with `--force` | discards work that is not committed |
| `npm publish`, and the same in pnpm, yarn, bun, cargo, uv and poetry; `twine upload`, `gem push` | publishes a package |
| `gh repo delete`, `gh release delete` | deletes it on GitHub |
| `terraform destroy` and `terraform apply -destroy` (or `--destroy`), the same in `tofu`; `kubectl delete` | changes or deletes live infrastructure |
| `sudo`, `doas` | runs as administrator |
| `dd` to a device, `mkfs`, `diskutil erase…` | erases a disk |
| `curl …` or `wget …` piped straight to `sh`, `bash`, `zsh` or `python3`; `bash <(curl …)`, `sh -c "$(curl …)"`, `eval "$(curl …)"`, `source <(curl …)` | runs a script from the internet |

It reads the whole command: a second line, `a && b`, a loop, `bash -c "…"`. A dry run does not ask. Text that only
mentions a command, such as a commit message, does not ask. A command with one of these words that Pointe cannot read
(a quote that never ends) does ask: "It could not be checked by Pointe."

These ordinary commands do not ask: `git push`, `rm -rf node_modules`, `gh pr merge`, `terraform apply`.

## What it does not see

- A script or a Makefile target that runs one of these commands. The same inside `python -c`, or behind an alias.
- A command that another one starts: `xargs`, `find -exec`, `ssh host "…"`, `docker exec`, `uv run --locked …`, `npx`, `watch`.
- A script saved first and run after: `curl -o install.sh …`, then `sh install.sh`.
- A script from the internet in any other shape: `curl x | (bash)`, `python3 -c "$(curl x)"`, `python3 <(curl x)`, or
  piped to another program, such as `node` or `perl`.
- A word of the list that the shell puts together as it runs: `git pu$'\x73'h` (`\x73` is an `s`), or `git pu$@sh`
  (`$@` is empty in an agent's shell).
- `rm -rf "$DIR"`, where only a variable says what goes. (Claude Code itself asks about some of these.)
- Other tools that delete: `aws s3 rm --recursive`, `docker system prune`, `gh api -X DELETE`, SQL of any kind.
- A path that only the shell knows: `rm -rf "$(pwd)"`, or `rm -rf ../x` after `cd -`.
- In a session you started in your home folder, the whole home folder is its project: `rm -rf Documents` does not ask.
- Edits and writes to files.
- A session whose settings turn hooks off (`"disableAllHooks": true`), or an organization's policy that allows only its
  own hooks.
- A session you started yourself, also one that skips prompts. Pointe adds nothing to it.
- A session on another machine, unless the Pointe there started it. That Pointe then asks on that machine.

Codex and OpenCode sessions ask at their own prompts: Pointe never starts one that skips them.

## While it waits

- **Nothing runs without a yes.** The command waits up to 12 hours. After a no, the agent is told that you said no. When
  12 hours pass, it is told that you did not confirm, not to run the command or an equivalent, and to go on with other work.
- **It waits with no screen open too.** The request is in the inbox of each of your screens, and your alerts fire as for
  any request. The terminal shows that Pointe checks a command and may need your yes.
- **If Pointe is not running,** the agent is told that you did not confirm. Ordinary commands run as before. If Pointe
  restarts while you are asked, it asks again. If it does not come back within a minute, the answer is no. If Pointe does
  not answer within 3 seconds, or the hook and the running Pointe are different versions, the answer is no too, and the
  agent is told that you were not asked and why.
- **Esc in the terminal** stops the request, and the card goes. So does a stop you say to Pointe: the command does not run.
- **A yes is for that one command.** "Yes for this session" does not cover it, a notification cannot approve it, and only
  the owner is asked, not the people invited to this machine.
- **Two requests in one session** are asked one after the other.
- **Only a session that skips prompts is asked about.** After you switch it to another mode, that mode decides: a mode that
  asks shows its own prompt, and auto mode can run a command on the list with no question.
- **A session that left Pointe** still skips prompts, and Pointe cannot ask you about it: a command on the list is refused
  there, and the agent is told so. Run it yourself, or join the session to Pointe again.

## Change it

- To approve each action, not only these: [choose Ask before actions](new-session.md#permissions-for-new-sessions), or say
  "new sessions ask first".
- To turn the question off, set `"sessions.risky_confirm": false` in `~/.claude-voice/prefs.json`, then run
  `pointe restart`. Sessions that are already open keep asking until you close them.

## How it works

Pointe writes a private settings file for each session it starts. For one that skips prompts, the file adds a `PreToolUse`
hook on Bash (`bin/voice-risky-hook`). From Claude Code 2.1.314 that hook also runs for a command Claude starts with the
Monitor tool; an older Claude Code runs such a command with no question. The plugin's own hooks do not change, so a
session you start yourself pays nothing.
The hook compares the command with the list on your Mac, with no model and no network. Only a command on the list goes to
the Pointe on this machine, and the hook waits for the answer.

Claude Code lets a command run when a hook fails, so the hook answers no on each failure it can see. It cannot answer when
it does not start at all. Claude Code 2.1.295 and later block the command then (`"onFailure": "block"`); an older one runs
it.

The list is in `pointe/risky.py`. `uv run --locked python bench/risky_bench.py` counts how often it asks about the commands
agents run, and what it misses.
