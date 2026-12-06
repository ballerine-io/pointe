#if os(macOS)
import AppKit
import LocalAuthentication
import SwiftUI

// The inbox in the Mac menu bar (docs/features/inbox.md): "Needs you", "Working" and "Done since", with Deny and
// Approve on a held request. ⌘↩ approves the first held request and ⌘⌫ denies it, while the menu is open; Esc closes the
// menu, as every Mac menu does, and never answers. Approve asks for Touch ID or the password, as the window's does.
// A request too long to read whole in a menu offers Deny only: Approve is in the window, where all of it shows.

extension MacSession {
    /// The inbox as the menu draws it.
    public var inbox: InboxModel { InboxModel.make(status, forMenu: true, hidden: inboxHidden) }

    /// "Done since 09:40", the time the menu last closed.
    public var inboxDoneTitle: String {
        let at = Date(timeIntervalSince1970: inboxSince)
        let f = DateFormatter()
        f.dateFormat = Calendar.current.isDateInToday(at) ? "HH:mm" : "EEE HH:mm"
        return "\(InboxCopy.doneSince) \(f.string(from: at))"
    }

    public var inboxDoneLines: [String] { inboxDone.map { $0.line() } }
    public var inboxProblemLine: String? { inboxProblem }

    /// What finished since the menu last closed: every few seconds, and at once when the menu opens.
    func inboxTick() async {
        guard !isDemo, Date().timeIntervalSince(inboxFetched) > 5 else { return }
        inboxFetched = Date()
        if let list = try? await call.api.inboxDone(since: inboxSince) { inboxDone = list.done }
        let waiting = Set(InboxModel.make(status).needsYou.map(\.id))
        inboxHidden = inboxHidden.intersection(waiting)  // gone from the status: nothing left to hide
    }

    /// The menu opened: "Done since" is read again now.
    public func inboxOpened() {
        inboxFetched = .distantPast
        Task { await inboxTick() }
    }

    /// The menu closed: what finished before now has been seen.
    public func inboxLooked() {
        inboxSince = Date().timeIntervalSince1970
        InboxLook.store(inboxSince)
        inboxDone = []
        inboxFetched = .distantPast
    }

    /// Deny, or Approve after Touch ID or the password. The answer names the action digest the menu showed; a request
    /// replaced since is refused by the Mac, and the menu says so and reads the status again.
    public func answer(_ item: InboxItem, allow: Bool) async {
        guard item.trust == .held, item.actions.contains(allow ? .approve : .deny) else { return }
        if allow {
            do {
                guard try await LAContext().evaluatePolicy(.deviceOwnerAuthentication,
                                                           localizedReason: "approve what \(item.session) wants to run")
                else { inboxProblem = OwnerCopy.notChecked; return }
            } catch {
                inboxProblem = OwnerCopy.refusal((error as? LAError)?.code)
                return
            }
        }
        if isDemo { inboxHidden.insert(item.id); return }
        do {
            try await call.api.answer(item, allow: allow)
            inboxProblem = nil
            inboxHidden.insert(item.id)
        } catch {
            inboxProblem = InboxAnswer.problem(error)
        }
        await refresh()
    }

    public func approveTop() async { if let top = inbox.topHeld, top.actions.contains(.approve) { await answer(top, allow: true) } }
    public func denyTop() async { if let top = inbox.topHeld { await answer(top, allow: false) } }

    /// Out of view on every screen (POST /voice/attention). A reported item only.
    public func dismiss(_ item: InboxItem) async {
        guard item.trust == .reported, let id = item.attentionId else { return }
        inboxHidden.insert(item.id)
        if isDemo { return }
        try? await call.api.dismissAttention(id)
        await refresh()
    }

    /// Reply or Hear it: the session in focus, and the call. The caller brings the window forward.
    public func talk(about item: InboxItem) async {
        guard item.trust == .reported, !isDemo else { return }
        try? await call.api.switchTo(item.session)
        await connect()
    }
}

/// Where the menu's "last looked" is kept, and how the app hears that the menu bar item's menu opened and closed.
public enum InboxLook {
    static let key = "pointe.inbox.seen"
    /// A first look shows the last twelve hours.
    static let firstLook: Double = 12 * 3600

    static func stored(_ defaults: UserDefaults = .standard) -> Double {
        let t = defaults.double(forKey: key)
        return t > 0 ? t : Date().timeIntervalSince1970 - firstLook
    }

