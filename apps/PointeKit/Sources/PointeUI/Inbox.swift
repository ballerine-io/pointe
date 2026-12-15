import Foundation

// The inbox (docs/features/inbox.md): Pointe's home while no call is up. "Needs you" (each thing that waits, from the
// status's attention list joined to its session), "Working" (the sessions at work, in words) and "Done since" (GET
// /voice/inbox: what finished since this screen last looked). The Mac menu bar draws it (InboxMenu.swift); the page has
// the same (ui_inbox.html). A held request says Approve and shows exactly what Approve lets run; a reported item never
// says approve.

/// The words, word for word inbox.COPY and the page's INBOX_COPY (tests/test_inbox.py).
public enum InboxCopy {
    static let tagline = "One voice for all your coding agents"
    static let needsYou = "Needs you"
    static let working = "Working"
    static let doneSince = "Done since"
    static let doneRecent = "Done in the last 12 hours"
    static let nothingNeeds = "Nothing needs you."
    static let nothingWorking = "No session is working."
    static let nothingDone = "Nothing has finished since then."
    static let idle = "Idle"
    static let offline = "Offline"
    static let needsApproval = "Needs approval"
    static let asks = "Asks you"
    static let atTerminal = "Waiting at its terminal"
    static let replied = "Replied"
    static let tells = "Tells you"
    static let approve = "Approve"
    static let deny = "Deny"
    static let reply = "Reply"
    static let hearIt = "Hear it"
    static let dismiss = "Dismiss"
    static let notHeld = "Pointe does not hold this request. A reply goes to the agent as words."
    static let itsWords = "Its words"
    static let changed = "The request changed. Review it again."
    static let cutShort = "Cut short: not all of what runs is here. Approve it in its terminal, or deny it here."
    static let masked = "Part of this request is hidden because it looks like a secret. Approve it in its terminal, or deny it here."
    static let tapOnly = "Approve by tap: this request can change files Pointe can't show here."
    static let offlineAnswer = "Offline: answer it in its terminal."
    static let tooLong = "Too long for the menu. Open Pointe to read all of it before you approve."
    static let finishedAt = "Finished at"
    static let turnsLast = "turns, last at"
    static let stoppedAt = "Stopped on an error at"
    static let clear = "Clear"
    static let openToAnswer = "Open Pointe to answer it"
    static let moreBelow = "More below: scroll the box to read all of it before you approve."
    static let tool = "Tool"
    static let readFirst = "Read it first."
    static let keys = "⌘↩ approves the first request, ⌘⌫ denies it"
}

extension InboxCopy {
    /// Why a request takes a tap when no voice can approve it: its change is not on the card, it has no words
    /// that say it whole, or it holds a secret.
    static func tapReason(_ s: API.Session) -> String {
        s.request_unshown == true ? tapOnly : "Can't be read out in full, or holds a secret: check it, then \(Surface.tap)."
    }
}

/// One thing that waits, as the inbox shows it. Held and reported are told apart by `trust`, and their answers do not
/// overlap: a held item offers Deny and Approve; a reported one Reply or Hear it, and Dismiss.
public struct InboxItem: Identifiable, Equatable, Sendable {
    public enum Trust: String, Sendable { case held, reported }
    public enum Action: String, Sendable { case approve, deny, reply, hearIt, dismiss }

    public let id: String
    public let trust: Trust
    public let kind: String
    public let session: String
    /// "shop", or "shop · devbox" where the machine needs saying.
    public let label: String
    /// Its state in words: "Needs approval", "Asks you", "Waiting at its terminal", "Replied".
    public let state: String
    /// A held request: the tool's name, and the folder when it runs elsewhere ("Bash in /tmp/x"): Pointe's own line,
    /// shown under what runs.
    public var tool: String? = nil
    /// A held request: all of what runs, the command or path first (RequestText). A reported item: what it said, or
    /// Pointe's fixed words.
    public let detail: String
    /// A line under it: cut short, offline, too long for the menu, or that Pointe holds nothing.
    public let note: String?
    public let actions: [Action]
    let requestId: String?
    let attentionId: String?
    /// The action digest the card shows, sent with the answer: the Mac refuses an answer for another action.
    let digest: String?
    /// When it began to wait (epoch seconds; 0: not known, an older Mac).
    var at: Double = 0
    /// It waits for this person now: its machine is up, and nobody else is asked first. What every count counts.
    var waitsForYou = true

