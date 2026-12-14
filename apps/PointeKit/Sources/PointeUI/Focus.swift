import Foundation

// Which sessions the voice is about (docs/features/sessions.md, "Focus"). One model: a set of sessions. None is All
// sessions, one is One session (the pin), two to six is Some sessions. The wire's `mode` stays "orchestrator" or
// "session"; the set comes in `focus`, which a Mac without focus sets does not send.

extension API {
    /// A session in focus, as the status names it: its id on the Mac and its name.
    struct FocusEntry: Decodable, Equatable, Hashable, Sendable {
        let id: String
        let name: String
    }

    /// The Sessions manager's Focus on N, and a row's Add to focus and Drop from focus (`Focus.body`). 400 names a focus
    /// over six or an unknown session in the Mac's words.
    func focus(_ action: String, _ sessions: [Session]) async throws {
        try await post("voice/focus", Focus.body(action, sessions))
    }
}

enum FocusKind: Equatable { case all, one, some }

/// The focus as this screen reads it. Pure, so the rules are unit tested.
struct Focus: Equatable {
    /// A focus holds six at most: more than that is All sessions with less noise, which Keep quiet already gives.
    static let most = 6

    let entries: [API.FocusEntry]
    /// The Mac sends `focus`: it has focus sets, /voice/focus, /voice/history and turns tagged with `about`.
    let sets: Bool

    init(entries: [API.FocusEntry], sets: Bool) {
        self.entries = entries
        self.sets = sets
    }

    init(_ status: API.Status?) {
        if let focus = status?.focus {
            self.init(entries: focus, sets: true)
        } else if status?.mode == "session", let active = status?.active {  // a Mac before focus sets: the pin, by name
            let id = status?.sessions.first { $0.name == active }?.uid ?? active
            self.init(entries: [API.FocusEntry(id: id, name: active)], sets: false)
        } else {
            self.init(entries: [], sets: false)
        }
    }

    var kind: FocusKind { entries.isEmpty ? .all : entries.count == 1 ? .one : .some }
    var names: [String] { entries.map(\.name) }
    var ids: Set<String> { Set(entries.map(\.id)) }

    /// The session is one the voice is about now: every one in All sessions.
    func has(_ s: API.Session) -> Bool {
        guard !entries.isEmpty else { return true }
        return s.in_focus ?? named(s)
    }

    /// The session is one of `entries`, by id or name: for a focus of this screen's own (a row's History), where the
    /// Mac's `in_focus` says nothing.
    func named(_ s: API.Session) -> Bool { entries.contains { $0.id == s.uid || $0.name == s.name } }

    /// A row's or a chip's menu: Add to focus or Drop from focus, on a Mac with focus sets; none for a seventh.
    func menuItem(_ s: API.Session) -> String? {
        guard sets else { return nil }
        if !entries.isEmpty && has(s) { return FocusCopy.drop }
        return entries.count < Self.most ? FocusCopy.add : nil
    }

    /// What /voice/focus takes: the action and the sessions, each by its id when the row has one.
    static func body(_ action: String, _ sessions: [API.Session]) -> [String: Any] {
        ["action": action, "sessions": sessions.map(\.ref)]
    }

    /// What the conversation shows. All sessions: every turn. In focus: a turn about a session in focus, and a turn
    /// about none only while it is in the newest exchange (the user's last turn and what came after it), so what was
    /// just said stays in view. A turn the Mac did not tag (an older Mac) always shows: nothing is hidden by a guess.
    static func shown(_ turns: [API.Turn], in focus: Focus) -> [API.Turn] {
        let ids = focus.ids
        guard !ids.isEmpty else { return turns }
        let newest = turns.lastIndex(where: \.mine) ?? turns.count
        return turns.enumerated().compactMap { index, turn in
            guard let about = turn.about else { return turn }
            if turn.several == true { return !about.isEmpty && ids.isSuperset(of: about) ? turn : nil }  // cannot be cut
            if !ids.isDisjoint(with: about) { return turn }
            return about.isEmpty && index >= newest ? turn : nil
        }
    }

}

