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

Found by looking, not by remembering: each line is a path that exists now. Pointe's own folder is listed first. Then:

| Path | Made by | Removed by `pointe uninstall` |
|---|---|---|
| `~/.local/bin/pointe` (only when it carries Pointe's mark) | `bin/link-pointe`: setup, `install.sh`, each start | yes |
| `~/.pointe/<version>` | `install.sh`, the Mac app | yes |
| `~/.claude/plugins/cache/pointe`, `marketplaces/pointe`, `data/pointe-pointe`, and the lines for `pointe@pointe` in `installed_plugins.json`, `known_marketplaces.json`, `settings.json` | Claude Code, when you install the plugin; it keeps older versions in the cache | `claude plugin uninstall`, then `claude plugin marketplace remove`, then the folders they leave. With no `claude` command found, it says how to do it in Claude Code |
| `~/Applications/Pointe.app`, or `/Applications/Pointe.app` when its bundle ID is Pointe's | `pointe apps mac`, the disk image | yes |
| `~/Library/Preferences/io.ballerine.pointe.mac.plist` | the Mac app's settings | yes, through `defaults delete` |
| `~/Library/{Caches,HTTPStorages,WebKit,Saved Application State,Application Support,Containers,Logs}/io.ballerine.pointe.mac*` | macOS, for the Mac app | yes |
| `~/.config/opencode/plugins/pointe-voice.ts` | `pointe join opencode --install-command` | yes |
| A block in `~/.zshrc`, `~/.bashrc` or `~/.bash_profile` | `pointe alias install`, `pointe setup codex` | the block only; the file stays |
| `~/.cache/pipecat/kokoro-onnx` | the local voice's download (Pipecat's folder) | yes |
| Keychain items `pointe.<vendor>-api-key` | `pointe key`, setup | only on their own yes |
| Keychain items `<vendor>-api-key`, models in the Hugging Face cache | pre-release builds; `pointe local` | asked separately: another tool may use them |
| uv: `~/.local/bin/uv`, `uvx`, `env`, the line its installer adds to a shell startup file, `~/.local/share/uv`, `~/.cache/uv` | `bin/install-uv`, only when uv is missing | never: other tools use uv. Listed so you can remove it yourself |

Not listed: a folder Pointe made only to hold one of these (`~/.local/bin`, `~/.config/opencode/plugins`). Those
are shared places other tools use too.

**How the list is kept exact.** `tests/test_footprint.py` runs what Pointe does that writes outside its folder (the
`pointe` command, the `cc` shortcut, the codex alias, the OpenCode command, each Claude Code hook) in a throwaway home,
adds what a download, Claude Code or the Mac app would add, and fails on any new file that `pointe footprint` does
not name. It then runs `pointe uninstall --yes` and fails if a listed file is left. A second test reads every path
under the home folder that the source names (`Path.home()`, `$HOME/...`) and fails on one that is neither in that
list nor marked as only read, with why.

## Hosts

The daemon records each connection and each datagram its Python code makes, from its start, in
`~/.claude-voice/hosts.json` (readable by you only). A Python audit hook sees every `socket.connect` and
`socket.sendto`, whichever library makes it (an SDK, aiohttp, websockets, the standard library). The name each
address was looked up by comes from `socket.getaddrinfo`, wrapped to remember its answers. A start replaces the last
run's record.

Each host is shown as on this computer (loopback), on your own network (a private, link-local or Tailscale address:
your phone, another machine of yours) or on the internet. A host on the internet that
[`egress-allowlist.txt`](egress-allowlist.txt) does not name is marked: either an address you set yourself (an
OpenAI-compatible URL) or something to report.

**"0 hosts run by Ballerine"** is printed only when it is true: no host name under `ballerine.com`, `ballerine.io`
or `ballerine.ai`, and no internet address reached by number without a name. An address alone does not say who runs
it, so with one of those the line says it cannot tell, instead.

**What the record cannot see.** Connections made by native code inside a library that does not go through Python's
sockets (hf-xet's Rust downloader for a model), the processes the daemon starts (the local text model's server), the
installers (uv, `install.sh`, `pointe update`) and the iPhone and Mac apps. Every host any of them can reach is in
[`egress-allowlist.txt`](egress-allowlist.txt), which `tests/test_supply_chain.py` checks against every URL in the
source.
