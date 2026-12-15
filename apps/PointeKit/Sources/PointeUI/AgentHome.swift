import PointeKit
import SwiftUI

// The iPhone's own agents, with no computer between: the first screen, the list, connecting one, and waiting for its
// owner's approval. Only the iPhone app shows these; they build for the Mac too, where the tests draw them.

/// Before anything is connected: what Pointe can connect to.
struct StartView: View {
    let locked: Bool
    let computer: () -> Void
    let agent: () -> Void
    var tryDemo: (() -> Void)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                BrandHeader().dynamicTypeSize(...DynamicTypeSize.accessibility2).padding(.bottom, 10)
                choice(AgentCopy.connectComputer, AgentCopy.connectComputerNote, "desktopcomputer", "connectComputer", computer)
                choice(AgentCopy.connectAgent, AgentCopy.connectAgentNote, "person.crop.circle.badge.plus", "connectAgent", agent)
                if locked {
                    Text(AgentCopy.locked).font(.brand(.footnote)).foregroundStyle(Brand.accent)
                        .fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("agentsLocked")
                }
                if let tryDemo {
                    Button(action: tryDemo) {
                        Label(AgentCopy.demo, systemImage: "play.circle")
                            .font(.brand(.subheadline, .semibold)).foregroundStyle(Brand.muted)
                            .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("tryDemo")
                }
            }
            .padding(.horizontal, 20).padding(.top, 12).padding(.bottom, 16)
        }
        .scrollBounceBehavior(.basedOnSize)
        .clipped()  // what scrolls up never draws under the clock
        .background(Brand.background)
    }

    private func choice(_ title: String, _ note: String, _ symbol: String, _ id: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: 14) {
                Image(systemName: symbol).font(.brand(.title2)).foregroundStyle(Brand.accent).frame(width: 34)
                VStack(alignment: .leading, spacing: 4) {
                    Text(title).font(.brand(.headline, .semibold)).foregroundStyle(Brand.text)
                    Text(note).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                }
                .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .brandCard(16)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(id)
    }
}

