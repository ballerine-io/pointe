import Foundation
import Observation
import PointeKit

/// What a conversation needs of a connection: AgentLink's, or the sample agent's.
@MainActor
protocol AgentChannel: AnyObject {
    var state: AgentLinkState { get }
    func request(_ method: String, _ params: [String: JSONValue]) async throws -> JSONValue
    func listen(_ heard: @escaping (AgentLinkNews) -> Void) -> UUID
    func unlisten(_ id: UUID)
}

extension AgentLink: AgentChannel {}

/// The text conversation with one agent. It outlives its screen, so a reply that comes while another one is open is
/// there; after every reconnect the gateway's own record settles what this phone missed.
@MainActor
@Observable
final class AgentTalk {
    let name: String
    private(set) var transcript: AgentTranscript
    /// The record is being read for the first time: an empty screen is not yet an empty conversation.
    private(set) var loading = false
    private(set) var problem: String?

    @ObservationIgnored private let channel: any AgentChannel
    @ObservationIgnored private var listener: UUID?
    /// What the gateway says while its record is read: applied after it.
    @ObservationIgnored private var heard: [(name: String, payload: JSONValue)]?
    @ObservationIgnored private var reading = 0
    @ObservationIgnored private var wentOut: [String: ContinuousClock.Instant] = [:]

    /// A message that may not have arrived goes again by itself within this time, with the same key, so the gateway
    /// answers it once. Later it waits for a tap: words from an hour ago may no longer be meant.
    static let resendFor: Duration = .seconds(120)
    static let notArrived = "This may not have arrived."
    static let refused = "The agent did not take this."
    static let noHistory = "The earlier messages could not be read."

    init(name: String, key: String, channel: any AgentChannel) {
        self.name = name
        self.channel = channel
        transcript = AgentTranscript(key: key)
        listener = channel.listen { [weak self] in self?.hear($0) }
        if channel.state == .online { read() }
    }

    var state: AgentLinkState { channel.state }

    func close() {
        if let listener { channel.unlisten(listener) }
        listener = nil
    }

    private func hear(_ news: AgentLinkNews) {
        switch news {
        case .online: read()
        case .away: break
        case .event(let name, let payload):
            if heard != nil { heard?.append((name, payload)) } else { transcript.event(name, payload) }
        }
    }

    private func read() {
        reading += 1
        let mine = reading
        heard = []
        loading = transcript.lines.isEmpty
        Task {
            do {
                let record = try await channel.request("chat.history", ["sessionKey": .string(transcript.key), "limit": 200])
                guard mine == reading else { return }
                transcript.history(record, heard: heard ?? [])
                (heard, loading, problem) = (nil, false, nil)
                settle()
            } catch {
                guard mine == reading else { return }
                for (name, payload) in heard ?? [] { transcript.event(name, payload) }
                (heard, loading) = (nil, false)
                if case AgentLinkError.refused = error { problem = Self.noHistory }
                // Still connected, so no reconnect will read the record again: the person decides.
                if channel.state == .online { transcript.unsettled.compactMap(\.run).forEach { transcript.failed(run: $0, Self.notArrived) } }
            }
        }
    }

    /// The record did not have these: they did not arrive, or it was written a moment too early. The same key is safe.
    private func settle() {
        for line in transcript.unsettled {
            guard let run = line.run else { continue }
            if let at = wentOut[run], ContinuousClock.now - at < Self.resendFor {
                transcript.resending(line.id, run: run)
                deliver(line.text, run: run)
            } else {
                transcript.failed(run: run, Self.notArrived)
            }
        }
    }

    /// False when there is no connection: the words stay in the field.
    @discardableResult
    func send(_ text: String) -> Bool {
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, channel.state == .online else { return false }
        let run = "pointe-\(UUID().uuidString.lowercased())"
        wentOut[run] = .now
        transcript.sending(run: run, text: words)
        deliver(words, run: run)
        return true
    }

    /// "Try again" on a message that did not go: a message of its own.
    func again(_ line: AgentTranscript.Line) {
        guard channel.state == .online, case .failed = line.state else { return }
        let run = "pointe-\(UUID().uuidString.lowercased())"
        wentOut[run] = .now
        transcript.resending(line.id, run: run)
        deliver(line.text, run: run)
    }

    private func deliver(_ words: String, run: String) {
        Task {
            do {
                let got = try await channel.request("chat.send", ["sessionKey": .string(transcript.key), "message": .string(words), "idempotencyKey": .string(run)])
                transcript.sent(run: run, as: got["runId"]?.string ?? run)
            } catch AgentLinkError.refused {
                transcript.failed(run: run, Self.refused)
            } catch {
                transcript.unsure(run: run)
                if channel.state == .online { read() }  // no answer, and the connection stayed: no reconnect will settle it
            }
        }
    }

    func stop() {
        for run in transcript.active {
            Task { _ = try? await channel.request("chat.abort", ["sessionKey": .string(transcript.key), "runId": .string(run)]) }
        }
    }
}
