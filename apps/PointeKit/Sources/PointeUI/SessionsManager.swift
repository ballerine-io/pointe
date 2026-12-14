import SwiftUI
#if os(macOS)
import AppKit
#endif

// The Sessions manager (docs/features/sessions.md): the Sessions sheet grown, not a second list. Every session on the
// voice with its machine, agent, state, last activity, watch, focus and quiet; select several and focus on them or start
// a side chat; a row's menu; the sessions that left the voice. Each field and action shows only when the Mac sends what
// it needs: a Mac without them gets the sheet as before.

extension API {
    /// A session that left the voice (GET /voice/sessions `departed`): Reopen when the Mac gave its key, and Forget.
    struct Departed: Decodable, Equatable, Hashable, Identifiable, Sendable {
        let id: String
        let name: String
        var harness: String? = nil
        var machine: String? = nil
        var left_at: Double? = nil
        var can_reopen: Bool? = nil
        var reopen: String? = nil   // the key POST /voice/add-sessions {reopen} takes

        init(id: String, name: String, harness: String? = nil, machine: String? = nil, left_at: Double? = nil,
             can_reopen: Bool? = nil, reopen: String? = nil) {
            (self.id, self.name, self.harness, self.machine) = (id, name, harness, machine)
            (self.left_at, self.can_reopen, self.reopen) = (left_at, can_reopen, reopen)
        }

        private enum Keys: String, CodingKey { case id, name, harness, machine, left_at, can_reopen, reopen }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            id = try c.decode(String.self, forKey: .id)
            name = try c.decode(String.self, forKey: .name)
            harness = try? c.decode(String.self, forKey: .harness)
            machine = try? c.decode(String.self, forKey: .machine)
            left_at = try? c.decode(Double.self, forKey: .left_at)
            can_reopen = try? c.decode(Bool.self, forKey: .can_reopen)
            reopen = try? c.decode(String.self, forKey: .reopen)
        }

        /// Reopen is offered only with the key it sends back.
        var reopenKey: String? { can_reopen == false ? nil : reopen.flatMap { $0.isEmpty ? nil : $0 } }
    }

    /// The list too slow-moving for the status poll. The sessions on the voice come with the status; this page is read
    /// for the ones that left.
    struct SessionsPage: Decodable, Equatable, Sendable {
        let departed: [Departed]

        private enum Keys: String, CodingKey { case departed }
        private struct Skip: Decodable {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            var out: [Departed] = []
            if var list = try? c.nestedUnkeyedContainer(forKey: .departed) {
                while !list.isAtEnd {
                    if let row = try? list.decode(Departed.self) { out.append(row) } else { _ = try? list.decode(Skip.self) }
                }
            }
            departed = out
        }
    }

    /// 404 from a Mac without the list: no Left the voice, no Forget.
    func sessionsPage() async throws -> SessionsPage {
        try JSONDecoder().decode(SessionsPage.self, from: try await checked(request("voice/sessions")))
    }

    /// Keep quiet, as the spoken "keep docs quiet": its news is held, and a request of its own still comes to you.
    func quiet(_ s: Session, on: Bool) async throws { try await post("voice/quiet", ManagerBody.quiet(s, on: on)) }

    /// Pointe's own notes and names of a session that left; 409 while it is on the voice.
    func forget(_ id: String) async throws { try await post("voice/forget", ManagerBody.forget(id)) }

    #if os(macOS)
    /// Tell me when done, from a row (the Mac's own app: the phone never reads the list of watches).
    func tell(_ s: Session) async throws { try await post("voice/handoffs/tell", ManagerBody.watch(s)) }
    func stopTelling(_ s: Session) async throws { try await post("voice/handoffs/cancel", ManagerBody.watch(s)) }
    #endif
}

/// What the manager's actions send.
enum ManagerBody {
    static func quiet(_ s: API.Session, on: Bool) -> [String: Any] { ["session": s.ref, "on": on] }
    static func forget(_ id: String) -> [String: Any] { ["id": id] }
    static func watch(_ s: API.Session) -> [String: Any] { ["session": s.ref] }
}

