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
    static let nothingNeeds = "Nothing needs you."
    static let nothingWorking = "No session is working."
    static let nothingDone = "Nothing has finished since then."
    static let idle = "Idle"
    static let offline = "Offline"
    static let needsApproval = "Needs approval"
    static let asks = "Asks you"
    static let atTerminal = "Waiting at its terminal"
    static let replied = "Replied"
    static let approve = "Approve"
    static let deny = "Deny"
    static let reply = "Reply"
    static let hearIt = "Hear it"
    static let dismiss = "Dismiss"
    static let notHeld = "Pointe does not hold this request. A reply goes to the agent as words."
    static let itsWords = "Its words"
    static let changed = "That request changed. Look at it again before you answer."
    static let cutShort = "Cut short: not all of what runs is here. Approve it in its terminal, or deny it here."
    static let offlineAnswer = "Offline: answer it in its terminal."
    static let tooLong = "Too long for the menu. Open Pointe to read all of it before you approve."
    static let finishedAt = "Finished at"
    static let turnsLast = "turns, last at"
    static let clear = "Clear"
    static let keys = "⌘↩ approves the first request, ⌘⌫ denies it"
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
    /// A held request: the exact request, what Approve lets run. A reported item: what it said, or Pointe's fixed words.
    public let detail: String
    /// A line under it: cut short, offline, too long for the menu, or that Pointe holds nothing.
    public let note: String?
    public let actions: [Action]
    let requestId: String?
    let attentionId: String?
    /// The action digest the card shows, sent with the answer: the Mac refuses an answer for another action.
    let digest: String?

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

    /// The detail's lines, as a menu shows them, one item each.
    public var lines: [String] { detail.split(separator: "\n", omittingEmptySubsequences: false).map(String.init) }
}

/// What finished since the screen last looked: one line per session (GET /voice/inbox).
struct InboxDone: Decodable, Equatable, Sendable, Identifiable {
    let session: String
    var machine: String? = nil
    var turns: Int = 1
    var last_at: Double = 0
    var id: String { "\(session)|\(machine ?? "")" }

    /// "s0-shop: 3 turns, last at 10:42", or "billing: Finished at 09:20".
    func line(_ clock: (Double) -> String = InboxModel.clock) -> String {
        let name = (machine ?? "").isEmpty ? session : "\(session) · \(machine ?? "")"
        return turns > 1 ? "\(name): \(turns) \(InboxCopy.turnsLast) \(clock(last_at))" : "\(name): \(InboxCopy.finishedAt) \(clock(last_at))"
    }
}

struct InboxDoneList: Decodable, Equatable, Sendable {
    let since: Double
    let done: [InboxDone]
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

    /// What a menu shows of an item, one menu item per line: a held request whole (an empty line kept as a space, so a
    /// menu draws it); one too long for the menu, and what an agent said, as one cut line.
    static func menuLines(_ item: InboxItem) -> [String] {
        if item.trust == .held && item.actions.contains(.approve) { return item.lines.map { $0.isEmpty ? " " : $0 } }
        let first = item.lines.first ?? ""
        let cut = first.count > menuLineChars || item.lines.count > 1
        return first.isEmpty ? [] : [cut ? String(first.prefix(menuLineChars)) + "…" : first]
    }

    public static let empty = InboxModel(needsYou: [], working: [], idle: [], offline: [])

    /// The first held request that can be approved here: what ⌘↩ approves and ⌘⌫ denies.
    public var topHeld: InboxItem? { needsYou.first { $0.trust == .held && $0.actions.contains(.deny) } }

    static func clock(_ t: Double) -> String {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f.string(from: Date(timeIntervalSince1970: t))
    }