    /// A held request's item, by its request id.
    static func heldId(_ requestId: String?) -> String { "p:\(requestId ?? "")" }

    /// A request by its action: the same id with another action is another request, armed and checked again.
    var armKey: String { "\(id)|\(digest ?? "")|\(tool ?? "")|\(detail)" }

    /// A button's title in a menu, where a line of an agent's could read like one: Approve and Deny name the request.
    public func button(_ action: Action) -> String {
        switch action {
        case .approve, .deny: "\(Self.label(action)) \(label)'s request"
        default: Self.label(action)
        }
    }

    /// The words on a button.
    public static func label(_ action: Action) -> String {
        switch action {
        case .approve: InboxCopy.approve
        case .deny: InboxCopy.deny
        case .reply: InboxCopy.reply
        case .hearIt: InboxCopy.hearIt
        case .dismiss: InboxCopy.dismiss
        }
    }

    /// "s4-docs: Asks you".
    public var headline: String { "\(label): \(state)" }

    /// The detail's lines, as a menu shows them, one item each: broken at every line break a screen breaks at (U+2028
    /// too), so no part of it starts a line without its mark.
    public var lines: [String] { detail.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline).map(String.init) }
}

/// What finished, or stopped on an error, since the screen last looked: one line per session (GET /voice/inbox).
struct InboxDone: Decodable, Equatable, Sendable, Identifiable {
    let session: String
    /// Two sessions under one name (one left, another joined under it) are two rows. Empty from an older Pointe.
    var session_id: String? = nil
    var machine: String? = nil
    var turns: Int = 1
    var last_at: Double = 0
    /// Its turn stopped on an error (InboxDoneList.failed).
    var stopped: Bool? = nil
    var id: String { "\((session_id ?? "").isEmpty ? session : session_id!)|\(machine ?? "")\(stopped == true ? "|stopped" : "")" }

    /// "s0-shop: 3 turns, last at 10:42", "billing: Finished at 09:20", or "billing: Stopped on an error at 09:20".
    func line(_ clock: (Double) -> String = InboxModel.clock) -> String {
        let name = (machine ?? "").isEmpty ? session : "\(session) · \(machine ?? "")"
        if stopped == true { return "\(name): \(InboxCopy.stoppedAt) \(clock(last_at))" }
        return turns > 1 ? "\(name): \(turns) \(InboxCopy.turnsLast) \(clock(last_at))" : "\(name): \(InboxCopy.finishedAt) \(clock(last_at))"
    }
}

struct InboxDoneList: Decodable, Equatable, Sendable {
    let since: Double
    let done: [InboxDone]
    /// Whose turn stopped on an error; nil from an older Pointe.
    var failed: [InboxDone]? = nil

    /// What "Done since" shows: what stopped on an error first, then what finished.
    var rows: [InboxDone] {
        (failed ?? []).map { var row = $0; row.stopped = true; return row } + done
    }
}

/// The inbox from one status. Pure, so it is tested without a screen.
public struct InboxModel: Equatable, Sendable {
    public let needsYou: [InboxItem]
    public let working: [String]
    public let idle: [String]
    public let offline: [String]

    /// A menu shows a request one line per item and has no room to scroll: past this, Approve is in the window only,
    /// where the whole request is on screen. Deny stays.
    static let menuLines = 8
    static let menuLineChars = 120

    /// What a menu shows of an item, one menu item per line: a held request's tool and where it runs, then all of what
    /// runs; one too long for the menu, and what an agent said, as one cut line. Every line an agent wrote (a request's
    /// input too) starts with `quote`, so none can pass for Pointe's words or for a button ("Approve", "billing: Needs
    /// approval"); the tool's line and a terminal prompt's line are Pointe's own.
    static func menuLines(_ item: InboxItem) -> [String] {
        let theirs = item.kind != "terminal"
        let mark: (String) -> String = { theirs ? quote + $0 : $0 }
        let tool = item.trust == .held ? item.tool.map { ["\(InboxCopy.tool): \($0)"] } ?? [] : []
        if item.trust == .held && item.actions.contains(.approve) { return tool + item.lines.map(mark) }
        let first = item.lines.first ?? ""
        let cut = first.count > menuLineChars || item.lines.count > 1
        return tool + (first.isEmpty ? [] : [mark(cut ? String(first.prefix(menuLineChars)) + "…" : first)])
    }

