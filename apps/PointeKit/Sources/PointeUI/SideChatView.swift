import SwiftUI

// The side chat on the iPhone and the Mac (the rules and the words are SideChat.swift's; the Mac's status decides what
// shows): a strip while it runs, a panel with each message as it lands, and the read-back's card with No and Start.

/// What the side chat's screens ask of the call: Face ID as for Approve, and the Mac's side chat routes.
struct SideChatActions {
    let ownerCheck: (String) async -> Bool
    /// The running chat, a read-back that waits, and the last seven; nil from a Mac without side chats.
    let page: () async throws -> API.SideChatPage?
    /// One chat with its messages after a number; nil when the Mac has no such chat.
    let chat: (_ id: String, _ since: Int) async throws -> API.SideChat?
    /// Two sessions and a topic: the Mac reads it back, and starts nothing.
    let start: (_ sessions: [String], _ topic: String) async throws -> Void
    /// stop, pause, continue, erase, confirm or cancel, with the chat's or the read-back's id.
    let act: (_ action: String, _ id: String) async throws -> Void
    /// "Tell them…": the typed words, the person's own.
    let steer: (_ id: String, _ text: String) async throws -> Void

    /// The Mac's routes.
    static func live(_ api: API, ownerCheck: @escaping (String) async -> Bool) -> SideChatActions {
        SideChatActions(ownerCheck: ownerCheck, page: { try await api.sideChat() }, chat: { try await api.sideChat(id: $0, since: $1) },
                        start: { try await api.startSideChat(sessions: $0, topic: $1) }, act: { try await api.sideChatAction($0, id: $1) },
                        steer: { try await api.steer(id: $0, text: $1) })
    }

    /// The demo's: its own chats, and nothing sent anywhere.
    static func demo(ownerCheck: @escaping (String) async -> Bool) -> SideChatActions {
        SideChatActions(ownerCheck: ownerCheck, page: { Demo.sideChatPage }, chat: { id, _ in Demo.sideChat(id) },
                        start: { _, _ in }, act: { _, _ in }, steer: { _, _ in })
    }
}

/// What a Mac menu asks of the side chat: its panel, or Stop.
enum SideChatAsk: Equatable { case open, stop }

/// Where the call screen's dock shows a side chat: the strip, the read-back's card, and the panel's sheet, which hangs
/// off this view and never off the call screen's chain (ViewStackTests). Nothing shows with no chat and no read-back.
struct SideChatSlot: View {
    let chat: API.SideChat?
    let pending: API.SideChatPending?
    /// On the road the spoken yes starts it and nothing is opened: the strip keeps only Stop.
    let driving: Bool
    let actions: SideChatActions
    @Binding var ask: SideChatAsk?
    /// A request waiting for the user: the panel closes for its card, which is under it.
    var request: String? = nil
    @State private var panel = false
    @State private var stopped: Set<String> = []   // stopped here: the strip goes before the status says so
    @State private var answered: Set<String> = []  // read-backs answered here, likewise
    @State private var seen: Set<String> = []      // ended chats whose panel was opened
    @State private var problem: String?

    private var strip: API.SideChat? {
        guard !(driving && chat?.phase == .ended) else { return nil }  // on the road nothing ended needs a look now
        return SideChatRule.showsStrip(chat, panelOpen: panel, stopped: stopped, seen: seen) ? chat : nil
    }

    private var card: API.SideChatPending? {
        guard let pending, !driving, !answered.contains(pending.id) else { return nil }
        return pending
    }

