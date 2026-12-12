# Parity matrix

Written by `python3 tools/parity.py` from the code of the four surfaces; do not edit by hand. The Linux hub
serves the page: its column is the page's unless a row or a Mac-only branch (at the end) says otherwise.
`tests/test_parity_matrix.py` fails when this file is stale, and when a feature is missing from a surface
without a reason. What the rows mean, how the scan works and the component spec: [parity.md](parity.md).

## Counts

| Surface | yes | partial | no | n/a (bound to another surface) |
|---|---|---|---|---|
| Page | 171 | 0 | 0 | 33 |
| iPhone | 179 | 0 | 0 | 25 |
| Mac | 190 | 0 | 0 | 14 |
| Linux hub | 171 | 0 | 0 | 33 |

Before this work (a pre-release build (2026-11-21)), by the same scan:

| Surface | yes | partial | no | n/a |
|---|---|---|---|---|
| Page | 73 | 0 | 1 | 14 |
| iPhone | 79 | 0 | 1 | 8 |
| Mac | 43 | 0 | 40 | 5 |
| Linux hub | not a surface then | | | |

## The call

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Connect, Try again, Cancel and Hang up, with the reason a call did not start <br>`call.connect` | yes `ui.html:1961` | yes `apps/PointeKit/Sources/PointeUI/Connect.swift:211` | yes `apps/PointeKit/Sources/PointeUI/Connect.swift:211` | yes (the page) |
| With no model key, Add a voice in place of Connect: the key window on the Mac, looked for again in front <br>`call.add-voice` | yes `ui.html:3328` | n/a | yes `apps/PointeKit/Sources/PointeUI/Connect.swift:23` | yes (the page) |
| A dropped call is redialled; a refused or idle-ended one is not, and says why <br>`call.redial` | yes `ui.html:3495` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:201` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:201` | yes (the page) |
| A dropped link comes back on the same call: its token in the hello, the copy while it does <br>`call.resume` | yes `ui.html:3461` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:211` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:211` | yes (the page) |
| The state line: listening, speaking, muted, holding, reconnecting <br>`call.state` | yes `ui.html:1920` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2555` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2555` | yes (the page) |
| Mute and unmute the microphone <br>`call.mute` | yes `ui.html:2053` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:247` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:247` | yes (the page) |
| An AirPods press talks or mutes <br>`ios.airpods` | n/a | yes `apps/PointeKit/Sources/PointeUI/AirPods.swift:12` | yes `apps/PointeKit/Sources/PointeUI/AirPods.swift:10` | n/a |
| The conversation, newest line followed <br>`call.transcript` | yes `ui.html:1301` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:571` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:571` | yes (the page) |
| A New pill when lines arrive while you read further up <br>`call.new-pill` | yes `ui.html:1969` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:599` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:599` | yes (the page) |
| Your words as you speak them <br>`call.hearing` | yes `ui.html:2030` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:154` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:154` | yes (the page) |
| Type instead of talking <br>`call.type` | yes `ui.html:2031` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:270` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:270` | yes (the page) |
| A new line in a typed message: Enter sends; Shift+Enter, Option+Enter, or New line on the iPhone <br>`call.newline` | yes `ui.html:4267` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:299` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:275` | yes (the page) |
| A typed line shows at once, Sending then Sent; one the Mac did not take can be sent again <br>`call.type-sending` | yes `ui.html:4226` | yes `apps/PointeKit/Sources/PointeUI/Outbox.swift:71` | yes `apps/PointeKit/Sources/PointeUI/Outbox.swift:71` | yes (the page) |
| Fix what was heard in a line of yours <br>`call.correct` | yes `ui.html:4217` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:218` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:218` | yes (the page) |
| Clean up my words <br>`call.polish` | yes `ui_quick.html:125` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:210` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:210` | yes (the page) |
| The daemon's last problem (a refused key, a vendor down) on screen <br>`call.problem` | yes `ui.html:1929` | yes `apps/PointeKit/Sources/PointeKit/NewSession.swift:168` | yes `apps/PointeKit/Sources/PointeKit/NewSession.swift:168` | yes (the page) |
| Hebrew lines read right to left <br>`call.rtl` | yes `ui.html:1358` | yes `apps/PointeKit/Sources/PointeUI/TextDirection.swift:6` | yes `apps/PointeKit/Sources/PointeUI/TextDirection.swift:6` | yes (the page) |
| A web address in a reply is a link to tap, shown short <br>`call.reply-links` | yes `ui.html:2186` | yes `apps/PointeKit/Sources/PointeUI/Links.swift:194` | yes `apps/PointeKit/Sources/PointeUI/Links.swift:194` | yes (the page) |
| How full the voice model's context is <br>`call.context` | yes `ui.html:1316` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:513` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:513` | yes (the page) |
| Recent requests and where each went <br>`call.recent` | yes `ui.html:1311` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:377` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:377` | yes (the page) |
| A line while the Mac keeps itself awake for a call from another device <br>`call.keep-awake` | n/a | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:689` | n/a | n/a |

## Push to talk and turn taking

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Microphone: Always on or Push to talk <br>`talk.mode` | yes `ui.html:1447` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:147` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:147` | yes (the page) |
| The microphone at hand: the switch over the mic, or on the Mac a chip in the quick row <br>`talk.switch` | yes `ui.html:2050` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:152` | yes `apps/macos/PointeMac/Panels.swift:141` | yes (the page) |
| Talk button: Hold to talk or Tap to talk <br>`talk.style` | yes `ui.html:1449` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:156` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:156` | yes (the page) |
| The mic is the talk button: hold it, or tap it <br>`talk.ring` | yes `ui.html:1955` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:281` | yes `apps/macos/PointeMac/AppModel.swift:762` | yes (the page) |
| A draft of what a press has heard so far <br>`talk.draft` | yes `ui.html:2030` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:544` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:544` | yes (the page) |
| Why the Mac closed a press by itself (held too long, no audio) <br>`talk.closed-why` | yes `ui.html:6290` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:34` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:34` | yes (the page) |
| Talk without touching the screen: a key, a system-wide shortcut, or the Action button <br>`talk.key` | yes `ui.html:1450` | yes `apps/ios/PointeShared/TalkIntents.swift:13` | yes `apps/macos/PointeMac/HotKey.swift:5` | yes (the page) |
| Skip from any app: a system-wide shortcut, set in Settings <br>`skip.key` | n/a | n/a | yes `apps/macos/PointeMac/AppModel.swift:109` | n/a |
| Wait before answering: Quick, Normal or Patient <br>`talk.patience` | yes `ui.html:1719` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:162` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:162` | yes (the page) |
| Hold mode ("don't interrupt me"): quiet until you release it <br>`talk.hold` | yes `ui.html:3370` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:27` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:27` | yes (the page) |

## Quick settings

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Reply length: Brief, Concise, Detailed or Thorough, a tap away, with a line on what each does <br>`quick.length` | yes `ui_quick.html:114` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:243` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:386` | yes (the page) |
| Speaking speed, 0.8× to 1.5×, this device's own, on every voice: Pointe makes it itself, with the pitch kept <br>`quick.speed` | yes `ui_quick.html:117` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:254` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:406` | yes (the page) |
| Clean up my words and Whisper as switches in the row, their state never colour alone <br>`quick.toggles` | yes `ui_quick.html:125` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:264` | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:410` | yes (the page) |
| A change by voice glows on its chip <br>`quick.glow` | yes `ui_quick.html:187` | n/a | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:345` | yes (the page) |
| On a narrow screen the row keeps its values: the page moves it to More, the Mac drops the words <br>`quick.narrow` | yes `ui.html:6469` | n/a | yes `apps/macos/PointeMac/Bubble.swift:226` | yes (the page) |
| A Quick button in the iPhone's header, with a dot while a quick setting is off its default <br>`quick.button` | n/a | yes `apps/PointeKit/Sources/PointeUI/QuickSettings.swift:217` | n/a | n/a |
| The Voice menu: ⌘1 to ⌘4 reply length, ⌥⌘1 to ⌥⌘8 speed, ⇧⌘K clean up my words <br>`quick.keys` | n/a | n/a | yes `apps/macos/PointeMac/PointeMacApp.swift:95` | n/a |

