import SwiftUI

// A session's history in focus (docs/features/sessions.md, "History"). The live conversation is the status's last turns,
// each tagged with the sessions it is about; older lines, and each session's own replies and what was typed in its
// terminal, come from GET /voice/history. A Mac without the route answers 404, and nothing more is asked of it.

extension API {
    /// One line of a session's history: yours, Pointe's, the agent's own reply, or a prompt typed in its terminal.
    struct HistoryEntry: Decodable, Equatable, Hashable, Identifiable, Sendable {
        let key: String
        var at: Double? = nil
        let who: String             // you, pointe, agent, terminal
        var session: String? = nil  // its name
        var session_id: String? = nil
        var session_label: String? = nil  // the session's short label (LineLabel)
        var via: String? = nil      // voice, typed, report, relay, side_chat, terminal
        let text: String
        var cut: Bool? = nil        // more of it is on the Mac: Show all fetches it whole
        var turn_id: Int? = nil     // the conversation turn it is, when it is one
        var folded: [Folded]? = nil // Pointe's report of this reply, said once and shown under it
        var about: [String]? = nil  // the sessions it is about, by id
        var several: Bool? = nil    // one line of several sessions' updates: shown in a focus that holds them all

        var id: String { key }
        var isTheAgents: Bool { who == "agent" || who == "terminal" }

        init(key: String, at: Double? = nil, who: String, session: String? = nil, session_id: String? = nil,
             session_label: String? = nil, via: String? = nil, text: String, cut: Bool? = nil, turn_id: Int? = nil,
             folded: [Folded]? = nil, about: [String]? = nil, several: Bool? = nil) {
            (self.key, self.at, self.who, self.session, self.session_id, self.via) = (key, at, who, session, session_id, via)
            self.session_label = session_label
            (self.text, self.cut, self.turn_id, self.folded) = (text, cut, turn_id, folded)
            (self.about, self.several) = (about, several)
        }

        private enum Keys: String, CodingKey {
            case key, at, who, session, session_id, session_label, via, text, cut, turn_id, folded, about, several
        }

        /// The three it cannot do without are required; every other field of an odd shape is nil.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            key = try c.decode(String.self, forKey: .key)
            who = try c.decode(String.self, forKey: .who)
            text = try c.decode(String.self, forKey: .text)
            at = try? c.decode(Double.self, forKey: .at)
            session = try? c.decode(String.self, forKey: .session)
            session_id = try? c.decode(String.self, forKey: .session_id)
            session_label = try? c.decode(String.self, forKey: .session_label)
            via = try? c.decode(String.self, forKey: .via)
            cut = try? c.decode(Bool.self, forKey: .cut)
            turn_id = try? c.decode(Int.self, forKey: .turn_id)
            folded = try? c.decode([Folded].self, forKey: .folded)
            about = try? c.decode([String].self, forKey: .about)
            several = try? c.decode(Bool.self, forKey: .several)
        }
    }

    struct Folded: Decodable, Equatable, Hashable, Sendable {
        let who: String
        let text: String
        var turn_id: Int? = nil
        var at: Double? = nil  // when Pointe said it; an older Mac sends none
    }

    /// A page of history, oldest first or not (they are sorted here); `before` is the cursor of the next older page.
    struct HistoryPage: Decodable, Equatable, Sendable {
        let entries: [HistoryEntry]
        var before: String? = nil

        init(entries: [HistoryEntry], before: String? = nil) {
            self.entries = entries
            self.before = before
        }

        private enum Keys: String, CodingKey { case entries, before }
        private struct Any_: Decodable {}

        /// An entry of a shape this app does not know is left out; the rest of the page stays.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            var list = try c.nestedUnkeyedContainer(forKey: .entries)
            var out: [HistoryEntry] = []
            while !list.isAtEnd {
                if let entry = try? list.decode(HistoryEntry.self) { out.append(entry) } else { _ = try? list.decode(Any_.self) }
            }
            entries = out
            before = try? c.decode(String.self, forKey: .before)
        }
    }

    static let historyPage = 30

    func historyRequest(ids: [String], before: String?) -> URLRequest {
        var query = [URLQueryItem(name: "sessions", value: ids.joined(separator: ",")),
                     URLQueryItem(name: "limit", value: String(Self.historyPage))]
        if let before { query.append(URLQueryItem(name: "before", value: before)) }
        return request("voice/history", query: query)
    }

    func historyEntryRequest(_ key: String) -> URLRequest { request("voice/history", query: [URLQueryItem(name: "entry", value: key)]) }

    func history(ids: [String], before: String?) async throws -> HistoryPage {
        try JSONDecoder().decode(HistoryPage.self, from: try await checked(historyRequest(ids: ids, before: before)))
    }

    /// One entry whole (Show all), masked as every text is.
    func historyEntry(_ key: String) async throws -> HistoryEntry {
        struct Whole: Decodable { let entry: HistoryEntry? }
        let data = try await checked(historyEntryRequest(key))
        if let whole = try? JSONDecoder().decode(Whole.self, from: data), let entry = whole.entry { return entry }
        return try JSONDecoder().decode(HistoryEntry.self, from: data)
    }
}