    var body: some View {
        if strip != nil || card != nil || panel || ask != nil {
            VStack(spacing: 10) {
                if let strip {
                    SideChatStrip(chat: strip, open: driving ? nil : { panel = true },
                                  stop: strip.phase == .ended ? nil : { await stop(strip) })
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                    if let problem {
                        Text(problem).font(.brand(.caption)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityIdentifier("sideChatStopProblem")
                    }
                }
                if let card {
                    SideChatCard(pending: card, answer: answer)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
            .background {
                Color.clear.sheet(isPresented: $panel, onDismiss: { if let chat, chat.phase == .ended { seen.insert(chat.id) } }) {
                    SideChatPanel(live: chat, actions: actions)
                        .presentationDetents([.large])
                        .sheetSurface()
                }
                .onChange(of: request) { _, now in if now != nil { panel = false } }
            }
            .onChange(of: ask, initial: true) { _, wanted in take(wanted) }
        }
    }

    private func take(_ wanted: SideChatAsk?) {
        guard let wanted else { return }
        ask = nil
        switch wanted {
        case .open: if !driving { panel = true }
        case .stop: if let chat, chat.phase != .ended { Task { await stop(chat) } }
        }
    }

    /// Stop needs no one: after it no message goes, and a turn already running finishes on its own.
    private func stop(_ chat: API.SideChat) async {
        do {
            try await actions.act("stop", chat.id)
            stopped.insert(chat.id)
            problem = nil
        } catch { problem = SideChatCopy.refusal(error) }
    }

    /// No never needs Face ID; Start does, as Approve does. A refusal stays on the card in the Mac's words.
    private func answer(_ pending: API.SideChatPending, _ start: Bool) async -> String? {
        if start, !(await actions.ownerCheck(SideChatCopy.faceIDReason)) { return nil }  // the call's problem line says why
        do {
            try await actions.act(start ? "confirm" : "cancel", pending.id)
            answered.insert(pending.id)
            return nil
        } catch { return SideChatCopy.refusal(error) }
    }
}

/// The closed panel, on every surface: who, how far, how it stands; Open and Stop. No orange but the status dot.
struct SideChatStrip: View {
    let chat: API.SideChat
    /// Nil on the road: nothing is opened while driving.
    let open: (() -> Void)?
    /// Nil once it ended.
    let stop: (() async -> Void)?
    @State private var busy = false

    var body: some View {
        // One row while it fits; with large type the buttons go under the line, which keeps the strip's width.
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 10) { line; buttons }
            VStack(alignment: .leading, spacing: 8) { line; buttons }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .brandCard()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sideChatStrip")
    }

    private var line: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Circle().fill(chat.phase == .ended ? Brand.dim : Brand.orange).frame(width: 6, height: 6)
                .alignmentGuide(.firstTextBaseline) { $0[.bottom] + 2 }
                .accessibilityHidden(true)
            Text(SideChatCopy.strip(chat)).font(.brand(.subheadline)).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("sideChatStripLine")
            Spacer(minLength: 4)
        }
    }

    @ViewBuilder private var buttons: some View {
        HStack(spacing: 8) {
            if let open {
                Button(SideChatCopy.open, action: open)
                    .buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                    .accessibilityIdentifier("sideChatOpen")
            }
            if let stop {
                Button(SideChatCopy.stop) {
                    busy = true
                    Task { await stop(); busy = false }
                }
                .buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                .disabled(busy)
                .accessibilityIdentifier("sideChatStop")
            }
        }
    }
}

/// A side chat the voice read back and waits to start: its exact words, No, and Start, which asks for Face ID as Approve
/// does. Its buttons wait a moment after the card is drawn, as an approval's do.
struct SideChatCard: View {
    let pending: API.SideChatPending
    /// Nil, or the words of a refusal.
    let answer: (API.SideChatPending, Bool) async -> String?
    @State private var busy = false
    @State private var refusal: (id: String, text: String)?

    var body: some View {
        AnswersInView {
            Label { Text(pending.extends ? SideChatCopy.extendTitle : SideChatCopy.startTitle) } icon: {
                Image(systemName: "bubble.left.and.bubble.right").foregroundStyle(Brand.accent)
            }
            .font(.brand(.headline))
            .accessibilityAddTraits(.isHeader)
            Text(Surface.pointer(pending.line)).font(.brand(.subheadline)).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("sideChatLine")
            if let refusal, refusal.id == pending.id {
                Text(refusal.text).font(.brand(.caption)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("sideChatRefusal")
            }
        } answers: {
            HStack(spacing: 10) {
                Button { act(false) } label: { Text(SideChatCopy.no).lineLimit(1).frame(maxWidth: .infinity) }
                    .buttonStyle(.brandQuiet).controlSize(.large)
                    .accessibilityIdentifier("sideChatNo")
                Button { act(true) } label: {
                    Label(SideChatCopy.start, systemImage: Surface.ownerSymbol).lineLimit(1).frame(maxWidth: .infinity)
                }
                .buttonStyle(.brandPrimary).controlSize(.large)
                .accessibilityIdentifier("sideChatStart")
            }
            .disabled(busy)
            .modifier(HeldTaps(key: pending.id))
        }
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Brand.orangeLine))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sideChatCard")
        .sensoryFeedback(.warning, trigger: pending.id)
    }

    private func act(_ start: Bool) {
        let asked = pending
        busy = true
        refusal = nil
        Task {
            if let why = await answer(asked, start) { refusal = (asked.id, why) }
            busy = false
        }
    }
}