/// What the manager asks of the call: each answers nil when the Mac took it, else the words to show.
struct ManagerActions {
    let focus: (String, [API.Session]) async -> String?
    let quiet: (API.Session, Bool) async -> String?
    /// Tell me when done and Stop watching; nil on the phone.
    var watch: ((API.Session, Bool) async -> String?)? = nil
    /// The sessions that left; nil when the Mac has no list.
    let departed: () async -> [API.Departed]?
    let reopen: (API.Departed) async -> String?
    let forget: (API.Departed) async -> String?
    /// The conversation narrowed to this session, without changing the focus.
    let history: (API.Session) -> Void
    let rename: (String, String) -> Void
    /// The selection's Side chat…, with exactly two: the topic, then the Mac's read-back (SideChatView.swift).
    var sideChat: SideChatActions? = nil
}

/// One row as the manager shows it. Pure: what each field says, and what VoiceOver reads.
struct ManagerRow: Equatable {
    let name: String
    /// The session's short label from its work, under its name; nil from a Mac without labels.
    let label: String?
    let agent: String
    let state: String
    /// It waits for you: its state is orange in any focus.
    let waits: Bool
    let last: String?
    let watch: String?
    let notes: [String]
    let inFocus: Bool
    /// Its focus is chosen (One or Some sessions): the dot then marks the rows in it, and the others are dim.
    let narrowed: Bool
    let why: String?

    init(_ s: API.Session, focus: Focus, isMac: Bool, now: Double = Date().timeIntervalSince1970,
         twelveHour: Bool = ClockStyle.twelveHour()) {
        name = s.name
        label = s.label.flatMap { $0.isEmpty || $0 == s.name ? nil : $0 }  // a name given is its label too: said once
        agent = s.agent
        state = sessionState(s)
        waits = !s.isOffline && (s.waiting || s.needs != nil)
        last = s.last_active_at.map { SessionsManagerCopy.ago($0, now: Date(timeIntervalSince1970: now), twelveHour: twelveHour) }
        #if os(macOS)  // the list of watches never crosses the phone's connection: the phone says how many, never which
        watch = isMac && s.watching == true ? SessionsManagerCopy.watching : nil
        #else
        watch = nil
        #endif
        notes = (s.quiet == true ? [SessionsManagerCopy.quiet] : []) + (s.on_hold == true ? [SessionsManagerCopy.onHold] : [])
        inFocus = focus.has(s)
        narrowed = focus.kind != .all
        why = s.needs
    }

    /// "billing, Claude, approve, now, Watching, in focus".
    var spoken: String {
        ([name] + [label].compactMap { $0 } + [agent, state] + [last, watch].compactMap { $0 } + notes
            + (narrowed && inFocus ? [FocusCopy.inFocus] : []))
            .joined(separator: ", ")
    }

    /// Under the name on a narrow row: "Claude · now · kept quiet".
    var detail: String { ([agent] + [last, watch].compactMap { $0 } + notes).joined(separator: " · ") }
}

/// A row's menu: what this Mac and this device can do with the session.
enum ManagerMenu: Equatable {
    case focus(add: Bool), history(String?), rename, quiet(on: Bool), watch(on: Bool), share, disconnect

    /// `quiet(on:)` and `watch(on:)` carry what the item sets: Keep quiet is `quiet(on: true)`.
    static func items(_ s: API.Session, focus: Focus, isMac: Bool, people: Bool, renames: Bool) -> [ManagerMenu] {
        var out: [ManagerMenu] = []
        if let item = focus.menuItem(s) { out.append(.focus(add: item == FocusCopy.add)) }
        if focus.sets { out.append(.history(s.uid)) }
        if renames { out.append(.rename) }
        if let quiet = s.quiet { out.append(.quiet(on: !quiet)) }
        if isMac, let watching = s.watching { out.append(.watch(on: !watching)) }
        if people { out.append(.share) }
        out.append(.disconnect)
        return out
    }

