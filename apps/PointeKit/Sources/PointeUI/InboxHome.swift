import SwiftUI

// The iPhone's home while no call is up (docs/features/inbox.md): the inbox the page and the Mac menu show, from the same
// InboxModel, with the same words (InboxCopy). Needs you, then Working, then what finished in the last 12 hours. A held
// request shows all of what Approve lets run, with Deny and Approve under it: Approve asks for Face ID, names the action
// digest the card showed, and waits a moment after the request appeared or became the first one (InboxArming). A
// reported item never says approve. A call takes the screen back.

/// The phone's own words, beside InboxCopy (which is word for word the page's and inbox.COPY).
enum PhoneInboxCopy {
    static let empty = "Nothing needs you."
    /// Notifications are off until turned on in Settings: the empty inbox promises them only when they are on.
    static func emptyWhere(alertsOn: Bool) -> String {
        alertsOn ? "Pointe will tell you here and by notification." : "Pointe will tell you here. Notifications are off."
    }
    static let turnOnAlerts = "Turn on notifications"
    static let whatRuns = "What runs"

    /// Reply or Hear it could not put the session in focus: the call would have gone to another one.
    static func notSwitched(_ session: String, _ error: Error) -> String {
        guard case API.Failure.status(_, let detail) = error, !detail.isEmpty, !detail.hasPrefix("HTTP ") else { return AlertCopy.unreachable }
        return detail.hasSuffix(".") ? "Not switched to \(session): \(detail)" : "Not switched to \(session): \(detail)."
    }
}

struct InboxHome: View {
    let status: API.Status?
    /// What finished in the last 12 hours; nil when it could not be read, and the section is not drawn.
    let done: [InboxDone]?
    /// The call screen's problem: with no call the inbox is the whole screen, and the conversation under it is not seen.
    let screenProblem: String?
    /// That problem's way out (`problemAction`), drawn under it: the Connect panel that has it is not on screen.
    var problemAction: ProblemAction? = nil
    var act: (ProblemAction) -> Void = { _ in }
    let alertsOn: Bool
    /// Settings, Notifications.
    let openAlerts: () -> Void
    /// The call screen's answers: what is hidden here, whether one is under way, and what the last one came to.
    let desk: AnswerDesk
    /// Deny, or Approve after Face ID: the desk has the outcome.
    let answer: (InboxItem, Bool) async -> Void
    /// Dismiss: nil when the Mac took it out of view, else why not.
    let dismiss: (InboxItem) async -> String?
    /// Reply or Hear it: the session in focus, and the call. Nil when it went, else why not.
    let talk: (InboxItem) async -> String?

    @State private var arming = InboxArming()
    @State private var problem: (text: String, item: String?)?

    /// The home is the inbox only with no call up, nothing wrong with the link, and a status read: a connection problem
    /// or Add a voice comes first, and a call has the screen.
    static func shown(phase: Call.State, trouble: Bool, status: API.Status?) -> Bool {
        phase == .off && !trouble && status != nil && status?.no_voice == nil
    }

    /// The line over the inbox: its own answer's problem first (it is about the card just tapped), else the screen's.
    static func problemLine(own: String?, screen: String?) -> String? {
        [own, screen].compactMap { $0 }.first { !$0.isEmpty }
    }

    /// What finished, before its first read: unread, so no section. Starting at "none finished" flashed "Nothing has
    /// finished since then." before the list arrived.
    static let doneBeforeFirstRead: [InboxDone]? = nil

    /// The way out of the problem shown: Fix the key for a refused key, Open Settings for a microphone the system denied.
    enum ProblemAction: Equatable {
        case fixKey(String)
        case openSettings

        var label: String {
            switch self {
            case .fixKey: ConnectCopy.fixKey
            case .openSettings: "Open Settings"
            }
        }
    }

    /// The action of the line shown: `mac` is the Mac's own problem line, which a refused key's is.
    static func problemAction(shown: String?, mac: String?, keyRefused: API.KeyRefused?) -> ProblemAction? {
        guard let shown else { return nil }
        if shown == ConnectCopy.micDeniedHere { return .openSettings }
        if let keyRefused, shown == mac { return .fixKey(keyRefused.vendor) }
        return nil
    }

    /// Reply and Hear it dial only with no call: Connect is a toggle, and on a call being placed a second tap hung it up.
    static func dials(phase: Call.State) -> Bool { phase == .off }

