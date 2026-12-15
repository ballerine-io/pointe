# Compared to other tools

Other tools cover parts of this, and several do more than Pointe in their own area. Each row was read at the
project's own docs, store page or source on 2026-12-06 (Happy and Happier on 2026-12-15), and links to what was read. A cell marked **not verified**
is one we could not confirm from a primary source. These products change often: follow the link before you rely on
a row.

## Tools that reach your agents from the phone

| | What it is | How the phone reaches it | Voice | Approving by voice |
|---|---|---|---|---|
| [T3 Code](https://github.com/pingdotgg/t3code) (MIT) | A desktop and web app for coding agents, with iOS and Android apps | Your network or Tailscale, or T3 Connect, a relay that needs an account ([remote access](https://github.com/pingdotgg/t3code/blob/main/docs/user/remote-access.md)) | Dictation, transcribed on the phone ([voice input](https://github.com/pingdotgg/t3code/blob/main/docs/user/voice-input.md)) | No |
| [Herdr](https://herdr.dev/) (Apache-2.0; the mobile app's source is not public) | A terminal workspace for agents, with free iOS and Android apps | SSH or Tailscale; no relay and no account ([mobile](https://herdr.dev/mobile/)) | Dictation on the phone | No |
| [Orca](https://github.com/stablyai/orca) (MIT) | A desktop app that runs agents in worktrees, with phone apps in beta | Your network, Tailscale, or Orca Relay, which needs a sign-in ([mobile](https://orca.dev/docs/mobile)) | Dictation | Not described |
| [Paseo](https://github.com/getpaseo/paseo) (Apache-2.0) | A daemon on your computer with desktop, iOS, Android, web and CLI clients for many agents | Directly, Tailscale, or an optional end-to-end encrypted relay | Dictation, and a voice mode that talks back (off by default); local speech runs on the daemon's computer ([voice](https://github.com/getpaseo/paseo/blob/main/public-docs/voice.md)) | Not described in its voice docs |
| [Happy](https://github.com/slopus/happy) (MIT) | iOS, Android and web apps, and a [desktop app](https://github.com/slopus/happy-desktop), for Claude, Codex and more agents | Its relay server, end-to-end encrypted | A spoken conversation on an ElevenLabs agent: 20 minutes free every 30 days, then a subscription, or an ElevenLabs agent of your own; its desktop app has experimental calls on GPT-Live ([voice](https://happy.engineering/docs/features/voice-coding-with-claude-code/)) | Yes: its voice docs say it "reads permission requests out loud" and "allows or denies one only when you say so, unless you tell it to accept the ones that follow". The prompt of another phone call in its repository says to answer in the app instead ([agent voice call](https://github.com/slopus/happy/blob/main/docs/agent-voice-call.md)). We read the docs, not the code |
| [Happier](https://github.com/happier-dev/happier) (MIT) | iOS, Android, desktop and browser apps for many agents, Claude Code, Codex and OpenCode among them | A relay, hosted or run by you, that cannot read session content | Realtime ElevenLabs voice, or a pipeline you choose, local speech included | Its README says the voice assistant "answers permission requests for you". Whether it reads the request aloud, and what counts as your yes, is **not verified** |
| [OpenCode mobile](https://opencode.ai/mobile) (the [repository](https://github.com/anomalyco/opencode-mobile) has no license) | An iPhone app for OpenCode (iOS 26); an Android app is **not verified** | `opencode pair` or `--remote`, through an end-to-end encrypted tunnel, no account | Voice calls on cloud models, brokered by the OpenCode server ([voice](https://github.com/anomalyco/opencode-mobile/blob/dev/ios/docs/voice.md)) | Yes: a separate delegator model answers through `reply_permission`, only for a request the user spoke to ([voice with GPT Live](https://github.com/anomalyco/opencode-mobile/blob/dev/ios/docs/voice-gpt-live.md)); we read the docs, not the code |
| [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control) | A session on your computer, continued from claude.ai/code or the Claude app on iOS and Android | Through Anthropic's service, signed in | None described | No |
| [Moshi](https://getmoshi.app/) | A phone terminal over SSH or Mosh, with hooks that bring agents' approvals to the phone | SSH or Mosh to your computer | Dictation into the terminal, and replies read aloud ([voice](https://getmoshi.app/docs/voice)) | Only in CarPlay, on the Pro plan ([CarPlay](https://getmoshi.app/docs/carplay)); a tap otherwise |

## Voice built into an agent

| | What it is | Voice | Approving by voice |
|---|---|---|---|
| [Codex voice](https://learn.chatgpt.com/docs/features/voice) | Voice in the Codex CLI (`/voice`, since [0.156.0](https://github.com/openai/codex/releases/tag/rust-v0.156.0)) and the ChatGPT desktop app (paid plans); on iOS through Codex remote, with a ChatGPT account, over OpenAI's service ([mobile](https://learn.chatgpt.com/docs/mobile.md)) | A spoken conversation that starts, checks and switches tasks. Where the speech is processed is **not verified** | The docs say voice "follows the same permissions as the tasks it directs" and describe no spoken approval |
| [Antigravity voice mode](https://antigravity.google/docs/voice-mode) | Voice in Google's agent IDE, on Gemini Live; the audio goes to Google | A spoken conversation with the agent ([blog](https://antigravity.google/blog/antigravity-voice-mode)) | Yes, but destructive actions need a click. Voice is not available in its [Remote Control](https://antigravity.google/docs/remote-control) web app. Who decides what is destructive is **not verified** |
| [Claude Code `/voice`](https://code.claude.com/docs/en/voice-dictation) | Dictation built into Claude Code, signed in to Claude.ai | Your speech becomes text in the prompt; no spoken reply is described | No |
| [Claude Duet](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) | A cloud agent on its own computer, with a waitlist; it does not connect to a computer of yours | Voice messages in. Whether it speaks back is **not verified** | Not described |
| [Omnara](https://github.com/omnara-ai/omnara) (Apache-2.0) | A platform that runs agents on managed or self-hosted machines | None named in its README | No |

## Where Pointe differs

- **Several agents in one place.** With no call, requests of Claude Code
  in a terminal, plain Codex commands and OpenCode requests other than edits and shell commands wait in the inbox; the
  rest wait at their own prompt ([harnesses](harnesses.md), [inbox](features/inbox.md#hold-without-a-call)). On a call, one
  voice speaks for all of them.
- **Code decides what a spoken yes approves.** Pointe's daemon reads a request out itself, from the command that will
  run: in short when every part of it is on an allowlist, word for word otherwise. It takes a plain yes only right
  after that read-out, on that session; a command that holds a credential-like value is never read out and waits for
  a tap ([SECURITY.md](../SECURITY.md#what-a-spoken-word-can-do)). Each closed way we know around this is a test:
  [44 ways to trick a spoken yes](security/bypasses.md). Happy, Happier, OpenCode mobile and Antigravity also approve
  by voice, and Happy reads the request out too. The difference is who decides that you said yes. In Happy's docs the
  voice agent answers through a tool (`processPermissionRequest`,
  [voice architecture](https://github.com/slopus/happy/blob/main/docs/voice-architecture.md)); in OpenCode mobile's, a
  separate delegator model answers through `reply_permission`, only for a request the user spoke to. Antigravity's docs
  say a click is needed for destructive actions. In Pointe, rules in code with tests decide, not a model. We read the
  others' docs, not their code.
- **No account, and Ballerine hosts no relay or server.** The call is between your browser or phone and a daemon on
  your computer. The phone reaches it only over a network you set up: the same Wi-Fi, Tailscale, Twingate or a
  Cloudflare tunnel ([phone](phone.md)). You can run [your own relay](relay.md), which is experimental. T3 Code, Orca
  and Paseo also work without their relay, Happier's can be your own, and OpenCode mobile's tunnel needs no account.
- **You choose each model, or run them on your computer.** Three or four vendors for each role, two local modes, and
  no metered voice minutes ([models](models.md)).
- **It joins sessions that are already running**, with `/pointe:voice` or by voice ("connect to the session about the
  pentest"), and they keep their context. It can also start a new one, or reopen a closed one, on your yes.

**Where the others are ahead.** T3 Code, Herdr, Orca, Paseo, Happy and Happier have Android apps, and T3 Code, Orca,
Paseo, Happy and Happier offer a hosted relay, so the phone needs no VPN and no server of your own. Happy and Happier
also send push notifications; Pointe's alerts come only while its app runs, or through ntfy, Telegram or a webhook.
Pointe's iPhone app is on the App Store. The App Store build can be older than the Mac's version. If the app says
Update the Pointe app, use the [TestFlight](https://testflight.apple.com/join/gkRJccpc) build. There is no Android app,
and the phone needs a network you set up. The built-in voices need nothing installed and work on Linux and Windows too.
Dictation and Pointe work side by side.