/// Starting a side chat between the two sessions picked: the topic, in the person's own words. Next asks the Mac for
/// the read-back, which the call then shows as a card; nothing starts here.
struct SideChatStartSheet: View {
    let sessions: [String]
    let actions: SideChatActions
    var started: () -> Void = {}
    @Environment(\.dismiss) private var dismiss
    @State private var topic = ""
    @State private var problem: String?
    @State private var busy = false

    var body: some View {
        NavigationStack {
            BrandForm {
                Section {
                    Text(SideChatCopy.names(sessions)).font(.brand(.headline)).accessibilityIdentifier("sideChatStartWho")
                }
                Section {
                    TextField(SideChatCopy.topicPlaceholder, text: $topic, axis: .vertical).lineLimit(2...6)
                        .onChange(of: topic) { _, now in
                            if now.count > SideChatRule.topicChars { topic = String(now.prefix(SideChatRule.topicChars)) }
                        }
                        .accessibilityIdentifier("sideChatStartTopic")
                } header: {
                    Text(SideChatCopy.topicLabel).brandKicker()
                } footer: {
                    Text(Surface.pointer(SideChatCopy.startRule)).brandFootnote()
                }
                if let problem {
                    Section { Text(problem).foregroundStyle(Brand.accent).accessibilityIdentifier("sideChatStartProblem") }
                }
            }
            .sheetTitle(SideChatCopy.title)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(SideChatCopy.cancel) { dismiss() }.accessibilityIdentifier("sideChatStartCancel")
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(SideChatCopy.next) { Task { await start() } }
                        .disabled(busy || sessions.count != 2 || SideChatRule.topic(topic).isEmpty)
                        .accessibilityIdentifier("sideChatStartNext")
                }
            }
        }
    }

    private func start() async {
        let words = SideChatRule.topic(topic)
        guard sessions.count == 2, !words.isEmpty else { return }
        busy = true
        defer { busy = false }
        do {
            try await actions.start(sessions, words)
            started()
            dismiss()
        } catch { problem = SideChatCopy.refusal(error) }
    }
}

/// The side chat open: who and about what, how far it is, each message as it lands, who writes now, and the buttons
/// its state offers. Once it ended: Pointe's summary over the transcript, and Erase. With no chat in the status it opens
/// on the newest of the last seven.
struct SideChatPanel: View {
    /// The chat as the call's status has it: its counts and state are the newest. The transcript is read again as it moves.
    let live: API.SideChat?
    let actions: SideChatActions
    @Environment(\.dismiss) private var dismiss
    @State private var loadedChat: API.SideChat?
    @State private var loaded = false
    @State private var absent = false   // a Mac without side chats
    @State private var problem: String?
    @State private var busy = false
    @State private var telling = false
    @State private var words = ""
    @State private var confirmErase = false
    @State private var erasedHere = false
    @State private var whole: Set<Int> = []  // messages shown whole (Show all)

    private var shown: API.SideChat? { SideChatRule.display(loadedChat, live: live) }

