import SwiftUI

/// Sample calls for looking at the screens without a Mac. Every name and word here is made up. Two ways in:
/// `-demo [call|sessions|edit|typing|request]` at launch (Debug builds only, for tests and screenshots; with
/// `-demoEnglish`, no Hebrew sample; `-demoStatus <json>` and `-demoNotes <json>` replace what the screen shows), and
/// "Try a demo" on the pairing screen (every build: App Review has no Mac to pair with), which shows the Demo badge.
struct Demo {
    enum Screen: String, CaseIterable { case call, sessions, edit, typing, request, brainDump, brainDumpReview, brainDumpPinned, brainDumpGone, meetingStart, meeting, meetingHand, meetingEnd, talking,
                       voiceLock, voiceLockEnrolling, voiceLockEnrolled, briefing, briefingPaused,
                       showing, showingOff, challenge, challengeEnded, conflict, conflictMeeting, dictionary, dictionaryLearned, drive,
                       whisper, whisperOff, rtl, machines, machinesOne, machinesOffline, machinesDrive, machinesSessions,
                       people, peopleWatch, peopleRemoved, peopleAdded, peopleAsked, peopleOpen, peopleResolved, peopleStart,
                       empty, noSessions, many, longNames, longRequest, hold, speaking, muted,
                       newSession, startPending, longTalk,
                       nightShiftStart, nightShift, nightShiftLedger, nightShiftPending, writing, held, thinking, working, addressed,
                       direct, directRTL, directWorking,
                       scopedYes, attachPending, attachChoose, memoryPaused, armed, watchProposal, inbox, inboxEmpty, updated, appOlder,
                       sessionsManager, someSessions, focusHistory, sideChat, sideChatPending, sideChatEnded, sessionLabels }
    let screen: Screen
    let status: API.Status
    var notes: [API.Note] = []
    /// Entered from "Try a demo": the header says Demo and offers the way out.
    var tried = false
    /// `-demoNoCall`: the Mac shell shows no call up (the menu bar's inbox as it is between calls).
    var noCall = false
    /// "Tell me when it's done": the watches the Mac menu lists (`.armed`, or `-demoHandoffs <json>`); fetched from nowhere.
    var handoffs: API.Handoffs? = nil
    /// The iPhone's home with no call (`inbox`): what finished in the last 12 hours, as GET /voice/inbox lists it.
    var inboxDone: [InboxDone] = []

    static func fromLaunch() -> Demo? {
        #if DEBUG
        let args = ProcessInfo.processInfo.arguments
        guard let i = args.firstIndex(of: "-demo") else { return nil }
        guard var demo = make(args.indices.contains(i + 1) ? Screen(rawValue: args[i + 1]) ?? .call : .call, english: args.contains("-demoEnglish")) else { return nil }
        // A picture of one exact moment (the site's story): the screen's status, and its notes, given as JSON.
        func given<T: Decodable>(_ name: String, _ type: T.Type) -> T? {
            guard let at = args.firstIndex(of: name), args.indices.contains(at + 1) else { return nil }
            return try? JSONDecoder().decode(type, from: Data(args[at + 1].utf8))
        }
        if let status = given("-demoStatus", API.Status.self) { demo = Demo(screen: demo.screen, status: status, notes: demo.notes) }
        if let notes = given("-demoNotes", [API.Note].self) { demo.notes = notes }
        if let handoffs = given("-demoHandoffs", API.Handoffs.self) { demo.handoffs = handoffs }
        demo.noCall = demo.noCall || args.contains("-demoNoCall")
        _ = updateSeenFromLaunch
        return demo
        #else
        return nil
        #endif
    }

    /// `-demoUpdateSeen <version>`: the version this app last said "Pointe was updated" for (UpdateLine.swift), set once
    /// per launch ("" is a first look). A plain -pointe.updated.seen would hold for the whole run, so Dismiss could not
    /// change it; and set on each fromLaunch (every redraw of the root) it woke the line's own setting, which redrew the
    /// root, which set it again: the app hung.
    static let updateSeenFromLaunch: Void = {
        #if DEBUG
        let args = ProcessInfo.processInfo.arguments
        guard let at = args.firstIndex(of: "-demoUpdateSeen"), args.indices.contains(at + 1) else { return }
        if args[at + 1].isEmpty { UserDefaults.standard.removeObject(forKey: UpdateNotice.key) }
        else { UserDefaults.standard.set(args[at + 1], forKey: UpdateNotice.key) }
        #endif
    }()

    /// "Try a demo": a call with a request waiting, so the approval card, the conversation and the sessions all show.
    static var tryIt: Demo? {
        guard var demo = make(.request) else { return nil }
        demo.tried = true
        return demo
    }

    /// The Hebrew samples of the screens that are not about Hebrew, with what `-demoEnglish` shows in their place: for
    /// pictures on the site, which are in English only. The Hebrew stays the default: the right-to-left checks read it.
    static let englishSamples = [("חנות", "store"), ("נשתמש במפתח אידמפוטנטי לכל חיוב.", "We use an idempotency key for every charge.")]

    static func inEnglish(_ json: String) -> String {
        englishSamples.reduce(json) { $0.replacingOccurrences(of: $1.0, with: $1.1) }
    }

    static func make(_ screen: Screen, english: Bool = false) -> Demo? {
        let json = english ? inEnglish(source(screen)) : source(screen)
        guard var status = try? JSONDecoder().decode(API.Status.self, from: Data(json.utf8)) else { return nil }
        status.attention = withAttention(status)
        if status.reading == nil { status.reading = API.ReadingStatus(on: false) }  // every screen: a Mac with the mute button
        if status.quick == nil { status.quick = .demo }  // and with quick settings
        if screen == .memoryPaused { status.memory_paused = "call" }  // the chip under the call's state (Memory.swift)
        let watches = screen == .armed ? try? JSONDecoder().decode(API.Handoffs.self, from: Data(armedJSON.utf8)) : nil
        if let watches { status.watching = watches.watching.count }  // what /voice/status says beside them: the phone's count
        let notes = (try? JSONDecoder().decode([API.Note].self, from: Data(notesJSON.utf8))) ?? []
        var demo = Demo(screen: screen, status: status, notes: [.meeting, .meetingHand, .meetingEnd].contains(screen) ? notes : [])
        demo.handoffs = watches
        if screen == .inbox || screen == .inboxEmpty { demo.noCall = true }  // the home with no call up (InboxHome.swift)
        if screen == .inbox {
            let now = Date().timeIntervalSince1970
            demo.inboxDone = [InboxDone(session: "shop", turns: 3, last_at: now - 1500), InboxDone(session: "search", last_at: now - 5400)]
        }
        return demo
    }

