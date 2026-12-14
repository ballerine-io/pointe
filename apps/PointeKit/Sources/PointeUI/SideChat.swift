import Foundation

// A side chat: two sessions on this machine talk to each other, inside the bounds the person said yes to (two
// participants, a topic in their own words, a number of messages and minutes). The Mac runs it; no model writes a
// message between them. This file is what the screens are told (`side_chat` and `side_chat_pending` in /voice/status,
// and GET /voice/side-chat), their words, and the rules with no view in them. SideChatView.swift draws it.

extension API {
    /// One message of a side chat, as the Mac keeps it: masked, its hidden characters already taken out. `from` and `to`
    /// are the screens' names for the sessions; the opening, Pointe's own frame around the topic, is from nobody ("").
    struct SideChatMessage: Decodable, Equatable, Identifiable, Hashable {
        let n: Int
        let from: String
        var to = ""
        var at: Double? = nil
        var text = ""
        /// The Mac passed on only the first part of it.
        var cut = false
        /// How many hidden characters the Mac took out of it.
        var hidden = 0
        /// sent, shown_only (the last one: shown, not passed on), waits_yes (it waits for its own spoken yes), refused.
        var state = "sent"
        /// A message that waits for its own yes: the words its read-back says.
        var line: String? = nil

        var id: Int { n }

        private enum Keys: String, CodingKey { case n, from, to, at, text, cut, hidden, state, line }

