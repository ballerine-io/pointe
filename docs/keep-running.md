# Keep Pointe running

Your phone reaches Pointe only while Pointe runs. Started by a session (`/pointe:voice`), a terminal (`pointe open`,
`pointe restart`) or the Mac app, it stops when the machine restarts, when you log out, or when it crashes, and nothing
starts it again until somebody sits down at the machine. On an always-on home (a Mac mini, a Linux box: [Lid closed,
and a Mac at home](lid-and-home.md#a-voice-that-stays-up-the-always-on-path)) you want it started again by the system.

| | How | Starts it | Again after it dies | With nobody logged in |
|---|---|---|---|---|
| Linux | `pointe service install` | at boot or login, by systemd | 30 seconds later | with lingering on (below) |
| Mac | the Mac app: Settings, This Mac, **Keep Pointe running** | at login, by launchd | 30 seconds later | no: a Mac runs it in the login session |

`pointe service status` says, on both, whether it is on and running.

This is for a hub, the computer that holds the voice. A node (a computer whose sessions join a hub, `pointe node join`)
is not a service: `pointe service install` refuses there and changes nothing, and `/pointe:voice` or `pointe restart`
starts the node.

## Linux: `pointe service`

```
pointe service install      # a systemd user unit, enabled and started now
pointe service status       # on or off, running, restarts, lingering, where its keys come from
pointe service uninstall    # stops Pointe and removes the unit
```

`install` writes `~/.config/systemd/user/pointe.service` and runs `systemctl --user enable --now pointe.service`. It
needs no `sudo`. The unit runs `~/.local/bin/pointe serve`, the newest installed Pointe, so `pointe update` changes
what it runs without touching the unit. It holds no key, and it carries the `PATH` of the terminal you ran `install`
in, so a session Pointe starts finds `claude`, `codex` and `opencode` there: run `install` again after you install one
of them somewhere new.

**What systemd does with it.**

- `pointe stop` stops Pointe, and it stays stopped (Pointe ends with 0). `pointe open`, `pointe restart` and
  `/pointe:voice` start it through systemd again, so systemd stays its one parent.
- If Pointe dies (a crash, killed, out of memory), systemd starts it again 30 seconds later. The same when the port is
  taken or the Python packages could not be fetched at boot (no network yet).
- With no key, or a setting it cannot run, it stays stopped until you fix that: a retry every 30 seconds would not help.
- The Claude Code sessions Pointe started in tmux are not stopped when Pointe is (`KillMode=process`): they live
  through a restart of Pointe.

**Lingering: after you log out, and at boot with nobody logged in.** Without it, systemd runs your user's services
only while you are logged in (a desktop or an SSH login). To keep Pointe running when you log out, and to start it at
boot before anybody logs in, turn lingering on for your account:

```
loginctl enable-linger "$USER"
```

Where your account may not (over SSH, on some distributions), an administrator runs `sudo loginctl enable-linger
<you>`. It applies to every user service of yours, which is why `pointe service install` does not turn it on: it says
whether it is on, and the command. `pointe service uninstall` leaves it as it is; `loginctl disable-linger "$USER"`
turns it off.

**Where it does not work.** A container or WSL with no systemd, and a shell from `su` or `sudo` (it has no
`XDG_RUNTIME_DIR`): `install` says so and writes nothing. Log in as the user directly, or run `pointe serve` under your
own supervisor; it exits 0 when stopped on purpose and non-zero when it died, as `Restart=on-failure` expects.

Only the default state folder and port run as the service, as on a Mac: a Pointe started with `CLAUDE_VOICE_STATE` or
`CLAUDE_VOICE_DAEMON_PORT` of its own is refused by `install` and never handed to systemd.

## Keys on a box nobody logs in to

The login keyring ([Linux, Keys](linux.md#keys)) is unlocked when you log in at the desktop. After a reboot with
lingering on, nobody has logged in, the keyring stays locked, and the service cannot read a key there. For that box,
save the key in Pointe's **key file**:

```
pointe key gemini --file
```

It asks in the terminal with hidden typing, checks the key with one tiny call, and saves it in
`~/.config/pointe/keys.env`. The key never goes on a command line or into the output. It is for a machine with no
usable keyring only: where the login keyring stores and reads back (Pointe tries a throwaway item and clears it), it
refuses and says "This machine has a keyring: run `pointe key <vendor>` to store it there." A session bus with a
locked or absent keyring still allows it.

- **Readable only by you.** The file is written `0600` in a `0700` folder, beside it and then renamed over it, so it is
  never half written or readable by others. Pointe reads it only when it is a plain file (not a link), yours, and
  nobody else can read or change it or its folder; otherwise it uses no key from it, and `pointe service status` and
  Pointe's log say why (`chmod 600`).
- **The format** is systemd's environment file: `GOOGLE_API_KEY=...`, one per line, `#` for a comment. Only the key
  variables are read: `GOOGLE_API_KEY` (or `GEMINI_API_KEY`), `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `SONIOX_API_KEY`,
  `ELEVENLABS_API_KEY`, `CARTESIA_API_KEY`, `DEEPGRAM_API_KEY`. You may write it yourself; keep it `0600`.
- **The order.** A key in the environment wins, then the key file, then the login keyring (only when a session bus is
  there to ask). The key file is Linux only: a Mac keeps keys in the Keychain.
- **Pointe holds the keys in its memory.** They are never put in its environment, so no program it starts (a session,
  git, a hook) inherits one.
- **What it protects against.** Other accounts on the machine, and a backup or sync tool that skips files only you can
  read. Not a program running as you: that one could read the login keyring too ([SECURITY.md](../SECURITY.md)). A key
  on disk is the cost of a box that starts with nobody there; on a desktop you log in to, the keyring is the better
  place.

`pointe uninstall` deletes the key file only on its own yes, as it does with keys in the keyring.

## Mac: the Mac app's Keep Pointe running

On a Mac the Mac app registers a launch agent: Settings, This Mac, **Keep Pointe running** (on by default). launchd
runs Pointe at login and again 30 seconds after it dies. How it works: [Keep Pointe running (the Mac's launch
agent)](design/mac-login-item.md). `pointe service status` reads launchd's view of it (running, its pid, how often it
started, its last exit). `pointe service install` and `uninstall` do not change it; they say where the switch is.

## What `pointe service` adds, and what removes it

| Added | By | Removed by |
|---|---|---|
| `~/.config/systemd/user/pointe.service`, and the link systemd makes in `default.target.wants/` | `pointe service install` | `pointe service uninstall`, or `pointe uninstall`. Empty folders it made go with it |
| `~/.config/pointe/keys.env` | `pointe key <vendor> --file` | `pointe uninstall`, on its own yes |
| Lingering | you, with `loginctl` | you: Pointe never changes it |

`pointe footprint` lists both files ([Footprint](security/footprint.md)).

## Checked, and not checked

On every push, CI's `linux-hub` job installs this commit as a hub on Ubuntu 24.04 and runs it under the runner's own
user systemd, with lingering on: `pointe service install`, `status`, Pointe answering with a key read from the key file
and none in its environment, killed and started again by systemd, `pointe stop` leaving it stopped, `pointe restart`
going through systemd, the user's systemd restarted (as at a log out and in) and Pointe back, then `pointe service
uninstall` leaving no unit and nothing running (`.github/workflows/test.yml`). The unit's text, the key file's rules,
the status words and the hand-off from `pointe open` to systemd are unit tests (`tests/test_service.py`,
`tests/test_keyfile.py`, `tests/test_keep_running.py`).

**Not checked yet:** a real reboot of a real Linux machine with lingering on, followed by a call from a phone; a desktop
distribution other than Ubuntu; and the Mac's launch agent on a real Mac (its checklist is in the
[design](design/mac-login-item.md#checked-only-on-a-real-mac)).
