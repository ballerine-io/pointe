import Foundation
import Observation
import PointeKit

// A direct conversation with an agent (docs/features/direct-conversation.md): your words reach her as you said them,
// and her own words are read as she wrote them, in her own voice. The Mac decides all of it (direct.py, the daemon's
// `_direct_status`): this file is what the status's `direct` says, the words the screen shows (the page's, word for
// word: pointe/ui_direct.html DIRECT_COPY), and the rules of the screen with no view in them. DirectView.swift draws it.

extension API {
    /// The conversation the owner is in; nil in the status outside one, and from a Mac without it.
    struct Direct: Decodable, Equatable {
        let agent: String                // the session's name: what a button acts on
        var name: String                 // the name as Pointe says it ("Say the name as")
        var refer: String? = nil         // she, he, they, it
        var pipe: String? = nil
        var pipe_label: String? = nil    // "Word for word"
        var length: String? = nil
        var state: String                // "speaking", "working", "listening"
        var working_for: Double? = nil
        var activity: String? = nil      // what she is doing, where her framework says
        var replies: [DirectReply] = []
        var can_continue: Bool? = nil    // a reply was cut: Continue reads on from the first sentence not heard
        var caught: DirectCaught? = nil  // words Pointe took as a command, for half a minute
        var send_instead: String? = nil  // "Send to mika instead"
        var adherence: String? = nil     // "Followed in 9 of her last 10 replies"
        var mic_notice: Bool? = nil      // the microphone is always on and the voice lock is off
        var mine: DirectMine? = nil      // the owner's last words to her, as said

        enum CodingKeys: String, CodingKey {
            case agent, name, refer, pipe, pipe_label, length, state, working_for, activity, replies, can_continue, caught, send_instead,
                 adherence, mic_notice, mine
        }

        init(agent: String, name: String, state: String, replies: [DirectReply] = []) {
            self.agent = agent
            self.name = name
            self.state = state
            self.replies = replies
        }

        /// A field a Mac does not send, or sends in a form this app does not know, is nothing: the conversation shows.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            agent = try c.decode(String.self, forKey: .agent)
            name = (try? c.decode(String.self, forKey: .name)) ?? agent
            state = (try? c.decode(String.self, forKey: .state)) ?? "listening"
            refer = try? c.decode(String.self, forKey: .refer)
            pipe = try? c.decode(String.self, forKey: .pipe)
            pipe_label = try? c.decode(String.self, forKey: .pipe_label)
            length = try? c.decode(String.self, forKey: .length)
            working_for = try? c.decode(Double.self, forKey: .working_for)
            activity = try? c.decode(String.self, forKey: .activity)
            replies = (try? c.decode([DirectReply].self, forKey: .replies)) ?? []
            can_continue = try? c.decode(Bool.self, forKey: .can_continue)
            caught = try? c.decode(DirectCaught.self, forKey: .caught)
            send_instead = try? c.decode(String.self, forKey: .send_instead)
            adherence = try? c.decode(String.self, forKey: .adherence)
            mic_notice = try? c.decode(Bool.self, forKey: .mic_notice)
            mine = try? c.decode(DirectMine.self, forKey: .mine)
        }
    }

    /// One reply of hers, one record: the part that is said, sentence by sentence, and the part that is only shown.
    struct DirectReply: Decodable, Equatable, Identifiable {
        let id: String
        var at: Double? = nil
        var text: String? = nil
        var final: Bool? = nil
        var state: String? = nil
        var screen: String? = nil     // "On screen, not read aloud"
        var error: Bool? = nil        // Pointe's own line (she is offline, she refused): never hers
        var silenced: Bool? = nil     // a stop that could not be confirmed: shown, never read
        var sentences: [DirectSentence]? = nil

        enum CodingKeys: String, CodingKey { case id, at, text, final, state, screen, error, silenced, sentences }

        init(id: String, at: Double? = nil, text: String? = nil, final: Bool? = nil, state: String? = nil, screen: String? = nil,
             error: Bool? = nil, silenced: Bool? = nil, sentences: [DirectSentence]? = nil) {
            (self.id, self.at, self.text, self.final, self.state) = (id, at, text, final, state)
            (self.screen, self.error, self.silenced, self.sentences) = (screen, error, silenced, sentences)
        }

        /// One field in a form this app does not know never drops the reply, or the replies after it.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            at = try? c.decode(Double.self, forKey: .at)
            text = try? c.decode(String.self, forKey: .text)
            final = try? c.decode(Bool.self, forKey: .final)
            state = try? c.decode(String.self, forKey: .state)
            screen = try? c.decode(String.self, forKey: .screen)
            error = try? c.decode(Bool.self, forKey: .error)
            silenced = try? c.decode(Bool.self, forKey: .silenced)
            sentences = try? c.decode([DirectSentence].self, forKey: .sentences)
        }
    }

    struct DirectSentence: Decodable, Equatable {
        let text: String
        let state: String             // waiting, speaking, heard, cut, shown
    }

    struct DirectCaught: Decodable, Equatable {
        var kind: String? = nil
        let said: String
        var did: String? = nil        // "Stopped", "Left the conversation": the Mac's words
    }

    struct DirectMine: Decodable, Equatable {
        let text: String
        var at: Double? = nil
    }

    /// One line a voice-only control left (voice_lines.py): "keep tide quiet", "send it anyway", a request a busy
    /// session did not take, a relay's read-back. The Mac's own words, shown as they came.
    struct VoiceLine: Decodable, Equatable, Identifiable {
        let id: Int
        let kind: String
        let line: String
        var at: Double? = nil
        /// The session it is about, and its label (LineChip); nil on a line about none, and from an older Mac.
        @Tolerant var session_id: String? = nil
        @Tolerant var session_label: String? = nil
    }

    /// The conversation's buttons: "continue", "again", "stop", "back", and "send" with the caught words.
    func direct(_ action: String, text: String? = nil) async throws {
        var body: [String: Any] = ["do": action]
        if let text { body["text"] = text }
        var r = request("voice/direct", method: "POST", body: body)
        r.timeoutInterval = 15
        let (data, response) = try await send(r)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw Failure.status(code, detail ?? "HTTP \(code)")
        }
    }
}