    /// `forMenu`: a request too long for a menu offers no Approve there. `hidden`: items answered on this screen and
    /// not yet gone from the status.
    static func make(_ status: API.Status?, forMenu: Bool = false, hidden: Set<String> = []) -> InboxModel {
        guard let status else { return .empty }
        let machines = MachineView(status)
        let attention = status.attention ?? []
        let rows = Dictionary(status.sessions.map { ($0.name, $0) }, uniquingKeysWith: { a, _ in a })
        let held: [(InboxItem, Bool, Double)] = status.sessions.compactMap { s in
            guard s.waiting, let id = s.request_id, s.canApprove, !machines.watchOnly(s) else { return nil }
            let a = attention.first { $0.kind == "permission" && $0.session == s.name && $0.request_id == id }
            return (heldItem(s, a, machines, forMenu: forMenu), s.isOffline, a?.at ?? 0)
        }
        .sorted { ($0.1 ? 1 : 0, $0.2) < ($1.1 ? 1 : 0, $1.2) }
        let reported: [(InboxItem, Double)] = attention.compactMap { a in
            guard let kind = a.kind, let state = reportedState[kind], let name = a.session, let s = rows[name], !machines.watchOnly(s)
            else { return nil }
            return (reportedItem(a, s, state, machines), a.at ?? 0)
        }
        .sorted { $0.1 < $1.1 }
        let needs = (held.map(\.0) + reported.map(\.0)).filter { !hidden.contains($0.id) }
        let named = Set(needs.map(\.session))
        let rest = status.sessions.filter { !named.contains($0.name) }
        return InboxModel(needsYou: needs,
                          working: rest.filter { $0.working && !$0.isOffline }.map(machines.label),
                          idle: rest.filter { !$0.working && !$0.isOffline }.map(machines.label),
                          offline: rest.filter(\.isOffline).map(machines.label))
    }

    /// A reported item's state, by kind: what the agent told us, never a request Pointe holds.
    static let reportedState = ["question": InboxCopy.asks, "terminal": InboxCopy.atTerminal, "agent_reply": InboxCopy.replied]

    private static func heldItem(_ s: API.Session, _ a: API.Attention?, _ machines: MachineView, forMenu: Bool) -> InboxItem {
        let request = s.request ?? ""
        let cut = s.request_truncated == true
        let lines = request.split(separator: "\n", omittingEmptySubsequences: false)
        let tooLong = forMenu && (lines.count > menuLines || lines.contains { $0.count > menuLineChars })
        var actions: [InboxItem.Action] = []
        var note: String? = cut ? InboxCopy.cutShort : tooLong ? InboxCopy.tooLong : nil
        if s.isOffline {
            note = InboxCopy.offlineAnswer
        } else if machines.waitsFor(s) == nil {  // somebody else is asked first on that machine: no answer from here yet
            actions = cut || tooLong ? [.deny] : [.deny, .approve]
        }
        return InboxItem(id: "p:\(s.request_id ?? "")", trust: .held, kind: "permission", session: s.name, label: machines.label(s),
                         state: InboxCopy.needsApproval, detail: request, note: note, actions: actions, requestId: s.request_id,
                         attentionId: a?.id, digest: a?.action_digest)
    }

    private static func reportedItem(_ a: API.Attention, _ s: API.Session, _ state: String, _ machines: MachineView) -> InboxItem {
        let said = a.body ?? a.text ?? ""
        let talk: [InboxItem.Action] = s.isOffline ? [] : a.kind == "question" ? [.reply] : a.kind == "agent_reply" ? [.hearIt] : []
        // Its own words may ask for approval: Pointe holds nothing here, and says so.
        let note = said.range(of: "approv", options: .caseInsensitive) != nil ? InboxCopy.notHeld : nil
        return InboxItem(id: a.id, trust: .reported, kind: a.kind ?? "", session: s.name, label: machines.label(s), state: state,
                         detail: said, note: note, actions: talk + [.dismiss], requestId: nil, attentionId: a.id, digest: a.action_digest)
    }
}

/// An answer from the inbox: the body the Mac is sent, and what to say when it is refused.
enum InboxAnswer {
    /// The request it answers, by session and id, and the action digest the card showed.
    static func body(_ item: InboxItem, allow: Bool) -> [String: Any] {
        var body: [String: Any] = ["session": item.session, "request_id": item.requestId ?? "", "decision": allow ? "allow" : "deny"]
        if let digest = item.digest, !digest.isEmpty { body["action_digest"] = digest }
        return body
    }

    /// Nil when it reached the session. A 409 "that request changed" means the request was replaced since it was
    /// drawn: the screen reads the status again and says so.
    static func problem(_ error: Error?) -> String? {
        guard let error else { return nil }
        if case API.Failure.status(let code, let detail) = error {
            if code == 409 && detail.lowercased().hasPrefix("that request changed") { return InboxCopy.changed }
            let said = detail.prefix(1).uppercased() + detail.dropFirst()
            return said.hasSuffix(".") ? "Not answered: \(said)" : "Not answered: \(said)."
        }
        return AlertCopy.unreachable
    }

    static func isChanged(_ problem: String?) -> Bool { problem == InboxCopy.changed }
}
