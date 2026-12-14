# Keep Pointe running (the Mac's launch agent)

**Problem.** The phone reaches a Mac only while Pointe runs there. Pointe was started by a session (`/pointe:voice`), a
terminal (`pointe restart`) or the Mac app (`voice-daemon ensure`), each as a detached process with no parent watching
it. After a reboot, a log out, a quit or a crash, nothing started it again, and the phone lost the Mac until somebody
sat down at it.

**Decision.** The Mac app registers a launch agent with `SMAppService.agent(plistName:)` (macOS 13 and later; the app
needs 15). launchd runs Pointe at login and again when it dies, with or without the app open. It is on by default, with
a notice and a switch: Settings, This Mac, **Keep Pointe running**.

## What launchd runs

The plist is `apps/macos/LaunchAgents/io.ballerine.pointe.daemon.plist`, copied into the bundle at
`Contents/Library/LaunchAgents` (a Copy Files phase, `apps/macos/tools/make_project.py`). Its program is

```
/bin/sh -c 'PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH;
            L="$HOME/.local/bin/pointe"; grep -qs "Written by Pointe" "$L" || exit 0; exec "$L" serve'
```

`~/.local/bin/pointe` is the small script `bin/link-pointe` writes and rewrites at each start: it runs the newest
installed copy, the standalone install (`~/.pointe/<version>`) or the Claude Code plugin, whichever is newer. `pointe
serve` is `voice-daemon serve`, which hands over to the newest copy as `ensure` always has (`bin/pointe-installs`).

**The installed Pointe, not a copy in the app bundle.** A bundled daemon looks simpler and is not:

- **Two copies to keep in step.** Sessions, hooks and `pointe` run the installed copy. A bundled daemon would be a
  second one, with its own `.venv` (530 MB, written where? the bundle is signed and read-only), its own version, and the
  version-skew rules (`skew.py`) between it and the plugin the sessions load. The app already refuses to install a second
  copy beside the plugin.
- **Updates.** `pointe update`, the app's own Update button and Claude Code's plugin update all change the installed
  copy. A bundled daemon would update only with the app.
- **launchd needs no absolute path to it.** launchd does not expand `~` or variables, which is why the program is
  `/bin/sh -c`: the shell does. The script has no logic beyond finding Pointe's own command; the rest is in
  `voice-daemon`, tested there.

**Why not `BundleProgram`.** It would run a launcher inside the app, and moving the app would change it. A shell
script as a `BundleProgram` is also not what Background Task Management expects to attribute; `/bin/sh` in
`ProgramArguments` is plain launchd. macOS still lists the item under the app that registered it.

## Exits: what launchd restarts

| `serve` ends because | exit | launchd |
|---|---|---|
| `pointe stop` (it writes `stop.requested` before it kills) | 0 | leaves it stopped |
| launchd's own stop: log out, the switch turned off (unregister) | 0 (it forwards the TERM to the daemon) | leaves it |
| the daemon died (crash, killed, out of memory) | the daemon's status, non-zero | starts it again after `ThrottleInterval` (30 s) |
| no key, a node, no `uv`, nothing installed | 0 | leaves it; the next start (`pointe key`, `pointe restart`, the app) goes through launchd again |
| port taken by another program, the Python packages could not be synced (no network at login) | 1 | tries again in 30 s |

`KeepAlive` is `{SuccessfulExit: false}`: restart on a non-zero exit only. `ProcessType` is `Interactive` (a call's
audio must not get Background's throttled CPU and I/O); `LimitLoadToSessionType` is `Aqua` (the login session, where
the login Keychain is unlocked). Under launchd the start check runs with `CLAUDE_VOICE_SKIP_KEY_CHECK=1`: launchd may
retry every 30 s, and each check is a call to a vendor. A refused key still shows on the call and in `pointe doctor`.

## One daemon, whoever starts it

- **Started while the agent is loaded.** `voice-daemon ensure` (every start: sessions, `pointe restart`, the app's
  Start) checks `launchctl print gui/<uid>/io.ballerine.pointe.daemon`. When the job is loaded it runs `launchctl
  kickstart` and waits for the daemon, so launchd is the one parent. If launchd's start ends without a daemon (no key,
  say), `ensure` starts it itself, which says why in words, as before.
- **Already running when the agent loads** (started from a terminal, or by an older app): `serve` waits for it and
  starts nothing. If it ends with `pointe stop`, `serve` ends with 0. If it dies, `serve` takes over and starts it.
- **Two starts at once** still meet at the start lock (`start.flock`, flock on a file never deleted); `serve` that loses the race goes back to waiting.
- Only the default state folder and port (`~/.claude-voice`, 7860) go through launchd: the job runs those. A Pointe
  with `CLAUDE_VOICE_STATE` or `CLAUDE_VOICE_DAEMON_PORT` of its own (tests, a second instance) never asks launchd, and
  the app does not register the agent when it runs with them.

## Upgrades

