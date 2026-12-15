# Features

How each feature behaves now. The daemon holds the state and enforces the rules, so the page, the iPhone app and the
Mac app never disagree. Most features work in all four ways in: by voice, on the page, in the iPhone app and in the Mac
app. The second table says where one does not, and each page says why.

Two rules hold for all of them: a mode or feature can only narrow what a spoken word may do, never widen it; and a no
from any voice denies a pending request, in every mode.

| Feature | In one line |
|---|---|
| [Voice lock](voice-lock.md) | Off by default: only a voice that matches yours counts, for approvals or for everything. Checked on this Mac; a recording of you can pass it |
| [Self-learning vocabulary](vocabulary.md) | Fix a misheard name once, and the next call hears it right |
| [Drive & walk mode](drive-mode.md) | Short answers, nothing to look at, and only safe requests approved by voice |
| [Push to talk](push-to-talk.md) | Nothing leaves the Mac unless you hold the key or the button |
| [Audio briefings](briefings.md) | "Brief me on the night": what each session did, failed and waits on |
| [Brain dump](brain-dump.md) | Dump your thoughts; Pointe structures them into a prompt in your words, and sends it only when you say |
| [Watch and desktop alerts](alerts.md) | A session needs you: the iPhone and its mirrored watch alert, the desktop notifies |
| [Show while it says](show-while-it-says.md) | The file, diff or failing test appears on screen as the voice mentions it |
| [Whisper mode](whisper-mode.md) | Quiet replies, a raised microphone, the same approval rules |
| [Mute](mute.md) | One button beside the status line: Pointe writes every reply instead of speaking, approvals unchanged |
| [Skip](skip.md) | Skip what Pointe is saying and go on to the next message: a button, a key on the Mac, or "skip"; a switch drops what waited |
| [Thinking and the waiting sound](thinking.md) | From the end of your turn to the reply the status says "Thinking…", and one soft sound marks a long wait |
| [Progress updates](progress.md) | Off by default: one short true line while a session works, 20 seconds in and then every 45 |
| [Only when I say Pointe](addressed-speech.md) | A microphone setting between Always on and Push to talk: side talk is dropped, words that say Pointe's name or a session's are acted on |
| [A direct conversation with an agent](direct-conversation.md) | "Talk to mika": your words reach an agent as you said them, her words are read as written in her own voice, and each agent has a profile |
| [Session tones](session-tones.md) | Off by default: a short tone before a background session's report, the same one for that session every time |
| [Inbox](inbox.md) | The home when no call is up, on the page and in the Mac menu bar: what needs you, what is working, what finished since you last looked; Approve only on a request Pointe holds; `pointe inbox` and `pointe approve <n>` on the command line; with no call, a Claude Code request waits while one of your screens is live |
| [Memory](memory.md) | Up to 19 short lines in your own words: your focus today, your goals, how you want to be told things; kept at once only when Pointe knows it is you, never written by a model |
| [Watch a session](handoffs.md) | "Tell me when billing is done": Pointe tells you once when it finishes, stops with an error, or gets stuck, in its own words; Stop watching ends it |
| [Since you were last here](inbox.md#since-you-were-last-here) | What you sent and approved, and what your sessions did, and what you said you would do, since your last call or your last look at a screen; built from Pointe's records, never by a model |
| [Approvals record](approvals-record.md) | Each answer that went through Pointe: when, by voice or by a tap, the exact request, the voice lock's score; and "yes for this session", which approves the exact same request again |
| [Accessibility](accessibility.md) | A name for every control, nothing told by sound, motion or colour alone, Reduce Motion, large text |
| [Conflict alarm](conflict-alarm.md) | Two sessions claim opposite things about the same work: you hear it at once |
| [Start a new session](new-session.md) | "Start a Codex session in shop": read back, started on your yes, only in folders you already work in |
| [Are you sure?](risky-confirm.md) | A session that skips permission prompts still waits for your yes before a few commands that are hard to undo, such as a force-push |
| [Add sessions](add-sessions.md) | "Connect to the session about the pentest", "reopen yesterday's session about billing": found, read back, joined on your yes; no typing in the session |
| [Night shift](night-shift.md) | "Tonight: billing fixes the retry tests": the sessions work while you sleep, nothing is approved for you, and the morning briefing leads with it |
| [Side chat](side-chat.md) | "Let billing and shop talk about the retry contract": two sessions talk on one spoken yes, inside a few messages, and Pointe says the bottom line |
| [Clean up my words](clean-up-my-words.md) | Under each thing you say, a clean version of what the voice understood |
| [Quick settings](quick-settings.md) | Reply length, speaking speed, Clean up my words and Whisper, one tap away and by voice; speed is each device's own |
| [Voices](voices.md) | Pointe's voice for each language and a voice for each agent, heard before you choose; what your voice vendor cannot do is greyed, with the reason and the key that does it best |
| [Voice stays on your Mac](voice-stays-local.md) | Ears and mouth on your Mac, no audio to any vendor; the cloud brain gets text only |
| [Fully local](local.md) | Every model on your Mac, no keys, nothing sent out; slower and less accurate, by measure |
| [OpenAI models from another host](openai-url.md) | Azure OpenAI or another OpenAI-compatible host for the text models, with the key in the Keychain; not measured |

Where each one works, and how to reach it:

| Feature | Voice | Page | iPhone | Mac |
|---|---|---|---|---|
| [Voice lock](voice-lock.md#use-it) | no phrase; teaching it your voice listens to you read lines on the call | Settings → Voice lock | Settings → Voice lock | Settings → Voice lock |
| [Self-learning vocabulary](vocabulary.md#use-it) | no: a fix is typed | click a line you said; Settings → Dictionary | tap a line you said; Settings → Dictionary | click a line you said; Settings → Dictionary |
| [Drive & walk mode](drive-mode.md#use-it) | "drive mode", "I've stopped" | no Drive button (for a phone in a car); shows it, "I've stopped" | Drive (the car) at the top | no Drive button, as on the page; shows it, "I've stopped" |
| [Push to talk](push-to-talk.md#use-it) | no: a setting | the switch above the mic; Space | the switch above the mic; Talk to Pointe: the Action button, a Control, a widget | the microphone chip at the top; the talk shortcut |
| [Audio briefings](briefings.md#use-it) | "brief me on the night" | Briefing in the dock | Settings → Briefing | Settings → Briefing; Call → Briefing |
| [Brain dump](brain-dump.md#use-it) | "brain dump", then "done" | Brain dump in the dock | Brain dump in the bottom bar | Brain dump in the bottom bar; Call → Brain Dump |
| [Challenge me](challenge.md#use-it) | "challenge me", then "verdict" | Settings → Labs → Challenge me; then Challenge in the dock | Settings → Labs → Challenge me; then Settings → Challenge | Settings → Labs → Challenge me; then Settings → Challenge |
| [Watch and desktop alerts](alerts.md#use-it) | no: a setting | Settings → Alerts | Settings → Alerts | Settings → Alerts |
| [Show while it says](show-while-it-says.md#use-it) | nothing to say: it follows the voice | the Showing pane, always on | the Showing card, after Settings → Show while it says | the Showing card, always on |
| [Whisper mode](whisper-mode.md#use-it) | "whisper mode", "back to normal" | Whisper in the dock or the top bar | Quick settings; Settings → Whisper | the Whisper chip at the top; Settings → Whisper |
| [Mute](mute.md#use-it) | "stop talking, I'll read", "talk again" | the speaker button beside the status line | the speaker button beside the status line | the speaker button beside the status line |
| [Skip](skip.md#use-it) | "skip", "next" | the skip button beside the status line, while Pointe speaks | the same button | the same button, and ⌃⌥S from any app |
| [Thinking and the waiting sound](thinking.md#turn-it-off) | nothing to say: it follows the call | the status line; Settings → Turn taking → Waiting sound | the status line; Settings → Waiting sound | the status line, the bubble and the menu bar; Settings → Waiting sound |
| [Progress updates](progress.md#use-it) | "keep me posted", "stop updates" | Settings → Turn taking → Progress updates | Settings → Progress updates | Settings → Progress updates |
| [Only when I say Pointe](addressed-speech.md#use-it) | no: a setting; then every turn starts with "Pointe" or a session's name | the switch above the mic; Settings → Microphone | the switch above the mic; Settings → Microphone | the microphone chip in the title strip; Settings → Microphone |
| [Session tones](session-tones.md#use-it) | no: a setting | Settings → Turn taking → Session tones | Settings → Session tones | Settings → Session tones |
| [Inbox](inbox.md#use-it) | no: a list to read and answer | the home, with no call up | the home, with no call up | the menu bar item |
| [Memory](memory.md#use-it) | "remember that ...", "my focus today is ...", "forget that ...", "undo" | Settings → Memory → Memory…; `pointe memory` in a terminal | not yet: a Memory paused chip says Memory is on your Mac's page | the Memory paused chip opens the page's Memory |
| [Watch a session](handoffs.md#use-it) | "tell me when billing is done", "stop watching billing" | Tell me when done on a Working row; each watch on the home, with Stop watching | how many sessions Pointe watches, never their names | the menu bar item lists each watch, with Stop watching |
| [Since you were last here](inbox.md#since-you-were-last-here) | "what happened?", "what did I promise?" | the top of the home, with no call up | not yet | the top of the menu bar item's menu, as text |
| [Approvals record](approvals-record.md#use-it) | no: a list to read | Settings → Approvals record | Settings → Approvals record | Settings → Approvals record |
| [Yes for this session](approvals-record.md#yes-for-this-session) | "yes for this session", "stop approving that", "never approve for the whole session" | Settings → Permissions → Never approve for the whole session | Settings → Permissions → Never approve for the whole session | Settings → Permissions → Never approve for the whole session |
| [Conflict alarm](conflict-alarm.md#use-it) | the alarm is spoken; "I know" dismisses it | the card; Settings → Conflict alarm | the card; Settings → Conflict alarm | the card; Settings → Conflict alarm |
| [Meeting mode](meeting-mode.md#start) | "meeting mode, listening", once consent was given | Settings → Labs → Meeting mode; then Meeting in the dock | Settings → Labs → Meeting mode; then Start a meeting at the top | Settings → Labs → Meeting mode; then Start a meeting at the top, Call → Start a Meeting |
| [Start a new session](new-session.md#use-it) | "start a new Codex session in shop" | New session under the sessions | Sessions → New session | New session under the sessions; File → New Session |
| [Add sessions](add-sessions.md#use-it) | "connect to the session about the pentest" | Add sessions under the sessions | Sessions → Add sessions | Add sessions under the sessions; File → Add Sessions |
| [Night shift](night-shift.md#use-it) | "tonight: billing fixes the retry tests" | Night shift under the sessions | Settings → Night shift | Settings → Night shift; Call → Night Shift |
| [Clean up my words](clean-up-my-words.md#use-it) | "clean up my words", "stop cleaning my words" | Clean words at the top | Quick settings; Settings → Clean up my words | the Clean words chip at the top (⇧⌘K); Settings → Clean up my words |
| [Quick settings](quick-settings.md#use-it) | "be more concise", "more detail from now on", "speak faster", "slow down" | the chips at the top (under More when narrow) | the sliders button at the top | the chips in the title strip; the Voice menu |
| [Voice stays on your Mac](voice-stays-local.md#use-it) | no | Settings → Model keys → Use this setup, on the Mac | no: chosen on the Mac; Settings shows it | Settings → Model keys → Setup |
| [Fully local](local.md#use-it) | no | Settings → Model keys → Use this setup, on the Mac | no: chosen on the Mac; Settings shows it | Settings → Model keys → Setup |
| [Voices](voices.md#use-it) | no: chosen on a screen (not by voice yet) | Settings → Voices | Settings → Voices | Settings → Voices; where voices come from, too |
| [A direct conversation with an agent](direct-conversation.md#use-it) | "talk to mika", then "back"; "stop", "again", "go on" | tap the agent among the sessions: the conversation shows above the call | tap the agent: the conversation is the screen; "Talk to mika in Pointe" from Siri or the Action button | click the agent: the conversation is the window; Talk to mika in the menu bar item and the Call menu; ⌘[ goes back |
| [Join every Claude Code session](../getting-started.md#every-claude-code-session-joins-by-itself) | "join every new session", "stop joining new sessions automatically" | Settings → New sessions → Join every Claude Code session | Settings → Join every Claude Code session | Settings → Join every Claude Code session |
| [OpenAI models from another host](openai-url.md#turn-it-on) | no | no: set in `config.json` | no | no |

Settings in the apps is the ••• button at the top (on the Mac also ⌘,). Call and File are menus in the Mac's menu bar.
On a narrow page, the sessions and Settings are behind the Sessions button.

## Labs

Settings → Labs holds features still taking shape: **Meeting mode**, **People on this machine** (inviting people to a
[shared machine](../multi-machine.md#a-shared-machine)) and **Challenge me**. Each has a switch on the page, the iPhone
and the Mac, saved on your computer. It changes from the computer's own Pointe page, the owner's apps, or a terminal:
`pointe labs` lists them, `pointe labs on meeting` (or `people`, `challenge`) turns one on, `off` turns it off. A page
opened from elsewhere (over the private network) shows them without the switch.

- **A new install** has all three off. Their buttons, menu items and settings are hidden, and asking by voice, by a
  script or from an older app gets one sentence that says where to turn it on.
- **An install where this Pointe has run before** (it answered someone there, or it has its record, `journal.jsonl`,
  which any start writes) has all three on, so nobody loses a button they had.
- **Turning meeting mode or challenge off** ends nothing that runs: a meeting or a challenge still ends from its own
  button.
- **Turning people off** signs out every person already invited, as `pointe people remove` does (their links close and
  their keys are deleted), and ends an invite code that is out, so it cannot add anybody later. Turning it on again
  brings nobody back: invite each again. Your own linked machines stay linked and listed under People whatever the
  switch says; with no person invited, the warning about people and their settings go. On a machine where People was
  already off before this version, the people invited then are signed out when Pointe starts.
- Linking another machine of your own (`pointe people invite <name> --mine`) is never refused.

Each Labs feature with a page of its own:

| Feature | In one line |
|---|---|
| [Meeting mode](meeting-mode.md) | Notes, lookups and a raised hand in a meeting, with consent and no sends; in Labs |
| [Challenge me](challenge.md) | The voice argues against your plan, grounded in your sessions, and cannot send; in Labs |

The rule and its tests: `pointe/labs.py`, `tests/test_labs.py`, `tests/test_labs_page.py`; the apps: `Labs.swift`,
`LabsTests`, `LabsUITests` and the Mac's `MacFlowsUITests`; the Linux hub end to end turns one off and on with `pointe labs`.

## Core

Always on, and described elsewhere:

- **Several sessions, one voice.** Say a session's name to talk to it, ask "by the way" questions, choose All sessions,
  One session or Some sessions: [What it does](../../README.md#what-it-does), and the targeting rule in
  [How it works](../how-it-works.md#rules-enforced-in-code). A focus speaks only about the sessions in it; the others'
  news waits as a count on the screen: [A focus](../how-it-works.md#a-focus-speaks-about-its-sessions).
- **Approvals.** A spoken yes approves only right after the daemon's own read-out; a tap always works:
  [Approvals, exactly](../how-it-works.md#approvals-exactly).
- **The live transcript, typing and correcting.** The conversation as it happens, Type instead of talking (Enter sends;
  Shift+Enter, Option+Enter on the Mac, or New line on the iPhone starts a new line, and the line breaks reach the
  session), and a fix to what was heard: [What it does](../../README.md#what-it-does); what a fix teaches is in
  [Self-learning vocabulary](vocabulary.md).
- **Turn taking.** "Don't interrupt me" holds the voice until "go ahead"; Settings → Wait before answering sets how long a
  pause ends your sentence: [design/turn-taking.md](../design/turn-taking.md).
- **Machines.** Sessions on your other Macs and Linux machines on the same voice: [Machines](../multi-machine.md).
- **Harnesses.** Claude Code, OpenCode and Codex, and how to add another: [Harnesses](../harnesses.md).

The rest of the core, which these build on:

- [How it works](../how-it-works.md): the pipeline, the rules enforced in code, echo handling.
- [Connect your phone](../phone.md): routes and pairing; [The iPhone app](../iphone-app.md): building it, alerts and the Apple Watch.
- [The Mac app](../mac-app.md): the menu bar item, the window, the menus and their keys.
- [Security](../../SECURITY.md): the threat model and what each route and key can do.

