import Foundation
import Observation
import PointeKit

/// One WebSocket to a gateway, as text frames. `receive` throws once the connection is gone.
protocol AgentSocket: AnyObject, Sendable {
    func send(_ text: String) async throws
    func receive() async throws -> String
    func close()
}

typealias AgentDial = @Sendable (URL) -> any AgentSocket

/// The real one: the system's own certificate checks, no cookies, nothing cached, and no redirect followed. The connect
/// frame carries a token, so it goes to the address the person typed and to no server that address names.
final class GatewaySocket: NSObject, AgentSocket, URLSessionTaskDelegate, @unchecked Sendable {
    private var session: URLSession!
    private var task: URLSessionWebSocketTask!

    static let dial: AgentDial = { GatewaySocket($0) }

    private init(_ url: URL) {
        super.init()
        let settings = URLSessionConfiguration.ephemeral
        settings.httpCookieStorage = nil
        settings.urlCache = nil
        session = URLSession(configuration: settings, delegate: self, delegateQueue: nil)
        task = session.webSocketTask(with: url)
        task.maximumMessageSize = 26_214_400  // the gateway's own maxPayload: a long history is one frame
        task.resume()
    }

    func send(_ text: String) async throws { try await task.send(.string(text)) }

    func receive() async throws -> String {
        switch try await task.receive() {
        case .string(let text): text
        case .data(let data): String(decoding: data, as: UTF8.self)
        @unknown default: ""
        }
    }