    static func store(_ t: Double, _ defaults: UserDefaults = .standard) { defaults.set(t, forKey: key) }

    /// Calls `opened` and `closed` as the menu bar item's menu opens and closes. SwiftUI's menu bar scene gives no such hook: its
    /// menu is told apart from the app's own menus by `marker`, the title of an item only it has.
    @MainActor public static func watch(marker: String, opened: @escaping @MainActor @Sendable () -> Void,
                                        closed: @escaping @MainActor @Sendable () -> Void) -> [NSObjectProtocol] {
        let ours: (Notification) -> Bool = { note in
            (note.object as? NSMenu)?.items.contains { $0.title == marker } == true
        }
        let center = NotificationCenter.default
        return [
            center.addObserver(forName: NSMenu.didBeginTrackingNotification, object: nil, queue: .main) { note in
                if ours(note) { MainActor.assumeIsolated { opened() } }
            },
            center.addObserver(forName: NSMenu.didEndTrackingNotification, object: nil, queue: .main) { note in
                if ours(note) { MainActor.assumeIsolated { closed() } }
            },
        ]
    }
}

/// The inbox's part of the menu bar item's menu. `open` brings the window forward.
public struct InboxMenu: View {
    private let session: MacSession
    private let open: () -> Void

    public init(session: MacSession, open: @escaping () -> Void) {
        self.session = session
        self.open = open
    }

    public var body: some View {
        let inbox = session.inbox
        let top = inbox.topHeld?.id
        if let problem = session.inboxProblemLine { Text(problem) }
        Section(InboxCopy.needsYou) {
            if inbox.needsYou.isEmpty { Text(InboxCopy.nothingNeeds) }
            ForEach(inbox.needsYou) { item in
                if item.id == top {
                    Text(item.headline)
                    contents(item, first: true)
                } else {
                    Menu(item.headline) { contents(item, first: false) }
                }
            }
        }
        Section(InboxCopy.working) {
            if inbox.working.isEmpty { Text(InboxCopy.nothingWorking) }
            ForEach(inbox.working, id: \.self) { Text("\($0): \(InboxCopy.working)") }
            if !inbox.idle.isEmpty { Text("\(InboxCopy.idle): \(inbox.idle.joined(separator: ", "))") }
            if !inbox.offline.isEmpty { Text("\(InboxCopy.offline): \(inbox.offline.joined(separator: ", "))") }
        }
        Section(session.inboxDoneTitle) {
            let done = session.inboxDoneLines
            if done.isEmpty { Text(InboxCopy.nothingDone) }
            ForEach(done, id: \.self) { Text($0) }
        }
    }

    /// The exact request (or what the agent said), a line under it when there is one, and its answers.
    @ViewBuilder private func contents(_ item: InboxItem, first: Bool) -> some View {
        let lines = Self.shown(item)
        ForEach(Array(lines.enumerated()), id: \.offset) { Text($0.element) }
        if let note = item.note { Text(note) }
        ForEach(item.actions, id: \.self) { action in
            Button(InboxItem.label(action)) { act(item, action) }
                .keyboardShortcut(first ? Self.key(action) : nil)
        }
    }

    /// A held request whole, line by line (an empty line kept as a space, so a menu draws it); one too long for the
    /// menu, and what an agent said, as one cut line.
    static func shown(_ item: InboxItem) -> [String] {
        let whole = item.trust == .held && item.actions.contains(.approve)
        if whole { return item.lines.map { $0.isEmpty ? " " : $0 } }
        let first = item.lines.first ?? ""
        let cut = first.count > InboxModel.menuLineChars || item.lines.count > 1
        return first.isEmpty ? [] : [cut ? String(first.prefix(InboxModel.menuLineChars)) + "…" : first]
    }

    static func key(_ action: InboxItem.Action) -> KeyboardShortcut? {
        switch action {
        case .approve: KeyboardShortcut(.return, modifiers: .command)
        case .deny: KeyboardShortcut(.delete, modifiers: .command)
        default: nil
        }
    }

    private func act(_ item: InboxItem, _ action: InboxItem.Action) {
        switch action {
        case .approve: Task { await session.answer(item, allow: true) }
        case .deny: Task { await session.answer(item, allow: false) }
        case .dismiss: Task { await session.dismiss(item) }
        case .reply, .hearIt:
            open()
            Task { await session.talk(about: item) }
        }
    }
}
#endif
