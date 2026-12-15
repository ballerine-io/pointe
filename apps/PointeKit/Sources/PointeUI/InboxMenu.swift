#if os(macOS)
import AppKit
import SwiftUI

// The inbox in the Mac menu bar (docs/features/inbox.md): "Since you were last here", "Needs you", "Working" and
// "Done since", with Deny and Approve on a held request. ⌘Y approves the first held request and ⌘D denies it, while the
// menu is open: the Call menu's own Approve and Deny keys (⌘↩ is Connect and Hang up there). Esc closes the menu, as every Mac menu does, and never
// answers. An answer the Mac refused opens the window on the request: the menu that would say why has closed. Approve asks for Touch ID or the password, as the window's does.
// A request too long to read whole in a menu offers Deny only: Approve is in the window, where all of it shows.

/// Why the last answer from the menu did not land, and the item it was for: it goes when the menu closes or the item
/// leaves the inbox.
public struct InboxProblem: Equatable, Sendable {
    let text: String
    let item: String?
    /// The person cancelled: the menu says it when it opens again, and no window comes forward.
    var quiet = false
}

extension MacSession {
    /// The inbox as the menu draws it.
    public var inbox: InboxModel { InboxModel.make(status, forMenu: true, hidden: inboxDesk.hidden) }

    /// "Done since 09:40" (with a 12-hour clock "9:40 AM"), the time the menu last closed; a first look, "Done in the
    /// last 12 hours".
    public var inboxDoneTitle: String {
        inboxFirstLook ? InboxCopy.doneRecent : Self.doneTitle(since: inboxSince)
    }

    nonisolated static func doneTitle(since t: Double, now: Date = Date(), twelveHour: Bool = ClockStyle.twelveHour()) -> String {
        let at = Date(timeIntervalSince1970: t)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = (Calendar.current.isDate(at, inSameDayAs: now) ? "" : "EEE ") + ClockStyle.time(twelveHour)
        return "\(InboxCopy.doneSince) \(f.string(from: at))"
    }

    public var inboxDoneLines: [String] { inboxDone.map { $0.line() } }

    /// "In Focus: billing, shop" under Working while a focus is chosen (Focus.swift); nil in All sessions.
    public var focusLine: String? {
        let focus = Focus(status)
        return focus.sets && focus.kind != .all ? FocusCopy.menuLine(focus.names) : nil
    }
    public var inboxProblemLine: String? { inboxProblem?.text }

    /// Each status check: what is new is armed, an answered item that left is no longer hidden, a refusal for an item
    /// that left is dropped. "Done since" and the armed watches are read only while the menu is open, every few seconds.
    func inboxTick() async {
        let now = InboxModel.make(status, forMenu: true)
        inboxArming.saw(InboxModel.make(status, forMenu: true, hidden: inboxDesk.hidden), now: Date())
        let waiting = now.needsYou.map(\.id)
        inboxDesk.follow(waiting)  // gone from the status: nothing left to hide
        if let item = inboxProblem?.item, !waiting.contains(item) { inboxProblem = nil }
        guard inboxOpen, !isDemo, Date().timeIntervalSince(inboxFetched) > 5 else { return }
        inboxFetched = Date()
        if let list = try? await call.api.inboxDone(since: inboxSince) { inboxDone = list.rows }
        if let read = since.due(demo: isDemo, paired: remote != nil) {
            let answer: Result<API.Since, Error>
            do { answer = .success(try await call.api.since()) } catch { answer = .failure(error) }
            since.landed(answer, read: read)
        }
        await handoffsTick()
    }

    /// The menu opened: "Done since" is read now, and while it stays open.
    public func inboxOpened() {
        inboxOpen = true
        since.opened()
        inboxFetched = .distantPast
        Task { await inboxTick() }
    }

    /// The menu closed: what finished before now has been seen, and a refusal it said is done with.
    public func inboxLooked() {
        inboxOpen = false
        inboxSince = Date().timeIntervalSince1970
        inboxFirstLook = false
        InboxLook.store(inboxSince)
        inboxDone = []
        since.closed()
        inboxProblem = nil
        inboxFetched = .distantPast
    }