    public static let empty = InboxModel(needsYou: [], working: [], idle: [], offline: [])

    /// The first held request that can be answered here.
    public var topHeld: InboxItem? { needsYou.first { $0.trust == .held && $0.actions.contains(.deny) } }
    /// What ⌘↩ approves and ⌘⌫ denies: the first held request, when its card names a digest (an older Mac sends none;
    /// its request is answered with a click).
    public var keyed: InboxItem? { topHeld.flatMap { ($0.digest ?? "").isEmpty ? nil : $0 } }
    /// How many wait for this person now: the number the menu bar, the menu and the window's line say.
    public var waitingForYou: Int { needsYou.filter(\.waitsForYou).count }

    /// An agent's words in a menu start with this, so no line of theirs reads as Pointe's or as a button.
    static let quote = "│ "

    static func clock(_ t: Double) -> String { clock(t, twelveHour: ClockStyle.twelveHour()) }

    static func clock(_ t: Double, twelveHour: Bool) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = ClockStyle.time(twelveHour)
        return f.string(from: Date(timeIntervalSince1970: t))
    }

    /// `forMenu`: a request too long for a menu offers no Approve there. `hidden`: items answered on this screen and
    /// not yet gone from the status.
    static func make(_ status: API.Status?, forMenu: Bool = false, hidden: Set<String> = []) -> InboxModel {
        guard let status else { return .empty }
        let machines = MachineView(status)
        let needs = items(status.sessions, machines, forMenu: forMenu).filter { !hidden.contains($0.id) }
        let named = Set(needs.map(\.session))
        let rest = status.sessions.filter { !named.contains($0.name) }
        return InboxModel(needsYou: needs,
                          working: rest.filter { $0.working && !$0.isOffline }.map(machines.label),
                          idle: rest.filter { !$0.working && !$0.isOffline }.map(machines.label),
                          offline: rest.filter(\.isOffline).map(machines.label))
    }

    /// Needs you, from these sessions: held requests first (a machine that is up first, then the longest waiting), then
    /// what agents reported, longest waiting first. MachineView.needingYou counts these too: one count everywhere.
    static func items(_ sessions: [API.Session], _ machines: MachineView, forMenu: Bool = false) -> [InboxItem] {
        let attention = machines.attention
        let rows = Dictionary(sessions.map { ($0.name, $0) }, uniquingKeysWith: { a, _ in a })
        let held: [(InboxItem, Bool, Double)] = sessions.compactMap { s in
            guard s.waiting, let id = s.request_id, s.canApprove, !machines.watchOnly(s) else { return nil }
            let a = attention.first { $0.kind == "permission" && $0.session == s.name && $0.request_id == id }
            return (heldItem(s, a, machines, forMenu: forMenu), s.isOffline, a?.at ?? .infinity)
        }
        .sorted { ($0.1 ? 1 : 0, $0.2) < ($1.1 ? 1 : 0, $1.2) }  // an item with no time (an older Mac) waits last
        let reported: [(InboxItem, Double)] = attention.compactMap { a in
            if let q = a.ask { return (askItem(a, q), a.at ?? .infinity) }  // an agent through pointe mcp: no session
            guard let kind = a.kind, let state = reportedState[kind], let name = a.session, let s = rows[name], !machines.watchOnly(s)
            else { return nil }
            return (reportedItem(a, s, state, machines), a.at ?? .infinity)
        }
        .sorted { $0.1 < $1.1 }
        return held.map(\.0) + reported.map(\.0)
    }

    /// A reported item's state, by kind: what the agent told us, never a request Pointe holds.
    static let reportedState = ["question": InboxCopy.asks, "terminal": InboxCopy.atTerminal, "agent_reply": InboxCopy.replied]

    private static func heldItem(_ s: API.Session, _ a: API.Attention?, _ machines: MachineView, forMenu: Bool) -> InboxItem {
        let shown = RequestText.parse(s.request ?? "")
        let request = shown.exact
        let cut = s.deniesOnly
        let lines = request.split(separator: "\n", omittingEmptySubsequences: false)
        let tooLong = forMenu && (lines.count > menuLines || lines.contains { $0.count > menuLineChars })
        var actions: [InboxItem.Action] = []
        var note: String? = s.masked ? InboxCopy.masked : cut ? InboxCopy.cutShort : tooLong ? InboxCopy.tooLong
            : s.voice_can_approve != true && s.request_unshown == true ? InboxCopy.tapOnly : nil
        if s.isOffline {
            note = InboxCopy.offlineAnswer
        } else if machines.waitsFor(s) == nil {  // somebody else is asked first on that machine: no answer from here yet
            actions = cut || tooLong ? [.deny] : [.deny, .approve]
        }
        return InboxItem(id: InboxItem.heldId(s.request_id), trust: .held, kind: "permission", session: s.name, label: machines.label(s),
                         state: InboxCopy.needsApproval, tool: shown.tool, detail: request, note: note, actions: actions,
                         requestId: s.request_id, attentionId: a?.id, digest: a?.action_digest, at: a?.at ?? 0,
                         waitsForYou: !s.isOffline && machines.waitsFor(s) == nil)
    }

    /// An agent's question or message (asks.py): its words quoted, Reply (by voice: the call) and Dismiss, never Approve.
    /// The page's card answers it in words; here Reply starts the call, where the user's own words answer it.
    private static func askItem(_ a: API.Attention, _ q: API.AgentAsk) -> InboxItem {
        let notice = q.notice == true
        return InboxItem(id: a.id, trust: .reported, kind: a.kind ?? "", session: "", label: q.asker,
                         state: notice ? InboxCopy.tells : InboxCopy.asks, detail: q.question,
                         note: notice ? nil : InboxCopy.notHeld, actions: notice ? [.dismiss] : [.reply, .dismiss],
                         requestId: nil, attentionId: a.id, digest: a.action_digest, at: a.at ?? 0)
    }

    private static func reportedItem(_ a: API.Attention, _ s: API.Session, _ state: String, _ machines: MachineView) -> InboxItem {
        let said = a.body ?? a.text ?? ""
        let talk: [InboxItem.Action] = s.isOffline ? [] : a.kind == "question" ? [.reply] : a.kind == "agent_reply" ? [.hearIt] : []
        // Its own words may ask for approval: Pointe holds nothing here, and says so. A finished reply the page can send on
        // to another session (its own button, as ui_handoffs.html offers it) says where that is.
        let sendable = a.tell?.end == "done" && a.tell?.gate == "send" && !s.isOffline
            && machines.sessions.contains { $0.name != s.name && !$0.isOffline }
        let note = said.range(of: "approv", options: .caseInsensitive) != nil ? InboxCopy.notHeld
            : sendable ? HandoffsCopy.sendOnPage(s.name) : nil
        return InboxItem(id: a.id, trust: .reported, kind: a.kind ?? "", session: s.name, label: machines.label(s), state: state,
                         detail: said, note: note, actions: talk + [.dismiss], requestId: nil, attentionId: a.id, digest: a.action_digest,
                         at: a.at ?? 0, waitsForYou: !s.isOffline)
    }
}