/// The agents, and each one's screen. On a phone with no computer paired this is the app; over a call it is a sheet.
struct AgentsHome: View {
    let book: AgentBook
    /// Connect a computer; nil over a call, which has one.
    var computer: (() -> Void)?
    var tryDemo: (() -> Void)?
    var close: (() -> Void)?
    /// The line of a link that opened the app: the form opens on it.
    var line: Binding<String?> = .constant(nil)
    @State private var path: [String] = []
    @State private var form: ConnectAgentModel?
    @State private var removing: PhoneAgent?
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if book.agents.isEmpty, let computer {
                    StartView(locked: book.shown == .locked, computer: computer, agent: connect, tryDemo: tryDemo)
                } else {
                    list
                }
            }
            .navigationDestination(for: String.self) { id in
                if let agent = book.agents.first(where: { $0.id == id }) { AgentRoom(book: book, agent: agent) }
            }
        }
        .sheet(isPresented: Binding(get: { form != nil }, set: { if !$0 { form = nil } })) {
            if let form {
                ConnectAgentSheet(model: form) { opened in
                    path = if case .agent(let id) = opened { [id] } else { [] }
                }
                .id(ObjectIdentifier(form)).presentationDetents([.large]).sheetSurface()
            }
        }
        .onChange(of: line.wrappedValue, initial: true) { _, text in
            guard let text else { return }
            line.wrappedValue = nil
            let next = ConnectAgentModel(book: book)
            next.paste(text, outside: true)
            form = next
        }
        .onChange(of: phase, initial: true) { _, now in
            // A glance at the notifications (.inactive) keeps the connections; behind another app iOS ends them.
            if now == .background { book.suspend() } else if now == .active { book.resume() }
        }
        .onDisappear { book.suspend() }
    }

    private func connect() { form = ConnectAgentModel(book: book) }

    private var list: some View {
        BrandList {
            Section {
                ForEach(book.agents) { row($0) }
                if book.shown == .locked {
                    Text(AgentCopy.locked).foregroundStyle(Brand.accent).accessibilityIdentifier("agentsLocked")
                } else if book.agents.isEmpty {
                    Text(AgentCopy.none).foregroundStyle(Brand.muted).accessibilityIdentifier("agentsNone")
                }
                if let problem = book.problem {
                    Text(problem).foregroundStyle(Brand.accent).accessibilityIdentifier("agentsProblem")
                }
            }
            Section {
                Button(action: connect) { Label(AgentCopy.connectAgent, systemImage: "plus") }
                    .accessibilityIdentifier("connectAgent")
                if let computer {
                    Button(action: computer) { Label(AgentCopy.connectComputer, systemImage: "desktopcomputer") }
                        .accessibilityIdentifier("connectComputer")
                }
            }
        }
        .sheetTitle(computer == nil ? AgentCopy.onPhone : AgentCopy.title)
        .toolbar { if let close { ToolbarItem(placement: .confirmationAction) { Button("Done", action: close) } } }
        .confirmationDialog(removing.map { AgentCopy.removeAsk($0.name) } ?? "", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible, presenting: removing) { agent in
            Button("\(AgentCopy.remove) \(agent.name)", role: .destructive) { Task { await book.remove(agent) } }
                .accessibilityIdentifier("phoneAgentRemoveConfirm")
            Button("Cancel", role: .cancel) {}
        }
    }

    private func row(_ agent: PhoneAgent) -> some View {
        let state = book.state(of: agent)
        return HStack(spacing: 12) {
            Button { path = [agent.id] } label: {
                HStack(spacing: 12) {
                    AgentInitial(name: agent.name, size: 36)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(agent.name).font(.brand(.body, .semibold)).foregroundStyle(Brand.text)
                        Text(AgentCopy.place(agent.url)).font(.brand(.caption)).foregroundStyle(Brand.muted)
                            .lineLimit(1).truncationMode(.middle)
                            .environment(\.layoutDirection, .leftToRight)  // an address reads left to right
                        Text(AgentCopy.state(state)).font(.brand(.caption)).foregroundStyle(state == .online ? Brand.successText : Brand.muted)
                            .accessibilityIdentifier("agentState.\(agent.name)")
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("agentOpen.\(agent.name)")
            Button(AgentCopy.remove, role: .destructive) { removing = agent }
                .buttonStyle(.brandQuiet).controlSize(.small)
                .accessibilityLabel("\(AgentCopy.remove) \(agent.name)")
                .accessibilityIdentifier("phoneAgentRemove.\(agent.name)")
        }
    }
}

/// One agent's screen: what its owner or the person has to do first, then the conversation.
struct AgentRoom: View {
    let book: AgentBook
    let agent: PhoneAgent

    var body: some View {
        Group {
            switch book.state(of: agent) {
            case .waiting(let request, let device):
                AgentWaitView(agent: agent, request: request, device: device) { book.link(agent)?.retry() }
            case .needsToken:
                AgentTokenView(agent: agent) { token in book.link(agent)?.enter(token: token) ?? false }
            case .readOnly:
                Text(AgentCopy.readOnlyNote).font(.brand(.callout)).foregroundStyle(Brand.muted).multilineTextAlignment(.center)
                    .padding(24).frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityIdentifier("agentReadOnly")
            default:
                if let talk = book.talk(agent) { AgentTalkView(talk: talk) }
            }
        }
        .background(Brand.background)
        .sheetTitle(agent.name)
    }
}

/// The agent took the token, and its owner has to approve this iPhone once: the words to send them. The connection asks
/// again by itself, and the conversation opens when it is let in.
struct AgentWaitView: View {
    let agent: PhoneAgent
    let request: String
    let device: String
    let check: () -> Void

    private var text: String { AgentApproval.text(agent: agent.name, request: request, device: device) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 12) {
                    AgentInitial(name: agent.name, size: 44)
                    Text(AgentCopy.waitTitle).font(.display(24)).fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader).accessibilityIdentifier("agentWaiting")
                }
                Text(AgentCopy.waitNote(agent.name)).font(.brand(.callout)).foregroundStyle(Brand.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Text(text).font(.brand(.callout)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    .padding(14).frame(maxWidth: .infinity, alignment: .leading).brandCard(14)
                    .environment(\.layoutDirection, .leftToRight)
                    .accessibilityIdentifier("agentRequest")
                ShareLink(item: text) { Label(AgentCopy.share, systemImage: "square.and.arrow.up").frame(maxWidth: .infinity) }
                    .buttonStyle(.brandPrimary).controlSize(.large)
                    .accessibilityIdentifier("agentShare")
                Button(action: check) { Text(AgentCopy.checkNow).frame(maxWidth: .infinity) }
                    .buttonStyle(.brandQuiet).controlSize(.large)
                    .accessibilityIdentifier("agentCheck")
            }
            .padding(20)
        }
        .scrollBounceBehavior(.basedOnSize)
    }
}

/// The shared token was changed at the agent: the new one, and nothing else.
struct AgentTokenView: View {
    let agent: PhoneAgent
    let enter: (String) -> Bool
    @State private var token = ""
    @State private var problem: String?