        /// Its number is needed to place it, and a sender, when named, must be a name; any other field in another form is
    /// dropped (no sender: Pointe's).
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            n = try c.decode(Int.self, forKey: .n)
            // Pointe's own opening may name no sender (absent or null); a sender in another form is not a message here.
            let anonymous = !c.contains(.from) || (try? c.decodeNil(forKey: .from)) == true
            self.from = anonymous ? "" : try c.decode(String.self, forKey: .from)
            to = (try? c.decode(String.self, forKey: .to)) ?? ""
            at = try? c.decode(Double.self, forKey: .at)
            text = (try? c.decode(String.self, forKey: .text)) ?? ""
            cut = (try? c.decode(Bool.self, forKey: .cut)) ?? false
            hidden = (try? c.decode(Int.self, forKey: .hidden)) ?? 0
            state = (try? c.decode(String.self, forKey: .state)) ?? "sent"
            line = try? c.decode(String.self, forKey: .line)
        }
    }

    /// A side chat. One type for the status's (`side_chat`, with its last two messages in `last`), the transcript's
    /// (GET /voice/side-chat?id=, with `messages`) and a past one's summary. Only `id` is required: a field the Mac does
    /// not send, or sends in another form, is empty, and a state this app does not know reads as running.
    struct SideChat: Decodable, Equatable, Identifiable {
        let id: String
        var state = "running"
        var sessions: [String] = []
        var topic = ""
        var n = 0
        var of = 0
        var secs_left: Double? = nil
        var turn = ""
        /// The status's: why it paused or how it ended, in words. The transcript's: the reason's key ("done").
        var why = ""
        /// The transcript's: how it ended, in words.
        var line = ""
        var last: [SideChatMessage] = []
        var messages: [SideChatMessage] = []
        var bottom_line = ""
        var started_at: Double? = nil
        var ended_at: Double? = nil
        var erased = false

        enum Phase: Equatable { case running, waitingUser, waitingYes, paused, ended, other }

        var phase: Phase {
            switch state {
            case "running": .running
            case "waiting_user": .waitingUser
            case "waiting_yes": .waitingYes
            case "paused": .paused
            case "ended": .ended
            default: .other
            }
        }

        private enum Keys: String, CodingKey {
            case id, state, sessions, topic, n, of, secs_left, turn, why, line, last, messages, bottom_line, started_at, ended_at, erased
            case at, ended  // the transcript's names for started_at and ended_at
        }

        init(id: String) { self.id = id }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            id = try c.decode(String.self, forKey: .id)
            func list(_ key: Keys) -> [SideChatMessage] {
                ((try? c.decodeIfPresent([Tolerant<SideChatMessage>].self, forKey: key)) ?? nil)?.compactMap(\.wrappedValue) ?? []
            }
            state = (try? c.decode(String.self, forKey: .state)) ?? "running"
            sessions = (try? c.decode([String].self, forKey: .sessions)) ?? []
            topic = (try? c.decode(String.self, forKey: .topic)) ?? ""
            n = (try? c.decode(Int.self, forKey: .n)) ?? 0
            of = (try? c.decode(Int.self, forKey: .of)) ?? 0
            secs_left = try? c.decode(Double.self, forKey: .secs_left)
            turn = (try? c.decode(String.self, forKey: .turn)) ?? ""
            why = (try? c.decode(String.self, forKey: .why)) ?? ""
            line = (try? c.decode(String.self, forKey: .line)) ?? ""
            last = list(.last)
            messages = list(.messages)
            bottom_line = (try? c.decode(String.self, forKey: .bottom_line)) ?? ""
            started_at = (try? c.decode(Double.self, forKey: .started_at)) ?? (try? c.decode(Double.self, forKey: .at))
            ended_at = (try? c.decode(Double.self, forKey: .ended_at)) ?? (try? c.decode(Double.self, forKey: .ended))
            erased = (try? c.decode(Bool.self, forKey: .erased)) ?? false
        }
    }

    /// A read-back that waits for a yes or a tap (`side_chat_pending`): a chat to start, or more for the running one.
    /// `line` is its exact words.
    struct SideChatPending: Decodable, Equatable, Identifiable {
        let id: String
        var line = ""
        var expires_in: Double? = nil
        var kind = "start"

        var extends: Bool { kind == "extend" }

        private enum Keys: String, CodingKey { case id, line, expires_in, kind }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            id = try c.decode(String.self, forKey: .id)
            line = (try? c.decode(String.self, forKey: .line)) ?? ""
            expires_in = try? c.decode(Double.self, forKey: .expires_in)
            kind = (try? c.decode(String.self, forKey: .kind)) ?? "start"
        }
    }

    /// GET /voice/side-chat: the running chat, a read-back that waits, and the last seven. A past chat this app cannot
    /// read is left out.
    struct SideChatPage: Decodable, Equatable {
        var current: SideChat? = nil
        var pending: SideChatPending? = nil
        var history: [SideChat] = []

        private enum Keys: String, CodingKey { case current, pending, history }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            current = try? c.decode(SideChat.self, forKey: .current)
            pending = try? c.decode(SideChatPending.self, forKey: .pending)
            history = ((try? c.decodeIfPresent([Tolerant<SideChat>].self, forKey: .history)) ?? nil)?.compactMap(\.wrappedValue) ?? []
        }
    }

    /// GET /voice/side-chat?id=: one chat with its messages.
    struct SideChatAnswer: Decodable {
        @Tolerant var chat: SideChat? = nil
    }

    private struct SideChatPendingAnswer: Decodable {
        @Tolerant var pending: SideChatPending? = nil
    }

    // MARK: the calls

    /// A read: nil when the Mac answers 404, a Mac without side chats (or with no chat by that id).
    private func sideChatRead(_ query: [URLQueryItem]) async throws -> Data? {
        let (data, response) = try await send(request("voice/side-chat", query: query))
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        if code == 404 { return nil }
        return try Self.sideChatChecked(data, code)
    }

    /// An action. A refusal carries the Mac's one sentence (`detail`).
    @discardableResult
    private func sideChatPost(_ body: [String: Any]) async throws -> Data {
        let (data, response) = try await send(request("voice/side-chat", method: "POST", body: body))
        return try Self.sideChatChecked(data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }

    private static func sideChatChecked(_ data: Data, _ code: Int) throws -> Data {
        guard (200..<300).contains(code) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw Failure.status(code, detail ?? "HTTP \(code)")
        }
        return data
    }

    /// The running chat, a read-back that waits, and the last seven; nil from a Mac without side chats.
    func sideChat() async throws -> SideChatPage? {
        guard let data = try await sideChatRead([]) else { return nil }
        return try JSONDecoder().decode(SideChatPage.self, from: data)
    }

    /// One chat, with the messages after `since` (all of them from 0); nil when the Mac has no such chat.
    func sideChat(id: String, since: Int = 0) async throws -> SideChat? {
        let query = [URLQueryItem(name: "id", value: id), URLQueryItem(name: "since", value: String(since))]
        guard let data = try await sideChatRead(query) else { return nil }
        return try JSONDecoder().decode(SideChatAnswer.self, from: data).chat
    }

    /// Two sessions and the topic in the person's own words. It starts nothing: the answer is the read-back, which only a
    /// spoken yes or Start on its card (after Face ID) starts.
    @discardableResult
    func startSideChat(sessions: [String], topic: String) async throws -> SideChatPending? {
        let data = try await sideChatPost(["action": "start", "sessions": sessions, "topic": topic])
        return (try? JSONDecoder().decode(SideChatPendingAnswer.self, from: data))?.pending
    }

    /// stop, pause, continue, erase; or a tap on a read-back's card, confirm or cancel, with the read-back's id.
    func sideChatAction(_ action: String, id: String) async throws {
        try await sideChatPost(["action": action, "id": id])
    }

    /// "Tell them…": typed words, the person's own, to the session whose turn is next, as a typed line goes (/voice/say).
    func steer(id: String, text: String) async throws {
        try await sideChatPost(["action": "steer", "id": id, "text": text])
    }
}

