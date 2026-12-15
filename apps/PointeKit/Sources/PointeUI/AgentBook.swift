import Foundation
import LocalAuthentication
import Observation
import PointeKit

// The agents this iPhone connects to itself, with no computer between (docs/design/agents.md, "On the iPhone").

/// What somebody typed, or pasted, about one agent.
struct AgentDraft: Equatable {
    var name = ""
    var url = ""
    var agent = ""
}

/// The words of these screens.
enum AgentCopy {
    static let title = "Agents"
    static let connectComputer = "Connect a computer"
    static let connectComputerNote = "Your Claude Code and Codex sessions, through Pointe on your Mac or Linux computer."
    static let connectAgent = "Connect an agent"
    static let connectAgentNote = "An OpenClaw agent you were given access to. No computer needed."
    static let demo = "Nothing to connect yet? Try a demo"
    static let onPhone = "Agents on this iPhone"
    static let onPhoneNote = "Agents this iPhone connects to itself, without your Mac."

    static let formTitle = "Connect an agent"
    static let formNote = "Whoever runs the agent gives you its address and its token. They then approve this iPhone once."
    static let keptNote = "The token is kept in this iPhone's Keychain, on this iPhone only. After the approval Pointe uses a token of this iPhone's own instead."
    static let reads = "Whoever runs the agent can read what you send it. Your conversation is separate from other people's by default, not private."
    static let nameField = "Name"
    static let urlField = "Address, like https://agent.example.com"
    static let agentField = "Agent id, if you were given one"
    static let tokenField = "Token"
    static let pasteNote = "Paste with the button: Pointe then clears the token from the clipboard."
    static let connect = "Connect"
    static let checking = "Connecting…"
    static let tokenSaved = "This iPhone already has the token for this address."

    static let pasteTitle = "Were you sent lines?"
    static let pasteLines = "Paste the lines here"
    static let useLines = "Use"
    static let pasteLinesNote = "One line per agent, starting with pointe://agent. They fill the form and send nothing."
    static let outside = "This came from a link outside Pointe. Check the address with whoever runs the agent before you enter a token."
    static let refusedTitle = "Not added"
    static let byHand = "Type one in instead"
    static func tokenFor(_ names: [String]) -> String { "Token for \(names.formatted(.list(type: .and)))" }
    static func connectAll(_ count: Int) -> String { count == 1 ? connect : "Connect \(count) agents" }
    static func refused(_ line: AgentLines.Refused) -> String { "\(line.name.isEmpty ? "Line \(line.line)" : line.name): \(line.why)" }

    static let wrongToken = "The agent refused this token. Check it, or ask for a new one."
    static let noToken = "Enter the token for this address."
    static let taken = "An agent here already has this name."
    static let locked = "The Keychain does not answer. Unlock this iPhone and try again."
    static let notKept = "This iPhone's Keychain did not keep it. Try again."

    static let waitTitle = "Waiting for approval"
    static let checkNow = "Check now"
    static let share = "Share the request"
    static func waitNote(_ name: String) -> String {
        "Send this to whoever runs \(name). This screen goes on by itself once they approve. It asks for read and write only."
    }

    static let tokenTitle = "Enter the token again"
    static let tokenNote = "The agent no longer accepts the token this iPhone has. Ask whoever runs it for the new one. Your conversation stays, and so does this iPhone's approval."
    static let readOnlyNote = "This iPhone is approved to read and not to send. Ask whoever runs the agent to approve it for operator.write."
    static let save = "Save"

    static let sample = "No agent yet? Try a sample one"
    static func empty(_ name: String) -> String { "Write to \(name). The conversation stays with the agent, so it goes on from here next time." }
    static func prompt(_ name: String) -> String { "Message \(name)" }
    static func working(_ name: String) -> String { "\(name) is working…" }
    static let stop = "Stop"
    static let again = "Try again"
    static let reconnecting = "Reconnecting. Your message stays in the field."
    static let remove = "Remove"
    static let none = "No agents yet."
    static func removeAsk(_ name: String) -> String {
        "Remove \(name) from this iPhone? Its token leaves the Keychain with the last agent at that address. The conversation stays with the agent."
    }
    static func removeReason(_ name: String) -> String { "Remove \(name) from this iPhone" }

