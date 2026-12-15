# Getting started

Pointe is a voice layer for your coding agents. You talk; it listens, reports what each session did, sends
your requests to the right one, and reads permission prompts out so you can answer them by voice. The sessions do the
work and keep their context.

This page takes you from nothing to your first call: install, four setup steps, and about 180 MB to download the
first time. You need macOS, a coding agent (Claude Code
2.1.224 or newer, Codex 0.160 or newer, or OpenCode v2), Google Chrome, headphones, and one model key (a free Google key
is enough to start). Chrome is the browser Pointe is tested in, so setup asks for it; Safari is not checked.
Everything Pointe installs, and how to remove it: [Install](install.md).

## 1. Install

**With Claude Code**, in Terminal:

```
claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe
```

In the Claude desktop app's Code tab, type the two commands instead:
`/plugin marketplace add https://github.com/ballerine-io/pointe.git`, then `/plugin install pointe@pointe`.

**With Codex or OpenCode** (no Claude Code needed), in Terminal:

```
curl -fsSLO https://eng.ballerine.com/pointe/install.sh
bash install.sh
```

It says what it will do and asks first, checks the release against a SHA-256, and needs no `sudo`
([The standalone install](install.md#the-standalone-install)). Then run `pointe setup` in a new terminal: the same steps
as below, in the terminal, and then it sets up Codex and OpenCode for the voice ([Codex](install.md#codex),
[OpenCode](install.md#opencode)).

## 2. The first setup

Open a new Claude Code session, so the plugin loads, and run:

```
/pointe:setup
```

The session first says "Pointe is installed. Run /pointe:setup to finish." Setup then:

1. Checks your Mac and installs what is missing: uv, and about 180 MB of Python packages on the first run.
2. Asks one question: "Start with Free start?". Free start runs every role on one Gemini key. Say no to see the other
   setups ([Models and setups](models.md)).
3. Opens the vendor's key page, and a Mac window for the key. The key goes from that window to your macOS Keychain; it
   never passes through the chat. Setup checks the key with one small call.
4. Starts your first call. Allow the microphone in the tab that opens, press **Connect**, and say "hello". Pointe
   answers that it hears you, and setup says "Pointe heard you. You're set up."

Your phone, the Mac app and faster setups come after, as optional extras: `/pointe:setup phone`, `/pointe:setup apps`.

**No key yet.** Pointe starts without one. The page, approvals, holds and sessions waiting at a terminal work; a
call, and what Pointe reads with a model (question alerts, reports), need a key. The page and the apps say **Add a
voice** where they would say Connect: on the Mac it opens the vendor's key page and the key window, checks the key and
restarts Pointe on it. The start and `pointe open` say the same as a command: `pointe key gemini`. A key saved any other
way is found when a call starts, or when the page or the Mac app comes back to the front. A Keychain that is locked, or
that waits for Always Allow, is said as that: **Pointe can't read its key**, with **Try again** in place of Add a voice.
Pointe does not ask the Keychain again by itself; a call start or Try again does.

## 3. The first call

The call is a page in Chrome, the tested browser (it opens in your default one), on `127.0.0.1`. In any Claude Code session you want to reach, run:

```
/pointe:voice
```

If Pointe is not running, this starts it and opens the page. Without Claude Code, `pointe open` does the same, and a
Codex or OpenCode session joins with `pointe join codex` or `pointe join opencode`, run in its folder. Press **Connect**, and talk:

- "What is this session doing?"
- "Tell it to run the tests and fix what fails."
- "What did it decide about the retry logic?"

The page shows the conversation as it happens, what Pointe heard as you speak, and every pending permission request
with its exact text and **Approve** and **Deny**. You can type instead of talking, and correct a line that was misheard.

When a session asks for permission, Pointe reads the request out and waits. A plain "yes", said right after the
read-out, approves it. "No" denies it. (A new Claude Code session that Pointe starts for you skips permission prompts,
so it keeps moving; [one setting makes it ask](features/new-session.md#permissions-for-new-sessions).) A request Pointe
has no short form for (unknown programs, `sudo`, several lines) is read word for word, and a yes counts only after all
of it. A command that holds a credential-like value is never read out: it waits for a tap on the page, the iPhone app
or the terminal. The exact rules: [How it works](how-it-works.md#rules-enforced-in-code).

To end the call, hang up on the page. To stop Pointe entirely, run `/pointe:stop` (or `pointe stop`).

## 4. Joining a session

A session you **join** to the voice is a coding-agent session that Pointe can hear about and talk to. It keeps running
where it is, in its own terminal, with its own context. Joining it means three things:

- **Pointe reads it.** It follows the session's transcript and keeps short notes on its goal, its state and what it
  decided. When the session finishes a turn, Pointe tells you what you need to know.
- **Pointe can send to it.** A request you speak goes to that session as a message, after a check that it matches what
  you said.
- **Pointe holds its permission prompts.** While a call is up, a joined session's prompts come to the call to be read
  out. When you hang up, they go back to the session's terminal.

One call can hold many joined sessions. One is **active**: what you say goes to it unless you name another. Say a
session's name to switch ("switch to billing"), or to address it once ("billing, run the tests"). The others stay
quiet, except for "finished" and "needs approval".

A Claude Code session is named after its folder, plus its git branch when the two differ (`shop/main`). Name it
yourself with `/pointe:voice --name billing`, or rename it on the page.

### Every Claude Code session joins by itself

With **Join every Claude Code session** on (the default), you do not run `/pointe:voice` at all: each Claude Code
session joins Pointe as it starts, while Pointe runs. A session you resume (`claude --resume`, `claude --continue`,
`/resume`), clear (`/clear`) or that compacts stays the same session on the voice, with the name you gave it and
Pointe's notes on it, never a second copy. A session you take off the voice (`/pointe:leave`, "close billing", × on the
page) stays off until you join it again yourself.

The plugin's `SessionStart` hook does it (`bin/voice-auto-join`). It never starts Pointe and never slows Claude Code's
start: it runs in the background, so on a busy Mac a session can join some seconds after it starts. With Pointe stopped
it exits at once; while Pointe runs and does not answer, it tries again for about half a minute. It does not try again
when Pointe refuses, as another version of Pointe can. A session has joined
when Pointe lists it: one that is not on the page, in the apps or in `pointe status` has not, and `/pointe:voice` in it
joins it. A session that was already open when Pointe started joins at its next resume, `/clear` or compaction, or with `/pointe:voice`; **Add sessions** joins them all at
once. Headless runs (`claude -p`) never join.

To turn it off: Settings → New sessions → **Join every Claude Code session** on the page, the iPhone or the Mac; say
"stop joining new sessions automatically"; or run `pointe auto-join off`. Then a session joins only with
`/pointe:voice`. `pointe auto-join on` (or "join every new session") turns it back on; `pointe auto-join` says which.
A machine paired as a node keeps its own setting: run `pointe auto-join off` on that machine.

### A shortcut: `cc`

```
pointe alias install
```

adds a `cc` shell function to your shell's startup file (zsh: `~/.zshrc`, bash: `~/.bashrc`), prints what it added, and
`pointe setup` offers it at the end. `cc` runs `claude` with whatever you type after it, so `cc --resume` works too; with
auto-join on, that session is on Pointe from its start. Pointe never redefines `claude` itself. On a Mac with the Xcode
tools, `cc` is also the C compiler (`/usr/bin/cc`): the shortcut hides it only where you type `cc` in a terminal (builds
do not read your startup file), and install warns and offers `cl` instead (`pointe alias install --name cl`). Open a new
terminal for it to take effect. `pointe alias remove` takes it out; both are safe to run twice.

| To | Do |
|---|---|
| Join a Claude Code session | Nothing: it joins as it starts ([above](#every-claude-code-session-joins-by-itself)); otherwise `/pointe:voice` in that session |
| Join an OpenCode or Codex session | `pointe join opencode` or `pointe join codex` ([Harnesses](harnesses.md)) |
| Join sessions you already run, without typing in them | Say "connect to the session about the pentest", or use **Add sessions** on the page or in the apps ([Add sessions](features/add-sessions.md)) |
| Start a new session | Say "start a new Codex session in shop", or use **New session** ([Start a new session](features/new-session.md)) |
| Join a session on another machine | Make that machine a node ([Machines](multi-machine.md)) |
| Take a session off the voice | `/pointe:leave` in it, say "close billing", or use × on the page |
| Stop all voice | `/pointe:stop`, or `pointe stop` |

## Commands

| Command | Does |
|---|---|
| `/pointe:setup` | guided setup: keys, first call, phone |
| `/pointe:voice` | join this session to the voice (starts the daemon if needed) |
| `/pointe:open` | open the page again |
| `/pointe:leave` | take this session off the voice (or say "close billing" or "close all except billing", or use × on the page) |
| `/pointe:stop` | stop all voice |
| `/pointe:doctor` | what runs here, what is missing, and the one key that would help most |
| `pointe auto-join on\|off` | Claude Code sessions join by themselves, or only with `/pointe:voice` ([above](#every-claude-code-session-joins-by-itself)) |
| `pointe alias install` | a `cc` shortcut that starts Claude Code; `pointe alias remove` takes it out ([above](#a-shortcut-cc)) |
| `pointe local` | fully local: download and start the local models, no keys ([details](features/local.md)) |
| `pointe local voice` | voice stays on your Mac: local ears and mouth, the brain in the cloud gets text only ([details](features/voice-stays-local.md)) |
| `/pointe:voice-review` | ask a session what happened in the last call |
| `pointe update` | the standalone install: the newest release, checked against its SHA-256 ([details](install.md#the-standalone-install)) |
| `pointe status` | whether Pointe runs, which build answers, and the sessions on the voice by machine |
| `pointe inbox` | what needs you, which sessions are working, and which finished; `pointe approve <n>` or `pointe deny <n>` answers request n of its list ([Inbox](features/inbox.md#on-the-command-line)) |
| `pointe since` | since you were last here: what you sent and approved, and what your sessions did ([details](features/inbox.md#since-you-were-last-here)) |
| `pointe watch <session>` | Pointe tells you when that session finishes, stops with an error, or gets stuck; you confirm the watch on a Pointe screen ([Watch a session](features/handoffs.md)) |
| `pointe memory` | the lines Pointe keeps in your own words; `pointe memory add "<text>"` proposes one, confirmed on a Pointe screen ([Memory](features/memory.md)) |
| `pointe mcp` | an MCP server for any agent: it asks you a question through Pointe and waits for your answer ([details](agents.md#let-any-agent-ask-you-pointe-mcp)) |
| `pointe service install` | on Linux, keeps Pointe running across log outs, crashes and reboots; on a Mac the Mac app's Keep Pointe running does that, and `pointe service status` says whether it is on ([Keep it running](keep-running.md)) |
| `pointe add phone`, `pointe add computer` | one QR with every route for the Pointe app, or one line that installs Pointe on another computer and joins it. Experimental ([Machines](multi-machine.md#set-it-up)) |
| `pointe link on --relay '<line>'` | reach this computer from any network through a relay you run. Experimental ([Relay](relay.md#use-it-from-your-hub)) |
| `pointe footprint` | every file and hook Pointe placed outside its folder, and every host it reached since it started ([details](security/footprint.md)) |
| `pointe uninstall` | removes Pointe: it lists what Pointe added and asks about your keys and settings first ([details](install.md#what-this-does-to-your-computer)) |

## Next

- [Connect your phone](phone.md): the same call on your iPhone, in the app or the browser.
- [The Mac app](mac-app.md): the call in the menu bar, with a system-wide talk shortcut.
- [Models and setups](models.md): which vendor does what, what it costs, and how to run everything on your Mac.
- [Features](features/README.md): night shift, briefings, meeting mode, push to talk and more.
- `pointe doctor` says what is ready and the one thing to fix.