/// The page's words (pointe/ui_direct.html, DIRECT_COPY), word for word: DirectTests holds the two together.
enum DirectCopy {
    static func speaking(_ name: String) -> String { "\(name), speaking" }
    static func working(_ name: String) -> String { "\(name) is working" }
    static func listening(_ name: String) -> String { "\(name), listening" }
    static let screen = "On screen, not read aloud"
    static let silenced = "Not read aloud: the stop could not be confirmed."
    static let now = "Being said now: "
    static let pointe = "Pointe"
    static let `continue` = "Continue"
    static let again = "Again"
    static let stop = "Stop"
    static let back = "Back"
    static func caught(_ said: String, _ did: String) -> String { "Caught by Pointe: “\(TextDirection.isolated(said))”. \(did)." }
    static func notReached(_ what: String, _ name: String, _ why: String?) -> String {
        "\(what) did not reach \(name): \(why.flatMap { $0.isEmpty ? nil : $0 } ?? "the Mac did not answer.")"
    }
    static func mic(_ name: String) -> String {
        "The microphone is always on and voice lock is off: talk in the room would reach \(name), who can act on it."
    }
    static let micPtt = "Hold to talk"
    static let micAddressed = "Only when I say Pointe"
    static let dismiss = "Dismiss"
    static let profile = "Profile"

    // The apps' own: the page draws these parts another way, or not at all.
    static let backToPointe = "Back to Pointe"
    static func sendInstead(_ name: String) -> String { "Send to \(name) instead" }
    /// "mika · her words": whose words a card holds. A voice is never the only sign of who speaks.
    static func words(_ name: String, refer: String?) -> String { "\(name) · \(possessive(refer)) words" }
    static func possessive(_ refer: String?) -> String {
        switch refer { case "she": "her"; case "he": "his"; case "they": "their"; default: "its" }
    }
    /// The agent frameworks' own names (the titles of Settings, Agents); any other is shown by its id.
    static func framework(_ harness: String?) -> String {
        ["openclaw": "OpenClaw", "hermes": "Hermes Agent", "a2a": "A2A", "openai": "OpenAI-compatible"][harness ?? ""] ?? Harness.name(harness)
    }
    static let yours = "You"
    static let empty = "Nothing said yet. Speak, and your words go as you say them."
    /// Why nobody is told anything on the way in: a turn costs the agent real tokens.
    static func entered(_ name: String) -> String { "Nothing was sent to \(name) yet." }

