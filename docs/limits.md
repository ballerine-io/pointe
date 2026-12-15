# Limits

What does not work yet, and what was not measured. Each feature page lists its own limits too.

- **Beta.** Pointe works and is used every day; expect rough edges, and please
  [report them](https://github.com/ballerine-io/pointe/issues).
- **The phone reaches your computer only over a network you set up**: the same Wi-Fi, Tailscale, Twingate or a
  Cloudflare tunnel ([Connect your phone](phone.md)). Ballerine hosts no relay or server, so away from home you need
  Tailscale (or your own VPN). You can run [your own relay](relay.md), which is experimental: not yet tested on real
  networks. A sleeping computer is out of reach too: a Mac with its lid closed sleeps
  ([Lid closed, and a Mac at home](lid-and-home.md)).
- **Outside a call, some requests wait only at their own prompt.** With no call up, a request of Claude Code in a
  terminal, a plain Codex command, or an OpenCode request that is not an edit or a shell command waits in the inbox
  while one of your screens is live. A Claude Code in an IDE or the desktop app, a Codex file change or a Codex command
  that grants more than it runs (the network, extra folders, input to a running command), an OpenCode edit or shell
  command, an older Codex or OpenCode, and a session on another machine wait at their own prompt until you call
  ([Hold without a call](features/inbox.md#hold-without-a-call)). Codex and OpenCode holds were read in their source,
  not yet checked live.
- **You bring the model keys.** A Claude subscription cannot run Pointe's own models, so it needs an API key billed per
  use, or a 32 GB Mac for fully local mode: [Which keys](install.md#which-keys).
- **Claude Code cannot be interrupted from outside.** "Stop" ends a Claude Code turn at its next tool step, and a
  command that is already running finishes first. Codex and OpenCode stop at once: [Harnesses](harnesses.md).
- **macOS, or Linux as a hub.** A Linux hub was tested in Ubuntu containers: the install, keys in the login keyring,
  the page, a session, a call's microphone audio reaching the hub, pairing and a node. A whole spoken call with a vendor,
  a real phone and Twingate were not tested on Linux: [Linux](linux.md). Windows is not supported.
- **One voice per person, and no isolation on a shared machine.** Each Pointe is one person's voice, with one call at a
  time; a phone or a browser paired with it acts as its owner. Several people can use one machine: its owner invites
  each, and each talks from their own voice on their own Mac or Linux machine. A person invited to a machine can make
  its agents run commands as that machine's account, and Pointe does not separate people on one account. A person who
  may send can answer a session's permission prompt once its owner had 20 seconds, and can start a session there; the
  owner can turn either off (`pointe people approvals off`, `pointe people starts off`). How many machines or people
  work well together is not measured ([Machines and people](multi-machine.md#limits)).
- **The Mac app** is `Pointe.dmg`, signed with Developer ID and notarized, the image and the app in it
  ([how](mac-app.md#getting-it)). Its
  first-launch install ran for real into an empty home folder, through the same installer code, but has not yet been
  followed on a fresh Mac account; its screens were checked in a preview. Its
  call, typed words, its microphone's audio reaching Pointe, a request and a brain dump were run against a real daemon
  on one MacBook Pro; AirPods, device changes, the Touch ID sheet and a spoken sentence heard through it in this
  version were not.
- **The iPhone app is on the [App Store](https://apps.apple.com/app/id6838678047)** (beta builds on [TestFlight](https://testflight.apple.com/join/gkRJccpc)). The App
  Store build can be older than the Mac's version. If the app says Update the Pointe app, use the TestFlight build. You can also build it from source
  (`pointe apps ios`, [how](iphone-app.md#getting-the-app)); with a free Apple Account such a build opens for 7 days. It was tested on a real iPhone over Twingate, and in the simulator. Without it, the
  page works in a phone browser. Talk to Pointe (the Control, the Action button, the widget) ran in the simulator against
  a stand-in Mac, Control Center and the Home Screen widget included; the Action button and a real microphone are still
  to be tried on a phone. With a free Apple Account the widget is a plain button, with no Mac status (no App Groups).
- **Mostly synthetic evidence.** The benchmarks, the voice lock thresholds and the whisper numbers use synthetic
  voices. Against a plain LLM-router baseline Pointe is not ahead on every measure:
  [the benchmarks](benchmarks/README.md) say where it loses. Recorded people are used for two things only: a one-word yes or no after a read-out (Speech Commands) and
  pauses and ends of turn in meetings (AMI). Use the voice lock at Approvals, and treat whisper recognition as limited.
- **Real hardware.** Drive mode has not been measured on car hands-free audio. Phone alerts depend on the app being alive
  (there is no push server). Conflict alarms have no live run with real OpenCode or Codex sessions.
- **A request without a short form is read word for word.** Most requests can be approved by voice, and a yes counts
  only after the read-out has ended (`pointe/guards.py`, `spoken_request`). Known programs in plain pipelines have
  a short form (`pointe/readout.py`); anything else, a compound shell command or an MCP tool call, is read word for
  word, which can take tens of seconds. A command or tool call that holds a credential-like value is never read out: it
  waits for a tap on the page, the phone or the terminal. A file write or edit is approved by its path, whatever it
  writes: look at its card first. A tap is also what approves a request whose card cannot show everything a yes grants: a Codex file
  change, an OpenCode edit or shell command.
- **"Yes for this session" approves a command again, not its effect.** The exact same request is approved again without
  asking until the session or the call ends; the same command can do something else the second time. Exact matches
  only, this Mac's own sessions only (another machine's session, or a person's, is asked each time). Turn it off in
  Settings → Permissions ([Approvals record](features/approvals-record.md#yes-for-this-session)).
- **Echo.** On laptop speakers, only Soniox ears have the echo guard; with other ears, use headphones. Known echo cases
  that are not solved are listed in [docs/how-it-works.md](how-it-works.md#echo).
- **Vendor-hosted cloud sessions are out of reach.** Claude Code on the web and Codex Cloud have no public interface to
  read them or answer their approvals, so Pointe cannot join them. A cloud VM you run works, as a node. See
  [docs/cloud-sessions.md](cloud-sessions.md).
- **Code running as you is trusted.** It can read Pointe's token and act as you. See [SECURITY.md](../SECURITY.md#known-limits).