/// The history of the sessions in focus as this screen loaded it: the newest page, and the older ones Earlier messages asked
/// for. Another focus starts clean; a Mac that answered 404 is asked nothing more for it.
@MainActor @Observable
final class HistoryFeed {
    typealias Fetch = (_ ids: [String], _ before: String?) async throws -> API.HistoryPage

    private(set) var entries: [API.HistoryEntry] = []
    private(set) var absent = false
    private(set) var loading = false
    private var before: String?
    private var earlierLoaded = false
    private var ids: [String] = []

    var hasEarlier: Bool { !absent && before != nil }

    func reset() { (entries, before, earlierLoaded, ids, absent, loading) = ([], nil, false, [], false, false) }

    /// The newest page for `ids`: what was loaded before for the same sessions is kept, each entry once.
    func load(ids: [String], fetch: Fetch) async {
        if ids != self.ids { reset(); self.ids = ids }
        guard !absent, !ids.isEmpty else { return }
        do {
            let page = try await fetch(ids, nil)
            guard ids == self.ids else { return }  // the focus moved while it was asked
            merge(page.entries)
            if !earlierLoaded { before = page.before }
        } catch API.Failure.status(404, _) {
            if ids == self.ids { absent = true; before = nil }
        } catch {}
    }

    /// The next older page, before the oldest one loaded.
    func earlier(fetch: Fetch) async {
        guard hasEarlier, !loading else { return }
        loading = true
        defer { loading = false }
        let asked = ids
        guard let page = try? await fetch(asked, before), asked == ids else { return }
        merge(page.entries)
        before = page.before
        earlierLoaded = true
    }

    /// Show all: the entry whole, in its place.
    func replace(_ entry: API.HistoryEntry) {
        if let i = entries.firstIndex(where: { $0.key == entry.key }) { entries[i] = entry }
    }

    private func merge(_ fresh: [API.HistoryEntry]) {
        var byKey = Dictionary(entries.map { ($0.key, $0) }, uniquingKeysWith: { _, new in new })
        for entry in fresh { byKey[entry.key] = entry }
        entries = byKey.values.sorted { ($0.at ?? .infinity, $0.key) < ($1.at ?? .infinity, $1.key) }
    }
}

/// A line of the conversation: a live turn, or an entry of a session's history, with the session's name before it in
/// Some sessions.
struct ConversationRow: Identifiable, Equatable {
    enum Kind: Equatable { case turn(API.Turn), entry(API.HistoryEntry) }
    let kind: Kind
    /// The chips over it: which sessions it is about (LineLabel), one chip each.
    let chips: [String]

    init(kind: Kind, chips: [String] = []) {
        self.kind = kind
        self.chips = chips
    }

    /// What VoiceOver says it is about, and what tells two runs of lines apart.
    var label: String? { chips.isEmpty ? nil : chips.joined(separator: ", ") }