/// The words of the side chat, on the iPhone and the Mac. The page has the same words: the page's are the source.
enum SideChatCopy {
    static let title = "Side chat"
    static let open = "Open"
    static let stop = "Stop"
    static let pause = "Pause"
    static let `continue` = "Continue"
    static let tell = "Tell them…"
    static let tellPlaceholder = "Your words, which go to them as yours"
    static let send = "Send"
    static let cancel = "Cancel"
    static let erase = "Erase"
    static let eraseAsk = "Erase this transcript? Each session's own record keeps its messages."
    static let yesErase = "Yes, erase"
    static let erased = "Erased here. Each session's own record still has these messages."
    static let done = "Done"
    static let showAll = "Show all"
    static let showLess = "Show less"
    static let summary = "Pointe's summary"
    static let waitsYes = "Say yes to send it, or no to end the side chat."
    static let shownOnly = "Shown here, not passed on."
    static let notSent = "Not sent."
    static let partLeftOut = "Part of it was left out when it was sent."
    static func hidden(_ count: Int) -> String { "Pointe removed \(count) hidden \(count == 1 ? "character" : "characters") from it." }
    static let pointe = "Pointe"
    static let empty = "No side chat yet."
    static let loading = "Loading…"
    static let older = "Pointe on the Mac has no side chat yet: update it."
    static let notReached = "The Mac did not answer, so nothing changed. Try again."
    // The read-back's card.
    static let startTitle = "Start this side chat?"
    static let extendTitle = "Give this side chat more?"
    static let start = "Start"
    static let no = "No"
    static let faceIDReason = "Start the side chat"
    // Starting one from the sessions you picked.
    static let topicLabel = "About what? In your words"
    static let topicPlaceholder = "What they should work out, in your words"
    static let next = "Next"
    static let startRule = "Pointe reads it back first, and nothing starts until you say yes or tap Start. Pointe approves nothing in a side chat: a request for approval comes to you."
    // How it stands, after the counts on the strip.
    static let working = "working"
    static let paused = "paused"
    static let needsYou = "needs you"
    static let waitingYes = "waiting for your yes"
    static let ended = "ended"

    /// "billing and shop".
    static func names(_ sessions: [String]) -> String {
        guard let last = sessions.last else { return "" }
        return sessions.count == 1 ? last : sessions.dropLast().joined(separator: ", ") + " and " + last
    }