    /// The address without its scheme and path: what tells two agents apart.
    static func place(_ url: String) -> String {
        guard let parts = URLComponents(string: url), let host = parts.host else { return url }
        return parts.port.map { "\(host):\($0)" } ?? host
    }

    static func state(_ state: AgentLinkState) -> String {
        switch state {
        case .idle, .connecting: "Connecting…"
        case .online: "Online"
        case .waiting: "Waiting for approval"
        case .readOnly: "Connected, not allowed to send"
        case .needsToken: "Needs the token again"
        case .locked: "Waiting for this iPhone's Keychain"
        case .offline: "Offline"
        }
    }
}

@MainActor
@Observable
final class AgentBook {
    enum Shown: Equatable {
        case list([PhoneAgent])
        /// The Keychain did not answer: what is there is not known.
        case locked
    }

    private(set) var shown: Shown = .list([])
    /// Why the last Remove did not go through.
    private(set) var problem: String?

    /// This iPhone's own agents. A paired computer's agents (GET /voice/agents) join the same list here, each marked with
    /// where it runs, when the two are merged; nothing is read from a computer today.
    var agents: [PhoneAgent] { if case .list(let agents) = shown { agents } else { [] } }

    @ObservationIgnored private let store: AgentStore
    @ObservationIgnored private let client: AgentClient
    @ObservationIgnored private let pace: AgentPace
    @ObservationIgnored private let dial: AgentDial
    @ObservationIgnored private let ownerCheck: (String) async throws -> Bool
    @ObservationIgnored private let refused = RefusedTokens()
    @ObservationIgnored private var record: AgentBookRecord?
    private var links: [String: AgentLink] = [:]
    @ObservationIgnored private var talks: [String: AgentTalk] = [:]
    @ObservationIgnored private var running = false

    init(vault: any AgentVault, client: AgentClient, pace: AgentPace = AgentPace(), dial: @escaping AgentDial,
         ownerCheck: @escaping (String) async throws -> Bool) {
        store = AgentStore(vault: vault)
        (self.client, self.pace, self.dial, self.ownerCheck) = (client, pace, dial, ownerCheck)
        load()
    }