/// The daemon sends the tool's name (and " in <folder>" when it runs elsewhere), Pointe's own line, then the tool's
/// input as JSON, without a shell command's description (the agent's note: apart, as request_note). Approve allows all of the input,
/// so all of it is shown: the command, or else the file's path, first and alone, then every other field as "name:
/// value", sorted, a known-harmless one last (and smaller where a screen can), none left out. A value's further lines
/// start with `continued`, so none can pass for a field of its own. The window's card, the inbox and the page's
/// inboxParsed (ui_inbox.html) follow this one rule.
enum RequestText {
    struct Field: Equatable { let name: String; let value: String; let minor: Bool }
    struct Shown: Equatable {
        var tool: String?
        var lead: String?
        var fields: [Field] = []
        /// All of it as text, a line per field: what a menu lists and what an answer's arming is keyed on.
        var exact: String
    }

    static let minor: Set<String> = ["timeout"]
    static let continued = "↳ "

    static func parse(_ raw: String) -> Shown {
        let lines = raw.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        guard lines.count == 2 else { return Shown(tool: nil, lead: nil, exact: raw) }
        guard let data = lines[1].data(using: .utf8), let input = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return Shown(tool: lines[0], lead: nil, exact: lines[1]) }  // cut short: what came, as it came
        let leadKey = ["command", "file_path"].first { input[$0] is String }
        let fields = input.keys.filter { $0 != leadKey }
            .sorted { (minor.contains($0) ? 1 : 0, $0) < (minor.contains($1) ? 1 : 0, $1) }
            .map { Field(name: $0, value: text(input[$0]!), minor: minor.contains($0)) }
        let lead = leadKey.flatMap { input[$0] as? String }
        let all = (lead.map { [continuing($0)] } ?? []) + fields.map { continuing("\($0.name): \($0.value)") }
        return Shown(tool: lines[0], lead: lead, fields: fields, exact: all.isEmpty ? lines[1] : all.joined(separator: "\n"))
    }

    /// Each line after a value's first starts with `continued`.
    private static func continuing(_ value: String) -> String {
        value.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline).enumerated()
            .map { $0.offset == 0 ? String($0.element) : continued + $0.element }.joined(separator: "\n")
    }

    /// A string as it is; anything else as compact JSON ("true", "600000", ["--force"]).
    private static func text(_ value: Any) -> String {
        if let s = value as? String { return s }
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed, .sortedKeys, .withoutEscapingSlashes])
        else { return "\(value)" }
        return String(decoding: data, as: UTF8.self)
    }
}