    static func state(_ chat: API.SideChat) -> String {
        switch chat.phase {
        case .running, .other: working
        case .paused: paused
        case .waitingUser: needsYou
        case .waitingYes: waitingYes
        case .ended: ended
        }
    }

    /// The closed panel's line: "Side chat: billing and shop · 3 of 6 · working".
    static func strip(_ chat: API.SideChat) -> String {
        let parts = [names(chat.sessions), chat.of > 0 ? "\(chat.n) of \(chat.of)" : "", state(chat)].filter { !$0.isEmpty }
        return "\(title): " + parts.joined(separator: " · ")
    }

    /// The bubble's second line on the Mac: "Side chat: 3 of 6".
    static func bubble(_ chat: API.SideChat) -> String { chat.of > 0 ? "\(title): \(chat.n) of \(chat.of)" : title }

    /// The same, while a chat is on; nil with none, or once it ended.
    static func bubbleLine(_ chat: API.SideChat?) -> String? {
        guard let chat, chat.phase != .ended else { return nil }
        return bubble(chat)
    }

    /// The panel's counts: "message 3 of 6 · 4:10 left". None once it ended.
    static func counters(_ chat: API.SideChat) -> String? {
        guard chat.phase != .ended else { return nil }
        let count = "message \(chat.n) of \(chat.of)"
        return chat.secs_left.map { "\(count) · \(left($0)) left" } ?? count
    }

    /// Seconds as minutes and seconds: 250 is "4:10".
    static func left(_ secs: Double) -> String {
        let total = max(0, Int(secs.rounded()))
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    /// "billing and shop, about: the retry contract for failed charges".
    static func about(_ chat: API.SideChat) -> String {
        chat.topic.isEmpty ? names(chat.sessions) : "\(names(chat.sessions)), about: \(chat.topic)"
    }

    static func writing(_ name: String) -> String { "\(name) is writing…" }

    /// "ended 14:09: billing said it is done.": when, in this device's clock, and why in the Mac's words.
    static func endedLine(_ chat: API.SideChat, twelveHour: Bool = ClockStyle.twelveHour(), timeZone: TimeZone = .current) -> String {
        let why = chat.line.isEmpty ? chat.why : chat.line
        let when = chat.ended_at.map { " " + SideChatRule.clock($0, twelveHour: twelveHour, timeZone: timeZone) } ?? ""
        return "\(ended)\(when)" + (why.isEmpty ? "" : ": \(why)")
    }

    static func transcript(_ count: Int) -> String { "Transcript (\(count) \(count == 1 ? "message" : "messages"))" }

    /// Whose message: a session's name, or Pointe for the opening.
    static func sender(_ message: API.SideChatMessage) -> String { message.from.isEmpty ? pointe : message.from }

    /// What VoiceOver says for a message: "billing, 14:02: I can retry three times…".
    static func spoken(_ message: API.SideChatMessage, twelveHour: Bool = ClockStyle.twelveHour(), timeZone: TimeZone = .current) -> String {
        let when = message.at.map { ", " + SideChatRule.clock($0, twelveHour: twelveHour, timeZone: timeZone) } ?? ""
        return "\(sender(message))\(when): \(SideChatRule.visible(message.text))"
    }

    /// A refusal in the Mac's own words; a Mac that is away, or too old for side chats, each get a line.
    static func refusal(_ error: Error) -> String {
        guard case API.Failure.status(let code, let detail) = error else { return notReached }
        if detail.hasPrefix("HTTP ") { return code == 404 ? older : "Not done: the Mac said \(code)." }
        return detail
    }
}

/// The side chat's rules, apart from the views so they are tested.
enum SideChatRule {
    /// A message shows this much, then Show all.
    static let previewChars = 1_500
    /// The topic, in the person's own words, is at most this long (the Mac cuts it there too).
    static let topicChars = 300

    enum Button: Equatable { case stop, pause, `continue`, tell, erase }