    // The approval, in a conversation (docs/features/direct-conversation.md, "Approvals"): Pointe's, never hers.
    static func asks(_ name: String) -> String { "Pointe asks · \(name) needs your yes" }
    static let no = "No"
    static let yesOnce = "Yes, once"
    static let asksNote = "Read to you in Pointe’s voice. Say yes or no, or \(Surface.tap). A yes here answers this request only: it is not sent into the conversation."
    static let asksSecret = "Can’t be read out in full, or holds a secret: check it, then \(Surface.tap). A yes here answers this request only."
    /// Where a scoped yes is allowed (scoped_yes.py): it is given by voice only, so the card says the words.
    static let yesForSession = "To approve this exact request again in this session, say “yes for this session”."

    static func title(_ d: API.Direct) -> String {
        switch d.state {
        case "speaking": speaking(d.name)
        case "working": working(d.name)
        default: listening(d.name)
        }
    }

    /// The page's `directElapsed`.
    static func elapsed(_ seconds: Double) -> String {
        let s = max(0, Int(seconds))
        return s < 60 ? "\(s) s" : "\(s / 60) min \(s % 60) s"
    }

    /// Under the title while she works: how long, and what she is doing when her framework says.
    static func subtitle(_ d: API.Direct) -> String {
        guard d.state == "working" else { return "" }
        return [d.working_for.map(elapsed), d.activity.flatMap { $0.isEmpty ? nil : $0 }].compactMap { $0 }.joined(separator: " · ")
    }
}

/// The conversation screen's rules, with no view: what is listed and in which order, which buttons show.
enum DirectRule {
    enum Item: Equatable, Identifiable {
        case mine(String)
        case reply(API.DirectReply)

        var id: String {
            switch self {
            case .mine: "mine"
            case .reply(let r): "reply.\(r.id)"
            }
        }
    }

    /// Her replies, oldest first, with the owner's last words above the reply they got (by the Mac's clock), or last
    /// while she still works on them. Words Pointe caught as a command are in the caught line, not here.
    static func items(_ d: API.Direct) -> [Item] {
        var out = d.replies.map(Item.reply)
        guard let mine = d.mine, !mine.text.isEmpty, mine.text != d.caught?.said else { return out }
        let at = mine.at ?? .infinity
        let index = d.replies.firstIndex { ($0.at ?? 0) >= at } ?? d.replies.count
        out.insert(.mine(mine.text), at: index)
        return out
    }

    /// What of a reply is said: its sentences; or, for a reply that came whole with nothing shown apart, its text.
    static func said(_ r: API.DirectReply) -> [API.DirectSentence] {
        if let sentences = r.sentences, !sentences.isEmpty { return sentences }
        if (r.screen ?? "").isEmpty, let text = r.text, !text.isEmpty { return [API.DirectSentence(text: text, state: "waiting")] }
        return []
    }

    /// A reply that was cut: a sentence of it was not heard, and none is being said now (direct.py, Record.state).
    static func isCut(_ r: API.DirectReply) -> Bool {
        let states = (r.sentences ?? []).map(\.state)
        return states.contains("cut") && !states.contains("speaking")
    }

    static func busy(_ d: API.Direct) -> Bool { d.state == "working" || d.state == "speaking" }
    static func showsStop(_ d: API.Direct) -> Bool { busy(d) }
    static func showsContinue(_ d: API.Direct) -> Bool { d.can_continue == true }
    /// Again says her last reply once more: there must be one of hers.
    static func showsAgain(_ d: API.Direct) -> Bool { d.replies.contains { $0.error != true } }

    /// The sessions' requests, in a conversation: the agent's own first, since it is the one being talked to.
    static func first(_ waiting: [API.Session], agent: String) -> API.Session? {
        waiting.first { $0.name == agent } ?? waiting.first
    }

    /// A scoped yes may follow this request. The Mac decides (the status's `scope_allowed`, the daemon's
    /// `_no_scope_why`: the setting, the machine, who started the session); a request with a secret is never read
    /// out, so no spoken yes answers it.
    static func scopedYesAllowed(_ s: API.Session) -> Bool { s.scope_allowed == true && s.voice_can_approve == true }

