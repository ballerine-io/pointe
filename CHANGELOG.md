# Changelog

One entry per version, newest first. Each line is the subject of that version's commit. The commits on `main` start at
0.13. Each version has a tag (`v0.8.1`), and the release notes are on the
[releases page](https://github.com/ballerine-io/pointe/releases). The version is the one in
`.claude-plugin/plugin.json`, which the page, the site and the apps show. How a version is made:
[docs/releases.md](docs/releases.md).

Pointe is in beta while its major version is 0: it works, it is used every day, and it is still changing. Report what
breaks in [GitHub issues](https://github.com/ballerine-io/pointe/issues).

## 0.13 (beta)

- **Unreleased** (beta): The iPhone app talks to an OpenClaw agent with no computer, in text

  The first screen offers Connect a computer or Connect an agent. An agent needs its address, its token and one approval
  by whoever runs it, which the app writes for you to send. A paired iPhone opens on the call as before, and has its
  agents in Settings, Agents on this iPhone. Several agents come in from the lines you were sent, with one token per address
  ([docs/iphone-app.md](docs/iphone-app.md#an-agent-with-no-computer)).
- **Unreleased** (beta): An agent's address written as one number is refused over plain http

  `http://134744072` is 8.8.8.8, and counted as a name on your own network.
- **Unreleased** (beta): An OpenClaw agent connects with its device token once its gateway approved this Mac, and a new
  agent's conversation is named after you, not after its name

  Connect any agent again with the same name and address to give it a new token: its conversation and its server's
  approval stay. An OpenClaw agent you remove and add again goes on with its conversation. An agent address that
  redirects to another one is now refused.
- **Unreleased** (beta): A half-typed answer to a question stays while other questions come and go

  The page drew every question's card again when another question arrived or left, which emptied the answer box you were
  typing in. A question that still waits now keeps its card, with your words, the focus and the caret. The last open card
  also goes as soon as you answer, skip or dismiss it; it stayed until you reloaded the page.
- **Unreleased** (beta): Tell me when done and Send this to are back on the page

  The page hid them for every session, as if each ran on another machine. A session on this machine has Tell me when done
  on its Working row and in its menu in Sessions, and its finished card sends its reply to another session here. A session
  on another machine still has neither on the page ([docs/features/handoffs.md](docs/features/handoffs.md)).
- **Unreleased** (beta): A session joins by itself on a busy Mac too

  Claude Code cancelled Pointe's join at its 2 second limit, and nothing said that the session had not joined. The join
  now runs in the background, so it never holds Claude Code's start, and it tries again for about half a minute while
  Pointe does not answer. `/pointe:leave` before the join arrived keeps the session off
  ([docs/getting-started.md](docs/getting-started.md#every-claude-code-session-joins-by-itself)).
- **Unreleased** (beta): A request from before a restart is never offered again as one to approve

  If Pointe stopped while a request waited, the page and `pointe inbox` offered it again after the start, also when you
  had already answered it in the terminal. Now the session says "A request from before the restart, to check in its
  terminal" until Claude Code says whether it still waits, or the session goes on. Codex and OpenCode send what still waits again
  ([docs/features/inbox.md](docs/features/inbox.md#hold-without-a-call)).
- **Unreleased** (beta): Cancelling Face ID or Touch ID keeps the request, and says no answer was sent

  - **A cancelled check is no answer.** Cancelling Face ID or the passcode on a request in the iPhone's inbox took it out
    of the inbox, though nothing was approved and the session still waited. It now stays, with "Cancelled. No answer
    sent." The card during a call no longer plays the success haptic after a cancel, or after an answer that failed.
  - **Every answer says how it ended**, in the inbox, on the card during a call, from the Call menu and its keys, and in
    the Mac menu: the request leaves only when Pointe took the answer. "The request changed. Review it again." when
    another took its place; "Not confirmed" when the answer may have arrived, and the request stays until that is known.
    VoiceOver says it once, and Approve and Deny are off while the check runs
    ([docs/features/inbox.md](docs/features/inbox.md#how-an-answer-ends-in-the-apps)).
  - **A notification says "Already answered" only when it was.** A request that still waits, on an offline machine or
    with somebody asked before you, says why, and is posted again.
- **Unreleased** (beta): `pointe setup` says Done only when Pointe answered your hello

  Setup ignored the result of its first-call check and printed "Done" either way. Now it says "Installed. First call not
  checked yet." with how to try again when nobody was heard, when no page was opened, or when the only answer on record
  is from an earlier call. The exit code is 0 in both cases; 1 means a step did not finish
  ([docs/install.md](docs/install.md)).
- **Unreleased** (beta): The site and the docs say what Pointe does, without the old claims

  A request is read aloud in short for commands Pointe knows and word for word for the rest, not always as the exact
  command. A Claude Code session that Pointe starts skips permission prompts by default, now said wherever approving by
  voice is. Laptop speakers need Soniox ears. The list of tricks against a spoken yes has 44 entries. The comparison adds
  Happy and Happier. On a phone the site has a menu, and each command has a Copy button.
- **Unreleased** (beta): Updating from 0.12: run the new installer once, not 0.12's `pointe update`

  `curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh`. 0.12's own updater does not put the old
  version back when the new one does not start, and it leaves the Claude Code plugin on 0.12. A plugin you added from
  GitHub updates through Claude Code: `claude plugin marketplace update pointe && claude plugin update pointe@pointe`,
  then restart your open Claude Code sessions. If you already updated with 0.12's `pointe update`, run `pointe update`
  once more: it updates the plugin, or names those commands ([docs/install.md](docs/install.md#updating)).
- **Unreleased** (beta): A lost phone is unpaired on the Mac, and the docs now say so

  Unpair this phone, in the iPhone app, deletes only the phone's own key: the Mac still takes that key until you unpair
  the phone there, in Settings, Phone ([docs/phone.md](docs/phone.md#rotate-and-unpair)). The docs also say that the Mac
  app turns on Keep Pointe running by itself, and `/pointe:setup` gives the downloads of the Mac and iPhone apps.
  `pointe node --help` answers without installing anything, and the voice names the Tell me when done button by its label.
  The Mac app's Update button says that a call keeps Pointe on the old version, and setup no longer promises a time.
- **0.13.1** (2026-12-14, beta): Side chats between two sessions on one spoken yes, focus on a few sessions with their own history, a Sessions manager, session labels, and safer approvals.
- **0.13.0** (2026-12-14, beta): Side chats between two sessions on one spoken yes, focus on a few sessions with their own history, a Sessions manager, session labels, and safer approvals.

  What is in it:
  - New for several sessions: Side chat, Some sessions with their own history, the Sessions manager, and session labels

    - **Side chat.** "Let billing and shop talk about the retry contract": on one spoken yes, two of your sessions pass
      their replies to each other inside fixed bounds (6 messages and 10 minutes by default), and Pointe says the bottom
      line. The read-back says whether each session asks before acting. Pointe approves nothing in a side chat, and "stop
      the side chat" ends it. The page, the iPhone app and the Mac app show every message, with Stop, Pause and "Tell
      them…"; Start asks for Face ID or Touch ID in the apps ([docs/features/side-chat.md](docs/features/side-chat.md)).
    - **Some sessions.** "Focus on billing and shop": Pointe speaks only about the two to six sessions in focus and sends
      among them. "Add docs to the focus", "drop shop from the focus"; on the page and in the iPhone and Mac apps, Some
      sessions.
    - **A focus shows its own history**: the lines about its sessions, with the sessions' own replies, and older ones as
      you scroll back. History, in a session's menu on the page and in the apps, shows one session's lines. The iPhone
      shows a session's own replies only with Show on phone on.
    - **The Sessions manager**, Manage beside Sessions on the page, Sessions on the iPhone, and Manage or ⇧⌘S in the Mac
      app: each session with its label, state and when it last moved, and the ones that left, to reopen or forget. Focus
      on several, keep one quiet or start a side chat from it. The iPhone says how many sessions are watched, never which.
    - **Session labels.** Each session has a short label made from its name: "unified api hardening" beside its lines on
      the page and in the iPhone and Mac apps, "hardening" aloud. Pointe says it only when the talk moves to another
      session.
    - **Security.** A session that skips its permission prompts acts on a side chat's messages with no prompt; the
      read-back says so ([SECURITY.md](SECURITY.md#side-chat)). Six more tricks against a spoken yes, each with its
      test: [docs/security/bypasses.md](docs/security/bypasses.md#side-chat).
  - New: Memory in your own words, Watch a session, Since you last spoke, the inbox as the iPhone's home, and every screen names the build it runs

    - **Memory.** Up to 19 lines about how you work, in your own words, kept only when you said them. Pointe reads them
      as preferences, never as permission. Settings, Memory, and `pointe memory`.
    - **Watch a session.** "Tell me when billing is done": Pointe tells you in its own words when that session's turn
      ends, with or without a call up. `pointe watch`.
    - **Since you last spoke.** What finished, what failed and what is stuck since your last call, with the open loops a
      screen can close. The home shows it as "Since you were last here".
    - **The inbox is the iPhone's home** while no call is up.
    - **A setup with Soniox's ears and an OpenAI brain**, offered first when no Anthropic key works. The setup offered
      first is now the best one your saved keys can run.
    - **Teach Pointe your voice**: a first-run invite on the page and in both apps, with Don't ask again.
    - **The build that runs is named** by `pointe version`, `pointe doctor`, the page and both apps. A copy built from a
      git checkout names its commit, and another build of the same version counts as an update.
  - Better: a refused key is remembered and named, push to talk says what became of each press, and nothing ends a live call unasked

    - **A refused key** is remembered until you save a new one, and the next start uses another vendor's key where one
      is saved. The call screen says which key was passed over and what is used instead, and the page, both apps and
      `pointe doctor` say Refused with Fix the key.
    - **Push to talk** says "Sending…" until Pointe answers, then Sent, or why nothing went.
    - **A microphone that gives only silence** is said on the page and in both apps, with the device's name. One that an
      interruption left silent is started again.
    - **The first word comes sooner**: connections to the vendors open while you are still talking.
    - **A restart, a key save, a setup change or an update never ends a live call unasked.** The page and the Mac app ask
      first.
    - **Times** follow your device's 12- or 24-hour clock. The Mac menu bar inbox answers with ⌘Y and ⌘D.
    - **Settings on the page** opens on Microphone and Model keys.
    - **One voice path.** The realtime voice fronts for Gemini and OpenAI, never a setting on any screen, are removed:
      Pointe always answers through its own brain. A start that still asks for one stops and says the fix in one line.
    - **Whatever the focus**, a watch you armed still tells you, and a held request about to go back to its terminal is
      named once.
  - Fixed: calls that never answer, a frozen page, vendor errors read as the wrong vendor's, and commands that ended in a traceback

    - A dial with no answer ends (after 15 s on the page, 10 s on the iPhone), and a Pointe that stopped is no longer
      redialled for ever.
    - A status request that hangs no longer freezes the page, and a wake from sleep no longer ends or stretches a hold or
      a countdown.
    - Try again after a hang-up says when the Mac cannot be reached.
    - A rate limit, an outage or a quota is read as a vendor's only in that vendor's own error shape, so one vendor's
      refused key no longer hides another vendor's outage.
    - An Approve is refused when Pointe could not record what it approves; Deny still answers.
    - `pointe join` and `pointe leave` end in one sentence, never a traceback. `pointe join opencode` checks OpenCode's
      version before it joins.
    - When uv cannot put `~/.local/bin` on your PATH, the installer gives the exact line for your shell.
  - Experimental: reach your computer from any network through a relay you run, add a phone or a computer with one code, and agent fleets

    Not yet tested on real networks; [feedback welcome](https://github.com/ballerine-io/pointe/issues).

    - **The Pointe relay** ([docs/relay.md](docs/relay.md)): one small process you run on a server with a public address
      (one `docker run`). Your computer dials out to it, so it needs no open port. The relay passes the encrypted bytes
      and cannot read them. `pointe link on --relay` turns it on. No relay or server of ours is involved.
    - **`pointe add phone` and `pointe add computer`**: one code each, carrying every route to your computer, and Allow on
      your computer for what pairs through the relay.
    - **Agent fleets**: one connector per cluster dials out to your computer and reaches only the agents you list.
  - Security: signing a device, a machine or a person out now ends everything it had at once: its calls, its links, the prompts waiting on it, and any pairing code not used yet. With People off in Labs, people still invited from an earlier version are signed out when Pointe starts. A request from another machine or for an invited person that has a part hidden as a secret can now only be denied there: approve it in its own terminal. Its card says a part is hidden, and no part of the secret crosses. Update every machine that runs Pointe. If you signed something out on an earlier version, look through your paired phones, machines and people once more, and run `pointe pair rotate` if you see one you do not know.
  - If you run Pointe from a git clone made before this release, run `git fetch origin && git reset --keep origin/main` once (or clone again).

## 0.12 (beta)

- **0.12.6** (2026-12-03, beta): An ordinary word no longer picks a session, a held request says why, the Mac app keeps Pointe running with a switch that works, and OpenCode works end to end
- **0.12.5** (2026-12-02, beta): An ordinary word no longer picks a session, a held request says why, the Mac app keeps Pointe running, and OpenCode works end to end
- **0.12.4** (2026-12-01, beta): A session you name always gets the message, even in session mode; corrections and a yes to Pointe's own offer move it; tapping Session says which session you are in
- **0.12.3** (2026-12-01, beta): 55 fixes: calls end and switch cleanly on the iPhone and the Mac, headphones are yours again after a call, the page keeps your settings, and clearer problems
- **0.12.2** (2026-12-01, beta): Calls stay up through a network blink and a machine change, a new call is not muted, audio comes back after Siri or a phone call, and Pointe says when your voice does not arrive
- **0.12.1** (2026-12-01, beta): The iPhone app starts again; after leaving an agent, a request that names no session is asked about; a cleared session resumed later rejoins as itself
- **0.12.0** (2026-11-30, beta): Talk with an agent directly, in its own voice; a voice for each agent from several vendors; speed up to 1.5x on every voice; and every Claude Code session joins by itself
## 0.11 (beta)

- **0.11.2** (2026-11-29, beta): Several machines, agents and the fleet rules on by default, a yes for the whole session, and a voice that steps back before it cuts and never sends to a guessed session
- **0.11.1** (2026-11-29, beta): Tagged, never released: a request sent to a second agent right after the first one finished was taken as a correction of the first, so this version shipped as 0.11.2
- **0.11.0** (2026-11-29, beta): Tagged, never released: the tag's tests failed, so this version shipped as 0.11.2
## 0.10 (beta)

- **0.10.2** (2026-11-27, beta): People approve and start sessions on machines they were invited to, agents join the voice behind a flag, quick settings for reply length and speed, and no lost reports from other machines
- **0.10.1** (2026-11-26, beta): Speech no longer breaks between words on the iPhone, the page and the Mac, and the iPhone app gets the People and Machines screens
- **0.10.0** (2026-11-26, beta): Machines running different Pointe versions say which one to update and how, a correction takes a request back from the wrong session, mute holds through quick taps, and Linux hubs, the iPhone and the Mac get their fixes

  What is in it:
  - Several people can use one machine, each from their own voice, and your voice can hold a machine somebody invited you to

    The owner of a machine invites a person by name (`pointe people invite dana`, or Invite a person on the page, the
    iPhone and the Mac). The person adds the machine to their own Pointe with the one-time line (`pointe machine add`, or
    Add a machine: paste it, or scan it on the iPhone) and talks to its sessions from their own call, with their own
    keys. Each session shows whose it is, the agent reads who sent each request, and the machine's journal records it. A
    person can be invited to watch only, the owner keeps a session to themselves with Private, and removing one person
    touches nobody else. A session that works on somebody else's request refuses yours until you say "send it anyway".
    You hear the reports of the turns you started; the others wait for "anything from the others?". The screens and the
    docs now say "your voice", "machines" and "people"; `pointe hub` and `pointe node` work as before. Limits: a person
    invited to a machine can make its agents run commands as that machine's account, cannot approve its permission
    prompts yet, and cannot start a session there. 0.10.2 lifted the last two: the session's owner is asked first, and
    the others may answer after 20 seconds ([docs/multi-machine.md](docs/multi-machine.md#a-shared-machine),
    [SECURITY.md](SECURITY.md#people-on-a-machine)).
  - An old part of Pointe next to a new one fails in one sentence with the command that fixes it

    The first step of Pointe over many machines and several people. A node and its hub each say the oldest and newest
    link protocol they speak, and their features: with none in common the node says which side to update, and the hub
    keeps the machine listed, offline, with the same line. Every script, hook and command says its version to the Pointe
    on its machine (`X-Pointe-Client`), which answers one of another version with `426` and the command. A script prints
    one sentence for any refusal, and a refused permission hook leaves the prompt in the terminal
    ([docs/multi-machine.md](docs/multi-machine.md#versions-an-old-pointe-next-to-a-new-one)).

## 0.9 (beta)

- **0.9.0** (2026-11-26, beta): Pointe runs as a hub on Linux (keys in the login keyring, sessions in tmux, pairing by QR in the terminal); new Claude Code sessions Pointe starts skip permission prompts by default, with a setting to ask first; a request aimed at a session by what it works on goes there, "Pointe." answers "which session?", and "Approved." over Pointe's own question answers it
## 0.8 (beta)

- **0.8.7** (2026-11-25, beta): The iPhone app is ready for App Store review (a privacy policy link, privacy manifests, no "beta" on the iPhone, the Sessions title whole), AirPods turn the mic off and on during a call on the Mac, an overview reaches a session signed in by a key, and a request's reminder and read-out are said as a person says them
- **0.8.6** (2026-11-25, beta): "Only when I say Pointe" acts only on words that name Pointe or a session, an optional short tone before a background session's report, "What's going on everywhere?" is answered by the sessions themselves, and replies sound spoken: no greeting that ends in a question, a session by its plain name, a caveat in a few words
- **0.8.5** (2026-11-25, beta): The wait says "Thinking…", Pointe waits 1.3 s before it answers, a command that is long to hear goes back for plain ones and a request is read once, "stop" and "never mind" keep a request from being sent, a question is not an answer to a request, and "yes" while Pointe talks does not cut it off
- **0.8.4** (2026-11-25, beta): Approvals and interruptions hold up by voice: every request can be approved after it is read in full, a command that only looks is read in a few words, a yes and a no always land with "Approved." or "Denied.", no turn ends in silence, a request you talked over is not sent, and "mm-hm" no longer ends an answer
- **0.8.3** (2026-11-24, beta): Mute and skip sit beside the status line: one mute button replaces reading mode, skip moves on to the next message, a switch stops speech at once, and the conversation's text can be copied

  What is in it:
  - One mute button beside the status line replaces reading mode. Muted, Pointe writes its replies and the status
    says "Writing…"; muting in the middle of a reply stops the audio at once. "Stop talking, I'll read" and "talk
    again" still work.
  - Skip what Pointe is saying and go on to the next message: a button beside the mute button, ⌃⌥S from any app on
    the Mac, or "skip" or "next" by voice.
  - A switch stops speech at once: moving to the orchestrator or to a session, by a click or by voice, cuts what
    Pointe is saying and clears what waited to be said.
  - The conversation's text can be selected and copied.
  - "Mute" now means only Pointe's voice. The microphone is on or off: the state reads "Mic off".
  - Mac app: the two bubble switches in Settings always take a click, the bubble's dot for a waiting session no
    longer sits over the mic's state, and the setup guide no longer says the first start downloads 180 MB.
- **0.8.2** (2026-11-24, beta): pointe key saves a key longer than 128 characters whole, and says so only after reading it back
- **0.8.1** (2026-11-24, beta): Pointe for Mac is one signed, notarized download: drag Pointe from Pointe.dmg to Applications and open it, and the app installs Pointe (checked, no Terminal), asks one question, takes your key and starts your first call; Uninstall Pointe… is in its menu
- **0.8.0** (2026-11-24, beta): The first public release. Beta: work in progress.

  What is in it:
  - One voice over every Claude Code, OpenCode and Codex session you join. Ask what each one did, switch by saying its
    name, send requests, say "stop", and answer permission prompts out loud, under rules enforced in code: a spoken yes
    approves only a request Pointe read out itself.
  - Install as a Claude Code plugin, or without Claude Code for Codex and OpenCode (`install.sh`, checked against the
    release's SHA-256). Setup takes one command and one key, with your vendor keys in the macOS Keychain. Or run
    `pointe local`: every model on your Mac.
  - Sessions by voice: add the ones already open, reopen recent ones, start new ones, close them.
  - Meeting mode, reading mode (no speech, every reply as text), brain dump, audio briefings, challenge me, drive mode,
    whisper mode, push to talk, the voice lock, the conflict alarm and the night shift.
  - Several machines under one voice. The iPhone app (Lock Screen, Control Center, the Action button, a widget) and the
    Mac app, built from source for now. Calls hold up on a weak network, and a phone that cannot reach your Mac says why.
  - A published security review ([docs/security/reviews/](docs/security/reviews/)) and the Pointe Conversational
    Engineering Benchmarks, with every result and its limits in [docs/benchmarks/](docs/benchmarks/README.md).

  Thanks to Omer Harell for OpenAI models from another host (`openai_url`).