    /// What a state offers. A state this app does not know offers Stop alone: stopping is always safe.
    static func buttons(_ chat: API.SideChat) -> [Button] {
        switch chat.phase {
        case .running: [.stop, .pause, .tell]
        case .paused, .waitingUser: [.stop, .continue, .tell]
        case .waitingYes, .other: [.stop]
        case .ended: chat.erased || !Surface.isMac ? [] : [.erase]  // Erase is the page's and the Mac's (the Mac's record)
        }
    }

    /// Who is writing now; nobody unless the chat runs.
    static func writing(_ chat: API.SideChat) -> String? {
        chat.phase == .running && !chat.turn.isEmpty ? chat.turn : nil
    }

    /// The strip shows while the chat is on, except over its own panel or once stopped here (the status catches up a
    /// moment later). An ended chat keeps it, for Open and Pointe's summary, until its panel was opened.
    static func showsStrip(_ chat: API.SideChat?, panelOpen: Bool, stopped: Set<String>, seen: Set<String>) -> Bool {
        guard let chat, !panelOpen else { return false }
        return chat.phase == .ended ? !seen.contains(chat.id) : !stopped.contains(chat.id)
    }

    /// The chat the panel opens on without a running one: the newest of the last seven.
    static func latest(_ page: API.SideChatPage) -> API.SideChat? {
        page.current ?? page.history.enumerated().max { ($0.element.started_at ?? 0, $0.offset) < ($1.element.started_at ?? 0, $1.offset) }?.element
    }

    /// A fresh answer over what the panel holds: its messages by number, the newer copy of each; the rest the answer's.
    static func merged(_ held: API.SideChat?, _ fresh: API.SideChat) -> API.SideChat {
        guard let held, held.id == fresh.id, !fresh.erased else { return fresh }
        var byNumber = Dictionary(held.messages.map { ($0.n, $0) }, uniquingKeysWith: { $1 })
        for message in fresh.messages { byNumber[message.n] = message }
        var out = fresh
        out.messages = byNumber.values.sorted { $0.n < $1.n }
        return out
    }

    /// What the panel shows: the status's chat (its counts and state are the newest) with the transcript's messages, or
    /// its own last two until the transcript comes. Without a chat in the status, the one the panel loaded.
    static func display(_ page: API.SideChat?, live: API.SideChat?) -> API.SideChat? {
        guard let live else { return page }
        var out = live
        guard let page, page.id == live.id else {
            out.messages = live.last
            return out
        }
        out.messages = page.messages
        out.line = page.line
        out.bottom_line = live.bottom_line.isEmpty ? page.bottom_line : live.bottom_line
        out.started_at = live.started_at ?? page.started_at
        out.ended_at = live.ended_at ?? page.ended_at
        out.erased = live.erased || page.erased
        return out
    }

    /// The first 1,500 characters and "…", unless all of it is asked for.
    static func preview(_ text: String, all: Bool) -> (text: String, cut: Bool) {
        guard !all, text.count > previewChars else { return (text, false) }
        return (String(text.prefix(previewChars)) + "…", true)
    }

    /// A format character the Mac left in (it takes out the hidden ones) is shown as its code, `⁡`, so nothing in a
    /// message acts unseen. A single joiner (U+200C, U+200D) stays: the Mac keeps it on purpose, inside an emoji or a
    /// word of a script that needs it.
    static func visible(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        for scalar in text.unicodeScalars {
            if scalar.properties.generalCategory == .format, scalar.value != 0x200C, scalar.value != 0x200D {
                out.append(contentsOf: String(format: "\\u%04X", scalar.value).unicodeScalars)
            } else {
                out.append(scalar)
            }
        }
        return String(out)
    }

    enum Part: Equatable { case words(String), code(String) }