    /// "Done in the last 12 hours", line by line; nil, and no section, when it could not be read.
    static func finished(_ done: [InboxDone]?, clock: (Double) -> String = InboxModel.clock) -> [String]? {
        guard let done else { return nil }
        return done.isEmpty ? [InboxCopy.nothingDone] : done.map { $0.line(clock) }
    }

    private var inbox: InboxModel { InboxModel.make(status, hidden: desk.hidden) }

    var body: some View {
        ScrollViewReader { scroller in
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Color.clear.frame(height: 0).id("inboxTop")
                if let problem = Self.problemLine(own: problem?.text, screen: screenProblem) {
                    Label(problem, systemImage: "exclamationmark.triangle.fill")
                        .font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("inboxProblem")
                    if let problemAction, self.problem == nil {  // its own answer's line has no such action
                        Button(problemAction.label) { act(problemAction) }
                            .font(.brand(.subheadline, .semibold)).tint(Brand.accent)
                            .accessibilityIdentifier("inboxProblemAction")
                    }
                }
                needsYou
                working
                finished
            }
            .padding(.horizontal, 18).padding(.vertical, 16)
            .frame(maxWidth: 640, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        // From its top, for the same role the conversation under it sets to its bottom (CallView): a plain .top lost to that
        // one, and the inbox opened with Needs you scrolled out of view.
        .defaultScrollAnchor(.top, for: .initialOffset)
        .defaultScrollAnchor(.top, for: .sizeChanges)
        .onAppear { scroller.scrollTo("inboxTop", anchor: .top) }
        .background(Brand.bg)
        .accessibilityIdentifier("inboxHome")
        .sensoryFeedback(.success, trigger: desk.accepted)
        .onChange(of: status, initial: true) { _, _ in
            arming.saw(inbox, now: Date())
            let waiting = InboxModel.make(status).needsYou.map(\.id)
            desk.follow(waiting)  // gone from the status: nothing left to hide
            if let item = problem?.item, !waiting.contains(item) { problem = nil }
        }
        }
    }

    // MARK: the sections

    @ViewBuilder private var needsYou: some View {
        section(InboxCopy.needsYou, id: "inboxNeedsYou") {
            if inbox.needsYou.isEmpty {
                InboxEmpty(alertsOn: alertsOn, openAlerts: openAlerts)
            } else {
                ForEach(inbox.needsYou) { item in card(item) }
            }
        }
    }

    @ViewBuilder private var working: some View {
        section(InboxCopy.working, id: "inboxWorking") {
            if inbox.working.isEmpty { quiet(InboxCopy.nothingWorking) }
            ForEach(inbox.working, id: \.self) { quiet("\($0): \(InboxCopy.working)") }
            // The watches ("tell me when it's done") belong with the work they wait on; the phone says how many, not which.
            if let watching = HandoffsCopy.watchingCount(status) {
                Label(watching, systemImage: "eye").font(.brand(.subheadline)).foregroundStyle(Brand.text)
                    .accessibilityElement(children: .ignore).accessibilityLabel(watching)
                    .accessibilityIdentifier("armedCount")
            }
            if !inbox.idle.isEmpty { quiet("\(InboxCopy.idle): \(inbox.idle.joined(separator: ", "))") }
            if !inbox.offline.isEmpty { quiet("\(InboxCopy.offline): \(inbox.offline.joined(separator: ", "))") }
        }
    }

    @ViewBuilder private var finished: some View {
        if let lines = Self.finished(done) { InboxFinished(lines: lines) }
    }

