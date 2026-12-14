import Observation
import PointeKit
import SwiftUI
import UserNotifications

// "<agent> replied" (docs/design/agents.md): an agent answered while no call was up. The notification names the agent
// and nothing more (alerts.py); a tap on it opens its replies here, and reading them counts as hearing them on the Mac.

extension API {
    struct AgentReplies: Decodable, Equatable {
        let agent: String
        let replies: [AgentReply]
    }

    struct AgentReply: Decodable, Equatable {
        let text: String
        var at: String? = nil
    }

}

enum AgentReplyCopy {
    static func title(_ name: String) -> String { "\(name) replied" }
    static let reading = "Reading the reply…"
    static let none = "No reply waits."
    static let unreachable = "The Mac did not answer. Try again in a moment."
}

/// Which tap opens an agent's replies. Pure, so it is tested without a notification center.
enum AlertOpen {
    static let agentReplyKind = "agent_reply"

    /// The agent whose replies a tap on "<agent> replied" opens; nil for an action or any other notification.
    static func agentReply(action: String, userInfo: [AnyHashable: Any]) -> String? {
        guard action == UNNotificationDefaultActionIdentifier, userInfo["kind"] as? String == agentReplyKind,
              let session = userInfo["session"] as? String, !session.isEmpty else { return nil }
        return session
    }
}

struct AgentName: Identifiable, Equatable { let id: String }

/// The agent a tap asked for: set by AlertCenter, which may run before any screen is up, and shown by the call screen.
@MainActor @Observable
final class AgentReplyOpener {
    static let shared = AgentReplyOpener()
    var agent: AgentName?
    /// A tap on a reply a machine posted (several machines): the root switches to it, then opens the agent there.
    var elsewhere: ReplyElsewhere?
}

/// The machine's key as the notification carried it, and the agent that replied.
struct ReplyElsewhere: Equatable {
    let machine: String
    let agent: String
}

extension Demo {
    /// A made-up reply, nothing sent: for screenshots and UI tests (`-sheet agentReply`).
    static func agentReplies(_ name: String) async throws -> API.AgentReplies {
        API.AgentReplies(agent: name, replies: [
            API.AgentReply(text: "Friday is clear until 2 pm. Your dentist appointment moved to Monday at 9."),
            API.AgentReply(text: "The flight to Lisbon is on time and the hotel confirmed late check-in."),
        ])
    }
}

/// Sits behind the call screen and opens the replies a notification asked for.
struct AgentReplyPresenter: View {
    let load: ((String) async throws -> API.AgentReplies)?
    /// "Talk to <agent>" under its replies: the conversation with it, once this sheet has closed.
    var talk: ((String) -> Void)? = nil
    @State private var next: String?

    var body: some View {
        @Bindable var opener = AgentReplyOpener.shared
        Color.clear.sheet(item: $opener.agent, onDismiss: { if let name = next { next = nil; talk?(name) } }) { a in
            AgentReplySheet(name: a.id, load: load, talk: talk == nil ? nil : { next = a.id }).presentationDetents([.large]).sheetSurface()
        }
    }
}

struct AgentReplySheet: View {
    let name: String
    let load: ((String) async throws -> API.AgentReplies)?
    var talk: (() -> Void)? = nil
    @State private var replies: [API.AgentReply]?
    @State private var problem: String?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            BrandForm {
                Section {
                    if let replies, !replies.isEmpty {
                        ForEach(Array(replies.enumerated()), id: \.offset) { _, r in
                            Links.text(r.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                                .readingDirection(of: r.text)
                                .accessibilityIdentifier("agentReplyText")
                        }
                    } else if replies != nil {
                        Text(AgentReplyCopy.none).foregroundStyle(Brand.muted).accessibilityIdentifier("agentReplyNone")
                    } else if let problem {
                        Text(problem).foregroundStyle(Brand.accent).accessibilityIdentifier("agentReplyProblem")
                    } else {
                        Text(AgentReplyCopy.reading).foregroundStyle(Brand.muted)
                    }
                }
                if let talk {  // from here into the conversation: nothing is sent to it until the owner speaks
                    Section {
                        Button { dismiss(); talk() } label: { Label(DirectTalkCopy.talkTo(name), systemImage: "mic.fill") }
                            .accessibilityIdentifier("agentReplyTalk")
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .environment(\.openURL, Links.openAction)
            .sheetTitle(AgentReplyCopy.title(name))
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .task {
                guard let load else { replies = []; return }
                do { replies = try await load(name).replies } catch { problem = AgentReplyCopy.unreachable }
            }
        }
    }
}
