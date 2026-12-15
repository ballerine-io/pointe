#if DEBUG
import Foundation
import PointeKit

/// OpenClaw's gateway as this app meets it, for the unit tests and for the UI tests in the Simulator (POINTE_STUB_GATEWAY):
/// no network and no real token. It keeps the rules of tests/agent_fakes.py's FakeOpenClaw for a connection from another
/// machine: the signature is checked, a device waits until it is approved, then gets a token of its own.
final class StubGateway: @unchecked Sendable {
    struct State: Codable {
        var shared = "made-up-agent-token"
        var requests: [String: String] = [:]  // device id -> its request id
        var approved: Set<String> = []
        var tokens: [String: String] = [:]    // device id -> its token
        var scopes = AgentConnect.scopes      // what an approval grants
        var history: [String: [Message]] = [:]  // session key -> its messages
        var asked = 0
        var clock = 1_795_734_223_000
    }

    struct Message: Codable {
        let role: String
        let text: String
        let at: Int
        let run: String
    }

    private let lock = NSRecursiveLock()
    private var held: State
    private var sockets: [StubSocket] = []
    private var sent: [JSONValue] = []
    private var running: [String: (key: String, text: String)] = [:]
    private var stopped: Set<String> = []
    private let saved: (State) -> Void
    /// Set by a test: the code every device token is refused with.
    var deviceRefusal: String?
    var down = false
    /// Approves a request by itself once it was asked for this many times (the UI tests).
    var approvesAfter: Int?
    /// What the agent says, piece by piece, and the time between two.
    var pieces = ["Booked: ", "seven o'clock, ", "two people."]
    var gap: Duration = .milliseconds(5)
    /// A turn waits here before its last piece, until `release`.
    var holds = false
    /// The connection drops after the first piece, and the turn ends while nobody is connected.
    var drops = false
    /// The next messages are lost: the connection goes before the gateway reads them.
    var loses = 0
    var refusesSend = false
    /// Connected, and answers no request.
    var mute = false
    /// Runs before a history is answered, after it was read.
    var beforeHistory: ((String) -> Void)?

    init(_ state: State = State(), saved: @escaping (State) -> Void = { _ in }) {
        held = state
        self.saved = saved
    }

    var state: State { lock.withLock { held } }
    var connects: [JSONValue] { lock.withLock { sent.filter { $0["method"]?.string == "connect" } } }
    func calls(_ method: String) -> [JSONValue] { lock.withLock { sent.filter { $0["method"]?.string == method }.compactMap { $0["params"] } } }

    /// How each connect proved itself: "shared" or "device".
    var proofs: [String] { connects.map { $0["params"]?["auth"]?["deviceToken"] == nil ? "shared" : "device" } }

    func change(_ edit: (inout State) -> Void) {
        lock.withLock { edit(&held); saved(held) }
    }

    func approveAll() { change { $0.approved.formUnion($0.requests.keys); $0.requests = [:] } }
    func rotate() { change { $0.tokens = $0.tokens.mapValues { _ in "rotated-\(UUID().uuidString)" } } }
    func removeDevices() { change { $0.approved = []; $0.tokens = [:] } }
    func release() { lock.withLock { holds = false } }
    func dropAll() { lock.withLock { defer { sockets = [] }; return sockets }.forEach { $0.close() } }

    /// The agent says something nobody here asked for.
    func announce(_ text: String, key: String) { finish(run: "cron-\(UUID().uuidString)", key: key, text: text) }

    @Sendable func dial(_ url: URL) -> any AgentSocket {
        let socket = StubSocket { [weak self] socket, text in self?.received(text, on: socket) }
        let up = lock.withLock { () -> Bool in
            if !down { sockets.append(socket) }
            return !down
        }
        if up { socket.arrive(Self.frame(event: "connect.challenge", ["nonce": "made-up-nonce", "ts": .int(1_795_734_223_229)])) } else { socket.close() }
        return socket
    }

    private static func frame(event: String, _ payload: [String: JSONValue]) -> String {
        JSONValue.object(["type": "event", "event": .string(event), "payload": .object(payload)]).json
    }

    private func broadcast(_ event: String, _ payload: [String: JSONValue]) {
        let text = Self.frame(event: event, payload)
        lock.withLock { sockets }.filter(\.admitted).forEach { $0.arrive(text) }
    }

