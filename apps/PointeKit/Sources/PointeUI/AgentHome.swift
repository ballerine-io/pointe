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
    @State private var path: [String] = []
    @State private var connecting = false
    @State private var removing: PhoneAgent?
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if book.agents.isEmpty, let computer {
                    StartView(locked: book.shown == .locked, computer: computer, agent: { connecting = true }, tryDemo: tryDemo)
                } else {
                    list
                }
            }
            .navigationDestination(for: String.self) { id in
                if let agent = book.agents.first(where: { $0.id == id }) { AgentRoom(book: book, agent: agent) }
            }
        }
        .sheet(isPresented: $connecting) {
            ConnectAgentSheet(model: ConnectAgentModel(book: book)) { first in path = [first] }.presentationDetents([.large]).sheetSurface()
        }
        .onChange(of: phase, initial: true) { _, now in
            // A glance at the notifications (.inactive) keeps the connections; behind another app iOS ends them.
            if now == .background { book.suspend() } else if now == .active { book.resume() }
        }
        .onDisappear { book.suspend() }
    }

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
                Button { connecting = true } label: { Label(AgentCopy.connectAgent, systemImage: "plus") }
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
                        Text(AgentCopy.place(agent)).font(.brand(.caption)).foregroundStyle(Brand.muted)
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

@MainActor
@Observable
final class ConnectAgentModel {
    var draft = AgentDraft()
    var token = ""
    private(set) var problem: String?
    private(set) var working = false
    @ObservationIgnored let book: AgentBook

    init(book: AgentBook) { self.book = book }

    var hasToken: Bool { book.hasToken(draft.url) }
    var canConnect: Bool {
        !working && ![draft.name, draft.url].contains { $0.trimmingCharacters(in: .whitespaces).isEmpty } && (hasToken || !token.isEmpty)
    }

    /// The id of the agent to open, once it is in the list.
    func connect() async -> String? {
        guard canConnect else { return nil }
        (working, problem) = (true, nil)
        defer { working = false }
        let key = AgentAddress.key(AgentAddress.normalized(draft.url)), name = draft.name.trimmingCharacters(in: .whitespacesAndNewlines)
        let refused = await book.connect([draft], tokens: [key: token])
        problem = refused[draft.name] ?? refused[name]
        guard problem == nil else { return nil }
        token = ""
        return name.lowercased()
    }
}

struct ConnectAgentSheet: View {
    @State var model: ConnectAgentModel
    let connected: (String) -> Void
    @State private var sample = AgentSample.talk()
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            BrandForm {
                Section {
                    TextField(AgentCopy.nameField, text: $model.draft.name).plainEntry().accessibilityIdentifier("agentName")
                    TextField(AgentCopy.urlField, text: $model.draft.url).plainEntry().addressKeys().accessibilityIdentifier("agentUrl")
                    TextField(AgentCopy.agentField, text: $model.draft.agent).plainEntry().accessibilityIdentifier("agentId")
                    if model.hasToken {
                        Text(AgentCopy.tokenSaved).foregroundStyle(Brand.muted).accessibilityIdentifier("agentTokenSaved")
                    } else {
                        AgentTokenField(token: $model.token, id: "agentToken")
                    }
                } footer: {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(AgentCopy.formNote)
                        Text(AgentCopy.keptNote)
                        Text(AgentCopy.pasteNote)
                        Text(AgentCopy.reads).accessibilityIdentifier("agentReads")
                    }
                    .brandFootnote()
                }
                Section {
                    if let problem = model.problem {
                        Text(problem).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("agentProblem")
                    }
                    Button {
                        Task { if let id = await model.connect() { dismiss(); connected(id) } }
                    } label: {
                        HStack {
                            Text(model.working ? AgentCopy.checking : AgentCopy.connect)
                            if model.working { Spacer(); ProgressView() }
                        }
                    }
                    .disabled(!model.canConnect)
                    .accessibilityIdentifier("phoneAgentConnect")
                }
                Section {
                    NavigationLink(AgentCopy.sample) { AgentTalkView(talk: sample).background(Brand.background).sheetTitle(AgentSample.name) }
                        .accessibilityIdentifier("agentSample")
                }
            }
            .sheetTitle(AgentCopy.formTitle)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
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
