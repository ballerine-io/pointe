import Foundation

/// The daemon's status and actions, over the same pinned HTTPS listener as the call.
struct API {
    let link: DaemonLink
    let session: URLSession

    /// The pinned connection was offered a certificate other than the paired one: the Mac's changed (PinnedDelegate).
    var pinRefused: Bool { (session.delegate as? PinnedDelegate)?.refused ?? false }

    init(link: DaemonLink, session: URLSession) {
        self.link = link
        self.session = session
    }

    init(pairing: Pairing, session: URLSession) { self.init(link: DaemonLink(pairing), session: session) }

    /// The Mac keeps itself awake while a call from another device is up, on AC power only.
    struct KeepAwake: Decodable, Equatable {
        let on: Bool?
        let why: String?

        static let line = "Keeping your Mac awake"
        /// The one quiet line under the call's state: only on a live call, only while the Mac says it is on.
        static func shown(_ status: Status?, live: Bool) -> String? {
            live && status?.keep_awake?.on == true ? line : nil
        }
    }

    /// The key a vendor refused, and whether the call's ears run on it (then nothing is heard).
    struct KeyRefused: Decodable, Equatable {
        let vendor: String
        let ears: Bool
    }

    /// No model key on the Mac yet: Pointe runs, and a call waits for `vendor`'s key (Add a voice).
    struct NoVoice: Decodable, Equatable, Sendable {
        let vendor: String
        let line: String
        /// The key is saved but the Keychain would not give it (locked, denied): Try again, not Add a voice.
        var keychain: Bool? = nil
        var locked: Bool { keychain == true }
    }

    struct Status: Decodable, Equatable {
        let version: String?   // the Mac's Pointe; the brand line shows it when it differs from this app
        var build: String? = nil  // which build of it: "" on a release, "+g<sha7>" from a checkout, "+dev" otherwise
        /// The Mac's version and build, as `AppVersion.identity` says this app's.
        var macBuild: String? { version.map { $0 + (build ?? "") } }
        /// The call protocol the Mac speaks, and the oldest app protocol it still serves: either side can be too old
        /// for the other (ConnectionCause.of(macProtocol:oldestApp:)). Nil from a Mac before them.
        var phone_protocol: Int? = nil
        var oldest_phone_protocol: Int? = nil
        var active: String?
        let connected: Bool
        var sessions: [Session]
        let monologue: Monologue?   // the old brainstorm field; brain_dump carries the dump now
        var brain_dump: BrainDump?  // brain dump (BrainDump.swift); nil from a Mac without it, or when there is none
        let hold: Hold?        // "don't interrupt me" (Turns.swift): quiet until a release; nil when none, or from an older Mac
        var talk: [Turn]?       // the last turns of the conversation, oldest first
        let hearing: String?    // the user's words while they speak
        var mode: String?       // "orchestrator" or "session"
        /// The sessions in focus, in the order they were added (Focus.swift): none is All sessions, one is One session,
        /// two to six is Some sessions. Nil from a Mac without focus sets: `mode` and `active` say it all there.
        @Tolerant var focus: [FocusEntry]? = nil
        /// "All sessions", "One session" or "Some sessions": the Mac's own name for `focus`.
        @Tolerant var mode_shown: String? = nil
        var polish: Bool?       // "clean up my words" is on
        var quick: QuickStatus? // quick settings (QuickSettings.swift); nil from a Mac before them
        let meeting: Meeting?   // on, or ended and not yet discarded; nil otherwise
        let notes: NotesVersion?
        var attention: [Attention]?
        let ptt: PTTStatus?     // push to talk; nil from a Mac without it
        var voice_lock: VoiceLock?  // the owner-voice lock; nil from a Mac without it, and the app hides the feature
        @Tolerant var voice_invite: VoiceInvite? = nil  // the offer to enrol (VoiceInvite.swift); nil when none, or from an older Mac
        var conflicts: [Conflict]?  // two sessions that disagree (Conflicts.swift); nil from a Mac without the alarm
        var briefing: BriefingStatus?  // audio briefings (Briefing.swift); nil from a Mac without them
        var showing: Showing?       // show while it says: what the voice is reporting on; nil when off on this phone
        let shown_earlier: [ShownSet]?
        var show_on_phone: Bool?    // the Mac's setting; nil from a Mac without the feature
        var drive: DriveStatus?     // drive & walk mode (Drive.swift); nil from a Mac without it
        var challenge: ChallengeStatus?  // devil's advocate (Challenge.swift): on, or the last one ended; nil from a Mac without it
        var dictionary: DictionaryStatus?  // the dictionary (Vocabulary.swift); nil from a Mac without it
        var whisper: WhisperStatus?  // whisper mode (Whisper.swift); nil from a Mac without it
        var reading: ReadingStatus?  // mute, the call's (Mute.swift; the wire's name is reading mode's); nil from a Mac without it
        var addressed: Addressed?    // "Only when I say Pointe" is on (Addressed.swift); nil otherwise, or from an older Mac
        var phase: Phase?            // thinking, or a session working on a request (Thinking.swift); nil when neither, or from an older Mac
        var held: HeldStatus?        // session mode: the other sessions' news, held and not spoken; nil from an older Mac
        var idle_hangup: Bool?      // the Mac's idle timer ended the last call: not redialled
        var recent: [Dispatch]?     // the last requests and where each went, oldest first; the page's Recent requests
        var tokens: Tokens?         // the voice model's own count of its context, after its last reply
        var local: LocalMode?       // local mode, read-only (local.summary); nil from a Mac without it
        var problem: String?        // the Mac's last error (a refused key, a vendor down), for a while; nil when none
        var key_refused: KeyRefused?  // a refused key while its problem shows: the title says so, never Listening
        var vendor_fault: KeyRefused?  // a vendor out of quota, failing, or gone for the call: the same, Cannot hear you
        @Tolerant var no_voice: NoVoice? = nil  // no key yet: Connect is Add a voice; nil with a voice, or from an older Mac
        var keep_awake: KeepAwake?  // the Mac holds off idle sleep under this call (mac.py); nil from an older Mac
        var machines: [Machine]?    // every machine with sessions on this voice, this Mac included; nil from a Mac without them
        /// Every way to reach this machine, for a client that holds several (an older machine sends none).
        @Tolerant var routes: [Pairing.Route]? = nil
        /// The routes through this machine's relay, each with its door's certificate (door.py); nil from an older Mac.
        @Tolerant var doors: [Pairing.Route]? = nil
        /// Phones and machines that paired through the relay and wait for Allow (the Mac app asks; Door.swift).
        @Tolerant var link_waiting: [LinkWaiting]? = nil
        var invite: Invite?         // the one-time code to pair another machine, while one is outstanding
        var invite_ended: String?   // why the last invite ended early: wrong codes, and the addresses they came from
        var starting: [NewSession.Starting]?    // sessions Pointe is starting, or that just failed to; nil from an older Mac
        var start_pending: NewSession.Pending?  // a read-back that waits for a yes or a tap; nil when none
        var attach_pending: AddSessions.Pending?  // sessions read back to add, waiting for a yes, a pick or a tap; nil when none
        @Tolerant var people: [Person]?       // the people invited to this machine (People.swift); nil with none, or from an older Mac
        @Tolerant var people_invite: PeopleInvite?  // the invite for a person that waits, for the owner's screens
        /// This client may make an invite, for a machine or a person: the Mac shows a code to it. Nil from an older Mac.
        @Tolerant var can_invite: Bool?
        /// The OS account the requests of invited people run as, on a machine with people.
        @Tolerant var account: String?
        /// What the people invited to this machine may do, on a machine with people (People.swift).
        @Tolerant var people_settings: PeopleSettings?
        @Tolerant var disclosure: Disclosure? // once after a machine is added: where your voice sends its transcripts, until dismissed
        @Tolerant var agents: AgentsFlag?     // the Mac runs agents (Agents.swift); nil from a Mac without them or with them off
        @Tolerant var agents_setting: AgentsSetting?  // Settings, Agents: the owner's switch; nil from an older Mac
        @Tolerant var labs: Labs?             // Settings, Labs: meeting mode, people, challenge (Labs.swift); nil from an older Mac
        @Tolerant var agent_disclosure: AgentDisclosure?  // once after an agent is added: which services hear it, until OK
        @Tolerant var direct: Direct?         // a direct conversation with an agent (Direct.swift); nil outside one
        @Tolerant var voice_lines: [VoiceLine]?  // what a voice-only control just did, and why (voice_lines.py)
        /// Memory paused: "all", or "call" for this call only (Memory.swift); nil while it runs, or from an older Mac.
        @Tolerant var memory_paused: String? = nil
        /// How many "tell me when it's done" watches there are (Handoffs.swift): the phone's count; nil from a Mac
        /// before the feature.
        @Tolerant var watching: Int? = nil
        /// What a voice on the call asked Pointe to watch, with the voice lock off (Handoffs.swift `watchProposals`).
        @Tolerant var watch_proposals: [Tolerant<WatchProposal>]? = nil
        /// The running version's line from CHANGELOG.md (UpdateLine.swift); nil from an older Mac or a checkout.
        @Tolerant var changelog: ChangelogLine? = nil
        var night_shift: NightShift.Summary?    // the running or the last night shift; nil when there was none, or from an older Mac
        var shift_pending: NightShift.Pending?  // a night shift's read-back that waits for a yes or a tap; nil when none
        @Tolerant var side_chat: SideChat? = nil  // two sessions talking (SideChat.swift); nil with none, or from an older Mac
        @Tolerant var side_chat_pending: SideChatPending? = nil  // a side chat's read-back that waits for a yes or a tap
        #if os(macOS)
        var phones: Phones?         // Settings → Phone: the paired phones; the Mac sends them to its own page and app only
        #endif
    }

