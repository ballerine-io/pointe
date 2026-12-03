<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-on-dark.svg">
    <img src="docs/brand/logo.svg" width="96" height="96" alt="The Pointe mark: one orange point and rings of dots around it">
  </picture>
</p>

<h1 align="center">Pointe</h1>

<p align="center">
  <b>Voice coding.</b> Talk to all your coding agents and agents from your phone, Mac or browser.
</p>

<p align="center">
  <a href="https://github.com/ballerine-io/pointe/releases/latest"><img src="https://img.shields.io/github/v/release/ballerine-io/pointe?label=release&color=f26b1d" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://apps.apple.com/app/id6838678047"><img src="https://img.shields.io/badge/App_Store-iPhone-black?logo=apple" alt="Pointe: Voice Coding on the App Store"></a>
  <a href="https://github.com/ballerine-io/pointe/actions/workflows/test.yml"><img src="https://github.com/ballerine-io/pointe/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="docs/harnesses.md"><img src="https://img.shields.io/badge/works_with-Claude_Code_%7C_Codex_%7C_OpenCode-555" alt="Works with Claude Code, Codex and OpenCode"></a>
</p>

<p align="center">
  <a href="https://eng.ballerine.com/pointe/film/desk-wide-light.mp4">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/pointe/film/desk-wide-dark.jpg">
      <img src="site/pointe/film/desk-wide-light.jpg" width="560" alt="Play a one-minute film with sound: on the left, AI-generated footage of a developer talking to five agents without touching the keyboard; on the right, the Pointe page with the five sessions and the conversation">
    </picture>
  </a>
  <br>
  <sub>Play the one-minute film (sound on, 7 MB). The left half is AI-generated footage; the right half is the Pointe page.</sub>
</p>

Pointe is one spoken conversation over every Claude Code, Codex and OpenCode session you join, on your Mac or
on your other machines. Say a session's name to talk to it, hear what each one did, and answer its permission prompts
out loud. The same call reaches agents built on frameworks such as OpenClaw and Hermes Agent ([Agents](docs/agents.md)).

## Install