    /// Deny, or Approve after Touch ID or the password. Both wait a moment after the request appeared, moved or
    /// became the first one, and after the check it must still be the request the menu showed. The answer names the action
    /// digest the menu showed; a request replaced since is refused by the Mac, and the menu says so.
    public func answer(_ item: InboxItem, allow: Bool) async {
        guard item.trust == .held, item.actions.contains(allow ? .approve : .deny) else { return }
        guard !inboxDesk.checking else { return }
        inboxArming.saw(inbox, now: Date())  // the list as it is now: one that has just moved waits
        if let wait = inboxArming.refusal(item, now: Date()) {
            inboxProblem = InboxProblem(text: wait, item: item.id)
            inboxDesk.say(.refused(wait), about: .init(item), allow: allow)
            return
        }
        inboxProblem = nil  // the last answer's, after the arming: a line that goes moves the list
        let first = item.lines.first.map { $0.count > 60 ? String($0.prefix(60)) + "…" : $0 } ?? ""
        await inboxDesk.answer(.init(item), allow: allow, reason: "approve what \(item.session) wants to run: \(first)",
                               asked: { InboxAnswer.stillShown(item, in: inbox) },
                               send: { if !isDemo { try await call.api.answer(item, allow: allow) } },
                               landed: { outcome in
            inboxProblem = outcome.line.map { InboxProblem(text: $0, item: outcome == .changed ? nil : item.id, quiet: outcome.quiet) }
            guard !isDemo else { return }
            await refresh()
            if outcome == .unconfirmed, !InboxModel.make(status, forMenu: true).needsYou.contains(where: { $0.id == item.id }) { inboxProblem = nil }
        })
    }

    public func approveTop() async { if let top = inbox.keyed, top.actions.contains(.approve) { await answer(top, allow: true) } }
    public func denyTop() async { if let top = inbox.keyed { await answer(top, allow: false) } }

    /// Out of view on every screen (POST /voice/attention), once the Mac took it. A reported item only.
    public func dismiss(_ item: InboxItem) async {
        guard item.trust == .reported, let id = item.attentionId else { return }
        if isDemo { inboxDesk.hide(item.id); return }
        do {
            try await call.api.dismissAttention(id)
            inboxDesk.hide(item.id)
            inboxProblem = nil
        } catch {
            inboxProblem = InboxProblem(text: InboxAnswer.notDismissed(error), item: item.id)
        }
        await refresh()
    }