    /// The agents of this Mac, by their sessions' names: who "Talk to <agent>" and the menu bar may offer.
    static func agents(_ status: API.Status?) -> [String] {
        (status?.sessions ?? []).filter { $0.is_agent == true && ($0.machine ?? "").isEmpty }.map(\.name)
    }

    /// What the Live Activity shows in a conversation.
    static func now(_ d: API.Direct) -> DirectNow {
        DirectNow(name: d.name, state: d.state, workingFor: d.working_for, activity: d.activity)
    }
}

extension Call.State {
    /// The call as PointeKit's rules name it.
    var phase: TalkLaunch.Phase {
        switch self {
        case .off: .off
        case .connecting: .connecting
        case .live: .live
        case .reconnecting: .reconnecting
        }
    }
}

/// A wish to talk to an agent that came from outside the call screen: a link, the App Intent, a tap on "<agent>
/// replied", the Mac's menu bar item. It may arrive before any screen is up; the call screen takes it (CallView
/// `directWanted`) and carries out DirectEntry's step.
@MainActor @Observable
final class DirectOpener {
    struct Wanted: Equatable {
        let id: Int
        let agent: String
        let source: DirectEntry.Source
    }

    static let shared = DirectOpener()
    private(set) var wanted: Wanted?
    private var count = 0

    func want(_ agent: String, _ source: DirectEntry.Source) {
        count += 1
        wanted = Wanted(id: count, agent: agent, source: source)
    }

    /// The call screen took it.
    func taken(_ wish: Wanted) { if wanted == wish { wanted = nil } }
}

// MARK: demo: a made-up agent and made-up words, nothing sent

extension Demo {
    static let directSessions = """
    [{"name": "mika", "working": false, "waiting": false, "needs": null, "harness": "openclaw", "is_agent": true},
     {"name": "luke", "working": false, "waiting": false, "needs": null, "harness": "hermes", "is_agent": true},
     {"name": "river-lantern", "working": false, "waiting": false, "needs": "a decision on the retry budget", "harness": "codex"},
     {"name": "billing/main", "working": true, "waiting": false, "needs": null, "harness": "claude-code"}]
    """

    private static let directHeld = """
    {"count": 2, "line": "2 updates from other sessions", "approvals": 0,
     "items": [{"session": "billing/main", "kind": "report", "line": "The retry fix is in. 48 tests pass.", "at": 1},
               {"session": "river-lantern", "kind": "report", "line": "Waits on a decision about the retry budget.", "at": 2}]}
    """

    /// With mika while she speaks: her reply with the sentence being said marked, the part that is only on screen, a
    /// word Pointe caught, and two updates from other sessions held. `hebrew`: the same in Hebrew, right to left.
    static func directJSON(hebrew: Bool) -> String {
        let mine = hebrew ? "מה יש לי מחר בבוקר?" : "What do I have tomorrow morning?"
        let first = hebrew ? "שלוש פגישות." : "Three meetings."
        let second = hebrew ? "הראשונה בתשע עם הצוות," : "The first is at nine with the team,"
        let third = hebrew ? "ואחריה שיחה עם דנה בעשר וחצי." : "then a call with Dana at half past ten."
        return """
        {"active": "mika", "connected": true, "mode": "session", "polish": false, "sessions": \(directSessions),
         "talk": [], "held": \(directHeld),
         "ptt": {"mode": "ptt", "open": false},
         "voice_lines": [{"id": 1, "kind": "quiet", "line": "Keeping billing/main quiet: you asked. Its finished turns are not read aloud, and wait under “updates from other sessions”. Say “stop keeping billing/main quiet” to hear it again.", "at": 5}],
         "direct": {"agent": "mika", "name": "mika", "refer": "she", "pipe": "word", "pipe_label": "Word for word", "length": "concise",
                    "state": "speaking", "working_for": null, "activity": "", "can_continue": false,
                    "mine": {"text": "\(mine)", "at": 10},
                    "caught": {"kind": "again", "said": "again", "did": "Said the last reply again", "agent": "mika", "at": 12},
                    "send_instead": "Send to mika instead", "adherence": "Followed in 9 of her last 10 replies", "mic_notice": false,
                    "replies": [{"id": "r1", "session": "mika", "at": 11, "text": "", "final": true, "state": "speaking",
                                 "screen": "09:00  Team sync · 30 min\\n10:30  Call with Dana · 45 min\\n12:00  Lunch, Ronen · Café Xoho",
                                 "how": "rule", "error": false, "silenced": false,
                                 "sentences": [{"text": "\(first)", "state": "heard"}, {"text": "\(second)", "state": "speaking"},
                                               {"text": "\(third)", "state": "waiting"}]}]}}
        """
    }

