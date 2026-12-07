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

<p align="center"><b>One voice for all your coding agents.</b></p> <!-- fact: F50 -->

Talk out loud to your Claude Code, Codex and OpenCode sessions, and hear back what each one did. They ask you in one
place, and on a call Pointe reads you the exact command before a yes counts. No account, no server, no telemetry: run
`pointe footprint` to check. <!-- fact: F2 F83 F51 F60 F56 F79 F52 -->

<!-- FILM SLOT: the launch film (45 seconds, captions burned in) goes here, dragged into the GitHub editor so it
becomes a github.com/user-attachments/assets/... line that plays inline. Until then, the picture below stays. -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/pointe/img/hero-web-dark-1600.jpg">
    <img src="site/pointe/img/hero-web-light-1600.jpg" width="760" alt="The Pointe page during a call: three sessions on the left, the conversation on the right, and a request from the billing session to run pytest, with Deny and Approve">
  </picture>
</p>

```
You:     What's billing doing?
Pointe:  It finished the retry fix. Tests pass. It wants to know if it should open the PR.
You:     Yes. And tell docs to update the changelog.
Pointe:  Billing wants to run: pytest -q tests/test_retry.py. Should it?
You:     Yes.
```

## Install

Paste this into a terminal, then run `/pointe:setup` in a new Claude Code session. Or paste
[this prompt](docs/install.md#or-let-claude-do-the-install-too) into Claude Code, and it does the install, asking
before each step. <!-- fact: F11 F61 -->

```
claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe
```

- **Mac app.** [Pointe.dmg](https://github.com/ballerine-io/pointe/releases/latest/download/Pointe.dmg): drag it to
  Applications and open it. It installs the rest and adds Pointe to Claude Code. <!-- fact: F53 -->
- **iPhone.** [Pointe on the App Store](https://apps.apple.com/app/id6838678047), then `/pointe:setup phone` on your
  computer. You can also build it from source with `pointe apps ios`. <!-- fact: F62 F82 -->
- **Codex or OpenCode only, or Linux:** the [standalone install](docs/install.md#the-standalone-install), then
  `pointe join codex` or `pointe join opencode` in the session's folder. <!-- fact: F63 -->

**Requirements:** macOS 15 or newer for the Mac app, or Linux as a hub; Claude Code 2.1.224 or newer, Codex 0.160 or
newer, or OpenCode v2; Google Chrome; headphones; one model key (a free Google key is enough to start).
<!-- fact: F64 F5 F2 F65 -->

## Why you can trust a spoken yes

- **Every closed way we know to trick it is a test.** [38 ways to trick a spoken yes](docs/security/bypasses.md), among them
  4,910 adversarial trials with no false approval. <!-- fact: F55 F66 -->
- **What needs you waits in one place.** With no call up, the inbox on the page, in the Mac menu bar and in
  `pointe inbox` lists it. A request of Claude Code in a terminal, a plain Codex command, or an OpenCode request that is
  not an edit or a shell command waits there while one of your screens is live. <!-- fact: F51 F57 F84 -->
- **One command shows what Pointe touched.** `pointe footprint` lists every file and hook it placed outside its folder
  and every host the daemon reached; `pointe uninstall` removes that list. <!-- fact: F52 F67 -->

**What it does not defend against.** Pointe decides in code what a yes may do, and it does not defend against code
that already runs as you: such code could approve a prompt. New Claude Code sessions that Pointe starts skip permission
prompts by default; Settings, Permissions for new sessions changes that. <!-- fact: F58 F34 F68 -->

## Four limits

- **The phone reaches your computer only over a network you set up**: the same Wi-Fi, Tailscale, Twingate or a
  Cloudflare tunnel. Pointe runs no relay, so away from home you need Tailscale (or your own VPN), and a sleeping
  computer is out of reach. <!-- fact: F69 F81 -->
- **macOS, or Linux as a hub.** No Windows, and no Android app. <!-- fact: F5 F70 -->
- **You bring the model keys.** A Claude subscription cannot run Pointe's own models: a free Google key to start, a
  paid key for about $1 a busy hour, or fully local mode on a 32 GB Mac. <!-- fact: F71 F72 -->
- **Outside a call, some requests wait only at their own prompt.** A Claude Code in an IDE or the desktop app, a Codex
  file change, an OpenCode edit or shell command, and a session on another machine wait there until you call.
  <!-- fact: F73 F84 -->

Everything else: [docs/limits.md](docs/limits.md). Similar tools, and where each is ahead:
[docs/comparison.md](docs/comparison.md). <!-- fact: F78 -->

## Your personal assistant too

Pointe talks to agents built on agent frameworks, such as OpenClaw and Hermes Agent, in the same call as your coding
sessions. "Ask openclaw to check my calendar for Friday" is one request; "talk to hermes" is a conversation. The agent
keeps its own memory, tools and approval rules. Connect one in Settings, Agents ([agents](docs/agents.md)).
<!-- fact: F3 F74 F75 -->

Built with Claude Code: most commits carry its co-author trailer, and the security reviews run in Claude Code too
([how](CONTRIBUTING.md#how-pointe-is-built)). <!-- fact: F76 F77 -->

<!-- first screen ends -->

## What it does

- **One call over every session you joined.** Say a session's name to talk to it. The others stay quiet except for
  "finished" and "needs approval".
- **Approvals by voice, decided by code.** A yes counts only right after Pointe read out the exact command that will
  run, in short for known programs and word for word for the rest. A no from any voice denies.
- **Side questions.** "By the way, why did billing drop the queue idea?" is answered from a read-only copy of the
  session, so the session is not interrupted.
- **Three harnesses in one call.** Claude Code, Codex CLI and OpenCode v2, and
  [sessions on your other machines, and on a machine somebody shares with you](docs/multi-machine.md).
- **Start or join sessions by voice.** "Start a Codex session in shop", "connect to the session about the pentest".
  Pointe reads back what it found and waits for your yes.
- **Three clients.** A browser page, a Mac menu bar app and an iPhone app, each with a live transcript and Approve and
  Deny on the exact request.
- **Your models.** Choose the vendor for each role with your own keys, or run `pointe local`: every model on your Mac,
  no keys, nothing sent out.

Night shift, briefings, push to talk, voice lock and the rest: [all features](docs/features/README.md).

## How it works

- One daemon on your Mac (Python, on [Pipecat](https://github.com/pipecat-ai/pipecat)) listens on `127.0.0.1`. The
  page, the Mac app and the iPhone app each hold one WebSocket to it.
- A call is speech to text, a model that answers you and routes your requests, then text to speech. Each is a vendor
  you chose, or a local model.
- One adapter per session reads its transcript, types your requests into it and holds its permission prompts. In Claude
  Code this is the `PermissionRequest` hook.
- A second model checks each send against what you said. Approvals are decided in code, with tests, not in a prompt.

More: [docs/architecture.md](docs/architecture.md) and [docs/how-it-works.md](docs/how-it-works.md).

## Privacy and security

Pointe runs on your Mac. It has no server, no account and no telemetry, and your keys stay in the macOS Keychain. Your
speech and your sessions' text go only to the model vendors you chose, under your keys; with `pointe local` they go
nowhere. The threat model, including what Pointe does not defend against, is in [SECURITY.md](SECURITY.md); the
[security reviews](docs/security/reviews/README.md) are published with each finding's status. What leaves the Mac,
row by row: [SECURITY.md](SECURITY.md#what-leaves-your-machine).

## Support

[Docs](docs/README.md) · [Slack](https://join.slack.com/t/ballerine-oss/shared_invite/zt-4i21px44h-8NJ_ILwisOX~WoRY5xHhVg) ·
[Q&A](https://github.com/ballerine-io/pointe/discussions/categories/q-a) ·
[Issues](https://github.com/ballerine-io/pointe/issues) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) ·
[Changelog](CHANGELOG.md) · [Third-party licenses](THIRD_PARTY.md)

Community-supported, best effort, no SLA. Report a vulnerability privately: [SECURITY.md](SECURITY.md).

MIT, © Ballerine. See [LICENSE](LICENSE). Built and open-sourced by Ballerine Engineering.