    var body: some View {
        BrandForm {
            Section {
                AgentTokenField(token: $token, id: "agentToken")
                if let problem { Text(problem).foregroundStyle(Brand.accent).accessibilityIdentifier("agentProblem") }
                Button(AgentCopy.save) { problem = enter(token.trimmingCharacters(in: .whitespacesAndNewlines)) ? nil : AgentCopy.locked }
                    .disabled(token.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("agentTokenSave")
            } header: { Text(AgentCopy.tokenTitle).brandKicker() } footer: { Group { Text(AgentCopy.tokenNote) }.brandFootnote() }
        }
        .accessibilityIdentifier("agentNeedsToken")
    }
}

/// A token, typed or pasted. The system's Paste button hands over what was copied without asking to read the clipboard,
/// and the clipboard is then cleared: a token left there goes to the next app that is allowed to read it.
struct AgentTokenField: View {
    @Binding var token: String
    let id: String

    var body: some View {
        HStack(spacing: 10) {
            SecureField(AgentCopy.tokenField, text: $token).plainEntry().accessibilityIdentifier(id)
            PasteButton(payloadType: String.self) { pasted in
                guard let text = pasted.first else { return }
                Task { @MainActor in
                    token = text.trimmingCharacters(in: .whitespacesAndNewlines)
                    Clipboard.clear()
                }
            }
            .labelStyle(.titleOnly).buttonBorderShape(.capsule).controlSize(.small)
        }
    }
}

/// What the form holds: one agent typed in, or several from the lines somebody sent.
@MainActor
@Observable
final class ConnectAgentModel {
    /// What to show once they are in the list: the one agent, or the list with each one's state.
    enum Opened: Equatable { case agent(String), list }
    struct Address: Equatable, Identifiable {
        let key: String
        let agents: [String]
        let saved: Bool
        var id: String { key }
    }

    var draft = AgentDraft()
    var token = ""
    private(set) var drafts: [AgentDraft] = []
    private(set) var refused: [AgentLines.Refused] = []
    /// By address: agents at one address share its token, and its approval.
    var tokens: [String: String] = [:]
    /// Why each one was not connected, by name.
    private(set) var why: [String: String] = [:]
    /// The line came in a link that opened the app.
    private(set) var outside = false
    private(set) var problem: String?
    private(set) var working = false
    @ObservationIgnored let book: AgentBook

    init(book: AgentBook) { self.book = book }

    var several: Bool { !drafts.isEmpty || !refused.isEmpty }
    var hasToken: Bool { book.hasToken(draft.url) }
    var addresses: [Address] {
        let keys = drafts.map { AgentAddress.key($0.url) }
        return Array(NSOrderedSet(array: keys)).compactMap { $0 as? String }.map { key in
            Address(key: key, agents: zip(keys, drafts).filter { $0.0 == key }.map(\.1.name), saved: book.hasToken(key))
        }
    }
    var canConnect: Bool {
        if working { return false }
        if several { return !drafts.isEmpty && addresses.allSatisfy { $0.saved || !Self.trimmed(tokens[$0.key] ?? "").isEmpty } }
        return ![draft.name, draft.url].contains { Self.trimmed($0).isEmpty } && (hasToken || !Self.trimmed(token).isEmpty)
    }

    /// Lines, pasted or from a link. One good line fills the form; anything more is a list, with what was refused.
    func paste(_ text: String, outside: Bool = false) {
        let read = AgentLines(text), found = read.agents.map { AgentDraft(name: $0.name, url: $0.url, agent: $0.agent) }
        guard found.count + read.refused.count > 0 else { return }
        byHand()
        self.outside = outside
        if found.count == 1, read.refused.isEmpty { draft = found[0] } else { (drafts, refused) = (found, read.refused) }
    }

    func byHand() {
        (drafts, refused, tokens, why, problem, outside) = ([], [], [:], [:], nil, false)
        (draft, token) = (AgentDraft(), "")
    }

    /// What to open; nil while something is left to correct here.
    func connect() async -> Opened? {
        guard canConnect else { return nil }
        (working, problem, why) = (true, nil, [:])
        defer { working = false }
        if several {
            why = await book.connect(drafts, tokens: tokens.mapValues(Self.trimmed))
            drafts.removeAll { why[$0.name] == nil }
            tokens = [:]
            return drafts.isEmpty && refused.isEmpty ? .list : nil
        }
        let name = Self.trimmed(draft.name), key = AgentAddress.key(AgentAddress.normalized(draft.url))
        let left = await book.connect([draft], tokens: [key: Self.trimmed(token)])
        problem = left[draft.name] ?? left[name]
        guard problem == nil else { return nil }
        token = ""
        return .agent(name.lowercased())
    }