extension API.Status {
    /// The action digest of a waiting request's item: what an answer names, taken from the status its card was drawn
    /// from. Nil from an older Mac, which binds its own.
    func digest(for s: API.Session) -> String? {
        attention?.first { $0.kind == "permission" && $0.session == s.name && $0.request_id == s.request_id }?.action_digest
    }
}

/// When an Approve may land, as on the page: a moment after the request (by its action) was first seen, and after it
/// became the first one. A click or a key meant for the item before it must not approve one nobody read.
struct InboxArming {
    static let wait: TimeInterval = 0.7
    private var seen: [String: (at: Date, place: Int)] = [:]
    private var top: (key: String, at: Date)?

    mutating func saw(_ inbox: InboxModel, now: Date) {
        // Those that can be answered now: one that could not be, and can again, is as new. So is one at another place.
        let held = inbox.needsYou.enumerated().filter { $0.element.trust == .held && !$0.element.actions.isEmpty }
        let keys = Set(held.map(\.element.armKey))
        seen = seen.filter { keys.contains($0.key) }
        for (place, item) in held where seen[item.armKey]?.place != place { seen[item.armKey] = (now, place) }
        if let first = inbox.topHeld?.armKey, top?.key != first { top = (first, now) }
    }

    /// The list moved with nothing in it changed (a line above it came or went).
    mutating func again(now: Date) { seen = seen.mapValues { (now, $0.place) } }

    /// What a key or click before an answer is armed says: nothing happened, and why.
    func refusal(_ item: InboxItem, now: Date) -> String? { ready(item, now: now) ? nil : InboxCopy.readFirst }

    func ready(_ item: InboxItem, now: Date) -> Bool {
        guard let at = seen[item.armKey]?.at else { return false }
        let since = top?.key == item.armKey ? max(at, top!.at) : at
        return now.timeIntervalSince(since) >= Self.wait
    }
}

/// An answer from the inbox: the body the Mac is sent, and what to say when a Dismiss is refused (an answer's own outcome
/// is AnswerOutcome).
enum InboxAnswer {
    /// The request it answers, by session and id, and the action digest the card showed.
    static func body(_ item: InboxItem, allow: Bool) -> [String: Any] {
        body(session: item.session, requestId: item.requestId ?? "", digest: item.digest, allow: allow)
    }

    static func body(session: String, requestId: String, digest: String?, allow: Bool) -> [String: Any] {
        var body: [String: Any] = ["session": session, "request_id": requestId, "decision": allow ? "allow" : "deny"]
        if let digest, !digest.isEmpty { body["action_digest"] = digest }
        return body
    }

    /// After Touch ID: the request is still the one the menu showed, by its action, and Approve is still offered.
    static func stillShown(_ item: InboxItem, in inbox: InboxModel) -> Bool {
        inbox.needsYou.contains { $0.armKey == item.armKey && $0.actions.contains(.approve) }
    }

    /// Why Dismiss did not take an item out of view.
    static func notDismissed(_ error: Error) -> String {
        if case API.Failure.status(_, let detail) = error, !detail.isEmpty {
            let said = detail.prefix(1).uppercased() + detail.dropFirst()
            return said.hasSuffix(".") ? "Not dismissed: \(said)" : "Not dismissed: \(said)."
        }
        return AlertCopy.unreachable
    }
}