    var body: some View {
        VStack(spacing: 0) {
            header
            Rectangle().fill(Brand.line).frame(height: 1)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) { content }
                    .padding(.horizontal, 18).padding(.vertical, 14)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .defaultScrollAnchor(shown?.phase == .ended ? .top : .bottom, for: .initialOffset)
            if let chat = shown, !absent, !SideChatRule.buttons(chat).isEmpty, !erasedHere { foot(chat) }
        }
        .background(Brand.group)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("sideChatPanel")
        .task(id: "\(live?.id ?? "")|\(live?.n ?? 0)|\(live?.state ?? "")") { await reload() }
        .onChange(of: shown?.id) { erasedHere = false; whole = []; telling = false }  // another chat: nothing carries over
        .confirmationDialog(SideChatCopy.eraseAsk, isPresented: $confirmErase, titleVisibility: .visible) {
            Button(SideChatCopy.yesErase, role: .destructive) { if let chat = shown { run("erase", chat) } }
                .accessibilityIdentifier("sideChatEraseConfirm")
            Button(SideChatCopy.cancel, role: .cancel) {}
        }
    }

    // MARK: who, about what, how far

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                Text(SideChatCopy.title).brandKicker().accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                Button(SideChatCopy.done) { dismiss() }
                    .buttonStyle(.plain).font(.brand(.body, .semibold)).foregroundStyle(Brand.text)
                    .touchTarget(width: 44, height: 44)
                    .accessibilityIdentifier("sideChatDone")
            }
            if let chat = shown {
                Text(SideChatCopy.about(chat)).font(.brand(.headline)).fixedSize(horizontal: false, vertical: true)
                    .readingDirection(of: chat.topic)
                    .accessibilityIdentifier("sideChatTopic")
                if chat.phase == .ended {
                    Text(SideChatCopy.endedLine(chat)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("sideChatEnded")
                } else {
                    if let counters = SideChatCopy.counters(chat) {
                        Text(counters).font(.brand(.footnote)).foregroundStyle(Brand.muted).monospacedDigit()
                            .accessibilityIdentifier("sideChatCounters")
                    }
                    if !chat.why.isEmpty {  // why it paused, in the Mac's words
                        Text(chat.why).font(.brand(.footnote)).foregroundStyle(Brand.muted).fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("sideChatWhy")
                    }
                }
            }
        }
        .padding(.horizontal, 18).padding(.top, 16).padding(.bottom, 12)
    }

    // MARK: the messages

    @ViewBuilder private var content: some View {
        if absent {
            Text(SideChatCopy.older).font(.brand(.subheadline)).foregroundStyle(Brand.muted).accessibilityIdentifier("sideChatOlder")
        } else if let chat = shown {
            if chat.phase == .ended { endedHead(chat) }
            if !(chat.erased || erasedHere) {
                ForEach(chat.messages) { message in
                    SideChatMessageView(message: message, whole: Binding(get: { whole.contains(message.n) },
                                                                         set: { if $0 { whole.insert(message.n) } else { whole.remove(message.n) } }))
                }
            }
            if let turn = SideChatRule.writing(chat) {
                Text(SideChatCopy.writing(turn)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                    .accessibilityIdentifier("sideChatWriting")
            }
        } else {
            Text(loaded ? SideChatCopy.empty : SideChatCopy.loading).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                .accessibilityIdentifier("sideChatEmpty")
        }
        if let problem {
            Text(problem).font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("sideChatProblem")
        }
    }

    /// Pointe's summary first, its own words labelled as Pointe's; the agents' own messages under it, as theirs.
    @ViewBuilder private func endedHead(_ chat: API.SideChat) -> some View {
        if !chat.bottom_line.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(SideChatCopy.summary).brandKicker().accessibilityAddTraits(.isHeader)
                Text(chat.bottom_line).font(.brand(.body)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    .readingDirection(of: chat.bottom_line)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .brandCard(14)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("sideChatSummary")
        }
        if chat.erased || erasedHere {
            Text(SideChatCopy.erased).font(.brand(.footnote)).foregroundStyle(Brand.muted).accessibilityIdentifier("sideChatErased")
        } else {
            Text(SideChatCopy.transcript(chat.messages.count)).brandKicker().accessibilityAddTraits(.isHeader)
                .padding(.top, 4)
                .accessibilityIdentifier("sideChatTranscript")
        }
    }

    // MARK: the buttons, and "Tell them…"

    private func foot(_ chat: API.SideChat) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if telling, SideChatRule.buttons(chat).contains(.tell) {
                composer(chat)
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { buttons(chat) }
                    VStack(alignment: .leading, spacing: 8) { buttons(chat) }
                }
            }
        }
        .padding(.horizontal, 18).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .top) { Rectangle().fill(Brand.line).frame(height: 1) }
    }

    @ViewBuilder private func buttons(_ chat: API.SideChat) -> some View {
        ForEach(SideChatRule.buttons(chat), id: \.self) { button in
            switch button {
            case .stop: action(SideChatCopy.stop, "sideChatStop") { run("stop", chat) }
            case .pause: action(SideChatCopy.pause, "sideChatPause") { run("pause", chat) }
            case .continue: action(SideChatCopy.continue, "sideChatContinue") { run("continue", chat) }
            case .tell: action(SideChatCopy.tell, "sideChatTell") { telling = true }
            case .erase: action(SideChatCopy.erase, "sideChatErase") { confirmErase = true }
            }
        }
    }

    private func action(_ title: String, _ id: String, _ perform: @escaping () -> Void) -> some View {
        Button(action: perform) { Text(title).lineLimit(1) }
            .buttonStyle(.brandQuiet).fixedSize()
            .disabled(busy)
            .accessibilityIdentifier(id)
    }

    private func composer(_ chat: API.SideChat) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            TextField(SideChatCopy.tellPlaceholder, text: $words, axis: .vertical).lineLimit(1...4)
                .textFieldStyle(.plain).font(.brand(.body))
                .padding(10)
                .background(Brand.raised, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(Brand.line))
                .accessibilityLabel(SideChatCopy.tell)
                .accessibilityIdentifier("sideChatComposer")
            HStack(spacing: 10) {
                Button(SideChatCopy.cancel) { telling = false; words = "" }
                    .buttonStyle(.brandQuiet).fixedSize()
                    .accessibilityIdentifier("sideChatTellCancel")
                Spacer(minLength: 0)
                Button(SideChatCopy.send) { Task { await steer(chat) } }
                    .buttonStyle(.brandPrimary).fixedSize()
                    .disabled(busy || words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("sideChatSend")
            }
        }
    }

    // MARK: what it asks of the Mac

    private func run(_ action: String, _ chat: API.SideChat) {
        busy = true
        Task {
            do {
                try await actions.act(action, chat.id)
                problem = nil
                if action == "erase" { erasedHere = true }
            } catch { problem = SideChatCopy.refusal(error) }
            busy = false
        }
    }

    private func steer(_ chat: API.SideChat) async {
        let typed = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !typed.isEmpty else { return }
        busy = true
        defer { busy = false }
        do {
            try await actions.steer(chat.id, typed)
            words = ""
            telling = false
            problem = nil
        } catch { problem = SideChatCopy.refusal(error) }
    }

    /// The chat in the status, or the newest of the last seven; then its messages after the ones already here.
    private func reload() async {
        do {
            var id = live?.id ?? loadedChat?.id
            if id == nil {
                guard let page = try await actions.page() else {
                    absent = true
                    loaded = true
                    return
                }
                id = SideChatRule.latest(page)?.id
            }
            // Whole each time (12 messages at most): a message's state can change after it landed.
            if let id, let fresh = try await actions.chat(id, 0) {
                loadedChat = SideChatRule.merged(loadedChat, fresh)
            }
            problem = nil
        } catch { problem = SideChatCopy.refusal(error) }
        loaded = true
    }
}