    private static func trimmed(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
}

struct ConnectAgentSheet: View {
    @State var model: ConnectAgentModel
    let connected: (ConnectAgentModel.Opened) -> Void
    @State private var sample = AgentSample.talk()
    @State private var lines = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            BrandForm {
                if model.outside {
                    Section { Text(AgentCopy.outside).fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("agentOutside") }
                }
                if model.several { list } else { one }
                Section {
                    if let problem = model.problem {
                        Text(problem).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("agentProblem")
                    }
                    Button {
                        Task { if let opened = await model.connect() { dismiss(); connected(opened) } }
                    } label: {
                        HStack {
                            Text(model.working ? AgentCopy.checking : model.several ? AgentCopy.connectAll(max(1, model.drafts.count)) : AgentCopy.connect)
                            if model.working { Spacer(); ProgressView() }
                        }
                    }
                    .disabled(!model.canConnect)
                    .accessibilityIdentifier("phoneAgentConnect")
                    if model.several {
                        Button(AgentCopy.byHand) { model.byHand() }.disabled(model.working).accessibilityIdentifier("agentByHand")
                    }
                }
                if !model.several {
                    Section {
                        pasteRow
                    } header: { Text(AgentCopy.pasteTitle).brandKicker() } footer: { Group { Text(AgentCopy.pasteLinesNote) }.brandFootnote() }
                    Section {
                        NavigationLink(AgentCopy.sample) { AgentTalkView(talk: sample).background(Brand.background).sheetTitle(AgentSample.name) }
                            .accessibilityIdentifier("agentSample")
                    }
                }
            }
            .sheetTitle(AgentCopy.formTitle)
            .toolbar { ToolbarItem(placement: .cancellationAction) { 
                // Only refused lines left: there is nothing to cancel.
                Button(model.several && model.drafts.isEmpty ? "Done" : "Cancel") { dismiss() }
            } }
        }
    }

    /// One agent, typed in or from one line.
    private var one: some View {
        Section {
            TextField(AgentCopy.nameField, text: $model.draft.name).plainEntry().accessibilityIdentifier("agentName")
            TextField(AgentCopy.urlField, text: $model.draft.url).plainEntry().addressKeys().accessibilityIdentifier("agentUrl")
            TextField(AgentCopy.agentField, text: $model.draft.agent).plainEntry().accessibilityIdentifier("agentId")
            if model.hasToken {
                Text(AgentCopy.tokenSaved).foregroundStyle(Brand.muted).accessibilityIdentifier("agentTokenSaved")
            } else {
                AgentTokenField(token: $model.token, id: "agentToken")
            }
        } footer: { notes }
    }

    /// Several: what each line gave, one token per address, and the lines that were refused.
    @ViewBuilder private var list: some View {
        if !model.drafts.isEmpty {
            Section {
                ForEach(model.drafts, id: \.name) { draft in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(draft.name).font(.brand(.body, .semibold))
                        Text(AgentCopy.place(draft.url)).font(.brand(.caption)).foregroundStyle(Brand.muted)
                            .environment(\.layoutDirection, .leftToRight)
                        if let why = model.why[draft.name] {
                            Text(why).font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("agentLine.\(draft.name)")
                }
            }
            Section {
                ForEach(model.addresses) { address in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(AgentCopy.tokenFor(address.agents)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                            .fixedSize(horizontal: false, vertical: true)
                        if address.saved {
                            Text(AgentCopy.tokenSaved).foregroundStyle(Brand.muted)
                        } else {
                            AgentTokenField(token: Binding(get: { model.tokens[address.key] ?? "" }, set: { model.tokens[address.key] = $0 }),
                                            id: "agentToken.\(AgentCopy.place(address.key))")
                        }
                    }
                }
            } footer: { notes }
        }
        if !model.refused.isEmpty {
            Section {
                ForEach(Array(model.refused.enumerated()), id: \.offset) { _, line in
                    Text(AgentCopy.refused(line)).font(.brand(.footnote)).fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("agentRefusedLine")
                }
            } header: { Text(AgentCopy.refusedTitle).brandKicker() }
        }
    }

    private var pasteRow: some View {
        HStack(spacing: 10) {
            TextField(AgentCopy.pasteLines, text: $lines).plainEntry().accessibilityIdentifier("agentLines")
                .onSubmit { take(lines) }
            if lines.isEmpty {
                PasteButton(payloadType: String.self) { pasted in
                    guard let text = pasted.first else { return }
                    Task { @MainActor in take(text) }
                }
                .labelStyle(.titleOnly).buttonBorderShape(.capsule).controlSize(.small)
            } else {
                Button(AgentCopy.useLines) { take(lines) }.buttonStyle(.brandQuiet).controlSize(.small).accessibilityIdentifier("agentLinesUse")
            }
        }
    }

    private func take(_ text: String) {
        lines = ""
        model.paste(text)
    }

    private var notes: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(AgentCopy.formNote)
            Text(AgentCopy.keptNote)
            Text(AgentCopy.pasteNote)
            Text(AgentCopy.reads).accessibilityIdentifier("agentReads")
        }
        .brandFootnote()
    }
}

private extension View {
    @ViewBuilder func addressKeys() -> some View {
        #if os(iOS)
        keyboardType(.URL).textContentType(.URL)
        #else
        self
        #endif
    }
}