    /// The app's own, made the first time a screen of agents opens.
    static let shared: AgentBook = {
        #if DEBUG  // UI tests: a gateway inside the app, and a store of its own (AgentStub.swift)
        if let stub = StubGateway.fromLaunch() {
            return AgentBook(vault: StubVault(), client: AgentClient(version: AppVersion.short), pace: AgentPace(approval: .seconds(1)),
                             dial: stub.dial, ownerCheck: { _ in true })
        }
        #endif
        return AgentBook(vault: KeychainAgentVault(), client: AgentClient(version: AppVersion.short), dial: GatewaySocket.dial) {
            try await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: $0)
        }
    }()

    /// The app is in front: read the list again if the Keychain did not answer, and connect.
    func resume() {
        running = true
        if record == nil { load() }
        links.values.forEach { $0.start() }
    }

    /// Behind another app iOS stops the connections anyway; the next `resume` makes new ones.
    func suspend() {
        running = false
        links.values.forEach { $0.stop() }
    }

    private func load() {
        switch store.book() {
        case .found(let kept): take(kept)
        case .absent: take(AgentBookRecord())
        case .unavailable: shown = .locked
        }
    }

    private func take(_ next: AgentBookRecord) {
        record = next
        shown = .list(next.agents)
        let addresses = Dictionary(next.agents.map { (AgentAddress.key($0.url), $0.url) }) { first, _ in first }
        for (key, link) in links where addresses[key] == nil {
            link.stop()
            links[key] = nil
        }
        for (id, talk) in talks where !next.agents.contains(where: { $0.id == id }) {
            talk.close()
            talks[id] = nil
        }
        for (key, url) in addresses where links[key] == nil {
            links[key] = AgentLink(url: url, store: store, client: client, refused: refused, pace: pace, dial: dial)
        }
        if running { links.values.forEach { $0.start() } }
    }

    /// The conversation with an agent, made once and kept while it is in the list.
    func talk(_ agent: PhoneAgent) -> AgentTalk? {
        if let talk = talks[agent.id] { return talk }
        guard let link = link(agent) else { return nil }
        let talk = AgentTalk(name: agent.name, key: agent.sessionKey, channel: link)
        talks[agent.id] = talk
        return talk
    }

    func link(_ agent: PhoneAgent) -> AgentLink? { links[AgentAddress.key(agent.url)] }
    func state(of agent: PhoneAgent) -> AgentLinkState { link(agent)?.state ?? .idle }

    /// Whether this iPhone has the token for the address already: agents at one address share it, and the approval.
    func hasToken(_ url: String) -> Bool { links[AgentAddress.key(AgentAddress.normalized(url))] != nil }

    /// Connects agents, each address checked once before anything is kept: accepted, or waiting for the approval. The
    /// answer is why each one left out was: its name and the words.
    func connect(_ drafts: [AgentDraft], tokens: [String: String]) async -> [String: String] {
        var out: [String: String] = [:], good: [AgentDraft] = [], names = Set(agents.map(\.id))
        for draft in drafts {
            let name = draft.name.trimmingCharacters(in: .whitespacesAndNewlines), url = AgentAddress.normalized(draft.url)
            let key = AgentAddress.key(url)
            if record == nil { out[draft.name] = AgentCopy.locked }
            else if let why = AgentNameRule.problem(name) ?? AgentAddress.problem(url) { out[draft.name] = why }
            else if names.contains(name.lowercased()) { out[draft.name] = AgentCopy.taken }
            else if links[key] == nil, tokens[key]?.isEmpty != false { out[draft.name] = AgentCopy.noToken }
            else {
                names.insert(name.lowercased())
                good.append(AgentDraft(name: name, url: url, agent: draft.agent.trimmingCharacters(in: .whitespacesAndNewlines)))
            }
        }
        var checked: [String: String?] = [:]
        for draft in good {
            let key = AgentAddress.key(draft.url)
            if links[key] == nil, checked[key] == nil {
                checked[key] = .some(await check(draft.url, token: (tokens[key] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)))
            }
            if let why = checked[key] ?? nil { out[draft.name] = why }
        }
        guard var next = record else { return out }
        next.agents += good.filter { out[$0.name] == nil }.map { PhoneAgent(name: $0.name, url: $0.url, agent: $0.agent, person: next.person) }
        guard next != record else { return out }
        guard store.save(next) else {
            for draft in good { out[draft.name] = AgentCopy.notKept }
            return out
        }
        take(next)
        return out
    }

    /// One connection with the token, kept nowhere until the gateway took it: then its record, with the key the
    /// request names, goes to the Keychain.
    private func check(_ url: String, token: String) async -> String? {
        let scratch = AgentStore(vault: MemoryAgentVault())
        // A key this address had (its last save of the list failed) is used again: it may be approved.
        var gateway = AgentGateway(url: url, shared: token)
        switch store.gateway(url) {
        case .found(var kept) where kept.identity != nil:
            kept.shared = token
            gateway = kept
        case .unavailable: return AgentCopy.locked
        default: break
        }
        guard scratch.save(gateway) else { return AgentCopy.notKept }
        let link = AgentLink(url: url, store: scratch, client: client, refused: refused, pace: pace, dial: dial)
        link.start()
        while [.idle, .connecting].contains(link.state), !Task.isCancelled { try? await Task.sleep(for: .milliseconds(20)) }
        link.stop()
        switch link.state {
        case .needsToken: return AgentCopy.wrongToken
        case .offline(let why): return why
        default: break
        }
        guard case .found(let kept) = scratch.gateway(url), store.save(kept) else { return AgentCopy.notKept }
        return nil
    }

    func remove(_ agent: PhoneAgent) async {
        problem = nil
        guard (try? await ownerCheck(AgentCopy.removeReason(agent.name))) == true, var next = record else { return }
        guard store.remove(agent.id, from: &next) else {
            problem = AgentCopy.notKept
            return
        }
        take(next)
    }
}
