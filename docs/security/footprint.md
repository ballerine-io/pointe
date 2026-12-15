# Footprint: what Pointe leaves on your computer, and whom it talks to

`pointe footprint` prints three lists for this computer:

1. **Files.** Every file and folder Pointe placed outside its own folder (`~/.claude-voice`), with its size. The same
   list is what `pointe uninstall` removes and what `pointe doctor` shows under "Footprint".
2. **Hooks.** Each Claude Code hook the plugin adds, read from the `hooks/hooks.json` of the copy Claude Code runs: the
   event, the script, when it runs, its timeout, and what it does.
3. **Hosts.** Every host the daemon reached since it started, how often, on which ports, and whether one of them is run
   by Ballerine.

`pointe footprint` runs on the Python macOS ships (standard library only) and changes nothing.

## Files

Found by looking, not by remembering: each line is a path that exists now. Pointe's own folder is listed first, with
the count of call records in its `calls/` (what you and Pointe said in each call, each send and each answer; see
[How it works](../how-it-works.md)). Then:

| Path | Made by | Removed by `pointe uninstall` |
|---|---|---|
| `~/.local/bin/pointe` (only when it carries Pointe's mark; `$POINTE_LINK_DIR/pointe` when that is set) | `bin/link-pointe`: setup, `install.sh`, each start | yes |
| `~/.pointe`: each version (`~/.pointe/<version>`), its Python (`~/.pointe/.venvs/<version>`), and `~/.pointe/.claude-marketplace`, the link to the installed version that Claude Code reads the plugin through (Claude Code copies the plugin into its cache, listed with the plugin below) | `install.sh`, the Mac app | yes, last: it holds the code that runs `pointe uninstall`, and goes after Claude Code removed the plugin it reads through the link. When Pointe did not stop, it is kept (Pointe still runs from its Python) and the list says so: `pointe stop`, then `pointe uninstall` again |
| `~/.claude/plugins/cache/pointe`, `marketplaces/pointe`, `data/pointe-pointe`, and the lines for `pointe@pointe` in `installed_plugins.json`, `known_marketplaces.json`, `settings.json` | Claude Code, when you install the plugin; it keeps older versions in the cache. Looked for in `~/.claude` and in `$CLAUDE_CONFIG_DIR`, the lines even when the folders are gone | `claude plugin uninstall`, then `claude plugin marketplace remove`, once for each of those folders that has any of it (with `CLAUDE_CONFIG_DIR` naming it), then the folders they leave. With no `claude` command found, it says how to do it in Claude Code |
| `~/Applications/Pointe.app` or `/Applications/Pointe.app`, when its bundle ID is Pointe's | `pointe apps mac`, the disk image | yes |
| The Mac app's login items: Keep Pointe running (the launch agent `io.ballerine.pointe.daemon`, inside the app), which the app turns on the first time it finds Pointe installed, and Open at login, off until you turn it on | the Mac app, Settings, This Mac | yes, before the app is deleted, when the app can: an app whose binary holds `--unregister-login-items` is started with it (10 seconds at most) and unregisters both. Released apps (0.12.6 and before) cannot: started with it, they would open their window and could register Keep Pointe running again, so they are never started, and the list says to turn both off in the app, or in System Settings, General, Login Items & Extensions. The same step is listed when the app is already gone but macOS keeps its settings. A launch agent still loaded is booted out in every case. Apple does not document whether macOS drops a deleted app's login items, so `pointe uninstall` also says where to look |
| `~/Library/Preferences/io.ballerine.pointe.mac.plist` | the Mac app's settings | yes, through `defaults delete` |
| `~/Library/{Caches,HTTPStorages,WebKit,Saved Application State,Application Support,Containers,Logs}/io.ballerine.pointe.mac*` | macOS, for the Mac app | yes |
| The Docker container `voice-connector` started, labelled `io.ballerine.pointe=voice-connector` (its name is in `~/.claude-voice/twingate-connector.name`, and the Docker context it was started in beside it, `twingate-connector.context`; Docker starts it again after each restart until it is removed), and the image `twingate/connector:1` | `voice-connector`, for phone access through Twingate | the container yes, before the folder that names it: only in the Docker context it was started in (the list says which; for a connector started before that was saved, the current one, and the list says so), and only a container with that label and that name, looked up again when it is removed. One without the label (started before it was added) is listed as probably Pointe's, with the command to remove it. The image is asked separately (another container may use it). With Docker not answering, it says what to run later |
| `~/.config/opencode/plugins/pointe-voice.ts` | `pointe join opencode --install-command` | yes |
| `~/.config/systemd/user/pointe.service`, its first line Pointe's mark, and the link systemd makes to enable it, `default.target.wants/pointe.service` | `pointe service install` (Linux) | yes, first: `pointe service uninstall` stops it through systemd, disables it and deletes both, and the folders it made when they are empty. A unit without the mark is never touched. Lingering is never changed |
| `~/.config/pointe/keys.env` (the variables it holds are listed, never their values), and its folder when nothing else is in it | `pointe key <vendor> --file` (Linux) | only on its own yes, with the other keys |
| Lines under a mark of Pointe's in `~/.zshrc`, `~/.bashrc` or `~/.bash_profile` (the one file the shell reads) | `pointe alias install`, `pointe setup codex` | those lines only, the file written whole beside it and renamed over it; the file stays |
| An MCP server that runs `pointe mcp` in `~/.claude.json` (user scope, and a project's local scope; also `$CLAUDE_CONFIG_DIR/.claude.json`), `~/.codex/config.toml` (`$CODEX_HOME`), `~/.config/opencode/opencode.json` or `opencode.jsonc` (both of OpenCode's shapes), `~/.cursor/mcp.json`, Claude Desktop's `~/Library/Application Support/Claude/claude_desktop_config.json`. A project's own `.mcp.json`, `.cursor/mcp.json` or `opencode.json` is not looked for | you, or the agent's own `mcp add`, following [harnesses.md](../harnesses.md#any-agent-pointe-mcp). Pointe never writes these files | no: they are the agents' settings. Each is listed with how to remove it (`claude mcp remove`, `codex mcp remove`, or the entry to delete), since without `pointe` the agent's server fails at its start |
| Keychain items `pointe.<vendor>-api-key`; an agent's credential and device key, `pointe.agent.<name>` and `pointe.agent.<name>.device` (a second state folder's: `pointe.<id>.agent.<name>`); `pointe.sink.*`; the Mac app's pairings with other machines, `io.ballerine.pointe.pairing`, one item per machine (its account), each opening a microphone into that machine's sessions | `pointe key`, setup, `pointe agent add`; the Mac app, when it redeems an invite to another machine | only on their own yes, before the state folder goes: its `agents.json` is the only list of the agents. Every item with one of these names is also found by name (`security dump-keychain`, which prints names and never a secret), so one whose list is gone is still found. Another item whose name starts with `pointe.` may be another tool's: listed with the command to remove it, never deleted. macOS may ask for your password to delete the Mac app's pairings, as the app saved them. On Linux the items are in the login keyring, found by the attribute `application=pointe` that Pointe saves with each (an item saved before it is found only by a name Pointe knows: a vendor key, or an agent `agents.json` still names); `secret-tool` has no search that leaves the values out, so the values pass through `pointe footprint`, which keeps only the names and never shows a value |
| Keychain items `<vendor>-api-key`; the models in the Hugging Face cache (Pointe's own, and a text model `config.json` names, chosen with `pointe local --model`), their lock folders under `hub/.locks`, and hf-xet's cache (`xet`, beside `hub`); `~/.cache/pipecat/kokoro-onnx` (the local voice, in Pipecat's own folder); provisioning profiles with Pointe's bundle ID in Xcode's two profile folders; the Docker image `twingate/connector:1` | pre-release builds; `pointe local`, the local voice; Xcode, when `pointe apps` signs an app for your team; `voice-connector` | asked separately: another tool may use them |
| uv: `~/.local/bin/uv`, `uvx`, `~/.local/share/uv`, `~/.cache/uv`, and the lines uv adds to put `~/.local/bin` on the PATH. `bin/install-uv` starts your login shell once, as a new terminal would (its startup files run; stopped after 20 seconds), without Pointe's own PATH, and reads whether a new terminal has `~/.local/bin`; when it does not, it runs `uv tool update-shell`, uv's own command, which adds `export PATH="<home>/.local/bin:$PATH"` to `.zshenv` (under `$ZDOTDIR`; zsh), `.bashrc` and `.bash_profile` (bash), or `fish_add_path` to fish's `config.fish`. uv's installer edits nothing there itself, because the installers run with `~/.local/bin` on their PATH; a uv you installed yourself may have added `~/.local/bin/env` and `env.fish` and a line sourcing one of them (`.profile`, `.bashrc`, `.bash_profile`, `.bash_login`, `.zshrc` or `.zshenv`, fish's `conf.d/uv.env.fish`), listed the same way | `bin/install-uv` (run by `/pointe:setup`, `install.sh` and the Mac app): uv only when it is missing; the PATH line only when a new terminal lacks `~/.local/bin` | never: other tools use uv, and `claude` and others live in `~/.local/bin` too. Listed under "Kept" so you can remove them yourself |

Not listed: a folder Pointe made only to hold one of these (`~/.local/bin`, `~/.config/opencode/plugins`). Those
are shared places other tools use too.

When `~/.claude-voice` is a link (a dotfiles setup), the header says where it points. `pointe uninstall` removes the
link and never deletes the folder it points to: it prints the command for that.

**Elsewhere, and left to you.** `pointe footprint` also names what is not a file here: Codex's shared app-server, if
`pointe setup codex` started it (Codex's process, used by other Codex sessions); on an iPhone, the app and its pairing
(the iPhone keeps it in its Keychain after the app is deleted) and, if you installed it for remote access, the
certificate profile; the app in the iPhone Simulator.

**How the list is kept exact.** `tests/test_footprint.py` runs what Pointe does that writes outside its folder (the
`pointe` command, the `cc` shortcut, the codex alias, the OpenCode command, each Claude Code hook) in a throwaway home,
adds what a download, Claude Code or the Mac app would add, and fails on any new file that `pointe footprint` does
not name. It then runs `pointe uninstall --yes` and fails if a listed file is left. A second test reads every path
under the home folder that the source names (`Path.home()`, `$HOME/...`) and fails on one that is neither in that
list nor marked as only read, with why.

**What that test cannot see.** It runs what Pointe's own code writes, and plants what others write on its behalf.
So it does not catch:

- a library that starts writing somewhere new during a real download (huggingface_hub, hf-xet, Pipecat's Kokoro
  download, mlx). The test plants what they leave today: the model folder, its lock folder, hf-xet's cache, Kokoro's
  folder;
- what the Mac and iPhone apps, Xcode and Docker write beyond what is listed (macOS's folders for the Mac app, found by
  bundle ID; Xcode's provisioning profiles, found by the bundle ID inside them; the connector container and its image);
- a text model chosen with `pointe local --model` and later replaced: no file names it any more, so it is not listed.
  The Hugging Face cache lists every model by name (`huggingface-cli scan-cache`);
- files under Claude Code's or Codex's own folders other than the plugin and its records (transcripts, their caches).

## Hosts

The daemon (on a machine that is a node, the node in its place) records each connection and each datagram its Python
code makes, in `~/.claude-voice/hosts.json` (readable by you only). It starts once its port is bound, so a second
start that cannot bind leaves the running one's record alone; the record is saved every two seconds while it changes,
and at exit. A Python audit hook sees every `socket.connect` and `socket.sendto`, whichever library makes it (an SDK,
aiohttp, websockets, the standard library). Each address keeps every name it was looked up by (from
`socket.getaddrinfo`, wrapped to remember its answers), in lower case and without a final dot, as DNS compares them:
two names for one address are both shown. An address shared by many names (a CDN) keeps its first 16, and any name
of Ballerine's past those. "Running" means the record's pid is Pointe's daemon or node now, not another program that
took the pid after a restart.

Each address is shown as on this computer (loopback), on a tailnet or VPN of yours (Tailscale's and Twingate's
`100.64.0.0/10`, `fd7a:115c:a1e0::/48`), on your own network (a private or link-local address: your phone on the
Wi-Fi) or on the internet. The place comes from the address, not the name: `phone.example.internal` at a tailnet
address is on your tailnet. A name on the internet that [`egress-allowlist.txt`](egress-allowlist.txt) does not
name is marked: either an address you set yourself (an OpenAI-compatible URL) or something to report.

**"The daemon reached 0 hosts run by Ballerine"** is printed only when it is true: no name of any internet address
under `ballerine.com`, `ballerine.io` or `ballerine.ai`, and no internet address reached without a name. An address
alone does not say who runs it, so with one of those the line says it cannot tell, instead. The line is about the
daemon: when Pointe was installed with `install.sh` (a `~/.pointe` folder), the next line says that script was
downloaded from `eng.ballerine.com`, which Ballerine runs. The plugin comes from GitHub, through Claude Code.

**Alert sinks** (Settings, Alerts; [alerts.md](../features/alerts.md)) send a message off this computer through ntfy,
Telegram or a webhook, from inside the daemon, so what they reach is in the record above. `pointe footprint` also says
which hosts each would contact now, each only while it is on: the ntfy server (`ntfy.sh` unless you set your own),
`api.telegram.org`, and the webhook's host. A webhook's URL is a Keychain item (`pointe.sink.webhook-url`), so its
host is not named there: it shows in the record once a message went. Their settings are `sinks.*` keys in
`~/.claude-voice/prefs.json` and what they sent is in `~/.claude-voice/sinks.json`, both removed with the folder;
their secrets (`pointe.sink.*`) are listed and deleted with Pointe's keys.

**What the record cannot see.** Connections made by native code inside a library that does not go through Python's
sockets (hf-xet's Rust downloader for a model), the processes the daemon starts (the local text model's server;
`claude -p`, for a side question; git), the installers (uv, `install.sh`, `pointe update`), `pointe doctor`'s look at
the newest release on github.com (not in the fully local setup, nor with `POINTE_SKIP_RELEASE_CHECK=1`), and the iPhone
and Mac apps. Every host any of them can reach is in
[`egress-allowlist.txt`](egress-allowlist.txt), which `tests/test_supply_chain.py` checks against every URL in the
source.

## What the hooks cost

Without Pointe's plugin no hook runs, so everything below is Pointe's cost, the shell included. Claude Code runs a
command hook with no `args` in "shell form": the command string goes to `sh -c` on macOS and Linux, the event's JSON on
stdin, and it waits for the hook to exit (code.claude.com/docs/en/hooks, "Exec form and shell form"; Pointe's hooks
have no `args`). The stop hook is on `PreToolUse` and `PostToolUse` with no matcher, so every tool call pays it twice.
The other hooks run once per permission prompt or per session start.

**Per tool call: two starts of `sh`, about 15 ms in all (26 ms at the 95th percentile).** The stop hook's command
checks in that shell whether a stop waits at all (`set -- <state>/stop/*; [ -e "$1" ] || exit 0`) and only then runs
`bin/voice-stop-hook`; with none waiting it costs what `sh -c true` costs. A 256 KB `PostToolUse` event (a large file
read) costs the same: the check exits without reading stdin.

Measured in CI on a GitHub macOS runner (3 cores, macOS 26.7, nothing else running; the benchmark's own processes put
the load at 14 by its end), 300 rounds, each round running every row once in turn. `.github/workflows/test.yml` runs it
on each push and writes the table into the run's summary. Milliseconds, from starting `sh -c <command>` to its exit:

| Hook, case | Median | 95th percentile |
|---|---|---|
| `sh -c true`: any command hook | 7.1 | 12.5 |
| `PreToolUse` stop hook, no stop waiting | 7.4 | 13.4 |
| `PostToolUse` stop hook, no stop waiting, 256 KB event | 7.4 | 12.7 |
| **Per tool call, both** | **15.0** | **26.1** |
| `PreToolUse` stop hook, a stop waiting for another session | 25.5 | 46.2 |
| the stop hook's script started on every call, as before the check | 13.3 | 24.8 |
| `voice-permission-hook`, never set up (each permission prompt) | 13.5 | 22.9 |
| `voice-permission-hook`, set up, Pointe stopped | 14.1 | 23.2 |
| `voice-first-run` (each session start), never set up / set up | 13.5 / 13.4 | 23.0 / 23.7 |
| `voice-auto-join` (each session start), never set up / set up | 18.1 / 21.2 | 32.2 / 38.6 |

A session that Pointe starts to skip permission prompts has one more hook, on Bash alone, in that session's own settings
([Are you sure?](../features/risky-confirm.md)). A later run on the same kind of runner, where `sh -c true` took 6.1 ms: an
ordinary command 13.7 ms (23.4 ms at the 95th percentile), and a command on the list, with Pointe stopped, 100.9 ms
(148.0 ms). A command that has one of the list's words starts Python, also when Pointe then lets it run.

With Pointe set up and stopped, the permission hook used to look for Pointe's port with `lsof` (100 to 200 ms on each
prompt). A pid file whose process is gone now ends it first. To measure on your Mac: `python3 tools/hook_cost.py`. It
uses throwaway state folders and never reads `~/.claude-voice`; the numbers move with the machine's load.

**Why the stop hook is on both events.** A stop lands at the next hook. On `PostToolUse` only, a stop said while the
model writes would let one more tool run: an edit or a command the person had just said stop to. On `PreToolUse` only,
a stop said while a tool runs would wait for the model's next pause too. `tools/stop_gap.py` measures that pause from
Claude Code's own transcripts (timestamps only). Over 200 recent sessions, 21,256 tool calls followed by another in
the same turn: a tool ran 0.9 s at the median (12.5 s at the 90th percentile); the model took 4.3 s before the next
tool (14.1 s); 56% of a turn was in tools. On `PreToolUse` only, a stop said at a random moment of a turn would land
5.9 s later on average. One `sh` start per tool call (about 7 ms) buys that; we keep both.

`tests/test_voice_stop.py` runs the hook's own command from `hooks/hooks.json` as Claude Code does and fails if the
script starts with no stop waiting, or if a stop no longer ends the turn. `tests/test_supply_chain.py` allows that
one check before a hook's script and nothing else.