    // MARK: machines (docs/multi-machine.md). With one machine, `machines` has only this Mac and nothing changes on screen.

    struct Machine: Decodable, Equatable, Identifiable, Hashable {
        let id: String
        let name: String
        let here: Bool?             // this Mac, the one with the call
        let os: String?             // "macos", "linux"
        let online: Bool?
        let since: Double?          // offline since (epoch seconds)
        let sessions: Int?
        let need: Int?
        let rtt_ms: Int?
        let key_fp: String?         // the first hex of the node key's SHA-256, as `pointe node status` prints it
        let notice: String?         // one line about its link, e.g. a takeover from another address
        /// This machine's own lasting id, on its own entry (an older machine sends none).
        @Tolerant var machine_id: String? = nil
        /// Whose machine it is, on one this person was invited to (docs/design/people-and-machines.md); nil on their own.
        @Tolerant var owner: String? = nil
        /// "send" or "watch", on a machine they were invited to.
        @Tolerant var grant: String? = nil
        /// The machine removed this voice: it stays listed, offline, until the person removes it here.
        @Tolerant var removed: Bool? = nil
        /// This voice may ask to start a session there now: online, the send grant, and the machine starts sessions.
        @Tolerant var can_start: Bool? = nil

        var isHere: Bool { here == true }
        /// Invited to watch only: the machine refuses this voice's requests, so nothing here offers to send one.
        var isWatchOnly: Bool { grant == "watch" }
        var isOffline: Bool { online == false }
        var osName: String {
            switch os ?? "" {
            case "macos": "macOS"
            case "linux": "Linux"
            case let other: other
            }
        }
    }

    struct Invite: Decodable, Equatable {
        let code: String
        let expires_in: Double?     // seconds left when the status was made
        let link: String?           // the whole pointe://hub?… line, when the Mac sends it
    }

    // MARK: show while it says (docs/features/show-while-it-says.md). Paths only in status; the
    // content comes from /voice/artifact, which the Mac refuses (403) until this phone turned the feature on.

    struct Dispatch: Decodable, Equatable, Hashable {
        let at: String?
        let said: String?
        let to: [String]?
        let how: String?
    }

    struct Tokens: Decodable, Equatable {
        let context: Int?
        let at: String?
    }

    struct LocalMode: Decodable, Equatable {
        let mode: String?           // full, voice, off
        let models: String?         // ready, missing; nil when off
        let line: String            // the page's Settings line, written by the Mac

        /// A menu item holds about three short lines: the same facts as `line`, shorter.
        var short: String {
            let models = models == "ready" ? "models here" : "models missing"
            switch mode {
            case "full": return "Fully local · \(models)"
            case "voice": return "Voice stays on your Mac · \(models)"
            case "off": return "Local mode: off"
            default: return line
            }
        }
    }

    struct ShownArtifact: Decodable, Equatable, Identifiable, Hashable {
        let id: String
        let kind: String        // test, edit, read
        let name: String?
        let path: String?
        let range: [Int]?
        let failed: Bool?
        let refused: String?    // why the Mac never shows it ("outside the project: not shown")
    }

    struct Showing: Decodable, Equatable {
        let id: String
        let session: String?
        let since: Double?
        let summary: String?
        let current: String?
        let artifacts: [ShownArtifact]
    }

    struct ShownSet: Decodable, Equatable, Identifiable {
        let id: String
        let session: String?
        let at: Double?
        let summary: String?
        let artifacts: [ShownArtifact]?
    }