    var id: String {
        switch kind {
        case .turn(let t): "t:\(t.id)"
        case .entry(let e): "h:\(e.key)"
        }
    }
    var at: Double? {
        switch kind {
        case .turn(let t): t.at
        case .entry(let e): e.at
        }
    }
    /// Yours, on the right.
    var mine: Bool {
        switch kind {
        case .turn(let t): t.mine
        case .entry(let e): e.who == "you"
        }
    }
    /// Who said it, for a bubble's grouping: two lines of one speaker in a row share a tail.
    var speaker: String {
        switch kind {
        case .turn(let t): t.mine ? "you" : "pointe"
        case .entry(let e): e.isTheAgents ? "agent:\(e.session ?? "")" : e.who
        }
    }
}

enum ConversationRows {
    /// All sessions on a Mac that labels its lines: every turn, each with its session's chip. Nil when no line has a
    /// label (an older Mac: today's display) and in One session, where the pin says which session.
    static func labelled(_ turns: [API.Turn], focus: Focus, sessions: [API.Session]) -> [ConversationRow]? {
        guard focus.kind != .one else { return nil }
        let rows = turns.map { ConversationRow(kind: .turn($0), chips: LineLabel.chips($0, focus: focus, sessions: sessions)) }
        return rows.contains { $0.label != nil } ? rows : nil
    }

    /// The phone shows an agent's own words only with Show on phone, as it shows what it reports; the Mac always.
    static func agentWords(isMac: Bool, showOnPhone: Bool?) -> Bool { isMac || showOnPhone == true }

    /// The live turns (already narrowed to the focus) and the history's entries, by time, each turn once: an entry that
    /// is a live turn gives way to it, and a live turn folded under an agent's reply shown here leaves the list. A turn
    /// id is the same turn only at the same time: ids start again when Pointe on the Mac restarts.
    static func make(live: [API.Turn], entries: [API.HistoryEntry], focus: Focus, agentWords: Bool,
                     sessions: [API.Session] = []) -> [ConversationRow] {
        func same(_ id: Int?, _ at: Double?, _ turn: API.Turn) -> Bool {
            id == turn.id && (at == nil || turn.at == nil || abs(at! - turn.at!) < 5)
        }
        let kept = entries.filter { e in
            (agentWords || !e.isTheAgents) && !live.contains { same(e.turn_id, e.at, $0) }
                && (e.several != true || focus.entries.isEmpty || focus.ids.isSuperset(of: e.about ?? []))
        }
        // A folded report is the live turn at its own time, or (without one) a turn up to 10 minutes after the reply.
        let folded = kept.flatMap { e in (e.folded ?? []).map { (id: $0.turn_id, own: $0.at, after: e.at) } }
        let turns = live.filter { t in
            !folded.contains { f in
                guard f.id == t.id, let at = t.at else { return f.id == t.id }
                if let own = f.own { return abs(own - at) < 5 }
                return f.after.map { at >= $0 - 5 && at <= $0 + 600 } ?? true
            }
        }
        let chips = { (t: API.Turn) in LineLabel.chips(t, focus: focus, sessions: sessions) }
        guard !kept.isEmpty else { return turns.map { ConversationRow(kind: .turn($0), chips: chips($0)) } }
        let rows = kept.map { e in ConversationRow(kind: .entry(e), chips: LineLabel.chips(e, focus: focus, sessions: sessions)) }
            + turns.map { ConversationRow(kind: .turn($0), chips: chips($0)) }
        // A live turn with no time is newer than anything with one: it is the one just said.
        return rows.enumerated().sorted { a, b in
            (a.element.at ?? .infinity, a.offset) < (b.element.at ?? .infinity, b.offset)
        }.map(\.element)
    }
}

/// The words of history. The page's HISTORY_COPY is the source.
enum HistoryCopy {
    static let terminal = SessionsManagerCopy.inTerminal
    static let pointeSaid = SessionsManagerCopy.pointeSaid
    static let showAll = SessionsManagerCopy.showAll
    static let earlier = SessionsManagerCopy.earlier
    static let back = SessionsManagerCopy.back
    static let relayed = "Relayed"
    static let sideChat = "Side chat"
    static let you = "You"
    static let pointe = "Pointe"