/// One message: whose, when, and its words as they were written, code drawn as code; past 1,500 characters, Show all.
/// One that waits for its own yes is a card with the read-back's words and no Start: that yes is spoken.
struct SideChatMessageView: View {
    let message: API.SideChatMessage
    @Binding var whole: Bool

    var body: some View {
        if message.state == "waits_yes" { waiting } else { said }
    }

    private var head: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(SideChatCopy.sender(message)).font(.brand(.subheadline, .semibold))
            Spacer(minLength: 8)
            if let at = message.at {
                Text(SideChatRule.clock(at)).font(.brand(.caption)).foregroundStyle(Brand.muted).monospacedDigit()
            }
        }
    }

    private var said: some View {
        let preview = SideChatRule.preview(SideChatRule.visible(message.text), all: whole)
        return VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 6) {
                head
                ForEach(Array(SideChatRule.parts(preview.text).enumerated()), id: \.offset) { _, part in
                    switch part {
                    case .words(let text):
                        Text(text).font(.brand(.body)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            .readingDirection(of: text)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    case .code(let code):
                        Text(code).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(8)
                            .background(Brand.raised2, in: RoundedRectangle(cornerRadius: 8))
                            .environment(\.layoutDirection, .leftToRight)  // code reads from the left, in any language
                    }
                }
                ForEach(notes, id: \.self) { note in
                    Text(note).font(.brand(.caption)).foregroundStyle(Brand.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(([SideChatCopy.spoken(message)] + notes).joined(separator: ". "))
            .accessibilityIdentifier("sideChatMessage.\(message.n)")
            if preview.cut || whole {
                Button(whole ? SideChatCopy.showLess : SideChatCopy.showAll) { whole.toggle() }
                    .buttonStyle(.plain).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.text).underline()
                    .touchTarget(height: 44)
                    .accessibilityIdentifier("sideChatShowAll.\(message.n)")
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .brandCard(14)
    }

    /// What the Mac did with it, under its words: not passed on, cut, hidden characters taken out.
    private var notes: [String] {
        var out: [String] = []
        if message.state == "shown_only" { out.append(SideChatCopy.shownOnly) }
        if message.state == "refused" { out.append(SideChatCopy.notSent) }
        if message.cut { out.append(SideChatCopy.partLeftOut) }
        if message.hidden > 0 { out.append(SideChatCopy.hidden(message.hidden)) }
        return out
    }

    private var waiting: some View {
        VStack(alignment: .leading, spacing: 8) {
            head
            let words = SideChatRule.visible(message.line.flatMap { $0.isEmpty ? nil : $0 } ?? message.text)
            if !words.isEmpty {  // the read-back's words; until the Mac sends them, the message itself
                Text(words).font(.brand(.subheadline)).fixedSize(horizontal: false, vertical: true)
            }
            Text(SideChatCopy.waitsYes).font(.brand(.footnote, .semibold)).fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.orangeLine))
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("sideChatMessage.\(message.n)")
    }
}