    /// A message in its parts: words, and the code between fences (```), drawn as code. An open fence runs to the end.
    static func parts(_ text: String) -> [Part] {
        var parts: [Part] = [], lines: [Substring] = [], code = false
        func flush() {
            let joined = lines.joined(separator: "\n")
            if code {
                if !joined.isEmpty { parts.append(.code(joined)) }
            } else {
                let words = joined.trimmingCharacters(in: .newlines)
                if !words.trimmingCharacters(in: .whitespaces).isEmpty { parts.append(.words(words)) }
            }
            lines = []
        }
        for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") {
                flush()
                code.toggle()
            } else {
                lines.append(line)
            }
        }
        if code || !lines.isEmpty { flush() }
        return parts
    }

    /// The topic as typed: trimmed, at most 300 characters.
    static func topic(_ typed: String) -> String {
        String(typed.trimmingCharacters(in: .whitespacesAndNewlines).prefix(topicChars))
    }

    /// A time of day in this device's clock: "14:02", or "2:02 PM".
    static func clock(_ at: Double, twelveHour: Bool = ClockStyle.twelveHour(), timeZone: TimeZone = .current) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = timeZone
        f.dateFormat = ClockStyle.time(twelveHour)
        return f.string(from: Date(timeIntervalSince1970: at))
    }
}

extension Demo {
    /// Two sessions talking, and one that is not in the chat. Every name and word is made up.
    private static let sideChatSessions = """
    [{"name": "billing", "working": true, "waiting": false, "needs": null, "harness": "claude-code"},
     {"name": "shop", "working": false, "waiting": false, "needs": null, "harness": "codex"},
     {"name": "docs", "working": false, "waiting": false, "needs": null, "harness": "opencode"}]
    """

    private static let sideChatTopic = "the retry contract for failed charges"

    /// Longer than a message shows at first, with code in it: Show all, and the code drawn as code.
    private static let billingAsks = #"I can retry three times with backoff: 2, 4 and 8 seconds. That is only safe if a retried charge is never taken twice, so I need shop to accept an idempotency key on POST /charge.\n\nThis is what billing sends today:\n```\nPOST /charge\nIdempotency-Key: <order id>\nContent-Type: application/json\n\n{\"order\": \"4411\", \"amount\": 1999, \"currency\": \"EUR\"}\n```\nWhat I need from shop:\n\n1. Keep each key for 24 hours. A retry inside that window returns the first answer, with the same status code, and does not charge again.\n2. A second request with the same key and another body is refused with 422, so a bug on our side shows at once instead of charging the wrong amount.\n3. A key that is still being worked on answers 409, and billing waits and asks again.\n\nOn my side I make one key per order and attempt group, keep it with the order, and send it on every retry. I never make a new key for a retry, so the window covers all three attempts. If the payment provider times out, billing treats the charge as unknown and asks shop for the order's charge state before it retries, instead of charging blind.\n\nTwo things I am not sure of: whether the key should be scoped by merchant as well as by order (two merchants can share an order number), and whether shop logs the key, which would let support match a complaint to the exact attempts. For the tests, I would add one that sends the same key three times and checks one charge, and one that sends the same key with another amount and checks the 422. Can you take all of that, or which part do you want to change?"#

    private static let shopAccepts = "Accepted. The key goes in the Idempotency-Key header, scoped by merchant and order, and kept for 24 hours. A replay returns the stored answer; another body with the same key gets 422. One question: do you want 409 while the first attempt still runs, or should shop hold the second request until the first ends?"