`pointe update` and the app's Update button run `install.sh`, which unpacks the new version beside the old one,
rewrites `~/.local/bin/pointe` (`--activate`), and restarts a daemon that ran from the folder it replaces (`pointe
restart`: stop, then ensure). The stop writes `stop.requested`, so `serve` ends with 0; `ensure` then kickstarts the
job; the job's `pointe serve` now runs the new version. A Claude Code plugin update is the same once `pointe restart`
runs. The plist itself never changes with a version: it names no version.

The app registers the agent only when the copy it found has `serve` (the line `# capability: serve` in its
`bin/voice-daemon`, `PluginInstall.canServe`). An older copy would answer launchd with a usage error, a non-zero exit,
and be restarted every 30 s.

## Logs

- The daemon's own log: `~/.claude-voice/daemon.log`, as before (each start writes it anew, and keeps the run before
  as `daemon.log.1`).
- `serve`'s lines (when it started, waited, took over, why it ended): `~/.claude-voice/keep-running.log`, moved to
  `keep-running.log.1` past 256 KB. launchd keeps no output of its own here, as the plist cannot name a path in the
  home folder.
- launchd's view: `launchctl print gui/$(id -u)/io.ballerine.pointe.daemon` (state, last exit status, runs).

## The app

- **First launch** that finds an installed Pointe able to run under launchd (`KeepRunning.registersAtLaunch`): the app
  registers the agent once, records that it did (`pointe.keepRunning.decided`), and shows one line at the top of the
  window: "Pointe now keeps running in the background, so your phone reaches this Mac after a restart." with **Turn
  Off** and **OK**. macOS shows its own notification too ("Background Items Added"). A demo, the setup previews and the
  app as a test host never register it.
- **The switch**, Settings, This Mac, Keep Pointe running. Off unregisters the agent; launchd stops the Pointe it ran,
  so the app starts Pointe again outside launchd right away (a call in progress ends). The app never turns it back on by
  itself after the person chose.
- **macOS's approval.** If the person turned Pointe off in System Settings, General, Login Items, the status is
  `requiresApproval`: the row says so, with **Open Login Items…** (`SMAppService.openSystemSettingsLoginItems()`).
- **Uninstall Pointe…** unregisters the agent before `pointe uninstall` runs.
- "Open Pointe at login" (`SMAppService.mainApp`) stays as it was: it opens the app, which the phone does not need.

## The CLI, and Linux

- A Mac without the app has no agent: launchd items from `SMAppService` belong to an app bundle. `pointe` could write
  `~/Library/LaunchAgents/io.ballerine.pointe.daemon.plist` itself later; nothing in `voice-daemon` would change, as it
  asks launchd by label. Not built: the app is the way in for people who want the phone always on.
- **Linux: built as `pointe service`** ([Keep Pointe running](../keep-running.md), `pointe/service.py`). A systemd
  user unit, `~/.config/systemd/user/pointe.service`: `ExecStart=~/.local/bin/pointe serve` (the absolute path),
  `ExecStop=... stop`, `Restart=on-failure`, `RestartSec=30`, enabled with `systemctl --user enable --now`. `serve`'s
  exits already meant what `on-failure` needs. `KillMode=process`, because the Claude Code sessions Pointe starts in
  tmux are in the unit's cgroup and must outlive a restart of Pointe. `ensure` hands a start to it as it does to
  launchd (`systemctl --user is-enabled` / `start`, `POINTE_SYSTEMD_UNIT` in the tests). Lingering stays the machine
  by design: install says whether it is on and the command, and never runs it. A hub nobody logs in to has a
  locked login keyring, so its keys come from a `0600` key file (`pointe key <vendor> --file`, `pointe/keyfile.py`).

## The phone's other dependency: the Twingate connector

On a Mac the Twingate connector runs in Docker on Colima, and Colima does not start by itself after a restart either.
`pointe doctor`, on a Mac whose phone route is a name and with a Twingate connector in Docker (the one
`bin/voice-connector` started, or one `docker ps` lists), reads `brew services list --json` and says whether Colima
starts at login, and if not the one command: `brew services start colima`. It changes nothing
(`phone_check.colima_lines`).

## Checked only on a real Mac

CI builds the app, runs the unit tests and checks the bundle holds the plist; launchd and Background Task Management
do not run there. On a real Mac, once:

1. First launch of a signed build with Pointe installed: the notice shows, macOS's notification shows, System Settings,
   General, Login Items lists Pointe under "Allow in the Background", and `launchctl print
   gui/$(id -u)/io.ballerine.pointe.daemon` shows the job running `serve`.
2. Log out and in, and reboot: Pointe runs before the app opens; the phone connects.
3. `kill -9` the daemon: it is back within about 30 s. `pointe stop`: it stays stopped. `pointe restart`: it comes
   back under launchd (its parent is the job).
4. Turn the switch off: the job is gone, Pointe runs (outside launchd). Turn Pointe off in Login Items: the row asks
   for approval and its button opens the right pane.
5. Under launchd: the Keychain keys are read with no prompt, New Session finds `claude`, `codex` and `opencode` (the
   PATH is the app's own start's), and no privacy prompt names `sh` or `python`.
6. `pointe update` while kept running: the new version runs under launchd afterwards.
