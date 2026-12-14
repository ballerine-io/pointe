import AppIntents
import PointeKit

// The intents the widget draws too are apps/ios/PointeShared/TalkIntents.swift, compiled into the widget extension. What
// only the app declares is here: the phrases Siri and Shortcuts offer, and "Talk to <agent>".

/// One of the Mac's agents, for "Talk to <agent>": its name, as the Mac last told this phone (PhoneTalk.agentNames).
struct AgentEntity: AppEntity {
    static let typeDisplayRepresentation = TypeDisplayRepresentation(name: "Agent")
    static let defaultQuery = AgentQuery()

    let id: String

    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(id)") }
}

struct AgentQuery: EntityQuery {
    @MainActor
    func entities(for identifiers: [String]) async throws -> [AgentEntity] {
        let known = TalkLaunchers.current?.agentNames() ?? []
        return identifiers.compactMap { DirectEntry.match($0, in: known) }.map(AgentEntity.init)
    }

    @MainActor
    func suggestedEntities() async throws -> [AgentEntity] {
        (TalkLaunchers.current?.agentNames() ?? []).map(AgentEntity.init)
    }
}

/// "Talk to mika" from Siri, Shortcuts or the Action button: Pointe opens in a direct conversation with that agent,
/// calling the Mac first if no call is up. Nothing is sent to the agent: your words reach it only once you speak.
struct TalkToAgentIntent: AppIntent {
    static let title: LocalizedStringResource = "Talk to an agent"  // DirectTalkCopy.intentTitle: the system reads a literal here
    static let description = IntentDescription("Open Pointe in a direct conversation with one of your agents.")
    static let openAppWhenRun = true

    @Parameter(title: "Agent") var agent: AgentEntity

    static var parameterSummary: some ParameterSummary { Summary("Talk to \(\.$agent)") }

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard let launcher = TalkLaunchers.current else { return .result(dialog: "\(TalkLaunchCopy.setUp).") }
        return .result(dialog: IntentDialog(stringLiteral: await launcher.talk(to: agent.id).said))
    }
}

struct PointeShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkIntent(), phrases: ["\(.applicationName): Talk", "Talk to \(.applicationName)"],
                    shortTitle: "Talk", systemImageName: "mic.fill")
        AppShortcut(intent: TalkToAgentIntent(), phrases: ["Talk to \(\.$agent) in \(.applicationName)",
                                                           "\(.applicationName): talk to \(\.$agent)"],
                    shortTitle: "Talk to an agent", systemImageName: "person.wave.2.fill")
    }
}
