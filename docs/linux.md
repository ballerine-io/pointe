# A Linux hub

Pointe can run on a Linux machine as a **hub**: the machine that holds the voice. Its page, your phone and your other
machines connect to it. Or a Linux machine can be a **node** of another hub, Mac or Linux, and only its sessions join
that hub's voice ([Machines](multi-machine.md)).

**What is tested on Linux.** On every push, CI installs the release as a hub on Ubuntu 24.04 (`.github/workflows/test.yml`).
`linux-hub` checks that its health, status and page answer, and that a key saved in a real login keyring (gnome-keyring)
is read back by a hub started with no key in its environment; with no key anywhere, the same hub starts without a voice,
says Add a voice, answers its status and inbox, and refuses only a call.
`linux-hub-e2e` (`tests/e2e/linux_hub/driver.py`) runs the hub with stand-ins for the speech, model and voice vendors
and drives it through its page in headless Chrome: a call from the page, a Linux node paired with `pointe node join`
and the invite the page shows, two Claude Code sessions that join (one through the node), typed sends to both, a
finished turn said and shown, permission prompts answered by a tap and by "yes for this session", drive mode by voice
(cards with no buttons, a spoken yes only for what is safe on the road), "keep shop quiet" shown on the page, a
stand-in agent in a direct conversation, and a quick-settings change. Each step is checked on the page, in the status
and in the hub's log. In the `page` job a stand-in phone pairs with the code the page makes and approves a request
(`tests/test_integration_join.py`). The offline tests cover Claude Code starts in tmux with a fake `tmux`, and a Linux
node runs alone in Docker (`tests/e2e/linux_node`). Nightly, and on a push that changes the install path,
`clean-install` runs the standalone install as a first-time user on an Ubuntu runner and in a bare Debian 12 container
(no procps, no Python, no browser), with no key: `pointe setup`, `pointe start` with no Claude Code, `pointe open` with
no browser to open, the page in headless Chrome with no error, `pointe doctor`, `pointe stop` and `pointe uninstall`
(`tests/e2e/clean_install.py`).
**Not tested on Linux:** a real vendor (your speech heard, a
model's answer, a voice), a Claude Code session that Pointe starts in a real tmux, pairing over the local network or
Twingate, and a real phone. The vendors' code is the same as on a Mac.

## Install

You need `curl`, and for the parts below `tmux` and `secret-tool`:

```
sudo apt install curl tmux libsecret-tools
curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh
```

The installer asks **1. hub** or **2. node**. Choose hub. (`bash install.sh --hub` or `--node` answers it.) Nothing
needs `sudo` past the packages above, and nothing starts at login until you ask for it (`pointe service install`,
below). Then:

```
pointe setup
```

It asks one question, asks for your key, and starts Pointe.

## Keys

The hub needs a model key, the same as on a Mac ([Which keys](install.md#which-keys)). On Linux the key lives in your
**login keyring**, through the freedesktop Secret Service (libsecret's `secret-tool`), the Linux equivalent of the
Keychain:

```
pointe key gemini
```

It asks in the terminal with hidden typing, checks the key with one tiny call, and saves it in your login keyring. The
key goes to `secret-tool` on its standard input, never on a command line, and never into a file. Pointe reads it from
the keyring each time it starts. `pointe uninstall` removes it.

The login keyring is open while you are logged in to the desktop (GNOME, KDE and others run a Secret Service). Over SSH
it works while you are also logged in at the desktop. A locked keyring cannot be read, and Pointe does not wait for it.
`secret-tool` answers a locked keyring and a missing key the same way (no key, exit 1), so on Linux a locked keyring
usually shows as no key: Pointe says **Add a voice**, not "can't read its key" as on a Mac. Only an unlock prompt left
unanswered past the read's time limit shows as "can't read its key". Unlock the keyring and start a call (or
`pointe restart`) before you save the key again.

**With no keyring** (a server with no desktop, a hub that starts at boot with nobody logged in), keep the key in
Pointe's key file, readable only by you:

```
pointe key gemini --file
```

It asks the same way and saves it in `~/.config/pointe/keys.env` (`0600`); Pointe refuses the file if anybody else can
read or change it. Where a working keyring is there, `--file` refuses and points to `pointe key <vendor>`. [Keep Pointe running](keep-running.md#keys-on-a-box-nobody-logs-in-to) has its rules. Or give the
key in the environment of the one command that starts Pointe, from your own secret store:

```
GOOGLE_API_KEY="$(<command that prints it>)" pointe restart
```

The environment wins over the key file, and the key file over the keyring. Do not put a key in `~/.bashrc`, in another
file of your own, or in an `export` that every program inherits. The variables are `GOOGLE_API_KEY`,
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `SONIOX_API_KEY` and `ELEVENLABS_API_KEY`. Pointe passes none of them to the
programs it starts.

## Where you talk

The hub needs no microphone of its own. You talk from one of these:

- **The hub's own desktop:** `pointe open` opens the page in the browser. Use Chrome or Chromium. With no browser to
  open (a server), it starts Pointe and says the page's address, with the key read from its file, not printed.
- **Your phone:** the Pointe iPhone app, or the phone's browser. First make the hub reachable (below).
- **Another computer's browser:** after the hub is reachable, `pointe pair link` on the hub prints an address and a
  QR. Open it once in that browser. It holds a secret: send it only to yourself.

## Reach it from other devices

Pick one route ([Connect your phone](phone.md) has the details, the same on Linux):

| Route | On the hub | Notes |
|---|---|---|
| Tailscale | `pointe pair tailscale` | Tailscale on the hub and the phone, same account |
| Same network | `pointe pair wifi` | Listens on the hub's private address on its default route (wired or Wi-Fi). Pair again if it changes |
| Twingate | `pointe pair host <alias>` | See below |

Or on the hub's page: **Settings → Phone → Connect your phone**. It lists the routes it finds and shows the QR.

**Twingate.** A Twingate connector must reach the hub's listener (port 7443). Two ways:

- **Connector on the hub, sharing its network** (simplest). Copy the connector's `docker run` command from the Twingate
  console, then run Pointe's `bin/voice-connector`. It reads the command from the clipboard (`wl-paste`, `xclip` or
  `xsel`), or lets you paste it when there is no clipboard, and starts the container with `--network host`. Give the
  resource the address `127.0.0.1`, port TCP 7443, and an alias such as `pointe.example.internal`. Then
  `pointe pair host pointe.example.internal`.
- **Connector in Docker's default bridge network** (the console's own command). It reaches the hub at the bridge's
  address, usually `172.17.0.1`, not `127.0.0.1`. Run `pointe pair host pointe.example.internal --listen docker`, and
  give the resource the address `172.17.0.1`, port TCP 7443. `--listen` also takes the address itself, and more
  than one (repeat it, or a comma list); it refuses an address that is not this machine's. `pointe pair host` and
  `pointe doctor` say so when they find such a connector. The listener then also answers other containers on that bridge; pairing still guards it.

## Your sessions

**Claude Code.** `install.sh` adds Pointe's plugin to Claude Code when Claude Code is on the machine
(`--no-claude-plugin` skips it), from the installed folder: the plugin is the version installed, and `pointe update`
updates both. Run `/pointe:voice` in each session. If Claude Code came after Pointe, or you skipped it, add it the
same way:

```
~/.pointe/.claude-marketplace/bin/pointe-claude-plugin add
```

Do not add the GitHub marketplace on top: it has the same name, `pointe`, and a plugin from it updates through Claude
Code, not with `pointe update`. The plugin also reads permission prompts out loud and takes a spoken yes. Without the plugin, use **Add sessions** on
the page, or say "connect to all open Claude Code sessions": Pointe joins the Claude Code sessions that are open, and their permission prompts
stay in their terminals.

**An older plugin.** A Pointe plugin from an older marketplace (for example `pointe@ballerine`, a 0.1 release) next to a
newer Pointe breaks `/pointe:voice`. `pointe doctor` and `install.sh` name it and print the commands to remove it. In
short:

```
claude plugin uninstall pointe@ballerine
~/.pointe/.claude-marketplace/bin/pointe-claude-plugin add
```

Then restart your Claude Code sessions.

**OpenCode and Codex:** `pointe join opencode` or `pointe join codex` in the session's folder.

**New sessions from the voice.** "Start a session in shop" opens Claude Code in a **tmux** window on the hub, in the
tmux session `pointe`. See it with `tmux attach -t pointe`; each started session has its own window. tmux, not a
desktop terminal, because Pointe runs in the background, often with no screen (over SSH), and a tmux window stays when
a terminal closes. Without tmux, Pointe says so: start `claude` yourself and run `/pointe:voice` in it. A new Claude
Code session skips permission prompts by default ([New session](features/new-session.md)).

**Session names.** A session that joins with `/pointe:voice` is named after its folder, with the git branch when it
has one: a session in `~/alon-pointe` with no branch is `alon-pointe`. Rename it by voice ("rename it to shop").

## Other machines, and other people

Each Pointe is **one person's voice**. A Linux machine can also be the machine other people are invited to: each of
them reaches its sessions from their own voice, on their own machine. These shapes are supported:

| Shape | How | Limits |
|---|---|---|
| Your other machines' sessions in your call | `pointe hub invite` on the machine with your voice, `pointe node join '<line>'` on the other machine | Such a machine serves one voice. Its prompts are approved from that voice |
| Colleagues on one Linux machine | `pointe people invite <name>` on the machine, `pointe machine add '<line>'` on the colleague's own machine | Below. A person who may send can answer a prompt after its owner had 20 seconds |
| Several phones | Each pairs with its own key: Settings → Phone, again for each | One call at a time |
| Several browsers | `pointe pair link`, opened once in each | They share one pairing secret; `pointe pair rotate` signs all out |
| Taking turns | A second phone or browser that calls while a call is up is refused ("a call is already up") | Not at the same time |

**A phone or a browser paired with a voice acts as its owner.** It hears every session's reports, can send to any
session and can approve its prompts. Pair only your own devices that way. For another person, use an invite: they get
their own key and their name on what they send and on what they approve; the session's owner is asked first.

### The office case: one Linux machine, several people

Avi runs his agents on a Linux machine, `avi-box`, under one account. It is his voice. Dana and Omer each have their
own Pointe, on their own Mac or Linux machine, with their own model keys.

**Before you invite anybody.** A person you invite can make the agents on `avi-box` run commands as the account Pointe
runs as, and a session Pointe starts skips permission prompts by default. Pointe does not separate people on one
account. Invite only people you would give a shell on that account
([SECURITY.md](../SECURITY.md#people-on-a-machine)).

1. **Avi installs Pointe on `avi-box` as a hub** ([Install](#install)), gives it his key and joins his sessions.
2. **Avi makes `avi-box` reachable on the private network**, with one route from
   [Reach it from other devices](#reach-it-from-other-devices): `pointe pair tailscale`, `pointe pair wifi` or
   `pointe pair host <alias>`. A person's voice connects to the same listener a phone does.
3. **What must be open:** TCP port 7443 on `avi-box`, reachable from each colleague's machine over the private
   network (Tailscale, Twingate or the LAN). It stays open while people are linked: each person's voice keeps one
   connection to it. Do not put it on the public internet.
4. **Avi invites Dana:**

   ```
   pointe people invite dana
   ```

   It prints one line that starts with `pointe://machine?`, valid once, for ten minutes, and waits. `--watch` invites
   her to watch only. Avi sends Dana the line. Whoever uses the line first becomes "dana" on this machine, so send it
   only to her.
5. **Dana adds the machine, on her own machine:**

   ```
   pointe machine add 'pointe://machine?v=1&host=…&port=7443&fp=…&code=K7PQ-2MXD&name=avi-box'
   ```

   Her voice checks the certificate of `avi-box` against the line, trades the code for her own key, and connects. The
   command says whose machine it is, what she can do there, and which services her voice sends its transcripts to.
   On `avi-box`, Avi's terminal prints who paired, from which address, with which key fingerprint.
6. **Dana talks from her own call.** The sessions on `avi-box` are in her conversation with Avi's name on them. A
   session there that works on somebody else's request refuses hers; "send it anyway" pushes it through.
7. **Avi keeps control on `avi-box`:**

   ```
   pointe people                      # who is invited, what each may do, who is linked
   pointe people grant dana watch     # or: send
   pointe share billing --private     # keep a session to himself; --shared shares it again
   pointe people remove dana          # delete her key and close her link
   ```

Permission prompts on `avi-box` go to the session's owner first, and after 20 seconds to everyone who may send. Avi
turns that off with `pointe people approvals off`. The whole guide, with the
screens, what each person hears and the limits: [Machines and people](multi-machine.md#a-shared-machine).

## Limits on Linux

- **Local models.** `pointe local` and "Voice stays local" need an Apple-silicon Mac. On Linux, local roles can be set
  by hand ([Local](features/local.md)); not measured.
- **The page and the CLI say "Mac"** in many places. On a Linux hub they mean this machine. The lines about the link
  to the hub say "computer" there: in the iPhone app ("Can't find your computer", **Computer asleep**) and on the
  page ("Computer not reachable", "Pointe on this computer is not running").
- **No Mac app, and the iPhone app is built on a Mac.** The phone's browser needs nothing built.
- **Idle time** (whether you are at the keyboard) is read on macOS only. Power works on Linux: during a call from
  another device, on AC power, the hub holds off sleep with `systemd-inhibit` where it is installed
  ([Lid closed, and a Mac at home](lid-and-home.md#what-pointe-keeps-awake)).
- **Keeping it running is a step.** `pointe service install` makes it a systemd user service: started at login (at
  boot too, with lingering on) and again after a crash ([Keep Pointe running](keep-running.md)). Without it, `pointe
  open` or `/pointe:voice` starts the hub when needed, and nothing starts it after a reboot.
- **No reopening a recent session.** Add sessions on a Linux hub joins sessions that are open; it does not offer to
  reopen one from this week, as a Mac does. Run `claude --resume` in the session's folder yourself:
  with Join every Claude Code session on (the default), it joins by itself.