    struct ArtifactLine: Decodable, Equatable, Hashable {
        let n: Int
        let text: String
        let hl: Bool?
    }

    struct ArtifactView: Decodable, Equatable {
        let id: String
        let kind: String
        let name: String?
        let path: String?
        let range: [Int]?
        let failed: Bool?
        let problem: String?
        let lines: [ArtifactLine]?
        let total: Int?
        let truncated: Bool?
        let changed_since: Bool?
        let diff: String?
        let command: String?
        let output: String?
        let focus: Int?
    }

    // MARK: owner-voice lock (docs/features/voice-lock.md). Every field optional, like the meeting's.

    struct VoiceLock: Decodable, Equatable {
        var level: String?              // off, approvals, commands, everything
        let enrolled: Bool?
        let devices: [VoiceDevice]?
        let enrolling: Enrolling?
        let lines: [String]?
        let model: String?              // missing, downloading, ready, failed
        let problem: String?
        let ignored: Ignored?
        let speaker: Verdict?
        let unsure_streak: Int?

        var isEnrolled: Bool { enrolled == true }
        var lockLevel: VoiceLockLevel { VoiceLockLevel(rawValue: level ?? "off") ?? .off }
    }

    struct VoiceDevice: Decodable, Equatable, Identifiable {
        let device: String
        let seconds: Double?
        let segments: Int?
        let enrolled_at: Double?
        var id: String { device }
    }

    struct Enrolling: Decodable, Equatable {
        let device: String?
        let progress: Double?           // 0...1
        let line: Int?
        let text: String?               // the line to read aloud
        let seconds: Double?
        let segments: Int?
        let rejected: Int?
        let last_reason: String?        // why the last segment did not count; empty when it did
    }

    struct Ignored: Decodable, Equatable {
        let count: Int?
        let last_at: Double?
        let recent: [IgnoredSpeech]?
    }

    struct IgnoredSpeech: Decodable, Equatable, Hashable {
        let at: Double
        let secs: Double?
        let text: String?               // only at the Commands level
    }

    struct Verdict: Decodable, Equatable {
        let owner: Bool?
        let score: Double?
        let at: Double?
    }

    /// The Mac's microphone gate. `open` is the truth the ring shows.
    struct PTTStatus: Decodable, Equatable {
        let mode: String?        // "always", "addressed" or "ptt"
        let open: Bool?
        let closed_why: String?  // "released", "held too long", "no audio", "switched to push to talk"
        let room_heard: Bool?    // a meeting is on: the room reaches the meeting without a press; talking to Pointe still needs one
        let draft: Bool?         // `hearing` is a press's words, sent as one message when it closes; nil from an older Mac
        /// What became of the last press (PressReport); nil before the first.
        let last: PTTLast?
        /// The Mac says what became of each press: `last` is in its status, null before the first press.
        let tellsLast: Bool