/// Which session a line is about, as the chip over it says: the session's short label from its work ("unified api
/// hardening"). All sessions and Some sessions; One session needs none, the pin says it.
enum LineLabel {
    static func of(_ turn: API.Turn, focus: Focus, sessions: [API.Session]) -> String? { joined(chips(turn, focus: focus, sessions: sessions)) }
    static func of(_ entry: API.HistoryEntry, focus: Focus, sessions: [API.Session]) -> String? { joined(chips(entry, focus: focus, sessions: sessions)) }

    static func chips(_ turn: API.Turn, focus: Focus, sessions: [API.Session]) -> [String] {
        chips(label: turn.session_label, ids: turn.session_id.map { [$0] } ?? turn.about ?? [], focus: focus, sessions: sessions)
    }

    static func chips(_ entry: API.HistoryEntry, focus: Focus, sessions: [API.Session]) -> [String] {
        chips(label: entry.session_label, ids: entry.session_id.map { [$0] } ?? [], focus: focus, sessions: sessions)
    }

    private static func joined(_ chips: [String]) -> String? { chips.isEmpty ? nil : chips.joined(separator: ", ") }

    /// The line's own label; else the label of each session it is about (in Some sessions, each in focus); else, in Some
    /// sessions on a Mac that labels nothing, their names, as before. One chip each.
    private static func chips(label: String?, ids: [String], focus: Focus, sessions: [API.Session]) -> [String] {
        guard focus.kind != .one else { return [] }
        if let label = label?.trimmingCharacters(in: .whitespaces), !label.isEmpty { return [label] }
        let shown = focus.kind == .some ? ids.filter(focus.ids.contains) : ids
        let labels = shown.compactMap { id in sessions.first { $0.uid == id }?.label }.filter { !$0.isEmpty }
        if !labels.isEmpty { return labels }
        return focus.kind == .some ? focus.entries.filter { ids.contains($0.id) }.map(\.name) : []
    }

    /// What VoiceOver says before the line: "About unified api hardening. ".
    static func spoken(_ label: String) -> String { "About \(label). " }
}

/// The words of focus. The page's FOCUS_COPY is the source.
enum FocusCopy {
    static let all = SessionsManagerCopy.all
    static let one = SessionsManagerCopy.one
    static let some = SessionsManagerCopy.some
    static let allShort = "All"
    static let oneShort = "One"
    static let add = SessionsManagerCopy.addFocus
    static let drop = SessionsManagerCopy.dropFocus
    static let inFocus = SessionsManagerCopy.inFocus
    static let menuTitle = "In Focus"

    static func shown(_ kind: FocusKind) -> String {
        switch kind {
        case .all: all
        case .one: one
        case .some: some
        }
    }

    /// The mode control's segments: whole words where there is room, short ones in a narrow place (the phone, the Mac
    /// window's sessions column), each with its whole name for VoiceOver. A Mac without focus sets has two, as before.
    static func segments(_ focus: Focus, compact: Bool) -> [(value: String, label: String, spoken: String)] {
        guard focus.sets else { return [("orchestrator", all, all), ("session", one, one)] }
        let n = focus.kind == .some ? focus.entries.count : 0
        return [("orchestrator", compact ? allShort : all, all), ("session", compact ? oneShort : one, one),
                ("some", compact ? someShort(n) : someSegment(n), some)]
    }

    /// The mode control's third state, with how many are in focus: "Some sessions · 2".
    static func someSegment(_ n: Int) -> String { n > 1 ? "\(some) · \(n)" : some }
    /// The same on the phone's narrow control: "Some · 2".
    static func someShort(_ n: Int) -> String { n > 1 ? "Some · \(n)" : "Some" }

    static func someFooter(_ names: [String]) -> String {
        "\(some): \(list(names)). You hear and see only these; the others wait behind the badge."
    }

    /// The call's line under its state: "In focus: billing and shop".
    static func header(_ names: [String]) -> String { "In focus: \(list(names))" }

    /// The Mac menu bar's line under Working: "In Focus: billing, shop".
    static func menuLine(_ names: [String]) -> String { "\(menuTitle): \(names.joined(separator: ", "))" }

    /// "billing", "billing and shop", "billing, shop and docs".
    static func list(_ names: [String]) -> String {
        guard names.count > 1 else { return names.first ?? "" }
        return names.dropLast().joined(separator: ", ") + " and " + names.last!
    }
}