    static func title(_ item: ManagerMenu) -> String {
        switch item {
        case .focus(let add): add ? FocusCopy.add : FocusCopy.drop
        case .history: SessionsManagerCopy.history
        case .rename: SessionsManagerCopy.rename
        case .quiet(let on): on ? SessionsManagerCopy.keepQuiet : SessionsManagerCopy.stopQuiet
        case .watch(let on): on ? SessionsManagerCopy.tell : SessionsManagerCopy.stopWatching
        case .share: ""
        case .disconnect: SessionsManagerCopy.disconnect
        }
    }

    static func symbol(_ item: ManagerMenu) -> String {
        switch item {
        case .focus(let add): add ? "plus.circle" : "minus.circle"
        case .history: "clock.arrow.circlepath"
        case .rename: "pencil"
        case .quiet(let on): on ? "speaker.slash" : "speaker.wave.2"
        case .watch(let on): on ? "eye" : "eye.slash"
        case .share: "person.2"
        case .disconnect: "xmark.circle"
        }
    }
}

/// The selection's bar: how many, Focus on N (never a dead button: over six it says why), Side chat… with two.
struct SelectBar: Equatable {
    let count: Int

    var label: String { count == 0 ? SessionsManagerCopy.pickSome : "\(count) selected" }
    var focus: String { "Focus on \(count)" }
    var canFocus: Bool { (1...Focus.most).contains(count) }
    var why: String? { count > Focus.most ? SessionsManagerCopy.tooMany(count - Focus.most) : nil }
    var canSideChat: Bool { count == 2 }
    var disconnect: String { "\(SessionsManagerCopy.disconnect) \(count)" }
}

/// The manager's words. The page's MANAGER_COPY is the source; "tap" is "click" on the Mac.
enum SessionsManagerCopy {
    static let title = "Sessions"
    static let manage = "Manage"
    static let select = "Select"
    static let cancel = "Cancel"
    static let close = "Close"
    static let all = "All sessions"
    static let one = "One session"
    static let some = "Some sessions"
    static let approve = "approve"
    static let needsYou = "needs you"
    static let working = "working"
    static let idle = "idle"
    static let offline = "offline"
    static let watching = "Watching"
    static let quiet = "kept quiet"
    static let onHold = "on hold"
    static let inFocus = "in focus"
    static let thisMac = "this Mac"
    static let leftVoice = "Left the voice"
    static let now = "now"
    static let reopen = "Reopen"
    static let forget = "Forget"
    static let yesForget = "Yes, forget"
    static let disconnect = "Disconnect"
    static let yesDisconnect = "Yes, disconnect"
    static let addFocus = "Add to focus"
    static let dropFocus = "Drop from focus"
    static let history = "History"
    static let rename = "Rename"
    static let keepQuiet = "Keep quiet"
    static let stopQuiet = "Stop keeping quiet"
    static let tell = "Tell me when done"
    static let stopWatching = "Stop watching"
    static let sideChat = "Side chat…"
    static let emptyTitle = "No sessions on the voice yet"
    static let emptyLine = "Start one here, or add a session you already run."
    static let pickSome = "Tick the sessions to focus on."
    static let back = "Back"
    static let earlier = "Earlier messages"
    static let loading = "Loading…"
    static let showAll = "Show all"
    static let inTerminal = "In its terminal"
    static let pointeSaid = "Pointe said"
    static let notReached = "The Mac did not answer, so nothing changed. Try again."