    private func received(_ text: String, on socket: StubSocket) {
        guard let frame = JSONValue(json: text), let id = frame["id"]?.string, let method = frame["method"]?.string else { return }
        lock.withLock { sent.append(frame) }
        let params = frame["params"] ?? .null
        func answer(_ payload: [String: JSONValue]) {
            socket.arrive(JSONValue.object(["type": "res", "id": .string(id), "ok": true, "payload": .object(payload)]).json)
        }
        func refuse(_ code: String, _ details: [String: JSONValue] = [:], top: String = "INVALID_REQUEST") {
            let error: [String: JSONValue] = ["code": .string(top), "message": "refused", "details": .object(details.merging(["code": .string(code)]) { $1 })]
            socket.arrive(JSONValue.object(["type": "res", "id": .string(id), "ok": false, "error": .object(error)]).json)
        }
        if method == "connect" {
            switch admit(params) {
            case .success(let auth):
                socket.admitted = true
                answer(["type": "hello-ok", "protocol": 4, "auth": .object(auth), "policy": .object(["tickIntervalMs": 15_000])])
            case .failure(let no): refuse(no.code, no.details, top: no.code == "PAIRING_REQUIRED" ? "NOT_PAIRED" : "INVALID_REQUEST")
            }
            return
        }
        guard socket.admitted, !mute else { return }
        let key = params["sessionKey"]?.string ?? ""
        switch method {
        case "chat.send" where lock.withLock({ loses > 0 }):
            lock.withLock { loses -= 1 }
            dropAll()
        case "chat.send" where refusesSend: refuse("INVALID_REQUEST")
        case "chat.send":
            let run = params["idempotencyKey"]?.string ?? "", message = params["message"]?.string ?? ""
            let new = lock.withLock { () -> Bool in
                guard running[run] == nil, held.history[key]?.contains(where: { $0.run == run }) != true else { return false }
                running[run] = (key, "")
                return true
            }
            if new { add(Message(role: "user", text: message, at: tick(), run: run), to: key) }
            answer(["runId": .string(run), "status": new ? "started" : "in_flight"])
            if new { Task { await self.turn(run: run, key: key, asked: message) } }
        case "chat.abort":
            let run = params["runId"]?.string ?? ""
            lock.withLock { _ = stopped.insert(run); running[run] = nil }
            answer(["aborted": true])
            broadcast("chat", ["runId": .string(run), "sessionKey": .string(key), "seq": 9, "state": "aborted"])
        case "chat.history":
            let (messages, live) = lock.withLock { (held.history[key] ?? [], running.first { $0.value.key == key }) }
            var out: [String: JSONValue] = ["messages": .array(messages.map { m in
                .object(["role": .string(m.role), "content": .array([.object(["type": "text", "text": .string(m.text)])]), "timestamp": .int(m.at)])
            }), "sessionInfo": .object(["hasActiveRun": .bool(live != nil)])]
            beforeHistory?(key)
            beforeHistory = nil
            if let live { out["inFlightRun"] = .object(["runId": .string(live.key), "text": .string(live.value.text)]) }
            answer(out)
        default: refuse("UNKNOWN_METHOD")
        }
    }

    private struct No: Error { let code: String; var details: [String: JSONValue] = [:] }

    private func admit(_ params: JSONValue) -> Result<[String: JSONValue], No> {
        lock.withLock {
            guard let device = params["device"], let id = device["id"]?.string, let key = device["publicKey"]?.string, let nonce = device["nonce"]?.string,
                  case .int(let at)? = device["signedAt"], let client = params["client"], let token = params["auth"]?["token"]?.string,
                  let asked = params["scopes"]?.list?.compactMap(\.string) else { return .failure(No(code: "DEVICE_AUTH_INVALID")) }
            var who = AgentClient(version: client["version"]?.string ?? "")
            who.id = client["id"]?.string ?? ""
            who.mode = client["mode"]?.string ?? ""
            who.platform = client["platform"]?.string ?? ""
            who.deviceFamily = client["deviceFamily"]?.string
            let signed = AgentSignature.payload(deviceID: id, client: who, role: params["role"]?.string ?? "", scopes: asked, token: token, nonce: nonce, signedAt: at)
            guard nonce == "made-up-nonce", AgentSignature.verifies(device["signature"]?.string ?? "", of: signed, publicKey: key) else {
                return .failure(No(code: "DEVICE_AUTH_SIGNATURE_INVALID"))
            }
            if params["auth"]?["deviceToken"] != nil {
                if let deviceRefusal { return .failure(No(code: deviceRefusal)) }
                guard held.approved.contains(id), held.tokens[id] == token else { return .failure(No(code: "AUTH_DEVICE_TOKEN_MISMATCH")) }
                return .success(["role": "operator", "scopes": .strings(held.scopes), "deviceToken": .string(token)])
            }
            guard token == held.shared else { return .failure(No(code: "AUTH_TOKEN_MISMATCH")) }
            if !held.approved.contains(id) {
                held.asked += 1
                let request = held.requests[id] ?? "req-\(held.requests.count + 1)"
                held.requests[id] = request
                if let approvesAfter, held.asked >= approvesAfter { held.approved.insert(id); held.requests[id] = nil }
                saved(held)
                return .failure(No(code: "PAIRING_REQUIRED", details: ["requestId": .string(request), "deviceId": .string(id)]))
            }
            let issued = held.tokens[id] ?? "device-\(UUID().uuidString)"
            held.tokens[id] = issued
            saved(held)
            return .success(["role": "operator", "scopes": .strings(held.scopes), "deviceToken": .string(issued)])
        }
    }

    private func tick() -> Int { lock.withLock { held.clock += 1000; return held.clock } }
    private func add(_ message: Message, to key: String) { change { $0.history[key, default: []].append(message) } }

