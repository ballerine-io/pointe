import Foundation
import PointeKit

/// A sample agent inside the app: the conversation for somebody who has no agent, and for App Review. It answers with
/// fixed words, opens no connection and keeps nothing.
@MainActor
final class AgentSample: AgentChannel {
    let state: AgentLinkState = .online
    private var listeners: [UUID: (AgentLinkNews) -> Void] = [:]
    private var working: [String: Task<Void, Never>] = [:]

    static let name = "sample"
    static let reply = "This is a sample agent, so nothing you write leaves this iPhone. A real one answers here in its own words, "
        + "as it writes them, and goes on with the same conversation on your next visit."

    static func talk() -> AgentTalk { AgentTalk(name: name, key: "agent:main:pointe-sample", channel: AgentSample()) }

    func listen(_ heard: @escaping (AgentLinkNews) -> Void) -> UUID {
        let id = UUID()
        listeners[id] = heard
        return id
    }

    func unlisten(_ id: UUID) { listeners[id] = nil }

    func request(_ method: String, _ params: [String: JSONValue]) async throws -> JSONValue {
        let key = params["sessionKey"] ?? .null
        func say(_ event: String, _ run: String, _ more: [String: JSONValue]) {
            let payload = JSONValue.object(more.merging(["runId": .string(run), "sessionKey": key]) { $1 })
            listeners.values.forEach { $0(.event(event, payload)) }
        }
        switch method {
        case "chat.send":
            let run = params["idempotencyKey"]?.string ?? ""
            working[run] = Task {
                var said = ""
                for word in Self.reply.split(separator: " ") {
                    try? await Task.sleep(for: .milliseconds(45))
                    if Task.isCancelled { return }
                    said += (said.isEmpty ? "" : " ") + word
                    say("agent", run, ["stream": "assistant", "data": .object(["text": .string(said)])])
                }
                say("chat", run, ["state": "final"])
            }
            return .object(["runId": .string(run)])
        case "chat.abort":
            let run = params["runId"]?.string ?? ""
            working[run]?.cancel()
            say("chat", run, ["state": "aborted"])
        default: break
        }
        return .object(["messages": .array([])])
    }
}