    /// "3 need you · Watching 1"; nil with neither.
    static func counts(need: Int, watching: Int) -> String? {
        let parts = (need > 0 ? ["\(need) \(need == 1 ? "needs" : "need") you"] : []) + (watching > 0 ? ["\(Self.watching) \(watching)"] : [])
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// "now", "4 min ago", "14:02" earlier today, "yesterday 18:20", "Mon 14:02".
    static func ago(_ t: Double, now: Date = Date(), twelveHour: Bool = ClockStyle.twelveHour()) -> String {
        let secs = now.timeIntervalSince1970 - t
        if secs < 60 { return Self.now }
        if secs < 3600 { return "\(Int(secs / 60)) min ago" }
        let at = Date(timeIntervalSince1970: t), cal = Calendar.current
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = ClockStyle.time(twelveHour)
        if cal.isDate(at, inSameDayAs: now) { return f.string(from: at) }
        if let yesterday = cal.date(byAdding: .day, value: -1, to: now), cal.isDate(at, inSameDayAs: yesterday) {
            return "yesterday \(f.string(from: at))"
        }
        f.dateFormat = "EEE " + ClockStyle.time(twelveHour)
        return f.string(from: at)
    }

    /// "left 14:02", "left yesterday 18:20", "left Mon 14:02": when, as a time, never "ago".
    static func left(_ t: Double?, now: Date = Date(), twelveHour: Bool = ClockStyle.twelveHour()) -> String {
        guard let t else { return "left" }
        let at = Date(timeIntervalSince1970: t), cal = Calendar.current
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = ClockStyle.time(twelveHour)
        if cal.isDate(at, inSameDayAs: now) { return "left \(f.string(from: at))" }
        if let yesterday = cal.date(byAdding: .day, value: -1, to: now), cal.isDate(at, inSameDayAs: yesterday) {
            return "left yesterday \(f.string(from: at))"
        }
        f.dateFormat = "EEE " + ClockStyle.time(twelveHour)
        return "left \(f.string(from: at))"
    }

    static func forgetAsk(_ name: String) -> String {
        "Forget \(name)? Pointe drops the name it kept and its notes. The session's own record stays."
    }

    /// Over six ticked: "A focus holds 6: untick 1."
    static func tooMany(_ over: Int) -> String { "A focus holds \(Focus.most): untick \(over)." }

    static func disconnectAsk(_ names: [String]) -> String {
        names.count == 1 ? "Disconnect \(names[0]) from the voice? It keeps running in its terminal."
            : "Disconnect \(FocusCopy.list(names)) from the voice? They keep running in their terminals."
    }
}

// MARK: views

/// A row of the manager: the focus dot, the name whole up to two lines, the agent, the state word, the last activity,
/// the watch and the notes. Wide it is one line of columns (the Mac's sheet); narrow, the state beside the name and the
/// rest under it (the phone).
struct ManagerRowView: View {
    let session: API.Session
    let row: ManagerRow
    /// The name as this list shows it (a remote session's machine suffix dropped), and whose it is when not yours.
    var shown: String? = nil
    var owner: String? = nil
    let selecting: Bool
    let selected: Bool
    let menu: [ManagerMenu]
    let tap: () -> Void
    let act: (ManagerMenu) -> Void
    var share: (makePrivate: Bool, title: String)? = nil
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        HStack(spacing: 8) {
            Button(action: tap) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if selecting {
                        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(selected ? Brand.accent : Brand.dim).font(.brand(.body))
                            .accessibilityHidden(true)
                    }
                    if typeSize.isAccessibilitySize { narrow } else {
                        ViewThatFits(in: .horizontal) { wide; narrow }
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .hoverLift()
            // The row is one element to VoiceOver, with the menu as its actions; the chevron and ⋯ stay their own.
            .accessibilityElement(children: .combine)
            .accessibilityLabel(([row.spoken] + (owner.map { [$0] } ?? [])).joined(separator: ", "))
            .accessibilityValue(selecting ? (selected ? "selected" : "not selected") : session.isPrivate ? PeopleCopy.privateMark : "")
            .accessibilityAddTraits(selecting && selected ? .isSelected : [])
            .accessibilityHint(selecting ? "" : "Focus on this session")
            .accessibilityActions { if !selecting { menuItems } }
            .accessibilityIdentifier("session.\(row.name)")
            #if os(macOS)
            if !selecting { menuButton }
            #else
            if !selecting, let history = menu.first(where: { if case .history = $0 { true } else { false } }) {
                Button { act(history) } label: {
                    Image(systemName: "chevron.right").font(.brand(.footnote, .semibold)).foregroundStyle(Brand.dim)
                        .touchTarget(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(SessionsManagerCopy.history): \(row.name)")
                .accessibilityIdentifier("managerHistory.\(row.name)")
            }
            #endif
        }
        .padding(.vertical, 4)
        .contextMenu { if !selecting { menuItems } }
    }

    @ViewBuilder private var menuItems: some View {
        ForEach(Array(menu.enumerated()), id: \.offset) { _, item in
            if item == .share, let share {
                Button(share.title, systemImage: share.makePrivate ? "lock" : "person.2") { act(item) }
            } else if item != .share {
                Button(ManagerMenu.title(item), systemImage: ManagerMenu.symbol(item), role: item == .disconnect ? .destructive : nil) { act(item) }
            }
        }
    }

    #if os(macOS)
    private var menuButton: some View {
        Menu { menuItems } label: {
            Image(systemName: "ellipsis").font(.brand(.footnote, .semibold)).foregroundStyle(Brand.muted)
                .frame(width: 24, height: 24)
        }
        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
        .help("More for \(row.name)")
        .accessibilityLabel("More for \(row.name)")
        .accessibilityIdentifier("managerMenu.\(row.name)")
    }
    #endif

    /// The 6-point dot: on the rows in focus while a focus is chosen, and orange on a row that waits for you in any focus.
    private var dot: some View {
        Circle().fill(row.waits ? Brand.orange : row.narrowed && row.inFocus ? Brand.text : Color.clear).frame(width: 6, height: 6)
            .accessibilityHidden(true)
    }

    private var ink: Color { row.inFocus || !row.narrowed ? Brand.text : Brand.dim }

    private var stateWord: some View {
        Text(row.state).font(.brand(.footnote, row.waits ? .semibold : .regular))
            .foregroundStyle(row.waits ? Brand.accent : Brand.muted).lineLimit(1).fixedSize()
    }

    private var nameText: some View {
        HStack(spacing: 6) {
            Text(shown ?? row.name).font(.brand(.body)).foregroundStyle(ink)
                .lineLimit(typeSize.isAccessibilitySize ? 4 : 2)  // whole up to two lines before any cut: never upper-cased
                .truncationMode(.middle)
                .fixedSize(horizontal: false, vertical: true)
                .help(row.name)
            if session.isPrivate {
                Image(systemName: "lock.fill").font(.brand(.caption)).foregroundStyle(Brand.muted).accessibilityHidden(true)
            }
            if let owner {
                Text(owner).font(.brand(.caption2, .semibold)).foregroundStyle(Brand.muted).fixedSize()
            }
        }
    }

    /// The session's label, under its name: what it is working on.
    @ViewBuilder private var labelLine: some View {
        if let label = row.label {
            Text(label).font(.brand(.footnote)).foregroundStyle(row.inFocus || !row.narrowed ? Brand.muted : Brand.dim)
                .lineLimit(2).fixedSize(horizontal: false, vertical: true)
        }
    }

    private var wide: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                dot.alignmentGuide(.firstTextBaseline) { $0[.bottom] }
                VStack(alignment: .leading, spacing: 1) { nameText; labelLine }.frame(minWidth: 120, maxWidth: .infinity, alignment: .leading)
                Text(row.agent).font(.brand(.footnote)).foregroundStyle(Brand.muted).lineLimit(1).frame(width: 74, alignment: .leading)
                stateWord.frame(width: 76, alignment: .leading)
                Text(row.last ?? "").font(.brand(.footnote)).foregroundStyle(Brand.muted).lineLimit(1).frame(width: 112, alignment: .leading)
                Text(row.watch ?? "").font(.brand(.footnote)).foregroundStyle(Brand.muted).lineLimit(1).frame(width: 70, alignment: .leading)
                Text(row.notes.joined(separator: ", ")).font(.brand(.footnote)).foregroundStyle(Brand.muted).lineLimit(1)
                    .frame(width: 84, alignment: .leading)
            }
            if let why = row.why { whyLine(why) }
        }
        .frame(minWidth: 560)
    }