## Sessions and machines

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Sessions, grouped by machine, with each one's agent and state <br>`sessions.list` | yes `ui.html:1285` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:185` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:185` | yes (the page) |
| Focus on a session <br>`sessions.switch` | yes `ui.html:4056` | yes `apps/PointeKit/Sources/PointeUI/API.swift:785` | yes `apps/PointeKit/Sources/PointeUI/API.swift:785` | yes (the page) |
| All sessions or One session mode <br>`sessions.mode` | yes `ui.html:1292` | yes `apps/PointeKit/Sources/PointeUI/API.swift:823` | yes `apps/PointeKit/Sources/PointeUI/API.swift:823` | yes (the page) |
| Session mode holds the other sessions' news: a quiet count, the list, Tell me <br>`sessions.held` | yes `ui.html:1925` | yes `apps/PointeKit/Sources/PointeUI/Held.swift:62` | yes `apps/PointeKit/Sources/PointeUI/Held.swift:62` | yes (the page) |
| Rename a session <br>`sessions.rename` | yes `ui.html:4035` | yes `apps/PointeKit/Sources/PointeUI/API.swift:791` | yes `apps/PointeKit/Sources/PointeUI/API.swift:791` | yes (the page) |
| Disconnect a session from the voice <br>`sessions.disconnect` | yes `ui.html:4352` | yes `apps/PointeKit/Sources/PointeUI/API.swift:788` | yes `apps/PointeKit/Sources/PointeUI/API.swift:788` | yes (the page) |
| Show only one machine's sessions <br>`sessions.filter` | yes `ui.html:1300` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:719` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:719` | yes (the page) |
| Start a new session: agent, folder, machine, name, first prompt <br>`sessions.new` | yes `ui.html:1850` | yes `apps/PointeKit/Sources/PointeUI/NewSession.swift:78` | yes `apps/PointeKit/Sources/PointeUI/NewSession.swift:78` | yes (the page) |
| The read-back card of a session asked for by voice: Start or Cancel <br>`sessions.new.readback` | yes `ui.html:2021` | yes `apps/PointeKit/Sources/PointeUI/NewSession.swift:220` | yes `apps/PointeKit/Sources/PointeUI/NewSession.swift:220` | yes (the page) |
| Add sessions already open, or reopen one from this week: search, by machine and agent <br>`sessions.add` | yes `ui.html:1865` | yes `apps/PointeKit/Sources/PointeUI/AddSessions.swift:14` | yes `apps/PointeKit/Sources/PointeUI/AddSessions.swift:14` | yes (the page) |
| The read-back card of sessions asked for by voice: Join, Reopen or Cancel <br>`sessions.add.readback` | yes `ui.html:2022` | yes `apps/PointeKit/Sources/PointeUI/AddSessions.swift:130` | yes `apps/PointeKit/Sources/PointeUI/AddSessions.swift:130` | yes (the page) |
| Which folders a new session may start in <br>`sessions.new.folders` | yes `ui.html:1751` | n/a | yes `apps/macos/PointeMac/MacSettings.swift:109` | yes (the page) |
| Permissions for new sessions: Skip permission prompts (default) or Ask before actions <br>`sessions.new.permissions` | yes `ui.html:1747` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:240` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:240` | yes (the page) |
| Join every Claude Code session: Settings → New sessions, on by default, so each session joins as it starts and stays itself after a resume, /clear or compaction <br>`sessions.auto_join.setting` | yes `ui.html:1743` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:230` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:230` | yes (the page) |
| The risk line under a start, the first time a session skips permission prompts <br>`sessions.new.notice` | yes `ui.html:2791` | yes `apps/PointeKit/Sources/PointeKit/NewSession.swift:153` | yes `apps/PointeKit/Sources/PointeKit/NewSession.swift:153` | yes (the page) |
| Machines on this voice: online, sessions, round trip, key fingerprint <br>`machines.list` | yes `ui.html:1578` | yes `apps/PointeKit/Sources/PointeUI/Settings.swift:10` | yes `apps/PointeKit/Sources/PointeUI/Settings.swift:10` | yes (the page) |
| Invite a machine with a one-time code, cancel it, revoke a machine <br>`machines.invite` | yes `ui.html:1590` | yes `apps/PointeKit/Sources/PointeUI/Settings.swift:195` | yes `apps/PointeKit/Sources/PointeUI/Settings.swift:195` | yes (the page) |
| Add a machine somebody invited you to, from its owner's line: paste it (the iPhone also scans it) <br>`machines.add` | yes `ui.html:1596` | yes `apps/PointeKit/Sources/PointeUI/AddMachine.swift:137` | yes `apps/PointeKit/Sources/PointeUI/AddMachine.swift:137` | yes (the page) |
| Once after a machine is added: which services your voice sends its transcripts to, until OK <br>`machines.disclosure` | yes `ui.html:1606` | yes `apps/PointeKit/Sources/PointeUI/AddMachine.swift:116` | yes `apps/PointeKit/Sources/PointeUI/AddMachine.swift:116` | yes (the page) |
| Agents built on agent frameworks on this voice: kind, address, whether each answers <br>`agents.list` | yes `ui.html:1654` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:192` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:192` | yes (the page) |
| Connect an agent: OpenClaw, Hermes, any A2A or OpenAI-compatible agent; its credential goes to the Keychain <br>`agents.add` | yes `ui.html:1658` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:335` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:335` | yes (the page) |
| Remove an agent and its saved credential, after a confirm <br>`agents.remove` | yes `ui.html:5440` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:249` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:249` | yes (the page) |
| Once after an agent is added: which services hear what it says, until OK <br>`agents.disclosure` | yes `ui.html:1667` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:211` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:211` | yes (the page) |
| Settings, Agents: agents on or off, saved on the Mac; says so when POINTE_AGENTS decides instead <br>`agents.setting` | yes `ui.html:1651` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:296` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:296` | yes (the page) |
| Connect an agent, offered while none is connected: the page's first screen, the apps' Settings <br>`agents.connect` | yes `ui.html:1966` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:299` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:299` | yes (the page) |
| Settings, Labs: meeting mode, people on this machine and challenge, each switched on your computer; off, its way in is hidden <br>`labs.settings` | yes `ui.html:1802` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:343` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:343` | yes (the page) |
| A direct conversation with an agent: her name as the header and what she is doing (speaking, working with the time and the tool, listening) <br>`direct.screen` | yes `ui_direct.html:106` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:22` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:22` | yes (the page) |
| Her reply as she wrote it, sentence by sentence, with the one being said marked and the ones not heard dimmed <br>`direct.words` | yes `ui_direct.html:169` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:422` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:422` | yes (the page) |
| The part of a reply that is on screen, not read aloud; a reply whose stop was not confirmed is shown, never read <br>`direct.on-screen` | yes `ui_direct.html:177` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:389` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:389` | yes (the page) |
| Stop: her voice if she is speaking, her work if she is working <br>`direct.stop` | yes `ui_direct.html:123` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:38` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:38` | yes (the page) |
| Again: her last reply once more, with no new turn <br>`direct.again` | yes `ui_direct.html:123` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:62` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:62` | yes (the page) |
| Continue a reply that was cut, from the first sentence not heard <br>`direct.continue` | yes `ui_direct.html:200` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:379` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:379` | yes (the page) |
| Back: leave the conversation for all sessions <br>`direct.back` | yes `ui_direct.html:123` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:109` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:109` | yes (the page) |
| Back to Pointe from the keyboard: ⌘[ <br>`direct.back-key` | n/a | n/a | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:284` | n/a |
| A word Pointe caught as a command, with Send to <agent> instead <br>`direct.caught` | yes `ui_direct.html:119` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:267` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:267` | yes (the page) |
| Your own words to the agent, as you said them, above the reply they got <br>`direct.mine` | n/a | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:53` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:53` | n/a |
| In a conversation the other sessions' updates wait in one quiet strip, with Tell me <br>`direct.held` | yes `ui.html:1925` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:143` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:143` | yes (the page) |
| In a conversation a request is Pointe's to ask: Pointe asks, No, Yes once, and the words for a yes for this session where the Mac allows one <br>`direct.approval` | yes `ui_direct.html:101` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2607` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2607` | yes (the page) |
| An open microphone with no voice lock, in a conversation: said once, with Hold to talk and Only when I say Pointe <br>`direct.mic-notice` | yes `ui_direct.html:111` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:222` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:222` | yes (the page) |
| A Hebrew reply reads from the right, each line of the screen part in its own direction <br>`direct.rtl` | yes `ui_direct.html:167` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:368` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:368` | yes (the page) |
| A tap on an agent opens the conversation with it: its row, and Talk in Settings, Agents <br>`direct.tap` | yes `ui.html:4056` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:277` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:277` | yes (the page) |
| From an agent's replies (a tap on "<agent> replied") into the conversation; on a call the tap opens it at once <br>`direct.reply-talk` | n/a | yes `apps/PointeKit/Sources/PointeUI/AgentReply.swift:112` | yes `apps/PointeKit/Sources/PointeUI/AgentReply.swift:112` | n/a |
| pointe://talk/<agent> asks "Talk to <agent>?" and enters on a tap; a link never enters or dials by itself <br>`direct.link` | n/a | yes `apps/PointeKit/Sources/PointeUI/PointeRoot.swift:119` | n/a | n/a |
| Talk to <agent> from Siri, Shortcuts and the Action button <br>`direct.intent` | n/a | yes `apps/ios/Pointe/TalkIntent.swift:32` | n/a | n/a |
| Talk to <agent> from the menu bar item and the Call menu <br>`direct.menu` | n/a | n/a | yes `apps/macos/PointeMac/PointeMacApp.swift:273` | n/a |
| The Lock Screen and the Dynamic Island in a conversation: With <agent>, Stop, the talk button, Back <br>`direct.live-activity` | n/a | yes `apps/ios/PointeWidget/TalkLiveActivity.swift:110` | n/a | n/a |
| An agent's conversation profile: name, refer, voice, speed, language, length, style, call me, long replies, code, pipe, the stricter choices <br>`profile.editor` | yes `ui_direct.html:252` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:359` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:359` | yes (the page) |
| The exact brief the agent receives, how its framework gets it, and how often it followed it <br>`profile.brief` | yes `ui_direct.html:312` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:509` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:509` | yes (the page) |
| Copy for AGENTS.md: the brief as text to paste into the agent's own instructions <br>`profile.copy` | yes `ui_direct.html:315` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:519` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:519` | yes (the page) |
| A change the Mac does not take is said in the Mac's own words; a choice goes back, typed words stay <br>`profile.refusal` | yes `ui_direct.html:351` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:406` | yes `apps/PointeKit/Sources/PointeUI/AgentProfile.swift:406` | yes (the page) |
| The profile opens from the agent's row in Settings, Agents, and from the conversation <br>`profile.open` | yes `ui_direct.html:224` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:283` | yes `apps/PointeKit/Sources/PointeUI/Agents.swift:283` | yes (the page) |
| What a voice-only control did stays on screen: keep quiet, send it anyway, a busy session, a relay's read-back <br>`voice.lines` | yes `ui.html:1928` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:445` | yes `apps/PointeKit/Sources/PointeUI/DirectView.swift:445` | yes (the page) |
| Whose a machine and a session is, shown only where it is not yours <br>`machines.owner` | yes `ui.html:2510` | yes `apps/PointeKit/Sources/PointeUI/People.swift:389` | yes `apps/PointeKit/Sources/PointeUI/People.swift:389` | yes (the page) |
| Mine: show only your own sessions, while somebody else's are in your voice <br>`sessions.mine` | yes `ui.html:2463` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:727` | yes `apps/PointeKit/Sources/PointeUI/Sessions.swift:727` | yes (the page) |
| Invite a person to this machine: a name, talk or watch only, a one-time line and its code; cancel it <br>`people.invite` | yes `ui.html:1630` | yes `apps/PointeKit/Sources/PointeUI/PeopleSheet.swift:155` | yes `apps/PointeKit/Sources/PointeUI/PeopleSheet.swift:155` | yes (the page) |
| Change what a person may do: talk to the sessions, or watch only <br>`people.grant` | yes `ui.html:5943` | yes `apps/PointeKit/Sources/PointeUI/People.swift:185` | yes `apps/PointeKit/Sources/PointeUI/People.swift:185` | yes (the page) |
| Remove a person from this machine, after a confirm <br>`people.remove` | yes `ui.html:5952` | yes `apps/PointeKit/Sources/PointeUI/People.swift:187` | yes `apps/PointeKit/Sources/PointeUI/People.swift:187` | yes (the page) |
| Private: keep a session of this machine to yourself, or share it with people again <br>`sessions.private` | yes `ui.html:1907` | yes `apps/PointeKit/Sources/PointeUI/People.swift:200` | yes `apps/PointeKit/Sources/PointeUI/People.swift:200` | yes (the page) |
| What people can do on this machine: approve requests, start sessions, how their sessions start <br>`people.settings` | yes `ui.html:1638` | yes `apps/PointeKit/Sources/PointeUI/People.swift:190` | yes `apps/PointeKit/Sources/PointeUI/People.swift:190` | yes (the page) |
| Start a session on a machine somebody invited you to: its folders, whose it is, how it starts sessions <br>`sessions.new.there` | yes `ui.html:2852` | yes `apps/PointeKit/Sources/PointeUI/API.swift:834` | yes `apps/PointeKit/Sources/PointeUI/API.swift:834` | yes (the page) |

## Approvals and alerts

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| A permission request as a card with the exact request, Deny and Approve <br>`approve.card` | yes `ui.html:2020` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2571` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2571` | yes (the page) |
| A request somebody else is asked first for: who and how long, Approve only once it is yours, and who answered <br>`approve.asked` | yes `ui.html:5640` | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:149` | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:149` | yes (the page) |
| Any request can be approved by a spoken yes: read out short or word for word; the card says which (a secret is never said: tap) <br>`approve.voice` | yes `ui.html:3251` | yes `apps/PointeKit/Sources/PointeUI/API.swift:595` | yes `apps/PointeKit/Sources/PointeUI/API.swift:595` | yes (the page) |
| Approve asks that it is you: Face ID on the phone, Touch ID or the password on the Mac <br>`approve.owner` | n/a | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:1457` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:1457` | n/a |
| How many more requests wait <br>`approve.more` | yes `ui.html:3237` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:890` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:890` | yes (the page) |
| A request whose machine went offline says it is back in its terminal <br>`approve.offline` | yes `ui.html:2465` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2629` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2629` | yes (the page) |
| A notification when a session needs you and you are not looking <br>`alerts.notify` | yes `ui.html:6506` | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:240` | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:240` | yes (the page) |
| Approve from notifications, as a setting <br>`alerts.approve` | yes `ui.html:1769` | yes `apps/PointeKit/Sources/PointeUI/API.swift:521` | yes `apps/PointeKit/Sources/PointeUI/API.swift:521` | yes (the page) |
| Deny and Approve on the notification itself <br>`alerts.actions` | n/a | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:321` | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:321` | n/a |
| An agent replied with no call up: one notification, and a tap opens its replies <br>`alerts.agent-reply` | yes `ui.html:6508` | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:436` | yes `apps/PointeKit/Sources/PointeUI/Alerts.swift:436` | yes (the page) |
| ntfy, Telegram and webhook messages while you are away from the computer <br>`alerts.sinks` | yes `ui_sinks.html:14` | n/a | n/a | yes (the page) |
| Alerts keep arriving while the app is in the background <br>`alerts.background` | n/a | yes `apps/ios/Pointe/PointeApp.swift:17` | yes `apps/macos/PointeMac/PointeMacApp.swift:24` | n/a |

## Brain dump and challenge

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Brain dump: think aloud, the thoughts listed, Done or Discard <br>`dump.panel` | yes `ui.html:2000` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:127` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:127` | yes (the page) |
| Review the structured prompt: edit, pick who gets it, send <br>`dump.review` | yes `ui.html:1389` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:300` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:300` | yes (the page) |
| Add more, or have it read back, before sending <br>`dump.more` | yes `ui.html:1400` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:302` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:302` | yes (the page) |
| Challenge the plan from the review <br>`dump.challenge` | yes `ui.html:1402` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:304` | yes `apps/PointeKit/Sources/PointeUI/BrainDump.swift:304` | yes (the page) |
| Challenge (devil's advocate): the items, the plan, End <br>`challenge.panel` | yes `ui.html:1989` | yes `apps/PointeKit/Sources/PointeUI/Challenge.swift:76` | yes `apps/PointeKit/Sources/PointeUI/Challenge.swift:76` | yes (the page) |

## Meetings

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Start a meeting: mode, context, sessions that may be asked, consent <br>`meeting.start` | yes `ui.html:1349` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:132` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:132` | yes (the page) |
| Listening or Participating, switched during the meeting <br>`meeting.mode` | yes `ui.html:1948` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:231` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:231` | yes (the page) |
| The notes feed, filtered by kind, and the transcript <br>`meeting.notes` | yes `ui.html:1986` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:419` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:419` | yes (the page) |
| A raised hand: let it speak, later, or type it <br>`meeting.hand` | yes `ui.html:1973` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:373` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:373` | yes (the page) |
| Name the speakers; "that was me" <br>`meeting.speakers` | yes `ui.html:1946` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:703` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:703` | yes (the page) |
| Ask or add context during the meeting, and look a note up <br>`meeting.ask` | yes `ui.html:1987` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:633` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:633` | yes (the page) |
| End: the summary, export notes (with the transcript), send the action items, discard <br>`meeting.end` | yes `ui.html:1374` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:751` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:751` | yes (the page) |
| Meeting settings: default mode, lookups, consent, notes language <br>`meeting.settings` | yes `ui.html:1696` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:874` | yes `apps/PointeKit/Sources/PointeUI/Meeting.swift:874` | yes (the page) |

## Briefings, whisper, drive

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Briefing: what happened since, play, stop, length <br>`briefing.sheet` | yes `ui.html:1817` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:187` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:187` | yes (the page) |
| A ready briefing offers itself; playing, it has its own bar <br>`briefing.ready` | yes `ui.html:2025` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:166` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:166` | yes (the page) |
| A scheduled briefing: days, time, length, skip when empty <br>`briefing.schedule` | yes `ui.html:1687` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:312` | yes `apps/PointeKit/Sources/PointeUI/Briefing.swift:312` | yes (the page) |
| Night shift: tasks for the sessions, the hours and the message budget, Start <br>`night.start` | yes `ui.html:1876` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:16` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:16` | yes (the page) |
| The read-back card of a night shift asked for by voice: Start or Cancel <br>`night.readback` | yes `ui.html:2023` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:216` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:216` | yes (the page) |
| A running night shift: tasks done, the blocked count, Stop <br>`night.status` | yes `ui.html:2024` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:168` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:168` | yes (the page) |
| The night's ledger: decisions, questions, done, blocked with the exact request, in flight <br>`night.ledger` | yes `ui.html:1892` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:253` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:253` | yes (the page) |
| Alerts about a night shift's blockers: off unless asked for <br>`night.notify` | yes `ui.html:1887` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:116` | yes `apps/PointeKit/Sources/PointeUI/NightShift.swift:116` | yes (the page) |
| Whisper: short quiet replies, with the notes it held back <br>`whisper` | yes `ui.html:2068` | yes `apps/PointeKit/Sources/PointeUI/Whisper.swift:61` | yes `apps/PointeKit/Sources/PointeUI/Whisper.swift:61` | yes (the page) |
| Mute Pointe: one button beside the status line, every reply as text, each device's own choice <br>`mute` | yes `ui.html:1920` | yes `apps/PointeKit/Sources/PointeUI/Mute.swift:71` | yes `apps/PointeKit/Sources/PointeUI/Mute.swift:71` | yes (the page) |
| Muted, the state line says Writing… where it would say Speaking… <br>`mute.writing` | yes `ui.html:3871` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:30` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:30` | yes (the page) |
| Muting mid-reply stops what the device still holds to play <br>`mute.cut` | yes `ui_mute.html:53` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:250` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:250` | yes (the page) |
| The status line says Thinking… from the end of the turn until the reply <br>`thinking` | yes `ui_thinking.html:20` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:32` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:32` | yes (the page) |
| The status line names the session that has the request: "billing is working…" <br>`thinking.working` | yes `ui_thinking.html:21` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:41` | yes `apps/PointeKit/Sources/PointeUI/CallTitle.swift:41` | yes (the page) |
| The call's own link says the turn was taken: Thinking… without waiting for a status <br>`thinking.link` | yes `ui.html:3475` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:704` | yes `apps/PointeKit/Sources/PointeUI/Call.swift:704` | yes (the page) |
| The state's dot tells thinking, speaking and working apart by motion, and Reduce Motion stops it <br>`thinking.motion` | yes `ui_thinking.html:13` | yes `apps/PointeKit/Sources/PointeUI/Thinking.swift:60` | yes `apps/PointeKit/Sources/PointeUI/Thinking.swift:60` | yes (the page) |
| Session tones: a setting, off by default, and a session's row names its tone <br>`tones` | yes `ui.html:1733` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:188` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:188` | yes (the page) |
| Voices: what the voice in use can do; what it cannot is greyed, with one line of reason and the vendor key that does it best <br>`voices.features` | yes `ui.html:1538` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:311` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:311` | yes (the page) |
| Voices: Pointe's voice for each language and a voice for each agent, chosen from a cast, with favourites first <br>`voices.choose` | yes `ui.html:1522` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:449` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:449` | yes (the page) |
| Voices: Pointe's Hebrew voice is greyed on a voice with no Hebrew, with the key that brings one <br>`voices.hebrew` | yes `ui_voices.html:165` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:628` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:628` | yes (the page) |
| Voices: two who sound alike in one call are named, with Pick for me; nothing is blocked <br>`voices.alike` | yes `ui.html:1534` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:587` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:587` | yes (the page) |
| Voices: where voices come from, the vendors compared by Hebrew, first sound and price <br>`voices.vendors` | yes `ui.html:1540` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:696` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:696` | yes (the page) |
| Voices: each voice says the sample line before you choose, made with your own key and kept <br>`voices.previews` | yes `ui_voices.html:243` | yes `apps/PointeKit/Sources/PointeUI/API.swift:995` | yes `apps/PointeKit/Sources/PointeUI/API.swift:995` | yes (the page) |
| Voices: All voices, the vendor's own list with your own voices first, and a search <br>`voices.all` | yes `ui_voices.html:188` | yes `apps/PointeKit/Sources/PointeUI/API.swift:990` | yes `apps/PointeKit/Sources/PointeUI/API.swift:990` | yes (the page) |
| Voices: one picker for every screen that names a voice (the Voices sheet, an agent's profile) <br>`voices.field` | yes `ui_voices.html:217` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:368` | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:368` | yes (the page) |
| Voices: speak with another vendor from the next call <br>`voices.vendor` | yes `ui_voices.html:209` | n/a | yes `apps/PointeKit/Sources/PointeUI/Voices.swift:704` | yes (the page) |
| Only when I say Pointe: the microphone setting between Always on and push to talk, and the state line says how to talk <br>`mic.addressed` | yes `ui.html:2049` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:145` | yes `apps/PointeKit/Sources/PointeUI/BottomBar.swift:145` | yes (the page) |
| The approvals record: each answer that went through Pointe, when, by voice or tap, the exact request, the voice lock's score <br>`approvals.record` | yes `ui.html:1786` | yes `apps/PointeKit/Sources/PointeUI/Approvals.swift:95` | yes `apps/PointeKit/Sources/PointeUI/Approvals.swift:95` | yes (the page) |
| Never approve for the whole session: Settings → Permissions, off by default, so a scoped yes (“yes for this session”) is allowed <br>`approvals.scoped.setting` | yes `ui.html:1779` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:261` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:261` | yes (the page) |
| What a scoped yes approves again: a line per request, how often, and Stop <br>`approvals.scoped.card` | yes `ui.html:5674` | yes `apps/PointeKit/Sources/PointeUI/ScopedYes.swift:32` | yes `apps/PointeKit/Sources/PointeUI/ScopedYes.swift:32` | yes (the page) |
| The approvals record names an approval a scoped yes gave <br>`approvals.scoped.record` | yes `ui_approvals.html:31` | yes `apps/PointeKit/Sources/PointeUI/Approvals.swift:54` | yes `apps/PointeKit/Sources/PointeUI/Approvals.swift:54` | yes (the page) |
| Reduce Motion: no animation runs, no symbol pulses and no scroll glides <br>`a11y.motion` | yes `ui.html:1231` | yes `apps/PointeKit/Sources/PointeUI/Motion.swift:30` | yes `apps/PointeKit/Sources/PointeUI/Motion.swift:30` | yes (the page) |
| A screen reader hears the state line as one element, with the line under it <br>`a11y.state` | yes `ui.html:1923` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2554` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2554` | yes (the page) |
| A session's agent is its name in plain text, read as "runs on Codex" <br>`a11y.agent` | yes `ui.html:2679` | yes `apps/PointeKit/Sources/PointeUI/Brand.swift:181` | yes `apps/PointeKit/Sources/PointeUI/Brand.swift:181` | yes (the page) |
| The call bubble and the menu bar item show thinking <br>`thinking.bubble` | n/a | n/a | yes `apps/macos/PointeMac/Bubble.swift:316` | n/a |
| The waiting sound: a setting, on by default <br>`thinking.cue` | yes `ui.html:1725` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:172` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:172` | yes (the page) |
| Progress updates while a session works: a setting, off by default <br>`progress` | yes `ui.html:1729` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:180` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:180` | yes (the page) |
| Skip what Pointe is saying: one button beside the status line, after the mute button, only while it speaks <br>`skip` | yes `ui.html:1921` | yes `apps/PointeKit/Sources/PointeUI/Skip.swift:18` | yes `apps/PointeKit/Sources/PointeUI/Skip.swift:18` | yes (the page) |
| Skipping stops what the device still holds to play <br>`skip.cut` | yes `ui_skip.html:24` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2202` | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:2202` | yes (the page) |
| The conversation's text can be selected and copied <br>`talk.copy` | yes `ui.html:524` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:94` | yes `apps/PointeKit/Sources/PointeUI/Conversation.swift:94` | yes (the page) |
| Drive mode on screen: the one line, the request, Stop <br>`drive.screen` | yes `ui.html:2014` | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:87` | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:87` | yes (the page) |
| Turn drive mode on from the screen <br>`drive.start` | n/a | yes `apps/PointeKit/Sources/PointeUI/CallView.swift:646` | n/a | n/a |
| Offer drive mode when the phone is in a car <br>`drive.suggest` | n/a | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:229` | n/a | n/a |

## Voice lock, dictionary, conflicts, show

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Voice lock: which actions only your voice may do <br>`lock.level` | yes `ui.html:1567` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:181` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:181` | yes (the page) |
| Teach Pointe your voice, per device, and delete a voiceprint <br>`lock.enrol` | yes `ui.html:1559` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:122` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:122` | yes (the page) |
| The invite to teach Pointe your voice: after the first hello, and once after a fallback; Skip <br>`lock.invite` | yes `ui.html:2027` | yes `apps/PointeKit/Sources/PointeUI/VoiceInvite.swift:41` | yes `apps/PointeKit/Sources/PointeUI/VoiceInvite.swift:41` | yes (the page) |
| What the lock ignored, and the note after three unsure yeses <br>`lock.ignored` | yes `ui.html:1837` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:219` | yes `apps/PointeKit/Sources/PointeUI/VoiceLock.swift:219` | yes (the page) |
| Dictionary: the terms, add, edit, delete, suggestions, learn from fixes <br>`dictionary.sheet` | yes `ui.html:1681` | yes `apps/PointeKit/Sources/PointeUI/Vocabulary.swift:139` | yes `apps/PointeKit/Sources/PointeUI/Vocabulary.swift:139` | yes (the page) |
| A term learned during the call shows, with Undo <br>`dictionary.toast` | yes `ui_dictionary.html:29` | yes `apps/PointeKit/Sources/PointeUI/Vocabulary.swift:120` | yes `apps/PointeKit/Sources/PointeUI/Vocabulary.swift:120` | yes (the page) |
| Two sessions disagree: the card, ask either, dismiss <br>`conflicts.card` | yes `ui.html:2013` | yes `apps/PointeKit/Sources/PointeUI/Conflicts.swift:80` | yes `apps/PointeKit/Sources/PointeUI/Conflicts.swift:80` | yes (the page) |
| Conflict alarm settings: on, spoken <br>`conflicts.settings` | yes `ui.html:1758` | yes `apps/PointeKit/Sources/PointeUI/Conflicts.swift:169` | yes `apps/PointeKit/Sources/PointeUI/Conflicts.swift:169` | yes (the page) |
| Show while it says: the file, the diff or the test the voice is talking about <br>`show.card` | yes `ui.html:2080` | yes `apps/PointeKit/Sources/PointeUI/Show.swift:86` | yes `apps/PointeKit/Sources/PointeUI/Show.swift:86` | yes (the page) |
| Also show on the phone, as a setting <br>`show.setting` | yes `ui.html:1712` | yes `apps/PointeKit/Sources/PointeUI/Show.swift:325` | yes `apps/PointeKit/Sources/PointeUI/Show.swift:325` | yes (the page) |

## Pairing, appearance, about, help

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Show the code that pairs a phone, list the paired phones, unpair <br>`pair.show` | yes `ui.html:1476` | n/a | yes `apps/PointeKit/Sources/PointeUI/PhoneSheet.swift:243` | yes (the page) |
| Pair with the Mac: scan or paste the code in the app, then confirm; unpair this phone <br>`pair.read` | n/a | yes `apps/PointeKit/Sources/PointeUI/PairView.swift:6` | n/a | n/a |
| Appearance: System, Light or Dark <br>`appearance` | yes `ui.html:1795` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:327` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:327` | yes (the page) |
| About: what Pointe is, the version, the repository <br>`about` | yes `ui.html:1803` | yes `apps/PointeKit/Sources/PointeUI/About.swift:54` | yes `apps/PointeKit/Sources/PointeUI/About.swift:54` | yes (the page) |
| The app's version beside the daemon's when they differ <br>`about.version` | yes `ui.html:1286` | yes `apps/PointeKit/Sources/PointeUI/Brand.swift:613` | yes `apps/macos/PointeMac/AppModel.swift:362` | yes (the page) |
| Local mode, as one read-only line <br>`local-mode` | yes `ui.html:1706` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:72` | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:72` | yes (the page) |
| The voice knows where this surface keeps each control (product_help.json) <br>`help` | yes `product_help.json (57 topics)` | yes `product_help.json (59 topics)` | yes `product_help.json (58 topics)` | yes (the page) |
| A demo with invented sessions, no Mac needed <br>`demo` | n/a | yes `apps/PointeKit/Sources/PointeUI/Demo.swift:7` | yes `apps/PointeKit/Sources/PointeUI/Demo.swift:7` | n/a |
| Keyboard: a key for every main action <br>`keys` | yes `ui.html:4264` | n/a | yes `apps/macos/PointeMac/Panels.swift:261` | yes (the page) |

## The Mac shell

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| A menu bar item with the state and who needs you <br>`mac.menubar` | n/a | n/a | yes `apps/macos/PointeMac/PointeMacApp.swift:24` | n/a |
| The inbox while no call is up: Needs you with Deny and Approve, Working, Done since (the iPhone: its home; the Mac: its menu bar item) <br>`inbox` | yes `ui_inbox.html:442` | yes `apps/PointeKit/Sources/PointeUI/InboxHome.swift:26` | yes `apps/PointeKit/Sources/PointeUI/InboxMenu.swift:176` | yes (the page) |
| Memory: the lines Pointe keeps in your own words, each with when and how you said it, to forget or pause (the Mac: the page's, from its Memory paused chip) <br>`memory` | yes `ui_memory.html:133` | n/a | yes `apps/macos/PointeMac/Panels.swift:19` | yes (the page) |
| Watch a session: Pointe tells you when it finishes, stops with an error or gets stuck; each watch with Stop watching <br>`watch` | yes `ui_handoffs.html:70` | n/a | yes `apps/PointeKit/Sources/PointeUI/Handoffs.swift:108` | yes (the page) |
| A watch asked for by a voice on the call (the voice lock off): the card with Watch it and No, on the call screen too, its buttons waiting as an approval's <br>`watch.proposal` | yes `ui_handoffs.html:225` | yes `apps/PointeKit/Sources/PointeUI/Handoffs.swift:143` | yes `apps/PointeKit/Sources/PointeUI/Handoffs.swift:143` | yes (the page) |
| Since you were last here: what you sent and approved, what your sessions did, your open loops <br>`since` | yes `ui_since.html:29` | n/a | yes `apps/PointeKit/Sources/PointeUI/API.swift:769` | yes (the page) |
| A small call bubble that floats over other apps while a call is up: click to open, drag, small or full, × <br>`mac.bubble` | n/a | n/a | yes `apps/macos/PointeMac/Bubble.swift:182` | n/a |
| The talk mode and the talk shortcut ("Hold ⌃⌥Space"), in the window and the bubble <br>`mac.talkmode` | n/a | n/a | yes `apps/macos/PointeMac/AppModel.swift:223` | n/a |
| Play/pause in a call: Mute Pointe, Skip or Nothing, set in Settings; taken only during a call; the window and bubble say what an AirPods press does <br>`mac.airpods` | n/a | n/a | yes `apps/PointeKit/Sources/PointeUI/MacShell.swift:422` | n/a |
| Open at login <br>`mac.login` | n/a | n/a | yes `apps/macos/PointeMac/Platform.swift:5` | n/a |
| Keep Pointe running: launchd starts it at login and again if it dies, on by default, with a switch and macOS's approval <br>`mac.keep` | n/a | n/a | yes `apps/macos/PointeMac/Platform.swift:25` | n/a |
| Find, start and restart Pointe on this Mac; say when versions differ <br>`mac.daemon` | n/a | n/a | yes `apps/macos/PointeMac/AppModel.swift:309` | n/a |
| Which roles the keys fill: a key no role needs is Optional, an empty role names the one key to add <br>`keys.status` | yes `ui.html:1467` | n/a | yes `apps/macos/PointeMac/AppModel.swift:557` | yes (the page) |
| Which vendor keys are in the Keychain, and Add… <br>`mac.keys` | n/a | n/a | yes `apps/macos/PointeMac/AppModel.swift:550` | n/a |

## The phone alone

| Feature | Page | iPhone | Mac | Linux hub |
|---|---|---|---|---|
| Drive mode on the lock screen <br>`ios.nowplaying` | n/a | yes `apps/PointeKit/Sources/PointeUI/Drive.swift:279` | n/a | n/a |
| Talk to Pointe from Control Center, the Lock Screen or the Action button: one press opens Pointe on All sessions, talking, the next sends <br>`ios.control` | n/a | yes `apps/ios/PointeWidget/TalkControl.swift:8` | n/a | n/a |
| The call on the Lock Screen and in the Dynamic Island, with Send, Cancel, Talk and Hang up <br>`ios.live-activity` | n/a | yes `apps/ios/PointeWidget/TalkLiveActivity.swift:12` | n/a | n/a |
| A Home Screen tile: Talk to Pointe, with the Mac's status where the app group allows <br>`ios.widget` | n/a | yes `apps/ios/PointeWidget/TalkWidget.swift:8` | n/a | n/a |
| Turn Talk from outside the app on or off <br>`ios.outside-setting` | n/a | yes `apps/PointeKit/Sources/PointeUI/CallSettings.swift:202` | n/a | n/a |

## Bound to a platform

A feature a surface cannot have, and why. Everything else is on all four.

| Feature | Not on | Why |
|---|---|---|
| With no model key, Add a voice in place of Connect: the key window on the Mac, looked for again in front | iPhone | the key is added on the Mac; the stage says where |
| An AirPods press talks or mutes | Page | a browser tab gets no AirPods mute gesture; the page has a headset's play/pause only while it has the focus |
| An AirPods press talks or mutes | Linux hub | a browser tab gets no AirPods mute gesture; the page has a headset's play/pause only while it has the focus |
| A line while the Mac keeps itself awake for a call from another device | Page | the rule runs only for a call from another device; on the Mac there is nothing to say |
| A line while the Mac keeps itself awake for a call from another device | Mac | the rule runs only for a call from another device; on the Mac there is nothing to say |
| A line while the Mac keeps itself awake for a call from another device | Linux hub | holding off sleep for a call, and the idle and power checks, are macOS only (pointe/mac.py: caffeinate, ioreg, pmset); on a Linux hub they are off (docs/linux.md, Limits on Linux) |
| Skip from any app: a system-wide shortcut, set in Settings | Page | A page hears keys only while its tab has the focus: it has the button, and no key from another app. |
| Skip from any app: a system-wide shortcut, set in Settings | iPhone | An iPhone has no system-wide key: it has the button. |
| Skip from any app: a system-wide shortcut, set in Settings | Linux hub | A page hears keys only while its tab has the focus: it has the button, and no key from another app. |
| A change by voice glows on its chip | iPhone | the iPhone's quick settings are in a sheet, closed while you talk; the dot on its button and the sheet show the new value |
| On a narrow screen the row keeps its values: the page moves it to More, the Mac drops the words | iPhone | the iPhone shows quick settings in a sheet of its own, the width of the screen |
| A Quick button in the iPhone's header, with a dot while a quick setting is off its default | Page | the page shows the chips themselves in its top bar |
| A Quick button in the iPhone's header, with a dot while a quick setting is off its default | Mac | the Mac shows the chips themselves in its title strip |
| A Quick button in the iPhone's header, with a dot while a quick setting is off its default | Linux hub | the page shows the chips themselves in its top bar |
| The Voice menu: ⌘1 to ⌘4 reply length, ⌥⌘1 to ⌥⌘8 speed, ⇧⌘K clean up my words | Page | a browser keeps ⌘1 to ⌘9 for its own tabs |
| The Voice menu: ⌘1 to ⌘4 reply length, ⌥⌘1 to ⌥⌘8 speed, ⇧⌘K clean up my words | iPhone | an iPhone has no menu bar; a hardware keyboard is rare on it |
| The Voice menu: ⌘1 to ⌘4 reply length, ⌥⌘1 to ⌥⌘8 speed, ⇧⌘K clean up my words | Linux hub | a browser keeps ⌘1 to ⌘9 for its own tabs |
| Which folders a new session may start in | iPhone | the daemon takes this setting at the Mac only (daemon.py: voice/prefs refuses sessions.folders off the Mac) |
| Back to Pointe from the keyboard: ⌘[ | Page | a browser keeps the key ⌘[ for its own Back, so the page has the button only |
| Back to Pointe from the keyboard: ⌘[ | iPhone | an iPhone has no menu bar; a hardware keyboard is rare on it |
| Back to Pointe from the keyboard: ⌘[ | Linux hub | a browser keeps the key ⌘[ for its own Back, so the page has the button only |
| Your own words to the agent, as you said them, above the reply they got | Page | the page shows the conversation above the call, whose own transcript under it already lists your words |
| Your own words to the agent, as you said them, above the reply they got | Linux hub | the page shows the conversation above the call, whose own transcript under it already lists your words |
| From an agent's replies (a tap on "<agent> replied") into the conversation; on a call the tap opens it at once | Page | the page is the call: its reply sheet opens over the conversation, with nothing to enter from |
| From an agent's replies (a tap on "<agent> replied") into the conversation; on a call the tap opens it at once | Linux hub | the page is the call: its reply sheet opens over the conversation, with nothing to enter from |
| pointe://talk/<agent> asks "Talk to <agent>?" and enters on a tap; a link never enters or dials by itself | Page | a page has no app link; its address is the daemon's |
| pointe://talk/<agent> asks "Talk to <agent>?" and enters on a tap; a link never enters or dials by itself | Mac | the Mac app registers no URL scheme, so that nothing outside it can open it with data (PointeMacTests); its way in is the menu bar |
| pointe://talk/<agent> asks "Talk to <agent>?" and enters on a tap; a link never enters or dials by itself | Linux hub | a page has no app link; its address is the daemon's |
| Talk to <agent> from Siri, Shortcuts and the Action button | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Talk to <agent> from Siri, Shortcuts and the Action button | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Talk to <agent> from Siri, Shortcuts and the Action button | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Talk to <agent> from the menu bar item and the Call menu | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Talk to <agent> from the menu bar item and the Call menu | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Talk to <agent> from the menu bar item and the Call menu | Linux hub | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| The Lock Screen and the Dynamic Island in a conversation: With <agent>, Stop, the talk button, Back | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| The Lock Screen and the Dynamic Island in a conversation: With <agent>, Stop, the talk button, Back | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| The Lock Screen and the Dynamic Island in a conversation: With <agent>, Stop, the talk button, Back | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Approve asks that it is you: Face ID on the phone, Touch ID or the password on the Mac | Page | a browser page cannot ask for Touch ID without WebAuthn enrolment; the page is on the unlocked Mac beside the terminal |
| Approve asks that it is you: Face ID on the phone, Touch ID or the password on the Mac | Linux hub | a browser page cannot ask for Touch ID without WebAuthn enrolment; the page is on the unlocked Mac beside the terminal |
| Deny and Approve on the notification itself | Page | a web notification has no authenticated action; the click opens the page |
| Deny and Approve on the notification itself | Linux hub | a web notification has no authenticated action; the click opens the page |
| ntfy, Telegram and webhook messages while you are away from the computer | iPhone | set on the computer's page: the messages arrive in ntfy, Telegram or the webhook, with the app closed |
| ntfy, Telegram and webhook messages while you are away from the computer | Mac | set on the computer's page: the messages arrive in ntfy, Telegram or the webhook, with the app closed |
| Alerts keep arriving while the app is in the background | Page | a background tab keeps its timer; there is nothing to schedule |
| Alerts keep arriving while the app is in the background | Linux hub | a background tab keeps its timer; there is nothing to schedule |
| Voices: speak with another vendor from the next call | iPhone | where voices come from is changed at the Mac itself: the choice is written to the Mac's own configuration |
| The call bubble and the menu bar item show thinking | Page | The page has no bubble and no menu bar item: its state line is always on screen. |
| The call bubble and the menu bar item show thinking | iPhone | The iPhone has no bubble: its state line is the call screen's. |
| The call bubble and the menu bar item show thinking | Linux hub | The page has no bubble and no menu bar item: its state line is always on screen. |
| Turn drive mode on from the screen | Page | drive mode is for a phone in a car: it starts there or by voice, and the Mac only shows it and stops it |
| Turn drive mode on from the screen | Mac | drive mode is for a phone in a car: it starts there or by voice, and the Mac only shows it and stops it |
| Turn drive mode on from the screen | Linux hub | drive mode is for a phone in a car: it starts there or by voice, and the Mac only shows it and stops it |
| Offer drive mode when the phone is in a car | Page | no motion sensor and no car audio route on a Mac |
| Offer drive mode when the phone is in a car | Mac | no motion sensor and no car audio route on a Mac |
| Offer drive mode when the phone is in a car | Linux hub | no motion sensor and no car audio route on a Mac |
| Show the code that pairs a phone, list the paired phones, unpair | iPhone | the phone is the device being paired: it reads the code the Mac shows |
| Pair with the Mac: scan or paste the code in the app, then confirm; unpair this phone | Page | the page is served by the daemon on the Mac: it is the side that shows the code |
| Pair with the Mac: scan or paste the code in the app, then confirm; unpair this phone | Mac | the Mac app talks to its own daemon on loopback: nothing to pair |
| Pair with the Mac: scan or paste the code in the app, then confirm; unpair this phone | Linux hub | the page is served by the daemon on the Mac: it is the side that shows the code |
| A demo with invented sessions, no Mac needed | Page | the page exists only while the daemon runs, so there is nothing to start, find or demo from it |
| A demo with invented sessions, no Mac needed | Linux hub | the page exists only while the daemon runs, so there is nothing to start, find or demo from it |
| Keyboard: a key for every main action | iPhone | an iPhone has no keyboard by default; VoiceOver and Switch Control reach every control by its label |
| A menu bar item with the state and who needs you | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| A menu bar item with the state and who needs you | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| A menu bar item with the state and who needs you | Linux hub | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Memory: the lines Pointe keeps in your own words, each with when and how you said it, to forget or pause (the Mac: the page's, from its Memory paused chip) | iPhone | not yet: the phone shows Memory paused and says Memory is on the Mac's page (docs/features/memory.md) |
| Watch a session: Pointe tells you when it finishes, stops with an error or gets stuck; each watch with Stop watching | iPhone | the phone shows how many sessions Pointe watches, never their names: no session name crosses its connection (docs/features/handoffs.md) |
| Since you were last here: what you sent and approved, what your sessions did, your open loops | iPhone | not yet: the call reads it to you, and the page shows it (docs/features/inbox.md) |
| A small call bubble that floats over other apps while a call is up: click to open, drag, small or full, × | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| A small call bubble that floats over other apps while a call is up: click to open, drag, small or full, × | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| A small call bubble that floats over other apps while a call is up: click to open, drag, small or full, × | Linux hub | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| The talk mode and the talk shortcut ("Hold ⌃⌥Space"), in the window and the bubble | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| The talk mode and the talk shortcut ("Hold ⌃⌥Space"), in the window and the bubble | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| The talk mode and the talk shortcut ("Hold ⌃⌥Space"), in the window and the bubble | Linux hub | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Play/pause in a call: Mute Pointe, Skip or Nothing, set in Settings; taken only during a call; the window and bubble say what an AirPods press does | Page | a browser tab gets no AirPods mute gesture and no media keys from other apps; the page has Space and a headset's play/pause while it has the focus |
| Play/pause in a call: Mute Pointe, Skip or Nothing, set in Settings; taken only during a call; the window and bubble say what an AirPods press does | iPhone | iOS mutes the input itself on the press, and the iPhone's play/pause is the talk button or drive mode's mute (ios.airpods) |
| Play/pause in a call: Mute Pointe, Skip or Nothing, set in Settings; taken only during a call; the window and bubble say what an AirPods press does | Linux hub | a browser tab gets no AirPods mute gesture and no media keys from other apps; the page has Space and a headset's play/pause while it has the focus |
| Open at login | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Open at login | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Open at login | Linux hub | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Keep Pointe running: launchd starts it at login and again if it dies, on by default, with a switch and macOS's approval | Page | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Keep Pointe running: launchd starts it at login and again if it dies, on by default, with a switch and macOS's approval | iPhone | a Mac shell feature: AppKit only (docs/design/macos-app.md) |
| Keep Pointe running: launchd starts it at login and again if it dies, on by default, with a switch and macOS's approval | Linux hub | a command on a Linux hub, not a control on its page: `pointe service install`, a systemd user unit running `pointe serve`, started again 30 s after it dies (docs/keep-running.md) |
| Find, start and restart Pointe on this Mac; say when versions differ | Page | the page exists only while the daemon runs, so there is nothing to start, find or demo from it |
| Find, start and restart Pointe on this Mac; say when versions differ | iPhone | the phone reaches a Mac that already runs Pointe |
| Find, start and restart Pointe on this Mac; say when versions differ | Linux hub | the page exists only while the daemon runs, so there is nothing to start, find or demo from it |
| Which roles the keys fill: a key no role needs is Optional, an empty role names the one key to add | iPhone | the keys live in the Mac's Keychain, and the iPhone app shows none of them |
| Which vendor keys are in the Keychain, and Add… | Page | keys are added with `pointe key`, never through a page |
| Which vendor keys are in the Keychain, and Add… | iPhone | the keys live in the Mac's Keychain |
| Which vendor keys are in the Keychain, and Add… | Linux hub | keys are added with `pointe key`, never through a page |
| Drive mode on the lock screen | Page | needs the phone's own hardware or system service |
| Drive mode on the lock screen | Mac | needs the phone's own hardware or system service |
| Drive mode on the lock screen | Linux hub | needs the phone's own hardware or system service |
| Talk to Pointe from Control Center, the Lock Screen or the Action button: one press opens Pointe on All sessions, talking, the next sends | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18); the page's from-any-app is a system-wide shortcut running `pointe talk` |
| Talk to Pointe from Control Center, the Lock Screen or the Action button: one press opens Pointe on All sessions, talking, the next sends | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18); the Mac app's is its talk shortcut (talk.key) |
| Talk to Pointe from Control Center, the Lock Screen or the Action button: one press opens Pointe on All sessions, talking, the next sends | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18); the page's from-any-app is a system-wide shortcut running `pointe talk` |
| The call on the Lock Screen and in the Dynamic Island, with Send, Cancel, Talk and Hang up | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| The call on the Lock Screen and in the Dynamic Island, with Send, Cancel, Talk and Hang up | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18); the Mac app's call bubble does the same (mac.bubble) |
| The call on the Lock Screen and in the Dynamic Island, with Send, Cancel, Talk and Hang up | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| A Home Screen tile: Talk to Pointe, with the Mac's status where the app group allows | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| A Home Screen tile: Talk to Pointe, with the Mac's status where the app group allows | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18); the Mac app's menu bar item shows the same (mac.menubar) |
| A Home Screen tile: Talk to Pointe, with the Mac's status where the app group allows | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Turn Talk from outside the app on or off | Page | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Turn Talk from outside the app on or off | Mac | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |
| Turn Talk from outside the app on or off | Linux hub | an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18) |

## Gaps

None: every feature is on every surface that can have it.

## The Linux hub: what the daemon does differently off a Mac

Each function in `pointe/` that asks which system it runs on (`LINUX_BRANCHES`). A path does the same another
way; a limit leaves part of the features out on Linux; a bound feature carries its Linux reason above.

| Branch | Kind | Features | On a Linux hub |
|---|---|---|---|
| `agent_fleet.py:peer_is_this_process` | path | none | a fleet target's port tells the daemon's own connections from another program's by /proc (the socket's inode among this process's), not lsof |
| `agents.py:_absent` | path | `agents.add` | an OpenClaw agent's device key is made when the Secret Service has none (secret-tool cannot tell a missing item from a locked keyring; saving fails while it is locked) |
| `agents.py:_ask_secret` | path | `agents.add` | `pointe agent add` asks for the agent's credential in the terminal with hidden typing, not in a Mac dialog |
| `agents.py:delete_secret` | path | `agents.remove` | removing an agent deletes its credential from the Secret Service (secret-tool), not the Keychain |
| `daemon.py:_start_harnesses` | path | `sessions.new` | the agent list says Claude Code opens in a tmux window on this machine |
| `daemon.py:_status_machines` | path | `machines.list` | the hub names its own system, linux, in the machines list |
| `daemon.py:add_key` | path | `keys.status` | the page's Add answers with the terminal command (pointe key <vendor>, hidden typing) instead of opening a key window |
| `daemon.py:add_sessions_options` | limit | `sessions.add` | a Linux hub joins its open sessions and its machines' sessions, and does not offer to reopen its own recent ones (reopen_here is false) |
| `doctor.py:key_how` | path | `keys.status` | doctor's Fix lines say `pointe key` asks in the terminal with hidden typing and keeps the key in the login keyring, not a Mac window and the Keychain |
| `doctor.py:no_key` | path | `keys.status` | with no key, `pointe open` and doctor say the terminal and the login keyring, not a Mac window and the Keychain |
| `doctor.py:no_key_about` | limit | `local-mode` | no "no key at all: pointe local" line: the local mode is Mac only |
| `follow.py:_began` | path | none | a Claude Code process's start time is read from /proc/<pid>/stat and the boot time in /proc/stat, not from proc_pidinfo |
| `footprint.py:_in_keychain` | path | none | not a feature row: the terminal setup and uninstall, run once; keys are looked up in the login keyring |
| `footprint.py:key_items` | path | none | not a feature row: the terminal setup and uninstall, run once; they are called keyring items |
| `footprint.py:keychain_entries` | path | none | not a feature row: the terminal setup and uninstall, run once; the login keyring is searched for application=pointe (secret-tool hands over the values too; only the names are kept) |
| `footprint.py:launch_agent_loaded` | path | none | not a feature row: the terminal setup and uninstall, run once; there is no launchd agent to list (mac.keep) |
| `footprint.py:plan` | path | none | not a feature row: the terminal setup and uninstall, run once; keyring items are listed, and no pre-release Keychain names |
| `footprint.py:report` | path | none | not a feature row: the terminal setup and uninstall, run once; the keys' heading says secret-tool hands over each value |
| `harnesses/claude_code.py:<module>` | path | none | Claude Code's managed settings are read from /etc/claude-code |
| `harnesses/claude_code.py:ClaudeCode.can_start` | path | `sessions.new` | starting Claude Code needs tmux; without it the start says how to install it |
| `harnesses/claude_code.py:could_not_open` | path | `sessions.new`, `sessions.add` | a failed start names tmux |
| `harnesses/claude_code.py:open_window` | path | `sessions.new`, `sessions.add` | a started or reopened session runs in a tmux window, not a Terminal window |
| `harnesses/claude_code.py:opens_where` | path | `sessions.new`, `sessions.add` | a started session opens in a tmux window (tmux attach -t pointe) |
| `harnesses/openclaw.py:<module>` | path | `agents.list` | the words for approving an OpenClaw device say "this computer", not "this Mac" |
| `keys.py:on_a_mac` | path | `keys.status` | `pointe key` asks in the terminal with hidden typing and saves the key in the login keyring (Secret Service), not the Keychain |
| `local.py:status_lines` | limit | `local-mode` | pointe doctor offers no `pointe local` and adds no line about it: the setups list names it once, as Mac only |
| `local.py:supported` | limit | `local-mode` | the one-step local mode needs an Apple-silicon Mac; on Linux each role is set to local by hand (docs/features/local.md), and the page's line shows it |
| `local.py:supported_voice` | limit | `local-mode` | Voice stays local needs an Apple-silicon Mac (MLX); on Linux ears and mouth are set to local by hand |
| `mac.py:<module>` | path | none | a call from another device keeps the machine awake through `systemd-inhibit` (when installed), on mains power or with no battery, read from /sys/class/power_supply |
| `node.py:_os` | path | `machines.list` | a node tells the hub its system, linux, for the machines list |
| `node_service.py:install` | path | none | the node service is a systemd user unit (Restart=always; at boot with lingering), not a launch agent; with no systemd user session it says so |
| `node_service.py:remove` | path | none | the node service's systemd user unit is disabled and its file removed |
| `node_service.py:status` | path | none | the node service's state is systemd's: running or not |
| `pair.py:_open_picture` | path | `pair.show` | the pairing QR is printed in the terminal; no picture opens |
| `pair.py:_wifi` | path | `pair.show` | Same network listens on the private address of the default route (wired or Wi-Fi) |
| `pair.py:main` | path | `pair.show` | Twingate through a Docker-bridged connector gets the --listen docker hint |
| `phone_check.py:<module>` | path | `pair.show` | the route check and `pointe doctor` say "this computer", not "this Mac", and the connector hint is `docker start` or Twingate's Linux package, not `colima start` |
| `service.py:install` | path | `mac.keep` | `pointe service install` writes and enables a systemd user unit that runs `pointe serve`; on a Mac it points to the Mac app's switch |
| `service.py:status` | path | `mac.keep` | `pointe service status` reads systemd's view of the unit, lingering and the key file; on a Mac, launchd's view of the Mac app's agent |
| `service.py:uninstall` | path | `mac.keep` | `pointe service uninstall` stops and removes the unit; on a Mac it points to the Mac app's switch |
| `setups.py:main` | path | none | not a feature row: the terminal setup and uninstall, run once; `pointe setup <id>` says pointe key asks in the terminal with hidden typing, not that it opens a Mac window |
| `setups.py:text_table` | limit | `local-mode` | `pointe setup` and the doctor name the two local setups once, as Mac only, and never recommend them |
| `sinks.py:Keychain.forget` | path | none | a sink's secret taken off is deleted from the Secret Service (secret-tool), not the Keychain |
| `sinks.py:Sinks.view` | limit | `alerts.sinks` | a Linux hub cannot read its idle time, so it sends even while you are at it, and the card says so; secrets are in the login keyring |
| `sinks.py:_lookup` | path | none | a sink's secret is read with secret-tool; a failure with nothing on stderr is "not there", any other failure is tried again |
| `terminal_setup.py:desktop` | path | none | not a feature row: the terminal setup and uninstall, run once; a screen exists only in a desktop session (DISPLAY, WAYLAND_DISPLAY) |
| `terminal_setup.py:first_setup` | path | none | not a feature row: the terminal setup and uninstall, run once; it says "this machine" and does not require Chrome first |
| `terminal_setup.py:here` | path | none | not a feature row: the terminal setup and uninstall, run once; codex and opencode setup say "this machine", not "this Mac" |
| `uninstall.py:_store` | path | none | not a feature row: the terminal setup and uninstall, run once; the keys are in the login keyring, and the words say so |
| `uninstall.py:main` | path | none | not a feature row: the terminal setup and uninstall, run once; no Mac app, so no login items to unregister and no System Settings step, and its list is of what Pointe added to "this computer" |
| `uninstall.py:remove` | path | none | not a feature row: the terminal setup and uninstall, run once; keyring items are removed with secret-tool |
| `vendors.py:_local_ears` | path | `local-mode` | local ears are faster-whisper instead of MLX Whisper |
| `vendors.py:_stored` | path | `keys.status` | only Pointe's own key names are read: the pre-release names are a Mac Keychain history |
| `vendors.py:from_store` | path | `keys.status` | keys are read from the Secret Service (secret-tool), not the Keychain |
| `vendors.py:missing_key_help` | path | `keys.status` | the no-key line says pointe key puts the key in the login keyring, or with --file in the key file, not a Keychain item |
| `vendors.py:store_name` | path | `keys.status` | a key the login keyring will not give is said as the login keyring's, not the Keychain's |
