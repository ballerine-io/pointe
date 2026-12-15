<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-on-dark.svg">
    <img src="docs/brand/logo.svg" width="112" height="112" alt="The Pointe mark: one orange point and rings of dots around it">
  </picture>
</p>

# Pointe

<p align="center">
  <a href="https://eng.ballerine.com/pointe/"><b>Website</b></a> ·
  <a href="https://eng.ballerine.com/pointe/#install"><b>Download for Mac</b></a> ·
  <a href="https://apps.apple.com/app/id6838678047"><b>iPhone app (App Store)</b></a> ·
  <a href="https://eng.ballerine.com/pointe/docs/"><b>Docs</b></a> ·
  <a href="https://join.slack.com/t/ballerine-oss/shared_invite/zt-4i21px44h-8NJ_ILwisOX~WoRY5xHhVg"><b>Slack</b></a>
</p>

**Know which agent needs you. Answer from anywhere.** <!-- fact: F51 F69 -->

Pointe is one inbox and one voice for your Claude Code, Codex and OpenCode sessions. It shows which ones wait for your
answer, and which finished or failed, on your Mac, your iPhone and the command line. You approve or deny with a tap. The
inbox needs no model key and no microphone. No account, no server of ours, no telemetry: run `pointe footprint` to check.
<!-- fact: F2 F51 F57 F83 F99 F100 F56 F79 F52 -->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/pointe/img/inbox-desktop-dark.jpg">
    <img src="site/pointe/img/inbox-desktop-light.jpg" width="760" alt="Pointe's page with no call up. Needs you: billing, a Claude Code session, asks to run git push --force-with-lease origin retry-fix, with Deny and Approve. Working: docs. Done: shop, a Codex session, finished">
  </picture>
  <br><sub>The real inbox, with sample sessions.</sub> <!-- fact: F51 -->
</p>