    func close() {
        task.cancel(with: .goingAway, reason: nil)
        session.invalidateAndCancel()  // a session keeps its delegate until it is invalidated
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

/// The waits of a link. `approval`: while somebody has to approve this device; a request there lasts five minutes after
/// the last time it was asked for, and OpenClaw locks an address out after ten refusals in a minute. `refused`: after the
/// shared token was refused, which only a person can change.
struct AgentPace: Sendable {
    var first: Duration = .seconds(1)
    var longest: Duration = .seconds(30)
    var approval: Duration = .seconds(7)
    var refused: Duration = .seconds(300)
    var hello: Duration = .seconds(10)
    var request: Duration = .seconds(20)
}

/// Device tokens a gateway turned down since the app started. They are never sent again, whatever the Keychain kept.
@MainActor
final class RefusedTokens {
    fileprivate(set) var tokens: Set<String> = []
}

enum AgentLinkState: Equatable {
    case idle, connecting, online
    /// Its owner has to approve this iPhone: the request to name, and this device's id.
    case waiting(request: String, device: String)
    /// Connected, and allowed to read only.
    case readOnly
    /// The token was refused, or there is none.
    case needsToken
    /// The Keychain does not answer: read again, and nothing sent meanwhile.
    case locked
    case offline(String)
}

enum AgentLinkError: Error, Equatable {
    /// No connection now, or it went while waiting for the answer: whether the request arrived is not known.
    case away
    case refused(String)
}

enum AgentLinkNews {
    case online, away
    case event(String, JSONValue)
}

/// This iPhone's connection to one gateway, kept up while the app is in front: every agent at that address uses it.
@MainActor
@Observable
final class AgentLink {
    let url: String
    private(set) var state: AgentLinkState = .idle

    @ObservationIgnored private let store: AgentStore
    @ObservationIgnored private let client: AgentClient
    @ObservationIgnored private let refused: RefusedTokens
    @ObservationIgnored private let pace: AgentPace
    @ObservationIgnored private let dial: AgentDial
    /// The record once it was read. Kept, so a phone that locks, or a write the Keychain refuses, changes nothing here.
    @ObservationIgnored private var gateway: AgentGateway?
    @ObservationIgnored private var unsaved = false
    /// Connects send the shared token until one is accepted: the device token no longer covers what this app asks for.
    @ObservationIgnored private var sharedNext = false
    @ObservationIgnored private var loop: Task<Void, Never>?
    @ObservationIgnored private var socket: (any AgentSocket)?
    @ObservationIgnored private var pending: [String: CheckedContinuation<JSONValue, any Error>] = [:]
    @ObservationIgnored private var listeners: [UUID: (AgentLinkNews) -> Void] = [:]

    init(url: String, store: AgentStore, client: AgentClient, refused: RefusedTokens, pace: AgentPace = AgentPace(), dial: @escaping AgentDial) {
        (self.url, self.store, self.client, self.refused, self.pace, self.dial) = (url, store, client, refused, pace, dial)
    }

    func start() {
        guard loop == nil else { return }
        loop = Task { [weak self] in await self?.run() }
    }

    func stop() {
        loop?.cancel()
        loop = nil
        hangUp()
        if state == .online || state == .connecting { state = .idle }
    }

    /// Tries at once: the app is in front again, or the person asked.
    func retry() {
        stop()
        start()
    }

    func listen(_ heard: @escaping (AgentLinkNews) -> Void) -> UUID {
        let id = UUID()
        listeners[id] = heard
        return id
    }

    func unlisten(_ id: UUID) { listeners[id] = nil }

    /// The token typed again: it alone is replaced. The device key, its approval and the conversations stay. False when
    /// the Keychain did not answer or did not keep it.
    func enter(token: String) -> Bool {
        var next: AgentGateway
        switch gateway.map(AgentRead.found) ?? store.gateway(url) {
        case .unavailable: return false
        case .absent: next = AgentGateway(url: url, shared: token)
        case .found(let kept):
            next = kept.identity == nil ? AgentGateway(url: url, shared: token) : kept
            next.shared = token
        }
        guard store.save(next) else { return false }
        (gateway, unsaved) = (next, false)
        state = .connecting  // not "needs the token" while this one is tried
        retry()
        return true
    }

    func request(_ method: String, _ params: [String: JSONValue]) async throws -> JSONValue {
        guard state == .online, let socket else { throw AgentLinkError.away }
        return try await ask(socket, method, within: pace.request) { .object(["type": "req", "id": .string($0), "method": .string(method), "params": .object(params)]) }
    }

    // MARK: the loop

    private func run() async {
        var wait = pace.first
        while !Task.isCancelled {
            let was = state
            if was == .idle { state = .connecting }
            let pause = await once()
            if Task.isCancelled { return }
            hangUp()
            switch pause {
            case .stop:
                loop = nil
                return
            case .after(let fixed):
                wait = pace.first
                try? await Task.sleep(for: fixed)
            case .backOff(let afresh):
                if afresh { wait = pace.first }
                try? await Task.sleep(for: wait)
                wait = min(wait * 2, pace.longest)
            }
        }
    }

    private enum Pause {
        case stop
        case after(Duration)
        /// `afresh`: the connection had been up.
        case backOff(afresh: Bool)
    }

    /// One connection, from the dial until it ends, and how long to wait before the next.
    private func once() async -> Pause {
        if gateway == nil {
            switch store.gateway(url) {
            case .found(let kept): gateway = kept
            case .absent:
                state = .needsToken
                return .stop
            case .unavailable:
                state = .locked
                return .backOff(afresh: false)
            }
        }
        guard var gateway, let identity = gateway.identity, let address = AgentAddress.socket(url) else {
            state = .needsToken
            return .stop
        }
        if unsaved { unsaved = !store.save(gateway) }
        let proof = gateway.proof(sharedNext: sharedNext, refused: refused.tokens)
        let socket = dial(address)
        self.socket = socket
        let grant: AgentGrant
        do {
            guard let challenge = try await challenge(on: socket) else { throw AgentRefusal.protocolVersion }
            guard let frame = AgentConnect.frame(id: "connect", proof: proof, identity: identity, client: client, challenge: challenge) else { throw AgentRefusal.signature }
            try await socket.send(frame.json)
            grant = try await hello(on: socket, proof: proof)
        } catch let refusal as AgentRefusal {
            return Task.isCancelled ? .stop : after(refusal, sent: proof)
        } catch {
            if !Task.isCancelled { state = .offline(Self.words(error)) }
            return .backOff(afresh: false)
        }
        if Task.isCancelled { return .stop }
        if !refused.tokens.contains(grant.deviceToken ?? ""), gateway.keep(grant) {
            self.gateway = gateway
            unsaved = !store.save(gateway)
        }
        guard grant.maySend else {
            // The shared token next: it makes a request for what is missing, which the agent's owner can approve.
            sharedNext = true
            state = .readOnly
            return .after(pace.refused)
        }
        sharedNext = false
        state = .online
        tell(.online)
        await read(socket, tick: grant.tick)
        if Task.isCancelled { return .stop }
        state = .offline("The connection dropped.")
        return .backOff(afresh: true)
    }

    private func after(_ refusal: AgentRefusal, sent proof: AgentConnect.Proof) -> Pause {
        switch refusal {
        case .pairing(let request, let device):
            state = .waiting(request: request, device: device)
            return .after(pace.approval)
        case .deviceTokenGone:
            if case .device(let token) = proof { refused.tokens.insert(token) }
            gateway?.dropDeviceToken()
            if let gateway { unsaved = !store.save(gateway) }
            state = .offline("The agent asked this iPhone to connect again.")
            return .after(pace.first)
        case .tokenRefused:
            state = .needsToken
            return .after(pace.refused)
        case .scopesChanged:
            sharedNext = true
            state = .offline("What this iPhone may do on the agent changed. Pointe asks for the approval again.")
            return .after(pace.first)
        case .signature: state = .offline("The agent did not accept this app's signature. Update Pointe.")
        case .protocolVersion: state = .offline("This agent runs a version of OpenClaw that Pointe cannot talk to. Update OpenClaw or Pointe.")
        case .other(let code): state = .offline("The agent refused the connection\(code.isEmpty ? "" : " (\(code))").")
        }
        return .backOff(afresh: false)
    }

    /// The gateway speaks first. Nil: something answered, and not with a gateway's question.
    private func challenge(on socket: any AgentSocket) async throws -> AgentChallenge? {
        JSONValue(json: try await receive(socket, within: pace.hello)).flatMap(AgentChallenge.init)
    }

    private func hello(on socket: any AgentSocket, proof: AgentConnect.Proof) async throws -> AgentGrant {
        while true {
            guard let frame = JSONValue(json: try await receive(socket, within: pace.hello)), frame["type"] == "res", frame["id"] == "connect" else { continue }
            guard frame["ok"]?.isTrue == true, let payload = frame["payload"] else { throw AgentRefusal(frame["error"], sent: proof) }
            return AgentGrant(payload)
        }
    }

    private func read(_ socket: any AgentSocket, tick: TimeInterval) async {
        while !Task.isCancelled, let text = try? await receive(socket, within: .seconds(tick * 2)) {
            if Task.isCancelled { return }
            guard let frame = JSONValue(json: text) else { continue }
            if let event = frame["event"]?.string {
                tell(.event(event, frame["payload"] ?? .null))
            } else if let id = frame["id"]?.string, let asked = pending.removeValue(forKey: id) {
                if frame["ok"]?.isTrue == true { asked.resume(returning: frame["payload"] ?? .null) }
                else { asked.resume(throwing: AgentLinkError.refused(frame["error"]?["code"]?.string ?? "")) }
            }
        }
    }

    /// Silence for longer than `limit` ends the connection: a phone that changed networks is told nothing.
    private func receive(_ socket: any AgentSocket, within limit: Duration) async throws -> String {
        let watch = Task.detached {
            try await Task.sleep(for: limit)
            socket.close()
        }
        defer { watch.cancel() }
        return try await socket.receive()
    }

    private func ask(_ socket: any AgentSocket, _ method: String, within limit: Duration, _ frame: (String) -> JSONValue) async throws -> JSONValue {
        let id = UUID().uuidString, text = frame(id).json
        let late = Task { [weak self] in
            try await Task.sleep(for: limit)
            self?.pending.removeValue(forKey: id)?.resume(throwing: AgentLinkError.away)
        }
        defer { late.cancel() }
        return try await withCheckedThrowingContinuation { asked in
            pending[id] = asked
            Task { [weak self] in
                do { try await socket.send(text) } catch { self?.pending.removeValue(forKey: id)?.resume(throwing: AgentLinkError.away) }
            }
        }
    }

    private func hangUp() {
        socket?.close()
        guard socket != nil else { return }
        socket = nil
        let asked = pending
        pending = [:]
        asked.values.forEach { $0.resume(throwing: AgentLinkError.away) }
        tell(.away)
    }

    private func tell(_ news: AgentLinkNews) { listeners.values.forEach { $0(news) } }

    private static func words(_ error: any Error) -> String {
        switch (error as? URLError)?.code {
        case .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .secureConnectionFailed:
            "Its certificate is not one this iPhone trusts."
        case .badServerResponse: "That address does not answer as an OpenClaw gateway."
        case .notConnectedToInternet: "This iPhone is offline."
        default: "Not reachable. Check the address, and that this iPhone is on its network."
        }
    }
}