    /// With mika while she works, with an approval of hers that Pointe asks for, and a reply that was cut.
    static let directWorkingJSON = """
    {"active": "mika", "connected": true, "mode": "session", "polish": false,
     "sessions": [{"name": "mika", "working": true, "waiting": true, "needs": null, "harness": "openclaw", "is_agent": true,
                   "request": "Bash\\n{\\"command\\": \\"gog calendar update dana-call --start 14:00\\"}", "request_id": "r9", "voice_can_approve": true, "scope_allowed": true},
                  {"name": "luke", "working": false, "waiting": false, "needs": null, "harness": "hermes", "is_agent": true},
                  {"name": "billing/main", "working": true, "waiting": false, "needs": null, "harness": "claude-code"}],
     "talk": [], "ptt": {"mode": "ptt", "open": false},
     "direct": {"agent": "mika", "name": "mika", "refer": "she", "pipe": "word", "pipe_label": "Word for word", "length": "concise",
                "state": "working", "working_for": 8.4, "activity": "using her calendar tool", "can_continue": true,
                "mine": {"text": "Move the call with Dana to two.", "at": 20},
                "caught": null, "send_instead": "Send to mika instead", "adherence": "", "mic_notice": true,
                "replies": [{"id": "r1", "session": "mika", "at": 11, "text": "", "final": true, "state": "cut", "screen": "",
                             "how": "fit", "error": false, "silenced": false,
                             "sentences": [{"text": "Three meetings.", "state": "heard"},
                                           {"text": "The first is at nine with the team, then a call with Dana at half past ten.", "state": "cut"}]},
                            {"id": "r2", "session": "mika", "at": 15, "text": "mika did not answer.", "final": true, "state": "shown",
                             "screen": "mika did not answer.", "how": "screen", "error": true, "silenced": false, "sentences": []}]}}
    """

    /// What a tap on an agent does to a demo's status: the conversation with it opens, as the Mac would answer.
    static func entering(_ name: String, from status: API.Status?) -> API.Status? {
        guard var made = Demo.make(.direct, english: true)?.status else { return status }
        guard name != "mika" else { return made }
        made.active = name
        made.direct = API.Direct(agent: name, name: name, state: "listening")
        return made
    }

    /// What a button of the conversation does to a demo's status, as the Mac would answer it.
    static func after(_ action: String, text: String?, status: API.Status?) -> API.Status? {
        guard var made = status, var d = made.direct else { return status }
        func each(_ change: (API.DirectSentence) -> String) {
            d.replies = d.replies.map { r in
                var r = r
                r.sentences = r.sentences?.map { API.DirectSentence(text: $0.text, state: change($0)) }
                return r
            }
        }
        switch action {
        case "back":
            made.direct = nil
            made.mode = "orchestrator"
            return made
        case "stop":
            each { $0.state == "speaking" || $0.state == "waiting" ? "cut" : $0.state }
            (d.state, d.can_continue, d.working_for, d.activity) = ("listening", d.replies.contains { $0.sentences?.contains { $0.state == "cut" } == true }, nil, nil)
        case "continue":
            var first = true
            each { s in
                guard s.state == "cut" else { return s.state }
                defer { first = false }
                return first ? "speaking" : "waiting"
            }
            (d.state, d.can_continue) = ("speaking", false)
        case "again":
            each { _ in "waiting" }
            d.state = "speaking"
        case "send":
            d.mine = API.DirectMine(text: text ?? d.caught?.said ?? "", at: (d.replies.last?.at ?? 0) + 1)
            (d.caught, d.state, d.working_for) = (nil, "working", 0)
        default: break
        }
        made.direct = d
        return made
    }
}