        private enum CodingKeys: String, CodingKey { case mode, open, closed_why, room_heard, draft, last }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            mode = try c.decodeIfPresent(String.self, forKey: .mode)
            open = try c.decodeIfPresent(Bool.self, forKey: .open)
            closed_why = try c.decodeIfPresent(String.self, forKey: .closed_why)
            room_heard = try c.decodeIfPresent(Bool.self, forKey: .room_heard)
            draft = try c.decodeIfPresent(Bool.self, forKey: .draft)
            last = try c.decodeIfPresent(PTTLast.self, forKey: .last)
            tellsLast = c.contains(.last)
        }
    }

    /// The Mac's word on the last press: sent, or why not ("nothing_heard", "no_audio", "ears_reconnecting", "timeout").
    struct PTTLast: Decodable, Equatable {
        let at: Double?    // when the Mac decided, its epoch seconds
        let sent: Bool?
        let why: String?
        let bytes: Int?    // the press's audio that reached the Mac
    }

    // MARK: meeting mode (docs/features/meeting-mode.md). Every field optional: an older daemon
    // sends none of them, and the app must still decode its status.

    struct Meeting: Decodable, Equatable {
        let on: Bool?
        let id: String?             // the meeting on now; an ended meeting's status has none
        let ending: Bool?           // the end pass (the summary) is running
        let ended: Bool?
        let mode: String?           // "listening" or "participating"
        let since: Double?          // epoch seconds
        let speakers: [Speaker]?
        let owner_known: Bool?
        let hand: Hand?
        let speaking: Bool?
        let paused: Bool?
        let vendors: Vendors?
        let recording: Bool?
        let sessions: [String]?
        let auto_lookups: Bool?
        let turns: Int?
        let result: MeetingResult?  // after the end
        let send_pending: SendPending?  // after the end: a spoken "send the action items to X", read back, waiting for a yes
        let sent_to: String?        // after the end: the session asked to take the action items, by a tap or a spoken yes

        struct SendPending: Decodable, Equatable {
            let session: String
            let line: String        // the read-back, word for word
        }

        var isOn: Bool { on == true }
        var isEnding: Bool { on == true && ending == true }
        var isEnded: Bool { on != true && ended == true }
        var participating: Bool { mode == "participating" }
    }

    struct Speaker: Decodable, Equatable, Identifiable, Hashable {
        let label: String
        let name: String?
        let is_owner: Bool?
        let turns: Int?
        var id: String { label }
        var shown: String { is_owner == true ? "You" : (name?.isEmpty == false ? name! : "Speaker \(label)") }
    }

    struct Hand: Decodable, Equatable {
        let line: String
        let at: Double?
        let urgency: String?
    }

    struct Vendors: Decodable, Equatable {
        let room_audio: String?
        let notes: String?
        let speech: String?
        let commands: String?
    }

    struct ActionItem: Decodable, Equatable, Hashable {
        let what: String
        let owner: String?
        let due: String?
    }

    struct MeetingResult: Decodable, Equatable {
        let summary: String?
        let decisions: [String]?
        let action_items: [ActionItem]?
        let open_questions: [String]?
    }

    struct NotesVersion: Decodable, Equatable {
        let version: Int?
        let last_id: Int?
    }

    struct Attention: Decodable, Equatable, Identifiable {
        var id: String
        let kind: String?
        let text: String?
        let session: String?
        // What a notification may show and do (alerts.py); an older Mac sends none, and gets no notifications.
        var request_id: String? = nil
        var title: String? = nil
        var body: String? = nil
        var approvable: Bool? = nil
        // The user is at the Mac: post nothing for it yet (the Mac decides; an older Mac sends none).
        var quiet: Bool? = nil
        /// Where the session really runs, `<machine id>/<session id there>` (an older machine sends none).
        var origin: String? = nil
        /// The paired machine this phone answers it through, set when several are merged (AlertMerge). Never sent.
        var via: String? = nil
        /// When it began to wait (epoch seconds); and its item in the attention store (docs/design/attention-items.md):
        /// `held` or `reported`, and the action digest an answer names. An older Mac sends none.
        var at: Double? = nil
        var item: String? = nil
        var trust: String? = nil
        var action_digest: String? = nil
        /// An agent's question or message through `pointe mcp` (asks.py): its words, quoted where shown. Never held.
        var ask: AgentAsk? = nil
        /// What a watch told ("tell me when it's done", handoffs.py): how the session ended, and whether its reply may be
        /// sent on (`gate` "send"). An older Mac, or any other item, sends none.
        @Tolerant var tell: Tell? = nil
    }

    struct Tell: Decodable, Equatable {
        var end: String? = nil
        var gate: String? = nil
    }

    struct AgentAsk: Decodable, Equatable {
        let id: String
        let asker: String
        let question: String
        var notice: Bool? = nil
    }

    struct Note: Decodable, Equatable, Identifiable {
        let id: Int
        let kind: String            // thought, question, answer, action, decision, hand, session_news, brief, summary, speaker
        let at: Double?
        let updated: Double?
        let text: String
        let meta: NoteMeta?
        let speakers: [String]?
        let session: String?
        let state: String?          // open, done, dismissed
        var meeting: String? = nil  // the meeting it was written in; older daemons send none
        var rev: Int? = nil         // the notes version when it last changed
    }

    struct NoteMeta: Decodable, Equatable {
        let why: String?
        let asked_by: String?
        let owner: String?
        let due: String?
        let label: String?          // a suggested speaker name: which label
        let name: String?           // and the name
        let full: String?           // a raised hand's whole point
        let lookup: Lookup?         // a question a linked session can answer
    }

    struct Lookup: Decodable, Equatable {
        let session: String?
        let how: String?
    }

    struct NotesPage: Decodable { let version: Int?; let notes: [Note]? }

    struct TranscriptTurn: Decodable, Equatable, Identifiable {
        let id: Int
        let who: String?
        let speaker: String?
        let at: Double?
        let lang: String?
        let text: String
    }

    struct Transcript: Decodable { let turns: [TranscriptTurn]? }

    struct VendorsReply: Decodable { let vendors: Vendors?; let soniox: Bool? }

    struct Prefs: Decodable, Equatable {
        var defaultMode: String
        var autoLookups: Bool
        var notesLanguage: String
        var consented: Bool
        var microphone: String  // "always" or "ptt"
        var conflictsOn: Bool
        var conflictsSpoken: Bool
        var watchApprove: Bool  // Approve on a notification, without Face ID
        var showOnPhone: Bool   // show while it says on this phone: off until turned on
        var patience: String    // "turns.patience": quick, normal or patient (Turns.swift)
        var waitCue: Bool?      // "thinking.cue": the waiting sound (Thinking.swift); nil from a Mac without it
        var progressSpoken: Bool?  // "progress.spoken": say how a session is doing while it works; nil from a Mac without it
        var sessionTones: Bool?    // "reports.tones": one sound per session (Tones.swift); nil from a Mac without it
        var newSessionPermissions: String?  // "sessions.permissions": "skip" or "ask"; nil from a Mac without it
        var neverForSession: Bool?  // "approvals.never_for_session": no scoped yes (ScopedYes.swift); nil from a Mac without it
        var autoJoin: Bool?  // "sessions.auto_join": Join every Claude Code session (AutoJoin.swift); nil from a Mac without it

        enum CodingKeys: String, CodingKey {
            case defaultMode = "meeting.default_mode", autoLookups = "meeting.auto_lookups"
            case notesLanguage = "meeting.notes_language", consented = "meeting.consented", microphone
            case conflictsOn = "conflicts.on", conflictsSpoken = "conflicts.spoken"
            case watchApprove = "alerts.watch_approve"
            case showOnPhone = "show.on_phone"
            case patience = "turns.patience"
            case waitCue = "thinking.cue", progressSpoken = "progress.spoken", sessionTones = "reports.tones"
            case newSessionPermissions = "sessions.permissions"
            case neverForSession = "approvals.never_for_session"
            case autoJoin = "sessions.auto_join"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            defaultMode = (try? c.decode(String.self, forKey: .defaultMode)) ?? "listening"
            autoLookups = (try? c.decode(Bool.self, forKey: .autoLookups)) ?? false
            notesLanguage = (try? c.decode(String.self, forKey: .notesLanguage)) ?? "auto"
            consented = (try? c.decode(Bool.self, forKey: .consented)) ?? false
            microphone = (try? c.decode(String.self, forKey: .microphone)) ?? "always"
            conflictsOn = (try? c.decode(Bool.self, forKey: .conflictsOn)) ?? true
            conflictsSpoken = (try? c.decode(Bool.self, forKey: .conflictsSpoken)) ?? true
            watchApprove = (try? c.decode(Bool.self, forKey: .watchApprove)) ?? false
            showOnPhone = (try? c.decode(Bool.self, forKey: .showOnPhone)) ?? false
            patience = (try? c.decode(String.self, forKey: .patience)) ?? TurnsCopy.defaultLevel  // an older Mac: Normal
            waitCue = try? c.decode(Bool.self, forKey: .waitCue)
            progressSpoken = try? c.decode(Bool.self, forKey: .progressSpoken)
            sessionTones = try? c.decode(Bool.self, forKey: .sessionTones)
            newSessionPermissions = (try? c.decode(String.self, forKey: .newSessionPermissions)).flatMap { ["skip", "ask"].contains($0) ? $0 : nil }
            neverForSession = try? c.decode(Bool.self, forKey: .neverForSession)
            autoJoin = try? c.decode(Bool.self, forKey: .autoJoin)
        }
    }

    struct Turn: Decodable, Equatable, Hashable, Identifiable {
        let id: Int             // stable while the turn is in the window
        let who: String         // "user" or "assistant"
        let text: String
        let understood: String? // the cleaned-up wording, when "clean up my words" is on
        let typed: Bool?
        let corrected: Bool?
        /// The sessions the turn is about, by id (Focus.shown): empty when it is about none. Nil from a Mac that tags
        /// no turn, whose conversation shows whole in any focus.
        @Tolerant var about: [String]? = nil
        /// When it was said (epoch seconds), for the merge with a session's history; nil from an older Mac.
        @Tolerant var at: Double? = nil
        /// The session the line is about, and its short label from its work ("unified api hardening"): the chip over
        /// the line (LineLabel). Nil on a line about no session, and from an older Mac.
        @Tolerant var session_id: String? = nil
        @Tolerant var session_label: String? = nil
        /// Pointe's one line made of several sessions' updates: it cannot be cut to a focus (Focus.shown).
        @Tolerant var several: Bool? = nil
        var mine: Bool { who == "user" }
    }

    struct Monologue: Decodable, Equatable {
        let said: String
    }

    struct Hold: Decodable, Equatable {
        let since: Double?
        let said: String
    }

    struct Session: Decodable, Identifiable, Equatable {
        let name: String
        let working: Bool
        let waiting: Bool
        let request: String?       // the exact request: what a tap approves
        /// The request came cut short: a tap may only deny it (the inbox, Inbox.swift). An older Mac sends none.
        var request_truncated: Bool? = nil
        /// A part of it was masked as a secret on its way here, so the card is not what runs: a tap may only deny it, and
        /// it is approved in its terminal. An older Mac sends none (`masked` reads the card then).
        var request_masked: Bool? = nil
        /// The agent's own note on it (never what runs): read only for the mask, from an older Mac.
        var request_note: String? = nil
        /// Its card cannot show what a yes lets change (a Codex file change): it takes a tap, and the card says why.
        var request_unshown: Bool? = nil
        var tone: SessionTone? = nil  // its sound before a report, once it has one (Tones.swift)
        let request_id: String?
        let voice_can_approve: Bool?
        let needs: String?
        /// Which coding agent runs it: "claude-code", "opencode", "codex"... Older daemons send nothing: Claude Code.
        let harness: String?
        let capabilities: Capabilities?
        /// The machine it runs on; nil or empty is this Mac. Older Macs send neither field.
        var machine: String? = nil
        /// False while its machine is offline: sends are refused and its prompt is back in its terminal.
        var online: Bool? = nil
        /// Whose session it is, when it is not this person's (docs/design/people-and-machines.md).
        @Tolerant var owner: String? = nil
        /// A session of this machine that its owner keeps to themselves: no person invited to the machine sees it.
        @Tolerant var `private`: Bool? = nil
        /// Set while the session works on another person's request.
        @Tolerant var by: By? = nil
        /// Who is asked first for its request, and until when (epoch seconds), while the owner-first time runs.
        @Tolerant var asked: Asked? = nil
        /// This side may answer its request now. False on a voice while `asked` is there; nil on a session nobody but
        /// its machine's owner answers, and from an older Mac.
        @Tolerant var can_answer: Bool? = nil
        /// Who answered its request, for half a minute after a person did.
        @Tolerant var resolved_by: ResolvedBy? = nil
        /// The person who started it from their voice.
        @Tolerant var started_by: String? = nil
        /// Requests the user said "yes for this session" to, approved again when asked again (ScopedYes.swift).
        @Tolerant var approving_again: [ApprovingAgain]? = nil
        /// An agent built on an agent framework (Agents.swift): a tap on it opens a direct conversation (Direct.swift).
        @Tolerant var is_agent: Bool? = nil
        /// A scoped yes may follow the request that waits (the Mac's own rule): the card then says the words.
        @Tolerant var scope_allowed: Bool? = nil
        /// The session's own id on its Mac, stable over a rename: what `focus`, a turn's `about` and the history name it
        /// by. The wire's `id`; the row's Identifiable id stays its name.
        @Tolerant var uid: String? = nil
        /// The Sessions manager's fields (SessionsManager.swift); each nil from a Mac without them, which then shows
        /// neither the field nor what it offers.
        @Tolerant var in_focus: Bool? = nil
        @Tolerant var last_active_at: Double? = nil  // epoch seconds: its last turn, else since when it is idle
        @Tolerant var quiet: Bool? = nil             // Keep quiet: its news is held
        @Tolerant var on_hold: Bool? = nil           // its turn is on hold: a broadcast skips it
        /// A "tell me when it's done" watch is on it: the Mac's own page and app only, never the phone.
        @Tolerant var watching: Bool? = nil
        /// A short label from its work, "unified api hardening": over each line about it, and in the manager.
        @Tolerant var label: String? = nil
        var id: String { name }
        var isMine: Bool { (owner ?? "").isEmpty }
        var isPrivate: Bool { `private` == true }
        var isOffline: Bool { online == false }

        var agent: String { Harness.name(harness) }
        /// An agent without approvals (Pi, for one) never gets Approve or Deny.
        var canApprove: Bool { capabilities?.approvals != false }
        /// Masked as a secret: the Mac says so (a local request it never masks says false), or, from a Mac that sends no
        /// word on it, the card or the agent's note shows the mask.
        var masked: Bool {
            request_masked ?? ((request ?? "").contains(API.maskShown) || (request_note ?? "").contains(API.maskShown))
        }
        /// What runs is not all on the card (cut short or masked): a tap may deny it, never approve it.
        var deniesOnly: Bool { request_truncated == true || masked }

        /// How a request names it: its id when the Mac sent one, else its name (every route takes either).
        var ref: String { uid ?? name }

        /// Written out for one reason: the wire's `id` is `uid` here. Every stored field has its key (FocusTests).
        enum CodingKeys: String, CodingKey, CaseIterable {
            case name, working, waiting, request, request_truncated, request_masked, request_note, request_unshown, tone, request_id, voice_can_approve,
                 needs, harness, capabilities, machine, online, owner, `private`, by, asked, can_answer, resolved_by,
                 started_by, approving_again, is_agent, scope_allowed, in_focus, last_active_at, quiet, on_hold, watching, label
            case uid = "id"
        }
    }

    /// What the Mac writes in place of a value that looks like a secret.
    static let maskShown = String(repeating: "\u{2022}", count: 6)

    /// Who a session is working for, and since when. `since` is read as epoch seconds or as a clock time already
    /// written ("14:02"): a form this app does not know leaves the name and drops the time.
    struct By: Decodable, Equatable {
        let name: String
        var since: Double? = nil
        var sinceText: String? = nil

        init(name: String, since: Double? = nil, sinceText: String? = nil) {
            self.name = name
            self.since = since
            self.sinceText = sinceText
        }

        private enum Keys: String, CodingKey { case name, since }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            name = try c.decode(String.self, forKey: .name)
            since = try? c.decode(Double.self, forKey: .since)
            sinceText = since == nil ? try? c.decode(String.self, forKey: .since) : nil
        }
    }

    struct Asked: Decodable, Equatable {
        let name: String
        var until: Double? = nil
    }

    /// `verdict` ("allow" or "deny") is absent when this voice only learned who from a refused answer of its own.
    struct ResolvedBy: Decodable, Equatable {
        let name: String
        var verdict: String? = nil
        var at: Double? = nil
    }

    struct Capabilities: Decodable, Equatable {
        let approvals: Bool?
        let side_questions: Bool?
        let attach: Bool?
        let spawn: Bool?
    }

    /// `waiting`: the Mac refused this device's key because it paired through the relay and is not allowed yet; the
    /// words the Mac shows beside it (door.py).
    enum Failure: Error { case status(Int, String), waiting(String) }

    /// This phone's name for the Mac's list, percent-encoded: a header is ASCII, and a name is often "Mira’s iPhone".
    static func header(for name: String) -> String {
        name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "iPhone"
    }
    nonisolated(unsafe) static var deviceHeader = "iPhone"  // set once at launch, on the main actor (PointeApp)

    func request(_ path: String, method: String = "GET", body: [String: Any]? = nil,
                 query: [URLQueryItem] = []) -> URLRequest {
        link.request(path, method: method, body: body, query: query)
    }

    /// The reply, whatever its status. On the Mac nothing is sent until the listener is verified, and a request nobody
    /// answered has the listener checked again before the key goes out once more.
    func send(_ r: URLRequest) async throws -> (Data, URLResponse) {
        guard link.ready else { throw URLError(.cannotConnectToHost) }
        do {
            return try await session.data(for: r)
        } catch {
            link.unreachable()
            throw error
        }
    }

    /// The reply's body when the Mac took the request; otherwise `Failure` with its words.
    func checked(_ r: URLRequest) async throws -> Data {
        let (data, response) = try await send(r)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            if code == 403, body?["waiting"] as? Bool == true { throw Failure.waiting(String((body?["words"] as? String ?? "").prefix(80))) }
            throw Failure.status(code, body?["detail"] as? String ?? "HTTP \(code)")
        }
        return data
    }

    func post(_ path: String, _ body: [String: Any] = [:]) async throws {
        _ = try await checked(request(path, method: "POST", body: body))
    }

    /// Where a status failed to decode ("ptt.open"), for the log: the field that changed shape.
    static func codingPath(_ error: Error) -> String? {
        guard let error = error as? DecodingError else { return nil }
        let path: [CodingKey]
        switch error {
        case .typeMismatch(_, let c), .valueNotFound(_, let c), .dataCorrupted(let c): path = c.codingPath
        case .keyNotFound(let key, let c): path = c.codingPath + [key]
        @unknown default: return nil
        }
        return path.map(\.stringValue).joined(separator: ".")
    }

    func status() async throws -> Status {
        try JSONDecoder().decode(Status.self, from: try await checked(request("voice/status")))
    }

    /// Add a voice, on the Mac: `pointe key <vendor>` opens the vendor's key page and the Mac's key window, checks the
    /// key and restarts Pointe on it. The key never passes through this app. The Mac refuses it from elsewhere (403).
    func addVoice(vendor: String) async throws { try await post("voice/key", ["vendor": vendor]) }

    /// Back in front while the Mac has no voice: Pointe looks for a key saved meanwhile, by any route.
    /// The answer is what is still missing (nil: Pointe has a voice now).
    @discardableResult
    func recheckVoice() async throws -> NoVoice? {
        struct Answer: Decodable { let no_voice: NoVoice? }
        let data = try await checked(request("voice/recheck", method: "POST", body: [:]))
        return (try? JSONDecoder().decode(Answer.self, from: data))?.no_voice
    }

    /// Hold without a call: this screen can answer a held request now, or no longer (PresenceBeat).
    func presence(_ body: [String: any Sendable]) async throws { try await post("voice/presence", body) }

    /// The window's card: bound to the request and the action digest the card was drawn with (nil from an older Mac).
    func answer(_ s: Session, digest: String?, allow: Bool) async throws {
        guard let id = s.request_id else { throw Failure.status(409, "that request is no longer pending") }
        try await post("voice/approve", InboxAnswer.body(session: s.name, requestId: id, digest: digest, allow: allow))
    }

    /// An answer from the inbox (Inbox.swift): bound to the request and the action digest its card showed.
    func answer(_ item: InboxItem, allow: Bool) async throws {
        try await post("voice/approve", InboxAnswer.body(item, allow: allow))
    }

    /// What finished since `since` (epoch seconds): the inbox's "Done since".
    func inboxDone(since: Double) async throws -> InboxDoneList {
        try JSONDecoder().decode(InboxDoneList.self, from: try await checked(request("voice/inbox", query: [URLQueryItem(name: "since", value: String(since))])))
    }

    /// Since you were last here (Since.swift). A Mac without it answers 404, and the menu has no section.
    func since() async throws -> Since {
        try JSONDecoder().decode(Since.self, from: try await checked(request("voice/since")))
    }

    /// An action on a notification, bound to the request and the action digest it was posted for. The Mac refuses an
    /// Approve (403) unless the request could be read out, "Approve from notifications" is on and the digest is named,
    /// and an answer for a request no longer pending, or for another action (409).
    func answerFromNotification(session: String, requestId: String, digest: String?, allow: Bool) async throws {
        try await post("voice/approve", AlertAnswer.body(session: session, requestId: requestId, digest: digest, allow: allow))
    }

    /// Stop approving a request again (a scoped yes): it is asked again the next time.
    func stopApprovingAgain(session: String, id: String) async throws {
        try await post("voice/scoped-yes/revoke", ["session": session, "id": id])
    }

    /// Make this session the one the voice talks to. Switching sends nothing to it.
    func switchTo(_ name: String) async throws { try await post("voice/switch", ["name": name]) }

    /// Take a session off the voice. It keeps running in its terminal.
    func disconnect(_ name: String) async throws { try await post("voice/disconnect", ["name": name]) }

    /// The page's rename: the Mac checks the name (letters, a word voice can pick) and that no session has it.
    func rename(_ name: String, to newName: String) async throws { try await post("voice/rename", ["name": name, "new_name": newName]) }

    /// Typed instead of spoken. It never answers a permission prompt: Approve asks for Face ID. `id` is the line's own:
    /// sent again after no answer, the Mac takes it once. Returns the turn the Mac made of it (nil in a meeting, or from
    /// a Mac before 1.26).
    @discardableResult
    func say(_ text: String, id: String? = nil) async throws -> Int? {
        var body: [String: Any] = ["text": text]
        if let id { body["client_id"] = id }
        let data = try await checked(link.request("voice/say", method: "POST", body: body, timeout: API.sayTimeout))
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["id"] as? Int
    }

    /// A typed line not answered in this long is sent again (Outbox): a request lost on a weak link fails fast.
    static let sayTimeout: TimeInterval = 8

    /// Mute for the call (this device keeps its own choice either way).
    func reading(_ on: Bool) async throws { try await post("voice/reading", ["on": on]) }

    /// Skip what Pointe is saying; it goes on to the next line that waits (Skip.swift).
    func skip() async throws { try await post("voice/skip") }

    /// Session mode's held news, said now (the badge's Tell me).
    func tellHeld() async throws { try await post("voice/held", ["action": "tell"]) }

    /// The transcript of one of the user's turns was wrong: this is what they meant.
    func correct(_ turn: Turn, to text: String) async throws { try await post("voice/correct", ["id": turn.id, "text": text]) }

    /// Show a cleaned-up wording under each thing the user says.
    func polish(_ on: Bool) async throws { try await post("voice/polish", ["on": on]) }

    /// "orchestrator" routes each request to the right session; "session" sends everything to the active one.
    func mode(_ mode: String) async throws { try await post("voice/mode", ["mode": mode]) }

    /// `token`: the call's resume token. The Mac acts only on the hang-up of the client on the call.
    func hungUp(token: String?) async throws { try await post("voice/hung-up", token.map { ["resume": $0] } ?? [:]) }

    // MARK: new session (NewSession.swift)

    /// What a new session may start as: the agents, the machines and the folders. The folders come from here only.
    /// With `machine`: that machine's own agents and folders, how its sessions start, and whose it is. It asks the
    /// machine, so it may take a while; 409, 403 and 502 carry one sentence.
    func startOptions(machine: String? = nil) async throws -> NewSession.Options {
        var r = request("voice/new-session", query: machine.map { [URLQueryItem(name: "machine", value: $0)] } ?? [])
        if machine != nil { r.timeoutInterval = 20 }
        return try JSONDecoder().decode(NewSession.Options.self, from: try await checked(r))
    }

    /// The sheet's Start (`NewSession.Draft.body`), or a tap on a read-back: `confirm` or `cancel` with its id. A refusal
    /// carries the Mac's own words.
    func newSession(_ body: [String: String]) async throws { try await post("voice/new-session", body) }

    // MARK: adding sessions (AddSessions.swift)

    /// The sessions here and on the paired machines that are not on the voice: open ones and this week's.
    func addSessionsListing() async throws -> AddSessions.Listing {
        try JSONDecoder().decode(AddSessions.Listing.self, from: try await checked(request("voice/add-sessions")))
    }

    /// The sheet's Join with the listed keys ticked.
    func joinSessions(_ keys: [String]) async throws { try await post("voice/add-sessions", ["join": keys]) }

    /// The sheet's Reopen, `reopen` with a listed key, or a tap on a read-back: `confirm` or `cancel` with its id.
    func addSessions(_ body: [String: String]) async throws { try await post("voice/add-sessions", body) }

    // MARK: night shift (NightShift.swift)

    /// The running or the last shift with its ledger (or the one from the history with this id), the last seven, the
    /// caps, and the sessions a task may go to.
    func nightShift(id: String? = nil) async throws -> NightShift.Options {
        let query = id.map { [URLQueryItem(name: "id", value: $0)] } ?? []
        return try JSONDecoder().decode(NightShift.Options.self, from: try await checked(request("voice/night-shift", query: query)))
    }

    /// The sheet's Start (`NightShift.Draft.body`). A refusal carries the Mac's own words.
    func startShift(_ draft: NightShift.Draft) async throws { try await post("voice/night-shift", draft.body) }

    /// `stop`, or a tap on a read-back: `confirm` or `cancel` with its id.
    func shiftAction(_ action: String, id: String? = nil) async throws {
        try await post("voice/night-shift", id.map { ["action": action, "id": $0] } ?? ["action": action])
    }

    // MARK: machines

    /// The hub's routes (hub_nodes.py) answer a refusal as plain text ("no machine called x is paired"), not JSON.
    private func hub(_ path: String, _ body: [String: Any]) async throws -> Data {
        let (data, response) = try await send(request(path, method: "POST", body: body))
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw Failure.status(code, detail ?? (text.isEmpty || text.hasPrefix("{") ? "HTTP \(code)" : text))
        }
        return data
    }

    /// A one-time code another machine pairs with: single use, 10 minutes. `{}` makes one (replacing any other).
    func invite() async throws -> Invite {
        try JSONDecoder().decode(Invite.self, from: try await hub("voice/hub/invite", [:]))
    }

    /// `{"cancel": true}`: anything else would make a new code.
    func cancelInvite() async throws { _ = try await hub("voice/hub/invite", ["cancel": true]) }

    /// Unpairs a machine: its sessions leave the voice, and it needs a new code to come back. 404 names an unknown one.
    func revoke(_ name: String) async throws { _ = try await hub("voice/hub/revoke", ["name": name]) }

    // MARK: meeting

    @discardableResult
    private func meeting(_ body: [String: Any], timeout: TimeInterval = 10) async throws -> Data {
        var r = request("voice/meeting", method: "POST", body: body)
        r.timeoutInterval = timeout
        return try await checked(r)
    }

    /// Who receives what, shown in the consent step before a meeting starts.
    func meetingVendors() async throws -> VendorsReply {
        try JSONDecoder().decode(VendorsReply.self, from: try await meeting(["action": "vendors"]))
    }

    func startMeeting(mode: String, brief: String, sessions: [String], autoLookups: Bool) async throws {
        try await meeting(["action": "start", "mode": mode, "consent": true, "brief": brief, "sessions": sessions,
                           "auto_lookups": autoLookups])
    }

    func meetingMode(_ mode: String) async throws { try await meeting(["action": "mode", "mode": mode]) }
    /// "speak" lets a raised hand talk (participating only), "type" turns it into a note, "later" puts it down.
    func hand(_ decision: String) async throws { try await meeting(["action": "hand", "decision": decision]) }
    func nameSpeaker(_ label: String, _ name: String) async throws { try await meeting(["action": "speaker", "label": label, "name": name]) }
    func thatWasMe(_ turnId: Int) async throws { try await meeting(["action": "owner", "turn_id": turnId]) }
    func addBrief(_ text: String) async throws { try await meeting(["action": "brief", "text": text]) }
    /// The operator's okay for one look-up in a linked session (a read-only copy; the session itself is never touched).
    func lookUp(_ note: Note) async throws { try await meeting(["action": "lookup", "note_id": note.id]) }
    /// A typed "Pointe, …" from the owner.
    func ask(_ text: String) async throws { try await meeting(["action": "ask", "text": text]) }

    func endMeeting() async throws -> MeetingResult {
        try JSONDecoder().decode(MeetingResult.self, from: try await meeting(["action": "end"], timeout: 120))  // the summary is written now
    }

    /// Saves the meeting as Markdown on the Mac (0600); the transcript only when asked. Returns the path.
    func exportMeeting(transcript: Bool) async throws -> String {
        let data = try await meeting(["action": "export", "transcript": transcript])
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["exported"] as? String ?? ""
    }

    /// The action items, as the owner's own request, through the normal send path and its checks.
    func sendActions(to session: String) async throws { try await meeting(["action": "send_actions", "session": session], timeout: 30) }
    func discardMeeting() async throws { try await meeting(["action": "discard"]) }
    /// A new stream for the room's audio. Speakers are labelled afresh: the owner taps "That was me" again (or, with a voiceprint, is matched by voice).
    func reconnectMeeting() async throws { try await meeting(["action": "reconnect"]) }

    /// New notes after the id `since`, and older ones changed after the version `changedSince` (every changed one without it).
    func notes(since: Int, changedSince: Int? = nil) async throws -> NotesPage {
        var query = [URLQueryItem(name: "since", value: String(since))]
        if let changedSince { query.append(URLQueryItem(name: "changed_since", value: String(changedSince))) }
        return try JSONDecoder().decode(NotesPage.self, from: try await checked(request("voice/notes", query: query)))
    }

    /// state: open, done or dismissed; accept applies a suggested speaker name.
    func setNote(_ id: Int, state: String? = nil, accept: Bool = false) async throws {
        var body: [String: Any] = ["id": id]
        if let state { body["state"] = state }
        if accept { body["accept"] = true }
        try await post("voice/notes", body)
    }

    func transcript() async throws -> [TranscriptTurn] {
        (try JSONDecoder().decode(Transcript.self, from: try await checked(request("voice/meeting/transcript")))).turns ?? []
    }

    func prefs() async throws -> Prefs {
        try JSONDecoder().decode(Prefs.self, from: try await checked(request("voice/prefs")))
    }

    // MARK: owner-voice lock

    /// enrol (with a device label), cancel, delete (one device, or all without one), level. 409 carries the Mac's reason.
    func voiceprint(_ body: [String: any Sendable]) async throws {
        try await post("voice/voiceprint", body)
    }

    /// The voice invite's answer (VoiceInvite.swift): `action` is seen, teach, not_now or skip.
    func voiceInvite(_ action: String, kind: String) async throws {
        try await post("voice/voice-invite", ["action": action, "kind": kind])
    }

    func setPrefs(_ changes: [String: any Sendable]) async throws { try await post("voice/prefs", changes) }

    // MARK: audio briefings

    /// Voices (Voices.swift): whose voice is whose, and what the vendor in use can do.
    func voices() async throws -> Voices {
        try JSONDecoder().decode(Voices.self, from: try await checked(request("voice/voices")))
    }

    /// "All voices": the same answer once the Mac has read the vendor's own list with the owner's key.
    func voicesAll() async throws -> Voices {
        try JSONDecoder().decode(Voices.self, from: try await checked(request("voice/voices/all")))
    }

    /// A voice saying the sample line, as a WAV file the Mac made (and keeps): played on this device, never into the call.
    func voicePreview(voice: String, language: String, who: String, speed: Double) async throws -> Data {
        try await checked(request("voice/voices/preview", method: "POST",
                                  body: ["voice": voice, "language": language, "who": who, "speed": speed]))
    }

    /// One change to the voices; the Mac answers with all of it again.
    func changeVoices(_ body: [String: any Sendable]) async throws -> Voices {
        try JSONDecoder().decode(Voices.self, from: try await checked(request("voice/voices", method: "POST", body: body)))
    }

    /// The approvals record (Approvals.swift), newest first.
    func approvals() async throws -> ApprovalsPage {
        try JSONDecoder().decode(ApprovalsPage.self, from: try await checked(request("voice/approvals")))
    }

    func briefings() async throws -> BriefingsPage {
        try JSONDecoder().decode(BriefingsPage.self, from: try await checked(request("voice/briefings")))
    }

    /// start (since, length), skip, stop, continue. 409 carries the Mac's reason: no call, a meeting on, nothing playing.
    func briefing(_ body: [String: any Sendable]) async throws { try await post("voice/briefings", body) }

    func setBriefingSchedule(_ changes: [String: any Sendable]) async throws -> BriefingSchedule? {
        let data = try await checked(request("voice/briefings/schedule", method: "POST", body: changes))
        struct Reply: Decodable { let schedule: BriefingSchedule? }
        return try JSONDecoder().decode(Reply.self, from: data).schedule
    }

    func dismissAttention(_ id: String) async throws { try await post("voice/attention", ["id": id]) }

    // MARK: tell me when it's done (Handoffs.swift)

    func handoffs() async throws -> Handoffs {
        try JSONDecoder().decode(Handoffs.self, from: try await checked(request("voice/handoffs")))
    }

    func cancelHandoff(_ watch: Handoffs.Watch) async throws {
        try await post("voice/handoffs/cancel", Handoffs.cancelBody(watch))
    }

    /// Watch it: the proposal's one-time code, then the page's confirm with it. No takes the proposal away. On the phone
    /// the Mac answers both only for a proposal a voice made (api/handoffs.py).
    func answerWatch(_ proposal: WatchProposal, watch: Bool) async throws {
        guard watch else { return try await post("voice/handoffs/drop", ["id": proposal.id]) }
        let codes = try JSONDecoder().decode([String: String].self, from: try await checked(request("voice/handoffs/codes")))
        try await post("voice/handoffs/confirm", ["id": proposal.id, "code": codes[proposal.id] ?? ""])
    }

    // MARK: challenge me

    /// start or end. 409 carries the Mac's reason: no call, a meeting on, one already on, none on. Starting reads the
    /// sessions' record first, so it may take a while.
    func challenge(_ action: String) async throws {
        var r = request("voice/challenge", method: "POST", body: ["action": action])
        r.timeoutInterval = 30
        _ = try await checked(r)
    }

    // MARK: brain dump (BrainDump.swift)

    /// The dump's buttons, the same as the words: start, done, more, edit (with text), discard, send (to a session, or
    /// to = "orchestrator"), read. 409 carries the Mac's reason; done waits for the reading model.
    func dump(_ action: String, text: String? = nil, session: String? = nil, to: String? = nil) async throws {
        var body: [String: Any] = ["action": action]
        if let text { body["text"] = text }
        if let session { body["session"] = session }
        if let to { body["to"] = to }
        var r = request("voice/dump", method: "POST", body: body)
        r.timeoutInterval = 30
        _ = try await checked(r)
    }

    // MARK: show while it says

    /// One shown artifact, by the id the status gave: never a path. 403 while off on this phone, 404 once forgotten.
    func artifact(_ id: String) async throws -> ArtifactView {
        try JSONDecoder().decode(ArtifactView.self, from: try await checked(request("voice/artifact",
                                                                                     query: [URLQueryItem(name: "id", value: id)])))
    }
}