You need a Mac (macOS 15 or newer for the Mac app; Linux works as a hub, [Linux](docs/linux.md)), **Google Chrome** for the call page (Safari
and Firefox are not tested yet, [#8](https://github.com/ballerine-io/pointe/issues/8)), headphones, and one model key.
A free Google AI Studio key is enough to start. Setup takes about five minutes.

| Where | One line |
|---|---|
| **Mac** | Download [Pointe.dmg](https://github.com/ballerine-io/pointe/releases/latest/download/Pointe.dmg) (signed and notarized) and open it: the app installs the rest. |
| **iPhone** | [Pointe: Voice Coding](https://apps.apple.com/app/id6838678047) on the App Store. It talks to Pointe on your Mac or Linux machine. |
| **Claude Code** | `claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe`, then `/pointe:setup` in a new session. |
| **Codex, OpenCode or Linux** | `curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh`, then `pointe setup` in a new terminal. |
| **Browser** | After any of the above, the call page opens in Chrome on the Mac, or in your phone's browser once paired. |

Then join the sessions you want to reach: `/pointe:voice` in a Claude Code session, `pointe join codex` or
`pointe join opencode` in a Codex or OpenCode session's folder. Claude Code users who installed the Mac app also run the
plugin line above, for `/pointe:voice` and voice approvals.

More: [the install, step by step](docs/install.md), [what it puts on your Mac](docs/install.md#what-this-does-to-your-mac),
[which keys it needs and what they cost](docs/install.md#which-keys), and the iPhone app's
[TestFlight beta or a build from source](docs/iphone-app.md#getting-the-app) (`pointe apps ios`). `pointe uninstall`
removes Pointe, and asks before it removes your keys.

```
You:     What's billing doing?
Pointe:  It finished the retry fix. Tests pass. It wants to know if it should open the PR.
You:     Yes. And tell docs to update the changelog.
Pointe:  Docs is on it.
You:     By the way, why did billing drop the queue idea?
Pointe:  Duplicate charges during failover. It decided that an hour ago.
Pointe:  Billing wants to run: pytest -q tests/test_retry.py. Should it?
You:     Yes.
```

## Compared to

Read at each project's own docs on 2026-12-02; they change, so follow [docs/comparison.md](docs/comparison.md) for the
sources and the detail.

| Tool | What it is | Where it is ahead of Pointe | What Pointe adds |
|---|---|---|---|
| **Claude Code `/voice`** | Dictation into the Claude Code prompt | Built in, nothing to install | Spoken replies, every session in one call, Codex and OpenCode, approvals by voice |
| **Happy** (MIT) | Phone, web and desktop clients for many agents over an encrypted relay, with a voice assistant | Android, Windows, Linux, more agents, many more users | No relay or account; code, not a prompt, decides what a spoken yes approves; your own models or local ones |
| **Paseo** | A local daemon with desktop, mobile, web and CLI clients for many agents; dictation and a voice mode | Android and more platforms, more agents | Approvals by voice (not described in its voice docs), one conversation across sessions |
| **Cursor voice chat** | A spoken conversation with the agent in Cursor's own editor, web and iOS app | Built in, nothing to set up | Works with the terminal agents you already run; approvals by voice (its docs describe none); your own keys |
| **Dictation apps** (Wispr Flow, Superwhisper) | Speech to text into any app | Every app, polished dictation, more platforms | Talks back, tracks each session, answers permission prompts |
| **VoiceMode** (MIT) | Voice conversations with Claude Code and other MCP agents, through an MCP server | Linux and Windows, any MCP agent | Many sessions in one call, approvals by voice (not described in its README), phone app |

## What it does

- **One call over every session you joined.** Say a session's name to talk to it. The others stay quiet except for
  "finished" and "needs approval".
- **Approvals by voice, decided by code.** A yes counts only right after Pointe read out the exact command that will
  run, in short for known programs and word for word for the rest. A no from any voice denies.
- **Side questions.** "By the way, why did billing drop the queue idea?" is answered from a read-only copy of the
  session, so the session is not interrupted.
- **Three harnesses in one call.** Claude Code, Codex CLI and OpenCode, and
  [sessions on your other machines, and on a machine somebody shares with you](docs/multi-machine.md).
- **Start or join sessions by voice.** "Start a Codex session in shop", "connect to the session about the release".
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

## Limits

Words used here: a *harness*: the coding agent program a session runs in (Claude Code, Codex, OpenCode). The *hub*: the
machine your voice runs on, with the call, the models and your keys. A *node*: another machine whose sessions your
voice can reach.

- **Beta.** A small team uses it every day. Expect rough edges.
- **macOS, or Linux as a hub. No Windows.** A Linux hub was tested in containers, but no whole spoken call has been
  measured there ([Linux](docs/linux.md)). The call page is tested in Chrome only.
- **You bring the model keys.** A Claude subscription cannot run Pointe's own models. A paid key costs about $1 for a
  busy hour of talk. Fully local mode needs a 32 GB Mac and is slower and less accurate.
- **Use headphones.** On laptop speakers the echo guard works only with Soniox as the speech-to-text vendor.
- **The iPhone reaches your Mac only over a network you set up** (Wi-Fi, Tailscale or a VPN). There is no relay.
- **One voice per person.** Several people can share a machine; a prompt goes to the session's owner first, and the
  others may answer it after 20 seconds ([Machines and people](docs/multi-machine.md#a-shared-machine)).

The full list, including what was not measured: [docs/limits.md](docs/limits.md).

## Built with Claude Code

Almost every commit in this repository was written with Claude Code, and says so in its `Co-Authored-By` line. The
rules that decide what a spoken word can approve live in code with tests ([SECURITY.md](SECURITY.md)), not in a prompt.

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

## Trademarks

Claude, Codex, OpenCode, OpenClaw, Hermes, Soniox, ElevenLabs, Gemini, Tailscale, Twingate and other names and logos
are trademarks of their owners, used only to show compatibility. Pointe is an independent open-source project and is
not affiliated with, sponsored by or endorsed by them. To ask for a change, email security@ballerine.com.