    private var narrow: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                dot.alignmentGuide(.firstTextBaseline) { $0[.bottom] }
                nameText
                Spacer(minLength: 8)
                stateWord
            }
            labelLine.padding(.leading, 14)
            Text(row.detail).font(.brand(.footnote)).foregroundStyle(Brand.muted).padding(.leading, 14)
                .fixedSize(horizontal: false, vertical: true)
            if let why = row.why { whyLine(why) }
        }
    }

    private func whyLine(_ why: String) -> some View {
        Text(why).readingDirection(of: why).font(.brand(.footnote)).foregroundStyle(Brand.muted).padding(.leading, 14)
            .lineLimit(2).fixedSize(horizontal: false, vertical: true)
    }
}

/// A session that left the voice: its name and when, Reopen when its Mac can, and Forget (asked first).
struct DepartedRowView: View {
    let row: API.DepartedLine
    let reopen: () -> Void
    let forget: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(row.departed.name).font(.brand(.body)).foregroundStyle(Brand.dim).lineLimit(2)
                Text(row.line).font(.brand(.footnote)).foregroundStyle(Brand.muted)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            if row.departed.reopenKey != nil {
                Button(SessionsManagerCopy.reopen, action: reopen).buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                    .accessibilityLabel("\(SessionsManagerCopy.reopen) \(row.departed.name)")
                    .accessibilityIdentifier("managerReopen.\(row.departed.name)")
            }
            #if os(macOS)
            Button(SessionsManagerCopy.forget, role: .destructive, action: forget).buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                .accessibilityLabel("\(SessionsManagerCopy.forget) \(row.departed.name)")
                .accessibilityIdentifier("managerForget.\(row.departed.name)")
            #endif
        }
        .contextMenu { Button(SessionsManagerCopy.forget, systemImage: "trash", role: .destructive, action: forget) }
        .swipeActions(edge: .trailing) { Button(SessionsManagerCopy.forget, systemImage: "trash", role: .destructive, action: forget) }
        .accessibilityAction(named: SessionsManagerCopy.forget, forget)
        // A container of its own: an identifier on a plain stack is given to each child, and Reopen lost its own.
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("managerDeparted.\(row.departed.name)")
    }
}