    private func turn(run: String, key: String, asked: String) async {
        broadcast("chat", ["runId": .string(run), "sessionKey": .string(key), "seq": 1, "state": "status", "phase": "starting_model"])
        let slow = asked.lowercased().contains("slowly"), drop = lock.withLock { drops } || asked.lowercased().contains("drop")
        let words = slow ? (1...60).map { "\($0), " } : pieces
        var said = ""
        for (n, piece) in words.enumerated() {
            try? await Task.sleep(for: slow ? .milliseconds(500) : gap)
            while lock.withLock({ holds }), n == words.count - 1 { try? await Task.sleep(for: .milliseconds(2)) }
            if lock.withLock({ stopped.contains(run) }) { return }
            said += piece
            lock.withLock { if running[run] != nil { running[run]?.text = said } }
            broadcast("agent", ["runId": .string(run), "sessionKey": .string(key), "seq": .int(n + 1), "stream": "assistant",
                                "data": .object(["delta": .string(piece), "text": .string(said)])])
            if drop, n == 0 { dropAll() }
        }
        finish(run: run, key: key, text: said)
    }

    private func finish(run: String, key: String, text: String) {
        let at = tick()
        add(Message(role: "assistant", text: text, at: at, run: run), to: key)
        lock.withLock { running[run] = nil }
        broadcast("chat", ["runId": .string(run), "sessionKey": .string(key), "seq": 99, "state": "final", "message": .object([
            "role": "assistant", "content": .array([.object(["type": "text", "text": .string(text)])]), "timestamp": .int(at)])])
    }
}

extension StubGateway {
    private static let key = "pointe.stub.gateway"

    /// POINTE_STUB_GATEWAY=fresh starts with nothing, =kept goes on from the launch before. It approves a request by
    /// itself at the twelfth time of asking, about ten seconds on; =approved is fresh, and approves at the first.
    static func fromLaunch() -> StubGateway? {
        guard let how = ProcessInfo.processInfo.environment["POINTE_STUB_GATEWAY"] else { return nil }
        if how != "kept" {
            UserDefaults.standard.removeObject(forKey: key)
            StubVault.clear()
        }
        let kept = UserDefaults.standard.data(forKey: key).flatMap { try? JSONDecoder().decode(State.self, from: $0) }
        let stub = StubGateway(kept ?? State()) { UserDefaults.standard.set(try? JSONEncoder().encode($0), forKey: key) }
        stub.approvesAfter = how == "approved" ? 1 : 12
        stub.gap = .milliseconds(200)
        return stub
    }
}

/// The stand-in's made-up tokens, where a relaunch finds them: an unsigned app in the Simulator has no Keychain.
struct StubVault: AgentVault {
    private static let key = "pointe.stub.vault"
    static func clear() { UserDefaults.standard.removeObject(forKey: key) }
    private var items: [String: Data] { UserDefaults.standard.dictionary(forKey: Self.key) as? [String: Data] ?? [:] }

    func read(_ account: String) -> AgentRead<Data> { items[account].map { .found($0) } ?? .absent }
    func write(_ data: Data, _ account: String) -> Bool { set(data, account) }
    func delete(_ account: String) -> Bool { set(nil, account) }

    private func set(_ data: Data?, _ account: String) -> Bool {
        var next = items
        next[account] = data
        UserDefaults.standard.set(next, forKey: Self.key)
        return true
    }
}

/// One connection to it: what arrives waits until it is read.
final class StubSocket: AgentSocket, @unchecked Sendable {
    private let lock = NSLock()
    private var waiting: [String] = []
    private var reader: CheckedContinuation<String, any Error>?
    private var closed = false
    private var passed = false
    private let sent: @Sendable (StubSocket, String) -> Void

    init(sent: @escaping @Sendable (StubSocket, String) -> Void) { self.sent = sent }

    var admitted: Bool { get { lock.withLock { passed } } set { lock.withLock { passed = newValue } } }

    func arrive(_ text: String) {
        let reader = lock.withLock { () -> CheckedContinuation<String, any Error>? in
            guard !closed else { return nil }
            defer { self.reader = nil }
            if self.reader == nil { waiting.append(text) }
            return self.reader
        }
        reader?.resume(returning: text)
    }

    func send(_ text: String) async throws {
        if lock.withLock({ closed }) { throw URLError(.networkConnectionLost) }
        sent(self, text)
    }

    func receive() async throws -> String {
        try await withCheckedThrowingContinuation { reader in
            let ready = lock.withLock { () -> Result<String, any Error>? in
                if !waiting.isEmpty { return .success(waiting.removeFirst()) }
                if closed { return .failure(URLError(.networkConnectionLost)) }
                self.reader = reader
                return nil
            }
            if let ready { reader.resume(with: ready) }
        }
    }

    func close() {
        let reader = lock.withLock { () -> CheckedContinuation<String, any Error>? in
            closed = true
            defer { self.reader = nil }
            return self.reader
        }
        reader?.resume(throwing: URLError(.networkConnectionLost))
    }
}
#endif