    static let emptyTitle = "Nothing about these sessions yet"
    static let emptyText = "What you say to them, and what they reply, shows here. All sessions shows the rest."

    static func viewing(_ name: String) -> String { "Viewing \(name)'s history." }

    /// Over an agent's line: its name, and where it was typed for a prompt from its terminal.
    static func speaker(_ e: API.HistoryEntry) -> String {
        let name = e.session ?? ""
        switch e.who {
        case "terminal": return "\(name) · \(terminal)"
        case "agent": return e.via == "relay" ? "\(name) · \(relayed)" : e.via == "side_chat" ? "\(name) · \(sideChat)" : name
        default: return name
        }
    }

    static func folded(_ f: API.Folded) -> String { "\(pointeSaid): \(f.text)" }

    static func accessibility(_ e: API.HistoryEntry) -> String {
        switch e.who {
        case "you": "\(you): \(e.text)"
        case "pointe": "\(pointe): \(e.text)"
        default: "\(speaker(e)): \(e.text)"
        }
    }
}

/// An entry of a session's history in the conversation: yours and Pointe's as their bubbles, the agent's own words on
/// a card under its name, with Pointe's report of it folded under it, and Show all when the Mac cut it.
struct HistoryBubble: View {
    let entry: API.HistoryEntry
    var tail = true
    /// Some sessions: the session it is about, said first by VoiceOver.
    var session: String? = nil
    let showAll: (API.HistoryEntry) async -> Void
    @State private var loading = false

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            if entry.who == "you" { Spacer(minLength: 56) }
            VStack(alignment: .leading, spacing: 5) {
                if entry.isTheAgents {
                    Text(HistoryCopy.speaker(entry)).font(.brand(.caption, .semibold)).foregroundStyle(Brand.muted)
                }
                Links.text(entry.text).readingDirection(of: entry.text).selectableOnMac()
                if entry.cut == true {  // also a named action: the bubble is one element to VoiceOver
                    Button(HistoryCopy.showAll) {
                        loading = true
                        Task { await showAll(entry); loading = false }
                    }
                    .buttonStyle(.plain).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.accent)
                    .disabled(loading)
                    .touchTarget(height: 24)
                    .accessibilityIdentifier("historyShowAll.\(entry.key)")
                }
                ForEach(Array((entry.folded ?? []).enumerated()), id: \.offset) { _, f in
                    Text(HistoryCopy.folded(f)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .font(.brand(.body))
            .lineSpacing(2)
            .multilineTextAlignment(.leading)
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .background(entry.who == "you" ? Brand.raised : Brand.card, in: shape)
            .overlay(shape.stroke(Brand.line))
            .frame(maxWidth: 520, alignment: entry.who == "you" ? .trailing : .leading)
            if entry.who != "you" { Spacer(minLength: 56) }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel((session.map(LineLabel.spoken) ?? "") + HistoryCopy.accessibility(entry)
                            + (entry.folded ?? []).map { ". " + HistoryCopy.folded($0) }.joined())
        .accessibilityIdentifier("historyEntry.\(entry.key)")
        .accessibilityActions {
            if entry.cut == true { Button(HistoryCopy.showAll) { Task { await showAll(entry) } } }
        }
    }

    private var shape: UnevenRoundedRectangle {
        let small: CGFloat = tail ? 3 : 16
        let mine = entry.who == "you"
        return UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: mine ? 16 : small,
                                      bottomTrailingRadius: mine ? small : 16, topTrailingRadius: 16)
    }
}

/// "Viewing billing's history." with Back, over the conversation: the History of a row, without changing the focus.
struct ViewingBar: View {
    let name: String
    let back: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Text(HistoryCopy.viewing(name)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            Button(HistoryCopy.back, action: back).buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                .accessibilityIdentifier("historyBack")
        }
        .padding(.horizontal, 18).padding(.vertical, 8)
        .background(Brand.bg)
        .overlay(alignment: .bottom) { Rectangle().fill(Brand.line).frame(height: 1) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("historyViewing")
    }
}