    private func section<Content: View>(_ title: String, id: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.muted).textCase(.uppercase)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier(id)
            content()
        }
    }

    private func quiet(_ line: String) -> some View {
        Text(line).font(.brand(.subheadline)).foregroundStyle(Brand.text).fixedSize(horizontal: false, vertical: true)
    }

    // MARK: a card

    private func card(_ item: InboxItem) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(item.label).font(.brand(.headline))
                    Text(item.state).font(.brand(.subheadline, .semibold))
                        .foregroundStyle(item.trust == .held ? Brand.accent : Brand.muted)
                }
                if let tool = item.tool { Text("\(InboxCopy.tool): \(tool)").font(.brand(.subheadline)) }
                if !item.detail.isEmpty {
                    // All of it, wrapped: what Approve lets run, or the agent's words. Nothing is cut, and the answers
                    // are under it, so they are reached past every line of it.
                    (item.trust == .held ? Text(item.detail) : Links.text(item.detail))  // what Approve runs stays as written
                        .font(item.trust == .held ? .system(.footnote, design: .monospaced) : .brand(.subheadline))
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(10)
                        .background(Brand.raised, in: RoundedRectangle(cornerRadius: 10))
                        .environment(\.openURL, Links.openAction)
                }
                if let note = item.note {
                    Text(note).font(.brand(.footnote)).foregroundStyle(Brand.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Self.label(item))
            .accessibilityIdentifier("inboxItem.\(item.label)")
            if !item.actions.isEmpty {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { buttons(item) }
                    VStack(alignment: .leading, spacing: 10) { buttons(item) }
                }
                .modifier(HeldTaps(needed: item.trust == .held))
                .disabled(item.trust == .held && desk.checking)
            }
            AnswerLine(outcome: desk.outcome(.init(item)), identifier: "inboxAnswer.\(item.label)")
        }
        .padding(14)
        .background(Brand.bg, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(item.trust == .held ? Brand.lineStrong : Brand.line))
        .accessibilityElement(children: .contain)
    }

    @ViewBuilder private func buttons(_ item: InboxItem) -> some View {
        ForEach(item.actions, id: \.self) { action in
            Button { Task { await act(item, action) } } label: {
                Text(InboxItem.label(action)).font(.brand(.subheadline, .semibold)).frame(minHeight: 44).padding(.horizontal, 16)
            }
            .buttonStyle(.plain)
            .foregroundStyle(action == .approve ? Brand.onOrange : Brand.text)
            .background(action == .approve ? Brand.orange : Brand.raised, in: Capsule())
            .overlay(Capsule().stroke(action == .approve ? Color.clear : Brand.lineStrong))
            .accessibilityLabel(Self.buttonLabel(action, item))
            .accessibilityIdentifier("inbox.\(action.rawValue).\(item.label)")
        }
    }

    private func act(_ item: InboxItem, _ action: InboxItem.Action) async {
        switch action {
        case .approve, .deny:
            arming.saw(inbox, now: Date())  // the list as it is now
            if let wait = arming.refusal(item, now: Date()) { desk.say(.refused(wait), about: .init(item), allow: action == .approve); return }
            problem = nil
            await answer(item, action == .approve)
        case .dismiss:
            if let why = await dismiss(item) { problem = (why, item.id) } else { desk.hide(item.id); problem = nil }
        case .reply, .hearIt:
            if let why = await talk(item) { problem = (why, item.id) }
        }
    }

    // MARK: what VoiceOver reads

    /// A card, read whole: whose it is, its state, the tool, all of what runs (or the agent's words), and its note.
    static func label(_ item: InboxItem) -> String {
        var parts = ["\(item.label), \(item.state)."]
        if let tool = item.tool { parts.append("\(InboxCopy.tool): \(tool).") }
        if item.kind == "failed" {
            parts.append(item.detail)  // Pointe's own words
        } else if !item.detail.isEmpty {
            parts.append("\(item.trust == .held ? PhoneInboxCopy.whatRuns : InboxCopy.itsWords): \(item.detail)")
        }
        if let note = item.note { parts.append(note) }
        return parts.joined(separator: " ")
    }

    /// Approve and Deny name the request, as the Mac menu does; the others say whose item they act on.
    static func buttonLabel(_ action: InboxItem.Action, _ item: InboxItem) -> String {
        action == .approve || action == .deny ? item.button(action) : "\(InboxItem.label(action)), \(item.label)"
    }
}

/// Nothing needs you: where news will come, and the way to turn notifications on when they are off. A view of its own,
/// so the inbox's body stays shallow (ViewStackTests).
private struct InboxEmpty: View {
    let alertsOn: Bool
    let openAlerts: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Image(systemName: "tray").font(.system(size: 28)).foregroundStyle(Brand.dim).accessibilityHidden(true)
            Text(PhoneInboxCopy.empty).font(.brand(.title3, .semibold))
            Text(PhoneInboxCopy.emptyWhere(alertsOn: alertsOn)).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("inboxEmpty")
        if !alertsOn {
            Button(PhoneInboxCopy.turnOnAlerts, action: openAlerts)
                .font(.brand(.subheadline, .semibold)).tint(Brand.accent)
                .accessibilityIdentifier("inboxTurnOnAlerts")
        }
    }
}

/// "Done in the last 12 hours", drawn only when it was read.
private struct InboxFinished: View {
    let lines: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(InboxCopy.doneRecent).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.muted).textCase(.uppercase)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("inboxDone")
            ForEach(Array(lines.enumerated()), id: \.offset) {
                Text($0.element).font(.brand(.subheadline)).foregroundStyle(Brand.text).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