    /// Reply or Hear it: the session in focus, and the call. The caller brings the window forward. A switch the Mac did
    /// not make is said, and nothing is dialled: the call would go to the session that was in focus before. Returns that
    /// line, nil when the call was placed.
    @discardableResult
    public func talk(about item: InboxItem) async -> String? {
        guard item.trust == .reported, !isDemo else { return nil }
        let api = call.api
        let said = await InboxMenu.talk(session: item.session, switchTo: { try await api.switchTo($0) }, dial: { await self.connect() })
        if let said { inboxProblem = InboxProblem(text: said, item: item.id) }
        return said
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
    static func isFirst(_ defaults: UserDefaults = .standard) -> Bool { defaults.double(forKey: key) <= 0 }

    /// Calls `opened` and `closed` as the menu bar item's menu opens and closes. SwiftUI's menu bar scene gives no such
    /// hook, and its menu items take no identifier from SwiftUI: the menu is told apart by `marker`, the title of an item
    /// only it has (one constant, MenuContent.bubble), and by being no part of the app's main menu.
    @MainActor public static func watch(marker: String, opened: @escaping @MainActor @Sendable () -> Void,
                                        closed: @escaping @MainActor @Sendable () -> Void) -> [NSObjectProtocol] {
        let ours: (Notification) -> Bool = { note in
            guard let menu = note.object as? NSMenu, menu.supermenu == nil, menu !== NSApp.mainMenu else { return false }
            return menu.items.contains { $0.title == marker }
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

/// The inbox's part of the menu bar item's menu. `open` brings the window forward. `answers`: Deny and Approve are
/// offered; during a call the window's card owns the answer, and the menu lists what waits without them.
public struct InboxMenu: View {
    private let session: MacSession
    private let answers: Bool
    private let open: (String?) -> Void

    /// `open`: the window forward, with the reason the menu could not say once it closed (nil: just open it).
    public init(session: MacSession, answers: Bool = true, open: @escaping (String?) -> Void) {
        self.session = session
        self.answers = answers
        self.open = open
    }

    public var body: some View {
        let inbox = session.inbox
        let top = inbox.topHeld?.id
        let keyed = inbox.keyed?.id
        if let problem = session.inboxProblemLine { Text(problem) }
        // The page's Since you were last here, as text: its Done and Not mine stay on the page.
        let since = session.since
        if !since.rows.isEmpty {
            Section(since.title) {
                ForEach(Array(since.rows.enumerated()), id: \.offset) { Text($0.element) }
            }
        }
        Section(InboxCopy.needsYou) {
            if inbox.needsYou.isEmpty { Text(InboxCopy.nothingNeeds) }
            ForEach(inbox.needsYou) { item in
                if item.id == top && answers {
                    Button(item.headline) { open(nil) }
                    contents(item, keys: item.id == keyed)
                } else {
                    Menu(item.headline) { contents(item, keys: false) }
                }
            }
        }
        Section(InboxCopy.working) {
            if inbox.working.isEmpty { Text(InboxCopy.nothingWorking) }
            ForEach(inbox.working, id: \.self) { Text("\($0): \(InboxCopy.working)") }
            // The watches ("tell me when it's done", Handoffs.swift) sit with the work they wait on, as on the iPhone's
            // home: how many, and in it each with Stop watching. What a watch told comes in as an item above.
            let armed = session.armedWatches
            if let watching = HandoffsCopy.watchingCount(armed.count) {
                Menu(watching) {
                    ForEach(armed) { watch in
                        Menu(HandoffsCopy.watching(watch)) {
                            Button(HandoffsCopy.stop) { Task { await session.stopWatching(watch) } }
                        }
                    }
                }
            }
            if let focus = session.focusLine { Text(focus) }
            if !inbox.idle.isEmpty { Text("\(InboxCopy.idle): \(inbox.idle.joined(separator: ", "))") }
            if !inbox.offline.isEmpty { Text("\(InboxCopy.offline): \(inbox.offline.joined(separator: ", "))") }
        }
        Section(session.inboxDoneTitle) {
            let done = session.inboxDoneLines
            if done.isEmpty { Text(InboxCopy.nothingDone) }
            ForEach(done, id: \.self) { Text($0) }
        }
    }

    /// The item's lines (InboxModel.menuLines: the agent's quoted), a line of Pointe's under them when there is one, and
    /// the answers, each named for its request. A held request's lines are items that open Pointe on it: a menu greys a
    /// disabled item, and what Approve runs must read at full contrast. Other lines are disabled.
    @ViewBuilder private func contents(_ item: InboxItem, keys: Bool) -> some View {
        ForEach(Array(InboxModel.menuLines(item).enumerated()), id: \.offset) { line in
            if item.trust == .held { Button(line.element) { open(nil) } } else { Text(line.element) }
        }
        if let note = item.note { Text(note) }
        ForEach(item.actions.filter { answers || ($0 != .approve && $0 != .deny) }, id: \.self) { action in
            Button(item.button(action)) { act(item, action) }
                .keyboardShortcut(keys ? Self.key(action) : nil)
                .disabled(item.trust == .held && session.inboxDesk.checking)
        }
        if !answers && item.trust == .held { Button(InboxCopy.openToAnswer) { open(nil) } }
    }

    /// Reply or Hear it: the session in focus (an agent's question has none), then the call. A switch the Mac did not make
    /// dials nothing and returns why.
    static func talk(session: String, switchTo: (String) async throws -> Void, dial: () async -> Void) async -> String? {
        if !session.isEmpty {
            do { try await switchTo(session) } catch {
                let detail: String? = if case API.Failure.status(_, let said) = error, !said.isEmpty { said } else { nil }
                return notSwitched(session, detail)
            }
        }
        await dial()
        return nil
    }

    /// Reply or Hear it, when the Mac did not put the session in focus.
    static func notSwitched(_ session: String, _ detail: String? = nil) -> String {
        let why = detail.map { $0.hasSuffix(".") ? String($0.dropLast()) : $0 } ?? "Pointe on the Mac did not answer"
        return "Not switched to \(session): \(why). Nothing was dialled."
    }

    static func key(_ action: InboxItem.Action) -> KeyboardShortcut? {
        switch action {
        case .approve: KeyboardShortcut("y", modifiers: .command)
        case .deny: KeyboardShortcut("d", modifiers: .command)
        default: nil
        }
    }

    private func act(_ item: InboxItem, _ action: InboxItem.Action) {
        switch action {
        case .approve, .deny:
            Task {
                await session.answer(item, allow: action == .approve)
                if let problem = session.inboxProblem, !problem.quiet { open(problem.text) }  // the menu that would say it has closed
            }
        case .dismiss: Task { await session.dismiss(item) }
        case .reply, .hearIt:
            open(nil)
            Task { if let why = await session.talk(about: item) { open(why) } }
        }
    }
}
#endif