    /// Two watches, named as the Mac names them (Pointe's own name, quoted), never by a title.
    static let armedJSON = #"""
    {"watching": [{"id": "demo-h1", "source": "demo-shop", "name": "shop", "harness": "claude_code", "since": 1000, "how": "page", "expires_at": 44200, "said": "\"shop\""},
                  {"id": "demo-h2", "source": "demo-billing", "name": "billing/main", "harness": "codex", "since": 1100, "how": "voice", "expires_at": 44300, "said": "\"billing\""}],
     "proposals": [], "outcomes": [], "changed_outside": false}
    """#

    /// The attention entries a Mac sends with the screen's sessions (daemon._attention_of), so the demo answers, counts
    /// and lists as real use does: a held request has a permission entry (alerts.permission_alert) whose action digest
    /// an answer names, and ⌘↩ in the Mac's menu needs; a session done with its turn that waits on the user's words
    /// (`needs`, no request) has a question entry (alerts.question_alert), the item the inbox lists and every count
    /// counts. A fixture names only the session; this adds what it lacks, beside a screen's own entries.
    static func withAttention(_ status: API.Status) -> [API.Attention]? {
        let entries = status.attention ?? []
        let machines = MachineView(status)
        let since = (Date().timeIntervalSince1970 - 300).rounded()
        let held = Set(entries.filter { $0.kind == "permission" }.compactMap(\.request_id))
        let permissions = status.sessions.filter { $0.waiting && $0.request_id != nil && !held.contains($0.request_id!) }.map { s in
            let shown = RequestText.parse(s.request ?? "")
            let body = shown.lead ?? shown.exact
            return API.Attention(id: "permission:\(s.request_id!)", kind: "permission", text: body, session: s.name,
                                 request_id: s.request_id, title: "\(machines.label(s)) needs approval", body: body,
                                 approvable: !s.isOffline, at: since, item: "demo-\(s.request_id!)", trust: "held",
                                 action_digest: "demo-digest-\(s.request_id!)")
        }
        let listed = Set(entries.compactMap(\.session))
        let questions = status.sessions.filter { !$0.working && !$0.waiting && !($0.needs ?? "").isEmpty && !listed.contains($0.name) }.map { s in
            API.Attention(id: "question:\(s.name):\(Int(since))", kind: "question", text: s.needs, session: s.name,
                          title: "\(s.name) needs you", body: s.needs, approvable: false, at: since,
                          item: "demo-\(s.name)", trust: "reported", action_digest: "demo-digest-\(s.name)")
        }
        let added = permissions + questions
        return added.isEmpty ? status.attention : entries + added
    }

    /// The status a screen shows, as the Mac would send it.
    static func source(_ screen: Screen) -> String {
        switch screen {
        case .request: requestJSON
        case .drive: driveJSON
        case .brainDump: brainDumpJSON(review: false)
        case .brainDumpReview: brainDumpJSON(review: true)
        case .brainDumpPinned: brainDumpJSON(review: true, pinned: "docs")
        case .brainDumpGone: brainDumpJSON(review: true, gone: "old-lantern")
        case .meeting: meetingJSON(hand: false)
        case .meetingHand: meetingJSON(hand: true)
        case .meetingEnd: meetingEndJSON
        case .talking: talkingJSON
        case .longTalk: longTalkJSON
        case .voiceLock: voiceLockJSON(lockNew)
        case .voiceLockEnrolling: voiceLockJSON(lockEnrolling)
        case .voiceLockEnrolled: voiceLockJSON(lockEnrolled, request: true)
        case .conflict: conflictJSON
        case .conflictMeeting: conflictMeetingJSON
        case .briefing: briefingJSON(paused: false)
        case .briefingPaused: briefingJSON(paused: true)
        case .showing: showingJSON(on: true)
        case .showingOff: showingJSON(on: false)
        case .challenge: challengeJSON(on: true)
        case .challengeEnded: challengeJSON(on: false)
        case .dictionary, .dictionaryLearned: dictionaryJSON(learned: screen == .dictionaryLearned)
        case .whisper, .whisperOff: whisperJSON(on: screen == .whisper)
        case .writing: writingJSON
        case .thinking: waitingJSON(working: false)
        case .working: waitingJSON(working: true)
        case .addressed: addressedJSON
        case .held: heldJSON
        case .direct: directJSON(hebrew: false)  // Direct.swift
        case .directRTL: directJSON(hebrew: true)
        case .directWorking: directWorkingJSON
        case .rtl: rtlJSON
        case .empty, .noSessions, .many, .longNames, .longRequest, .hold: stressJSON(screen)
        case .machines, .machinesOne, .machinesOffline, .machinesDrive, .machinesSessions: machinesJSON(screen)  // Settings.swift
        case .people, .peopleWatch, .peopleRemoved, .peopleAdded, .peopleAsked, .peopleOpen, .peopleResolved, .peopleStart: peopleJSON(screen)  // PeopleDemo.swift
        case .newSession, .startPending: newSessionJSON(pending: screen == .startPending)  // NewSession.swift
        case .nightShiftStart, .nightShift, .nightShiftLedger, .nightShiftPending: nightShiftJSON(screen)  // NightShift.swift
        case .scopedYes: scopedYesJSON  // ScopedYes.swift
        case .sessionsManager, .someSessions, .focusHistory, .sessionLabels: focusJSON(screen)  // SessionsManagerCalls.swift
        case .sideChat, .sideChatPending, .sideChatEnded: sideChatJSON(screen)  // SideChat.swift
        case .attachPending, .attachChoose: attachJSON(choose: screen == .attachChoose)  // NewSession.swift
        case .inbox: inboxJSON()  // InboxHome.swift
        case .inboxEmpty: inboxEmptyJSON
        case .updated: withVersion("0.13.0", line: true)  // UpdateLine.swift
        case .appOlder: withVersion("0.99.0", line: false)
        case .watchProposal: #"{"watch_proposals": [{"id": "demo-p1", "name": "docs"}], "# + String(callJSON.drop { $0 != "{" }.dropFirst())  // Handoffs.swift
        default: callJSON
        }
    }

    /// The iPhone's home with no call: a held request, a question, a reply, a session at work, two watches.
    static func inboxJSON(now: Double = Date().timeIntervalSince1970) -> String {
        let request = #"Bash in /work/other-repo\n{\"command\": \"git push --force-with-lease origin retry-fix\"}"#
        return """
        {"active": null, "connected": false, "mode": "orchestrator", "polish": false, "hearing": "", "talk": [], "watching": 2,
         "sessions": [
          {"name": "api", "working": true, "waiting": true, "request": "\(request)", "request_id": "ab12cd34", "voice_can_approve": true},
          {"name": "docs", "working": false, "waiting": false, "needs": "Should the changelog list the retry fix under Fixes or under Changes?"},
          {"name": "mobile", "working": false, "waiting": false},
          {"name": "billing/main", "working": true, "waiting": false}],
         "attention": [{"id": "agent_reply:mobile:1", "kind": "agent_reply", "session": "mobile", "title": "mobile replied",
                        "body": "The release build passes on both simulators.", "at": \(now - 60), "trust": "reported", "action_digest": "cccc"}]}
        """
    }

    /// The same home with nothing that waits.
    private static let inboxEmptyJSON = """
    {"active": null, "connected": false, "mode": "orchestrator", "polish": false, "hearing": "", "talk": [], "attention": [],
     "sessions": [{"name": "shop", "working": false, "waiting": false}, {"name": "docs", "working": false, "waiting": false}]}
    """

    /// The call, from a Mac that runs `version`, with its CHANGELOG.md line when `line`.
    private static func withVersion(_ version: String, line: Bool) -> String {
        let changelog = line ? #"{"version": "\#(version)", "subject": "The inbox on the iPhone, and a line when Pointe was updated", "anchor": "013-beta"}"# : "null"
        return #"{"version": "\#(version)", "changelog": \#(changelog), "# + String(callJSON.drop { $0 != "{" }.dropFirst())
    }

    static let pairing = Pairing(host: "demo.invalid", port: 7443, fingerprint: String(repeating: "0", count: 64),
                                 key: String(repeating: "x", count: 32))

    static let sessions = """
    [{"name": "billing/main", "working": true, "waiting": false, "needs": null, "harness": "claude-code"},
     {"name": "docs", "working": false, "waiting": false, "needs": null, "harness": "opencode"},
     {"name": "river-lantern", "working": false, "waiting": false, "needs": "a decision on the retry budget", "harness": "codex"}]
    """

    static let talk = """
    [{"id": 40, "who": "user", "text": "what's billing doing", "typed": false, "corrected": false,
      "understood": "What is the billing session doing?"},
     {"id": 41, "who": "assistant", "text": "It finished the retry fix. Tests pass. It wants to know if it should open the PR."},
     {"id": 42, "who": "user", "text": "yes and tell docs to update the change log", "typed": false, "corrected": false,
      "understood": "Yes. And tell docs to update the changelog."},
     {"id": 43, "who": "assistant", "text": "Docs is on it. Billing is opening the PR."},
     {"id": 44, "who": "user", "text": "by the way why did billing drop the queue idea", "typed": true, "corrected": false},
     {"id": 45, "who": "assistant", "text": "Duplicate charges during failover. It decided that an hour ago."},
     {"id": 46, "who": "user", "text": "tell building to bump the timeout to 30 seconds", "typed": false, "corrected": true,
      "understood": "Tell billing to raise the timeout to 30 seconds."}]
    """

    /// The dictionary in status: the menu item shows; with `learned`, a fix just taught "Quillfeather" (the toast).
    private static func dictionaryJSON(learned: Bool) -> String {
        """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
         "sessions": \(sessions), "talk": \(talk),
         "dictionary": {"count": 2, "cap": 400, "full": false, "learn": true, "problem": null,
                        "learned_this_call": \(learned ? "[{\"term\": \"Quillfeather\", \"at\": 1}]" : "[]")}}
        """
    }

    /// The owner's turn was taken and nothing is said yet ("Thinking…"), or billing has their request ("billing/main is
    /// working…"): Thinking.swift.
    private static func waitingJSON(working: Bool) -> String {
        """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
         "sessions": \(sessions),
         "talk": [{"id": 40, "who": "user", "text": "what's billing doing", "typed": false, "corrected": false},
                  {"id": 41, "who": "assistant", "text": "It finished the retry fix. Tests pass. It wants to know if it should open the PR."},
                  {"id": 42, "who": "user", "text": "Ask it to run the whole suite on the staging copy first.", "typed": false, "corrected": false}
                  \(working ? #", {"id": 43, "who": "assistant", "text": "Asked billing to run the whole suite on the staging copy."}"# : "")],
         "phase": \(working ? #"{"name": "working", "session": "billing/main", "since": 1700000000}"# : #"{"name": "thinking", "session": null, "since": 1700000000}"#)}
        """
    }

    /// "Only when I say Pointe" is on, and nothing is being said: the line says how to talk (Addressed.swift).
    private static let addressedJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
     "sessions": \(sessions),
     "talk": [{"id": 40, "who": "user", "text": "what's billing doing", "typed": false, "corrected": false},
              {"id": 41, "who": "assistant", "text": "It finished the retry fix. Tests pass. It wants to know if it should open the PR."}],
     "ptt": {"mode": "addressed", "open": false},
     "addressed": {"on": true, "open": false, "dropped": 3}}
    """

    /// Pointe muted, its newest reply just written: the status line says "Writing…" (Mute.swift).
    private static let writingJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
     "sessions": \(sessions),
     "talk": [{"id": 40, "who": "user", "text": "what's billing doing", "typed": false, "corrected": false},
              {"id": 41, "who": "assistant", "text": "It finished the retry fix. Tests pass. It wants to know if it should open the PR."},
              {"id": 42, "who": "user", "text": "Open the PR.\\nThen ask docs to update the changelog.", "typed": true, "corrected": false},
              {"id": 43, "who": "assistant", "text": "Billing is opening the PR. Docs is on the changelog."},
              {"id": 45, "who": "assistant", "text": "Billing opened PR 212. All 48 tests pass."}],
     "reading": {"on": true, "held": null, "read_through": -1, "writing": true}}
    """

    /// Session mode on billing: two updates from other sessions held (one an approval, whose card stays and is tapped).
    private static let heldJSON = """
    {"active": "billing/main", "connected": true, "mode": "session", "polish": false,
     "sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null, "harness": "claude-code"},
                  {"name": "docs", "working": false, "waiting": false, "needs": null, "harness": "opencode"},
                  {"name": "river-lantern", "working": false, "waiting": true, "needs": null, "harness": "codex",
                   "request": "Bash\\n{\\"command\\": \\"npm test\\"}", "request_id": "r7", "voice_can_approve": true}],
     "talk": \(talk),
     "held": {"count": 2, "line": "2 updates from other sessions", "approvals": 1,
              "items": [{"session": "docs", "kind": "report", "line": "The changelog is updated for 2.4.", "at": 1},
                        {"session": "river-lantern", "kind": "approval", "line": "needs your approval", "at": 2}]}}
    """

    /// Whisper mode from the Mac: on (with the voice lock at Approvals, and push to talk off, so both notes show), or off.
    private static func whisperJSON(on: Bool) -> String {
        let note = "Your voiceprint was learned from your normal voice. A whispered yes may not match it: then tap to approve."
        let whisper = on ? "{\"on\": true, \"output_gain\": 0.5, \"max_words\": 20, \"suggest_ptt\": true, \"lock_note\": \"\(note)\"}"
                         : "{\"on\": false, \"output_gain\": 1.0, \"max_words\": null, \"suggest_ptt\": false, \"lock_note\": null}"
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
         "hearing": "ask billing whether the retry fix landed", "sessions": \(sessions), "talk": \(talk),
         "whisper": \(whisper)}
        """
    }

    /// Right-to-left messages: Hebrew, Arabic, a sentence that starts in Hebrew with English inside, and English.
    private static let rtlJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
     "hearing": "תבדוק את ה-retry ב-billing.", "sessions": \(sessions),
     "talk": [{"id": 1, "who": "user", "text": "מה המצב של billing?", "typed": false, "corrected": false},
              {"id": 2, "who": "assistant", "text": "הוא סיים את התיקון. הבדיקות עוברות."},
              {"id": 3, "who": "user", "text": "أرسل الإصلاح للمراجعة.", "typed": false, "corrected": false},
              {"id": 4, "who": "assistant", "text": "פתחתי PR חדש ל-billing. הוא מעלה את ה-timeout לשלושים שניות ומוסיף בדיקה לכפל חיובים בזמן failover."},
              {"id": 5, "who": "user", "text": "And tell docs to update the changelog.", "typed": false, "corrected": false}]}
    """

    /// The edges of the layout: nothing said, no session, twenty sessions, long and Hebrew names, a very long command, a hold.
    private static func stressJSON(_ screen: Screen) -> String {
        let long = "payments-gateway/feature/idempotency-keys-for-refunds"
        let command = (1...9).map { "uv run pytest -q tests/test_refunds_\($0).py --maxfail=1 --timeout=120" }.joined(separator: " && ")
        let many = (1...20).map { n in
            #"{"name": "\#(["billing", "docs", "shop", "api", "river"][n % 5])-\#(n)", "working": \#(n % 3 == 0), "waiting": false, "needs": \#(n == 4 ? "\"a decision\"" : "null"), "harness": "\#(["claude-code", "codex", "opencode", "pi"][n % 4])"}"#
        }.joined(separator: ",")
        let named = """
        [{"name": "\(long)", "working": true, "waiting": true, "needs": null, "harness": "codex",
          "request": "Bash: Push the branch\\n{\\"command\\": \\"git push --force-with-lease origin \(long)\\"}", "request_id": "long-1", "voice_can_approve": true},
         {"name": "חנות-מקוונת/ענף-תשלומים", "working": false, "waiting": false, "needs": "לאשר את תקציב הניסיונות החוזרים", "harness": "claude-code"},
         {"name": "docs", "working": false, "waiting": false, "needs": null, "harness": "opencode"}]
        """
        let asking = """
        [{"name": "billing/main", "working": true, "waiting": true, "needs": null, "request": "Bash: Run every refund test\\n{\\"command\\": \\"\(command)\\"}",
          "request_id": "long-2", "voice_can_approve": false},
         {"name": "docs", "working": false, "waiting": false, "needs": null}]
        """
        let list = switch screen {
        case .noSessions: "[]"
        case .many: "[\(many)]"
        case .longNames: named
        case .longRequest: asking
        default: sessions
        }
        let hold = screen == .hold ? #", "hold": {"since": 1700000000, "said": "so the thing about the retry loop is"}"# : ""
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": \(list), "talk": \(screen == .empty || screen == .noSessions ? "[]" : talk)\(hold)}
        """
    }

    private static let callJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": true,
     "hearing": "and after that ask river lantern whether the retry", "sessions": \(sessions), "talk": \(talk),
     "local": {"mode": "voice", "models": "ready", "line": "Voice stays on your Mac: on · models on this Mac"},
     "tokens": {"context": 12480, "at": "10:42:07"},
     "recent": [{"at": "10:41:50", "said": "tell docs to update the change log", "to": ["docs"], "how": "(named)"},
                {"at": "10:42:01", "said": "push it", "to": [], "how": "blocked: ambiguous between billing/main and docs"}]}
    """

    /// A conversation long enough to scroll; in this demo a new line arrives every second and a half (CallView), so a
    /// test can read above and see the New pill come and go.
    private static var longTalkJSON: String {
        let turns = (1...30).map { Demo.line($0) }.joined(separator: ",")
        // Every feature a current Mac reports, so the ••• menu is as long as on a real call.
        let features = #""machines": [{"id": "hub", "name": "studio", "here": true, "os": "macos", "online": true, "sessions": 3, "need": 0}], "invite": null, "whisper": {"on": false, "output_gain": 1.0, "max_words": null, "suggest_ptt": false, "lock_note": null}, "dictionary": {"count": 2, "cap": 400, "full": false, "learn": true, "problem": null, "learned_this_call": []}, "voice_lock": \#(lockNew), "conflicts": [], "show_on_phone": false, "drive": {"on": false, "since": null, "how": null, "pending": []}, "local": {"mode": "voice", "models": "ready", "line": "Voice stays on your Mac: on · models on this Mac"}"#
        return #"{"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "sessions": \#(sessions), "talk": [\#(turns)], \#(features)}"#
    }

    private static func line(_ n: Int) -> String {
        n % 2 == 1 ? #"{"id": \#(n), "who": "user", "text": "what is billing doing now, line \#(n)", "typed": false, "corrected": false}"#
                   : #"{"id": \#(n), "who": "assistant", "text": "Billing is still on the retry fix, line \#(n). The tests for refunds pass and it is writing the summary."}"#
    }

    /// The next line of the long conversation.
    static func nextLine(after talk: [API.Turn]) -> API.Turn {
        let n = (talk.map(\.id).max() ?? 0) + 1
        return (try? JSONDecoder().decode(API.Turn.self, from: Data(line(n).utf8))) ?? API.Turn(id: n, who: "assistant", text: "line \(n)", understood: nil, typed: nil, corrected: nil)
    }

    /// Push to talk, held open on the Mac: the ring and the state line show the Mac's gate.
    private static let talkingJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false,
     "hearing": "ask docs whether the changelog", "sessions": \(sessions), "talk": \(talk),
     "ptt": {"mode": "ptt", "open": true, "closed_why": ""}}
    """

    // MARK: conflict alarm

    private static let conflicts = """
    [{"id": "c0ffee01", "a": "river-lantern", "b": "billing/main", "agent_a": "Codex", "agent_b": "Claude",
      "claim_a": "The migration adding the refund_reason column ran on staging and passed.",
      "claim_b": "The refunds test that reads refund_reason failed on staging: the column does not exist.",
      "at_a": 1700000000, "at_b": 1700000720, "at": 1700000725, "why": "The column cannot both exist and be missing.",
      "severity": "high", "questions": {"a": "Which database did the migration run against?", "b": "Which database did the test use?"},
      "branches": null, "asked": [], "state": "open"}]
    """

    private static let conflictJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
     "sessions": \(sessions), "talk": \(talk), "conflicts": \(conflicts),
     "attention": [{"id": "conflict:c0ffee01", "kind": "conflict", "text": "river-lantern and billing/main disagree"}]}
    """

    private static var conflictMeetingJSON: String {
        meetingJSON(hand: false).replacingOccurrences(of: #""notes": {"#, with: #""conflicts": \#(conflicts), "notes": {"#)
    }

    // MARK: audio briefings

    /// A scheduled briefing waits (the banner), or one is paused after its first part.
    private static func briefingJSON(paused: Bool) -> String {
        let briefing = paused
            ? #"{"playing": false, "paused": "question", "part": 1, "parts": 3, "id": "b7c1", "building": false, "latest_id": "b7c1", "ready": null}"#
            : #"{"playing": false, "paused": "", "part": 0, "parts": 0, "id": null, "building": false, "latest_id": "b7c1", "ready": {"id": "b7c1", "at": 1700000000, "slot": "2026-11-12 08:30", "empty": false}}"#
        let attention = paused ? "[]" : #"[{"id": "briefing:b7c1", "kind": "briefing", "text": "Your 08:30 briefing is ready."}]"#
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": \(sessions), "talk": \(talk), "attention": \(attention), "briefing": \(briefing)}
        """
    }

    static let briefingsPage = try? JSONDecoder().decode(API.BriefingsPage.self, from: Data(briefingsJSON.utf8))

    private static let briefingsJSON = """
    {"briefings": [
      {"id": "b7c1", "at": 1700000000, "since": 1699970000, "since_label": "overnight", "length": "normal", "scheduled": true,
       "slot": "2026-11-12 08:30", "heard": false, "empty": false,
       "opener": "Three sessions overnight. river-lantern needs you; billing/main failed; docs is done.",
       "sections": [{"session": "river-lantern", "status": "waiting", "text": "river-lantern waits for your answer on the retry budget."},
                    {"session": "billing/main", "status": "failed", "text": "billing/main: 2 of 40 checkout tests failed after the retry change."},
                    {"session": "docs", "status": "done", "text": "docs updated the changelog and opened a PR."}]},
      {"id": "a1f0", "at": 1699900000, "since": 1699880000, "since_label": "today", "length": "short", "scheduled": false,
       "slot": "", "heard": true, "empty": true, "opener": "Quiet today. Nothing waits on you.", "sections": []}],
     "schedule": {"time": "08:30", "days": [0, 1, 2, 3, 4], "length": "normal", "speak_on_connect": true, "skip_empty": false},
     "status": null}
    """

    // MARK: owner-voice lock

    /// Voices, as a Mac with an ElevenLabs key and two agents answers (pointe/voices.py made this text).
    static let voices: API.Voices? = try? JSONDecoder().decode(API.Voices.self, from: Data(#"""
    {"vendor": "elevenlabs", "name": "ElevenLabs v4 Turbo", "features": [{"id": "hebrew", "title": "Hebrew voices", "state": "ok"}, {"id": "speed", "title": "Speaking speed", "state": "ok"}, {"id": "streaming", "title": "Read as written", "state": "ok"}, {"id": "agentVoices", "title": "A voice for each agent", "state": "ok"}, {"id": "previews", "title": "Hear a voice before you choose", "state": "ok"}, {"id": "ownVoices", "title": "Your own voices", "state": "ok"}, {"id": "localVoice", "title": "A voice that stays on this Mac", "state": "greyed", "reason": "ElevenLabs v4 Turbo is a cloud voice: your words go to it to be spoken.", "suggest": {"vendor": "local", "command": "pointe local voice", "line": "A voice that stays on this Mac: switch to the setup Voice stays on your Mac, pointe local voice"}}], "vendors": [{"id": "elevenlabs:eleven_v4_turbo", "name": "ElevenLabs v4 Turbo", "in_use": true, "key": true, "hebrew": true, "first_audio_ms": 213, "usd_per_1k": 0.04, "live": true, "command": ""}, {"id": "elevenlabs:eleven_v3_conversational", "name": "ElevenLabs v3 Conversational", "in_use": false, "key": true, "hebrew": true, "first_audio_ms": 181, "usd_per_1k": 0.04, "live": true, "command": ""}, {"id": "elevenlabs:eleven_flash_v2_5", "name": "ElevenLabs Flash v2.5", "in_use": false, "key": true, "hebrew": false, "first_audio_ms": 174, "usd_per_1k": 0.04, "live": true, "command": ""}, {"id": "soniox:tts-rt-v2", "name": "Soniox", "in_use": false, "key": true, "hebrew": true, "first_audio_ms": 301, "usd_per_1k": 0.05, "live": true, "command": ""}, {"id": "gemini:gemini-3.8-flash-lite-tts", "name": "Gemini Flash-Lite", "in_use": false, "key": true, "hebrew": true, "first_audio_ms": 441, "usd_per_1k": 0.012, "live": true, "command": ""}, {"id": "gemini:gemini-3.8-flash-tts", "name": "Gemini Flash", "in_use": false, "key": true, "hebrew": true, "first_audio_ms": 733, "usd_per_1k": 0.018, "live": true, "command": ""}, {"id": "openai:gpt-4o-mini-tts", "name": "OpenAI", "in_use": false, "key": false, "hebrew": true, "first_audio_ms": 799, "usd_per_1k": 0.035, "live": true, "command": "pointe key openai"}, {"id": "cartesia:sonic-3.6", "name": "Cartesia Sonic", "in_use": false, "key": false, "hebrew": true, "first_audio_ms": null, "usd_per_1k": 0.05, "live": false, "command": "pointe key cartesia"}, {"id": "deepgram:aura-2", "name": "Deepgram Aura-2", "in_use": false, "key": false, "hebrew": false, "first_audio_ms": null, "usd_per_1k": 0.03, "live": false, "command": "pointe key deepgram"}, {"id": "local:kokoro-mlx", "name": "This Mac (Kokoro)", "in_use": false, "key": true, "hebrew": false, "first_audio_ms": 185, "usd_per_1k": null, "live": true, "command": ""}], "pointe": {"en": {"id": "cjVigY5qzO86Huf0OWal", "name": "Eric", "describe": "Smooth · mid pitch", "pitch": "mid pitch", "own": false, "cast": true}, "he": {"id": "cjVigY5qzO86Huf0OWal", "name": "Eric", "describe": "Smooth · mid pitch", "pitch": "mid pitch", "own": false, "cast": true}}, "agents": [{"name": "juniper", "voice": {"id": "Xb7hH8MSUJpSbSDYk0k2", "name": "Alice", "describe": "Clear · higher pitch", "pitch": "higher pitch", "own": false, "cast": true}, "sample": {"en": "Hi Dana, this is juniper. I finished, and two things are waiting for you.", "he": "היי Dana, כאן juniper. סיימתי, ושני דברים מחכים לך."}}, {"name": "hermes", "voice": {"id": "bIHbv24MWmeRgasZH58o", "name": "Will", "describe": "Optimist · lower pitch", "pitch": "lower pitch", "own": false, "cast": true}, "sample": {"en": "Hi Dana, this is hermes. I finished, and two things are waiting for you.", "he": "היי Dana, כאן hermes. סיימתי, ושני דברים מחכים לך."}}], "voices": [{"id": "cjVigY5qzO86Huf0OWal", "name": "Eric", "describe": "Smooth · mid pitch", "pitch": "mid pitch", "own": false, "cast": true, "favourite": false, "used_by": ["Pointe, English", "Pointe, Hebrew"], "hebrew": true}, {"id": "cgSgspJ2msm6clMCkdW9", "name": "Jessica", "describe": "Playful · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "describe": "Reassuring · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "Xb7hH8MSUJpSbSDYk0k2", "name": "Alice", "describe": "Clear · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": ["juniper"], "hebrew": true}, {"id": "nPczCjzI2devNBz1zQrb", "name": "Brian", "describe": "Deep · lower pitch", "pitch": "lower pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "JBFqnCBsd6RMkjVDRZzb", "name": "George", "describe": "Warm · mid pitch", "pitch": "mid pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "IKne3meq5aSn9XLyUdCD", "name": "Charlie", "describe": "Energetic · mid pitch", "pitch": "mid pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "pFZP5JQG7iQjIQuC4Bku", "name": "Lily", "describe": "Velvety · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "SAz9YHcvj6GT2YYXdXww", "name": "River", "describe": "Relaxed · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "pqHfZKP75CvOlQylNhV4", "name": "Bill", "describe": "Wise · mid pitch", "pitch": "mid pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "XrExE9yKIg1WjnnlVkGX", "name": "Matilda", "describe": "Professional · higher pitch", "pitch": "higher pitch", "own": false, "cast": true, "favourite": false, "used_by": [], "hebrew": true}, {"id": "bIHbv24MWmeRgasZH58o", "name": "Will", "describe": "Optimist · lower pitch", "pitch": "lower pitch", "own": false, "cast": true, "favourite": false, "used_by": ["hermes"], "hebrew": true}], "alike": [], "all": true, "sample": {"en": "Hi Dana, this is Pointe. I finished, and two things are waiting for you.", "he": "היי Dana, כאן פוינט. סיימתי, ושני דברים מחכים לך."}}
    """#.utf8))

    /// The approvals record's sample: the same invented answers as tests/fixtures/approvals_journal.jsonl.
    static let approvals: [API.Approval] = (try? JSONDecoder().decode([API.Approval].self, from: Data(#"""
    [{"at": "2026-11-21 08:00:00.250", "session": "harbor", "request_id": "p5", "decision": "allow", "by": "voice", "request": "Bash\ncat > docs/retry-plan.md <<'EOF'\nRetry plan\n\nWhen the queue drops a message during failover, the worker", "cut": true, "lock": "commands", "score": 0.64},
     {"at": "2026-11-20 11:05:31.900", "session": "bluebell/dev", "request_id": "p4", "decision": "deny", "by": "voice", "request": "Bash\nnpm publish", "lock": "off"},
     {"at": "2026-11-20 11:02:10.007", "session": "docs", "machine": "devbox", "request_id": "p3", "decision": "allow", "by": "notification", "request": "Edit\ndocs/changelog.md", "lock": "off"},
     {"at": "2026-11-20 09:20:44.500", "session": "river-lantern/main", "request_id": "p2", "decision": "deny", "by": "tap", "request": "Bash\nrm -rf build", "lock": "approvals"},
     {"at": "2026-11-20 09:14:02.121", "session": "bluebell/dev", "request_id": "p1", "decision": "allow", "by": "voice", "request": "Bash\ngit push --force-with-lease origin retry-fix", "lock": "approvals", "score": 0.71}]
    """#.utf8))) ?? []

    private static func voiceLockJSON(_ lock: String, request: Bool = false) -> String {
        let billing = request
            ? #"{"name": "billing/main", "working": true, "waiting": true, "needs": null, "request": "git push origin retry-fix", "request_id": "ef56ab78", "voice_can_approve": true}"#
            : #"{"name": "billing/main", "working": true, "waiting": false, "needs": null}"#
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": [\(billing), {"name": "docs", "working": false, "waiting": false, "needs": null}], "talk": \(talk),
         "voice_lock": \(lock)}
        """
    }

    private static let lockLines = #"["The quick brown fox jumps over the lazy dog.", "Pack my box with five dozen jugs.", "Bright vixens jump; dozy fowl quack.", "שלום, זה הקול שלי.", "היום יום יפה לתכנת.", "אני מדבר בקצב רגיל."]"#

    private static let lockNew = """
    {"level": "off", "enrolled": false, "devices": [], "enrolling": null, "lines": \(lockLines), "model": "ready",
     "problem": null, "ignored": {"count": 0, "last_at": null, "recent": []}, "speaker": null, "unsure_streak": 0}
    """

    private static let lockEnrolling = """
    {"level": "off", "enrolled": false, "devices": [], "lines": \(lockLines), "model": "downloading", "problem": null,
     "enrolling": {"device": "iPhone", "progress": 0.42, "line": 2, "text": "Pack my box with five dozen jugs.",
                   "seconds": 10.5, "segments": 2, "rejected": 1, "last_reason": "too quiet"},
     "ignored": {"count": 0, "last_at": null, "recent": []}, "speaker": null, "unsure_streak": 0}
    """

    private static let lockEnrolled = """
    {"level": "approvals", "enrolled": true, "enrolling": null, "lines": \(lockLines), "model": "ready", "problem": null,
     "devices": [{"device": "iPhone", "seconds": 31.2, "segments": 6, "enrolled_at": 1700000000},
                 {"device": "iPhone · AirPods Pro", "seconds": 28.4, "segments": 5, "enrolled_at": 1700003600}],
     "ignored": {"count": 2, "last_at": 1700007300, "recent": [{"at": 1700007200, "secs": 1.8},
                 {"at": 1700007300, "secs": 2.4, "text": "tell docs to delete the branch"}]},
     "speaker": {"owner": false, "score": 0.31, "at": 1700007300}, "unsure_streak": 3}
    """

    // MARK: show while it says

    private static let shownArtifacts = """
    [{"id": "s3a0", "kind": "test", "name": "test output", "path": "", "range": null, "failed": true},
     {"id": "s3a1", "kind": "edit", "name": "pricing.py", "path": "billing/pricing.py", "range": [40, 42], "failed": false},
     {"id": "s3a2", "kind": "read", "name": "test_pricing.py", "path": "tests/test_pricing.py", "range": null, "failed": false},
     {"id": "s3a3", "kind": "edit", "name": ".env", "path": ".env", "range": null, "failed": false, "refused": "a hidden file: not shown"}]
    """

    /// The Mac's own gate: off, it sends no showing at all.
    private static func showingJSON(on: Bool) -> String {
        let showing = on ? """
        {"id": "s3", "session": "billing/main", "since": 1700000000, "summary": "pricing.py · edited 40–42 · 1 failing test",
         "current": "s3a1", "artifacts": \(shownArtifacts)}
        """ : "null"
        let earlier = on ? """
        [{"id": "s3", "session": "billing/main", "at": 1700000000, "summary": "pricing.py · edited 40–42 · 1 failing test", "artifacts": \(shownArtifacts)},
         {"id": "s2", "session": "docs", "at": 1699999000, "summary": "changelog.md · edited 3–9",
          "artifacts": [{"id": "s2a0", "kind": "edit", "name": "changelog.md", "path": "changelog.md", "range": [3, 9], "failed": false}]}]
        """ : "[]"
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": \(sessions), "talk": \(talk), "showing": \(showing), "shown_earlier": \(earlier), "show_on_phone": \(on)}
        """
    }

    static func artifact(_ id: String) -> API.ArtifactView? {
        let lines = (20...62).map { n -> String in
            let text = n == 40 ? "    for attempt in range(retries):" : n == 41 ? "        delay = backoff(attempt)" : n == 42 ? "        await sleep(delay)" : "    # step \(n)"
            return #"{"n": \#(n), "text": "\#(text)", "hl": \#((40...42).contains(n))}"#
        }.joined(separator: ",")
        let json: String? = switch id {
        case "s3a0": #"{"id": "s3a0", "kind": "test", "name": "test output", "failed": true, "command": "uv run pytest -q tests/test_pricing.py", "output": "tests/test_pricing.py::test_discount FAILED\n    assert price(100, 'GOLD') == 80\nE   AssertionError: assert 90 == 80\n=========== 1 failed, 4 passed in 0.31s ===========", "focus": 1}"#
        case "s3a1": #"{"id": "s3a1", "kind": "edit", "name": "pricing.py", "path": "billing/pricing.py", "range": [40, 42], "lines": [\#(lines)], "total": 100, "changed_since": false, "diff": "--- a/billing/pricing.py\n+++ b/billing/pricing.py\n@@ -38,5 +38,5 @@\n     # step 38\n-    for attempt in range(5):\n+    for attempt in range(retries):\n         delay = backoff(attempt)"}"#
        case "s3a2": #"{"id": "s3a2", "kind": "read", "name": "test_pricing.py", "path": "tests/test_pricing.py", "lines": [{"n": 1, "text": "def test_discount():", "hl": false}, {"n": 2, "text": "    assert price(100, 'GOLD') == 80", "hl": false}], "changed_since": true}"#
        case "s2a0": #"{"id": "s2a0", "kind": "edit", "name": "changelog.md", "path": "changelog.md", "range": [3, 9], "problem": "no longer there"}"#
        default: nil
        }
        return json.flatMap { try? JSONDecoder().decode(API.ArtifactView.self, from: Data($0.utf8)) }
    }

    // MARK: challenge me

    /// A challenge on, two objections and an answer in Hebrew; or ended, with its verdict, until closed.
    private static func challengeJSON(on: Bool) -> String {
        let verdict = on ? "" : #", {"kind": "verdict", "text": "Ship the retry fix behind a flag; keep the queue idea shelved.", "at": 1700000300}"#
        return """
        {"active": "billing/main", "connected": true, "mode": "\(on ? "challenge" : "orchestrator")", "polish": false, "hearing": "",
         "sessions": \(sessions), "talk": \(talk),
         "challenge": {"id": "c7", "on": \(on), "since": 1700000000, "ended_at": \(on ? "null" : "1700000300"),
                       "plan": "Move the checkout retries into a queue so a slow gateway never blocks the customer.",
                       "sessions": ["billing/main"], "objections": 2, "evidence": 3,
                       "verdict": \(on ? "null" : #""Ship the retry fix behind a flag; keep the queue idea shelved.""#),
                       "items": [{"kind": "objection", "text": "A queue replays the charge on failover: billing dropped it for duplicate charges.", "at": 1700000100},
                                 {"kind": "rebuttal", "text": "נשתמש במפתח אידמפוטנטי לכל חיוב.", "at": 1700000150},
                                 {"kind": "objection", "text": "The gateway ignores that key on refunds.", "at": 1700000200}\(verdict)]}}
        """
    }

    // MARK: brain dump (BrainDump.swift): dumping, with two thoughts landed and a third being heard; or the structured prompt in review,
    // started in orchestrator mode, or in session mode pinned to `pinned`, or pinned to `gone`, which has since left.

    private static func brainDumpJSON(review: Bool, pinned: String? = nil, gone: String? = nil) -> String {
        let quoted = { (s: String?) in s.map { "\"\($0)\"" } ?? "null" }
        let sendTo = #"{"orchestrator": \#(pinned == nil), "session": \#(quoted(pinned)), "gone": \#(quoted(gone))}"#
        let thoughts = """
        [{"text": "So the checkout keeps timing out for some customers.", "at": 1700000100},
         {"text": "I think it's the retry loop, it retries five times with no backoff.", "at": 1700000130},
         {"text": "We must not touch the tax service this sprint.", "at": 1700000160}]
        """
        let prompt = """
        {"goal": "stop the checkout timing out for some customers",
         "context": ["the retry loop retries five times with no backoff"],
         "constraints": ["we must not touch the tax service this sprint"],
         "open_questions": ["whether the timeout is on our side or the provider's"],
         "text": "Goal\\nstop the checkout timing out for some customers\\n\\nContext\\n- the retry loop retries five times with no backoff\\n\\nConstraints\\n- we must not touch the tax service this sprint\\n\\nOpen questions\\n- whether the timeout is on our side or the provider's"}
        """
        return """
        {"active": \(quoted(pinned ?? "billing/main")), "connected": true, "mode": \(pinned == nil ? "\"orchestrator\"" : "\"session\""), "polish": false,
         "hearing": \(review ? "\"\"" : "\"and maybe the cache should live per merchant\""), "sessions": \(sessions), "talk": \(talk),
         "brain_dump": {"id": "demo-dump", "state": \(review ? "\"review\"" : "\"dumping\""), "since": 1700000090, "thoughts": \(thoughts),
                        "dropped": 0, "prompt": \(review ? prompt : "null"), "target": null, "problem": null, "resumed": false, "fallback": false,
                        "send_to": \(sendTo)}}
        """
    }

    private static let requestJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
     "sessions": [{"name": "billing/main", "working": true, "waiting": true, "needs": null,
                   "request": "git push --force-with-lease origin retry-fix", "request_id": "ab12cd34", "voice_can_approve": true},
                  {"name": "docs", "working": false, "waiting": false, "needs": null}],
     "talk": \(talk)}
    """

    /// Drive mode on, with a request a spoken yes may not answer from the road: no buttons, "I've stopped" instead.
    private static let driveJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
     "sessions": [{"name": "billing/main", "working": true, "waiting": true, "needs": null,
                   "request": "Bash: Clean the build\\n{\\"command\\": \\"rm -rf build\\"}", "request_id": "ab12cd34", "voice_can_approve": true},
                  {"name": "docs", "working": false, "waiting": false, "needs": null}],
     "talk": \(talk),
     "drive": {"on": true, "since": 1794400000, "how": "voice",
               "pending": [{"session": "billing/main", "request_id": "ab12cd34", "voice": false}]}}
    """

    private static let speakers = """
    [{"label": "1", "name": null, "is_owner": true, "turns": 9}, {"label": "2", "name": "Dana", "is_owner": false, "turns": 14},
     {"label": "3", "name": null, "is_owner": false, "turns": 6}]
    """

    private static func meetingJSON(hand: Bool) -> String {
        let since = Date().timeIntervalSince1970 - 1_712
        return """
        {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": \(sessions), "talk": [], "notes": {"version": 7, "last_id": 9},
         "meeting": {"on": true, "mode": "\(hand ? "participating" : "listening")", "since": \(since), "speakers": \(speakers),
                     "owner_known": true, "speaking": false, "paused": false, "recording": true, "turns": 29,
                     "vendors": {"room_audio": "soniox", "notes": "anthropic", "speech": "elevenlabs", "commands": "anthropic"},
                     "sessions": ["billing/main"], "auto_lookups": false,
                     "hand": \(hand ? #"{"line": "The retry fix already shipped in billing an hour ago.", "at": \#(since + 1_600), "urgency": "now"}"# : "null")}}
        """
    }

    private static let meetingEndJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
     "sessions": \(sessions), "talk": [],
     "meeting": {"on": false, "ended": true, "since": 1700000000,
       "result": {"summary": "The team agreed to ship the retry fix behind a flag on Thursday. The queue idea stays shelved.",
                  "decisions": ["Ship the retry fix behind a flag", "No queue for now"],
                  "action_items": [{"what": "Open the PR for the retry fix", "owner": "You", "due": "Thursday"},
                                   {"what": "Draft the rollout note", "owner": "Dana", "due": null}],
                  "open_questions": ["What timeout does the partner gateway use?"]}}}
    """

    private static let notesJSON = """
    [{"id": 1, "kind": "brief", "at": 1700000000, "text": "Weekly sync: retry fix rollout, queue idea, partner timeouts.", "state": "open"},
     {"id": 2, "kind": "decision", "at": 1700000300, "text": "Ship the retry fix behind a flag.", "meta": {"why": "Dana and You agreed"}, "state": "open"},
     {"id": 3, "kind": "question", "at": 1700000400, "text": "What timeout does the partner gateway use?",
      "meta": {"asked_by": "Dana", "lookup": {"session": "billing/main", "how": "read-only"}}, "state": "open"},
     {"id": 4, "kind": "speaker", "at": 1700000450, "text": "Speaker 3 may be Sam", "meta": {"label": "3", "name": "Sam"}, "state": "open"},
     {"id": 5, "kind": "thought", "at": 1700000500, "text": "Nobody named who watches the error rate after the rollout.", "state": "open"},
     {"id": 6, "kind": "answer", "at": 1700000600, "text": "The billing session set the timeout to 30 seconds yesterday.", "session": "billing/main", "state": "open"},
     {"id": 7, "kind": "action", "at": 1700000700, "text": "Open the PR for the retry fix", "meta": {"owner": "You", "due": "Thursday"}, "state": "open"},
     {"id": 8, "kind": "action", "at": 1700000800, "text": "Draft the rollout note", "meta": {"owner": "Dana"}, "state": "done"}]
    """
}

/// The header's mark while "Try a demo" runs: nothing here is a real Mac, and a tap goes back to pairing.
struct DemoBadge: View {
    static let label = "Demo"
    static let exit = "Exit demo"
    let tap: () -> Void

    var body: some View {
        Button(action: tap) {
            HStack(spacing: 4) {
                Text(Self.label).font(.brand(.caption, .bold))
                Image(systemName: "xmark").font(.brand(.caption2, .bold))
            }
            .foregroundStyle(Brand.accent)
            .padding(.horizontal, 10).frame(height: 26)
            .background(Brand.tint, in: Capsule())
            .overlay(Capsule().stroke(Brand.orangeLine))
            .touchTarget(height: 26)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Self.exit)
        .accessibilityIdentifier("demoBadge")
    }
}

/// The demo's voices: the Mac's sample answer (Demo.voices), changed in memory as the Mac would change it, so the
/// Voices screens can be walked without a Mac. A class: the screens hold one and see each change.
@MainActor
final class DemoVoices {
    private(set) var now: API.Voices = Demo.voices ?? .empty

    /// What `POST /voice/voices` does to the answer: a voice for Pointe or an agent, a favourite, another vendor.
    func apply(_ body: [String: any Sendable]) -> API.Voices {
        if let who = body["who"] as? String, let id = body["voice"] as? String, let voice = now.voices.first(where: { $0.id == id }) {
            let label = who == "pointe" ? ((body["language"] as? String) == "he" ? VoicesCopy.pointeHe : VoicesCopy.pointeEn) : who
            for i in now.voices.indices {
                var used = (now.voices[i].used_by ?? []).filter { $0 != label }
                if now.voices[i].id == id { used.append(label) }
                now.voices[i].used_by = used
            }
            if who == "pointe" {
                now.pointe[(body["language"] as? String) ?? "en"] = voice
            } else if let i = now.agents.firstIndex(where: { $0.name == who }) {
                now.agents[i].voice = voice
            }
        } else if let id = body["favourite"] as? String, let i = now.voices.firstIndex(where: { $0.id == id }) {
            now.voices[i].favourite = (body["on"] as? Bool) ?? true
        } else if let mouth = body["mouth"] as? String {
            for i in now.vendors.indices { now.vendors[i].in_use = now.vendors[i].id == mouth }
        }
        return now
    }

    /// "All voices": the vendor's own list adds one of the person's own voices.
    func all() -> API.Voices {
        if !now.voices.contains(where: { $0.id == "demoOwnVoice01" }),
           let own = try? JSONDecoder().decode(API.VoiceInfo.self, from: Data(#"{"id": "demoOwnVoice01", "name": "Robin at the desk", "own": true, "cast": false, "hebrew": true, "used_by": []}"#.utf8)) {
            now.voices.append(own)
        }
        return now
    }

    /// A third of a second of silence, as a WAV file: what a preview is on the demo.
    static let silence: Data = {
        let rate: UInt32 = 8000, samples: UInt32 = 2667
        var d = Data()
        func le<T: FixedWidthInteger>(_ v: T) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: Array("RIFF".utf8)); le(UInt32(36 + samples * 2)); d.append(contentsOf: Array("WAVEfmt ".utf8))
        le(UInt32(16)); le(UInt16(1)); le(UInt16(1)); le(rate); le(rate * 2); le(UInt16(2)); le(UInt16(16))
        d.append(contentsOf: Array("data".utf8)); le(samples * 2); d.append(Data(count: Int(samples * 2)))
        return d
    }()
}