extension API {
    /// A departed row with its line, made once per draw.
    struct DepartedLine: Identifiable {
        let departed: Departed
        let line: String
        var id: String { departed.id }

        init(_ departed: Departed, now: Date = Date()) {
            self.departed = departed
            let agent = Harness.name(departed.harness)
            line = [agent, SessionsManagerCopy.left(departed.left_at, now: now)].joined(separator: " · ")
        }
    }
}

/// The selection's bar at the foot: how many, Focus on N, Side chat… with exactly two, Disconnect N.
struct SelectBarView: View {
    let bar: SelectBar
    let sideChat: Bool
    let focus: () -> Void
    let chat: () -> Void
    let disconnect: () -> Void
    var problem: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(bar.label).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.muted)
                .accessibilityIdentifier("selectCount")
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { buttons }
                VStack(alignment: .leading, spacing: 8) { buttons }
            }
            if let why = bar.why ?? problem {
                Text(why).font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("selectWhy")
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Brand.surface)
        .overlay(alignment: .top) { Rectangle().fill(Brand.line).frame(height: 1) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("selectBar")
    }

    @ViewBuilder private var buttons: some View {
        Button(bar.focus, action: focus).buttonStyle(.brandPrimary).controlSize(.small).fixedSize()
            .disabled(!bar.canFocus)
            .accessibilityIdentifier("selectFocus")
        if sideChat && bar.canSideChat {
            Button(SessionsManagerCopy.sideChat, action: chat).buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                .accessibilityIdentifier("selectSideChat")
        }
        if bar.count > 0 {
            Button(bar.disconnect, role: .destructive, action: disconnect).buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                .accessibilityIdentifier("selectDisconnect")
        }
    }
}