A request waits in the inbox while Pointe is open on a screen. Otherwise it waits in its own terminal, and
[some always do](docs/features/inbox.md#hold-without-a-call). The iPhone app reaches your computer on your own network or
VPN. <!-- fact: F101 F84 F69 -->

Beta. [Where Pointe loses, measured](docs/benchmarks/README.md). <!-- fact: F85 F86 -->

## Install

**You need:** a Mac on macOS 15 or newer (a Linux machine can hold the call instead: [how](docs/linux.md)); Claude
Code 2.1.224 or newer, Codex 0.160 or newer, or OpenCode v2; Google Chrome (the only browser the page is tested in);
for the voice, headphones (only one of the speech vendors has an echo guard) and one model key. A free Google key is
enough to start.
<!-- fact: F64 F5 F2 F65 F90 F91 -->

**With Claude Code** (macOS): paste this into a terminal, then open a new Claude Code session, run `/pointe:setup` and
choose "Inbox only". Add a voice later with `pointe setup --voice`.
<!-- fact: F11 -->

```
claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe
```

- **Mac app.** [Pointe.dmg](https://github.com/ballerine-io/pointe/releases/latest/download/Pointe.dmg): drag it to
  Applications and open it. It installs the rest and adds Pointe to Claude Code. <!-- fact: F53 -->
- **iPhone.** [Pointe on the App Store](https://apps.apple.com/app/id6838678047), then `/pointe:setup phone` on your
  computer. You can also build it from source with `pointe apps ios`. <!-- fact: F62 F82 -->
- **Codex or OpenCode, no Claude Code:** the [standalone install](docs/install.md#the-standalone-install), then
  `pointe join codex` or `pointe join opencode` in the session's folder. <!-- fact: F63 -->
- **Linux (as a hub, tested in containers):** [docs/linux.md](docs/linux.md). <!-- fact: F5 -->
- **Let Claude Code do it:** paste [this prompt](docs/install.md#or-let-claude-do-the-install-too) into Claude Code,
  and it does the install, asking before each step. <!-- fact: F61 -->

## One voice for all your coding agents

Press Connect and talk. Ask what each session did, send work to one by its name, and answer what it asks. On a call,
Pointe reads a request aloud before a yes counts: in short for commands it knows, word for word for the rest. The exact
command is on screen. <!-- fact: F83 F60 F97 F99 -->

```
You:     What's billing doing?
Pointe:  It finished the retry fix. Tests pass. It wants to know if it should open the PR.
You:     Yes. And tell docs to update the changelog.
Pointe:  billing wants to run: pytest test retry.py. Should it?
You:     Yes.
```

A yes counts only right after that read-out. Said earlier, said to another session's request, or said by Pointe's own
voice through the speaker, it approves nothing. Laptop speakers need Soniox ears, the only ones with the echo guard;
with any other speech vendor, use headphones. <!-- fact: F60 F87 F88 F89 F90 -->

The first word comes a median of 1.9 s after you stop speaking, measured on 0.8.5 with synthetic speech:
[benchmarks](docs/benchmarks/README.md). <!-- fact: F86 -->

## What a spoken yes can do

- **One default to know.** A new Claude Code session that Pointe starts for you skips permission prompts, so it keeps
  moving. On this computer, Pointe still asks you once before a short list of commands that are hard to undo, such as a
  force-push or deleting outside the project. It checks common commands; it is not a sandbox, and it cannot see inside a
  script. Want the session to ask about everything? Settings, Permissions for new sessions. Sessions
  you join keep their own prompts. <!-- fact: F34 F68 F92 F98 -->
- **44 ways to trick a spoken yes, each closed one a test.** [The list](docs/security/bypasses.md). The approval code is
  also fuzzed: 4,910 adversarial trials from a fixed seed, none approved. The ways that still work are
  [on the same page](docs/security/bypasses.md#known-and-not-closed). <!-- fact: F55 F66 -->
- **What needs you waits in one place.** With no call up, the inbox on the page, in the Mac menu bar and in
  `pointe inbox` lists it. Not every request can be held there yet: [which ones](docs/features/inbox.md#hold-without-a-call).
  <!-- fact: F51 F57 F84 -->
- **One command shows what Pointe touched.** `pointe footprint` lists every file and hook it placed outside its folder
  and every host the daemon reached; `pointe uninstall` removes that list. <!-- fact: F52 F67 -->

**What it does not defend against.** Pointe decides in code what a yes may do, and it does not defend against code
that already runs as you: such code could approve a prompt. <!-- fact: F58 -->

## Four limits

- **The phone reaches your computer only over a network you set up**: the same Wi-Fi, Tailscale, Twingate or a
  Cloudflare tunnel. Ballerine hosts no relay or server, so away from home you need Tailscale (or your own VPN). You
  can run [your own relay](docs/relay.md), which is experimental: not yet tested on real networks. A sleeping computer is out
  of reach. <!-- fact: F69 F81 -->
- **macOS, or Linux as a hub.** The Linux hub is tested in Ubuntu containers with stand-in vendors; a real spoken call
  there was not tested. No Windows, and no Android app. <!-- fact: F5 F70 F93 -->
- **You bring the model keys.** A Claude subscription cannot run Pointe's own models. Start on a free Google key (small
  quota, and Google may review what you send on the free tier), pay about $1 for a busy hour of talk
  ([how that is counted](docs/benchmarks.md#cost-arithmetic)), or run fully local on a 32 GB Apple-silicon Mac, where
  replies take 6 to 12 s. <!-- fact: F71 F72 F94 F95 F96 -->
- **Outside a call, some requests wait only at their own prompt.** A Claude Code in an IDE or the desktop app, a Codex
  file change, an OpenCode edit or shell command, and a session on another machine wait there until you call.
  <!-- fact: F73 F84 -->

Everything else: [docs/limits.md](docs/limits.md). Similar tools, and where each is ahead:
[docs/comparison.md](docs/comparison.md). <!-- fact: F78 -->

Built with Claude Code, and the security reviews run in Claude Code too ([how](CONTRIBUTING.md#how-pointe-is-built)).
<!-- fact: F76 F77 -->

<!-- first screen ends -->

## What it does

- **One call over every session you joined.** Say a session's name to talk to it. The others stay quiet except for
  "finished" and "needs approval".
- **Approvals by voice, decided by code.** A yes counts only right after Pointe read the request out, from what will
  run: in short for commands it knows, a file edit by its path, other commands word for word. The page and the apps
  show the exact request. A command that holds what looks like a secret is never read out: it takes a tap, and so do a
  Codex file change and an OpenCode edit or shell command. A no from any voice denies.
- **Side questions.** "By the way, why did billing drop the queue idea?" is answered from a read-only copy of the
  session, so the session is not interrupted.
- **Three harnesses in one call.** Claude Code, Codex CLI and OpenCode v2, and
  [sessions on your other machines, and on a machine somebody shares with you](docs/multi-machine.md) (experimental:
  not yet tested on real networks).
- **Start or join sessions by voice.** "Start a Codex session in shop", "connect to the session about the pentest".
  Pointe reads back what it found and waits for your yes.
- **Three clients.** A browser page (Chrome), a Mac menu bar app and an iPhone app, each with a live transcript and Approve and
  Deny on the exact request.
- **Your models.** Choose the vendor for each role with your own keys, or run `pointe local`: every model on your Mac,
  no keys, nothing sent out.

Night shift, briefings, push to talk, voice lock and the rest: [all features](docs/features/README.md).

## Other agents in the same call

Pointe talks to agents built on agent frameworks, such as OpenClaw and Hermes Agent, in the same call as your coding
sessions. "Ask openclaw to check my calendar for Friday" is one request; "talk to hermes" is a conversation. The agent
keeps its own memory, tools and approval rules. Connect one in Settings, Agents ([agents](docs/agents.md)).

## How it works

- One daemon on your Mac (Python, on [Pipecat](https://github.com/pipecat-ai/pipecat)) listens on `127.0.0.1` (and on
  port 7443 for your phone, only after you pair one). The page, the Mac app and the iPhone app each hold one WebSocket to it.
- A call is speech to text, a model that answers you and routes your requests, then text to speech. Each is a vendor
  you chose, or a local model.
- One adapter per session reads its transcript, types your requests into it and holds its permission prompts. In Claude
  Code this is the `PermissionRequest` hook.
- A second model checks each send against what you said. Approvals are decided in code, with tests, not in a prompt.

More: [docs/architecture.md](docs/architecture.md) and [docs/how-it-works.md](docs/how-it-works.md).

## Privacy and security

Pointe runs on your own computer. It has no server of ours, no account and no telemetry. Your keys stay in the macOS
Keychain (the login keyring on Linux). Your speech and your sessions' text go only to the model vendors you chose,
under your keys; with `pointe local` they go nowhere. The [security reviews](docs/security/reviews/README.md) are
published with each finding's status. What leaves the machine, row by row:
[SECURITY.md](SECURITY.md#what-leaves-your-machine); what Pointe does not defend against:
[Known limits](SECURITY.md#known-limits).

## Support

[Docs](docs/README.md) · [Slack](https://join.slack.com/t/ballerine-oss/shared_invite/zt-4i21px44h-8NJ_ILwisOX~WoRY5xHhVg) ·
[Q&A](https://github.com/ballerine-io/pointe/discussions/categories/q-a) ·
[Issues](https://github.com/ballerine-io/pointe/issues) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) ·
[Changelog](CHANGELOG.md) · [Third-party licenses](THIRD_PARTY.md)

Community-supported, best effort, no SLA. Report a vulnerability privately: [SECURITY.md](SECURITY.md).

MIT, © Ballerine. See [LICENSE](LICENSE). Built and open-sourced by Ballerine Engineering.