    /// The running chat as the status has it (`side_chat`), and as GET /voice/side-chat?id= answers (`whole`).
    private static func runningChat(whole: Bool) -> String {
        let messages = whole
            ? #""messages": [{"n": 2, "from": "billing", "to": "shop", "at": 1700000520, "text": "\#(billingAsks)", "state": "sent"}, {"n": 3, "from": "shop", "to": "billing", "at": 1700000580, "text": "\#(shopAccepts)", "state": "sent"}], "at": 1700000500"#
            : #""last": [{"n": 2, "from": "billing", "text": "I can retry three times with backoff: 2, 4 and 8 seconds."}, {"n": 3, "from": "shop", "text": "Accepted. The key goes in the Idempotency-Key header."}]"#
        return #"""
        {"id": "sc-run", "state": "running", "sessions": ["billing", "shop"], "topic": "\#(sideChatTopic)", "n": 3, "of": 6,
         "secs_left": 250, "turn": "billing", "why": "", \#(messages)}
        """#
    }

    /// The chat once shop said it is done: the status's line, and the transcript's five messages with Pointe's summary.
    private static func endedChat(whole: Bool) -> String {
        let summary = #""bottom_line": "They agreed on an Idempotency-Key header on POST /charge, kept for 24 hours, with 409 while a charge still runs. Open: whether shop logs the key for support. Nothing needs you yet.""#
        let messages = whole ? #"""
        "messages": [
          {"n": 1, "from": "", "to": "billing", "at": 1699990000, "text": "The user's own words: \#(sideChatTopic)", "state": "sent"},
          {"n": 2, "from": "billing", "to": "shop", "at": 1699990060, "text": "I can retry three times with backoff, if shop takes an idempotency key on POST /charge:\n```\nIdempotency-Key: <order id>\n```\nKeep each key for 24 hours, and refuse the same key with another body.", "state": "sent"},
          {"n": 3, "from": "shop", "to": "billing", "at": 1699990180, "text": "\#(shopAccepts)", "state": "sent"},
          {"n": 4, "from": "billing", "to": "shop", "at": 1699990300, "text": "409 while it runs. Billing waits two seconds and asks again. I will write the migration for the key column if you add the lookup.", "state": "sent"},
          {"n": 5, "from": "shop", "to": "billing", "at": 1699990420, "text": "Done on my side: the header, the 24-hour store and the 409. The migration is yours.", "state": "shown_only"}],
        "at": 1699990000, "ended": 1699990540, "line": "shop said it is done.", "why": "done", \#(summary)
        """# : #""why": "shop said it is done.", "last": [{"n": 4, "from": "billing", "text": "409 while it runs."}, {"n": 5, "from": "shop", "text": "Done on my side."}]"#
        return #"""
        {"id": "sc-end", "state": "ended", "sessions": ["billing", "shop"], "topic": "\#(sideChatTopic)", "n": 5, "of": 6,
         "secs_left": 0, "turn": "", \#(messages)}
        """#
    }

    /// The call with a side chat: one running (the strip), one read back and waiting for a yes or a tap, or one ended.
    static func sideChatJSON(_ screen: Screen) -> String {
        let chat = screen == .sideChat ? runningChat(whole: false) : screen == .sideChatEnded ? endedChat(whole: false) : "null"
        let pending = screen == .sideChatPending ? #"""
        {"id": "sp-side", "line": "Side chat. billing and shop, about: \#(sideChatTopic). Up to 6 messages and 10 minutes. It stops when one of them says it is done, needs you, or repeats itself, or when you say stop. I approve nothing: a request for approval comes to you. Start?",
         "expires_in": 41, "kind": "start"}
        """# : "null"
        return """
        {"active": "billing", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
         "sessions": \(sideChatSessions), "talk": \(talk), "side_chat": \(chat), "side_chat_pending": \(pending)}
        """
    }

    /// What the Mac would answer on GET /voice/side-chat?id=.
    static func sideChat(_ id: String) -> API.SideChat? {
        let json = id == "sc-run" ? runningChat(whole: true) : id == "sc-end" ? endedChat(whole: true) : nil
        return json.flatMap { try? JSONDecoder().decode(API.SideChat.self, from: Data($0.utf8)) }
    }

    /// What the Mac would answer on GET /voice/side-chat with no chat running: the last one.
    static var sideChatPage: API.SideChatPage? {
        try? JSONDecoder().decode(API.SideChatPage.self, from: Data(#"{"current": null, "pending": null, "history": [\#(endedChat(whole: false))]}"#.utf8))
    }
}
