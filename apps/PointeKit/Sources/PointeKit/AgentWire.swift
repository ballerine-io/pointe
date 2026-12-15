import CryptoKit
import Foundation

// An OpenClaw agent, as the iPhone app talks to it with no computer between: the address it may use, the device
// identity it signs with, the connect frame, and what each refusal means. Rules only, no I/O. They are the daemon's
// (pointe/agents.py, pointe/harnesses/openclaw.py, openclaw_device.py): tests/fixtures/agent_contract.json holds the
// two to the same answers.

extension JSONValue {
    /// A frame the gateway sent; nil when it is not JSON.
    public init?(json text: String) {
        guard let any = try? JSONSerialization.jsonObject(with: Data(text.utf8), options: [.fragmentsAllowed]) else { return nil }
        self = JSONValue(any)
    }

    private init(_ any: Any) {
        switch any {
        case let v as String: self = .string(v)
        case let v as NSNumber where CFGetTypeID(v) == CFBooleanGetTypeID(): self = .bool(v.boolValue)
        case let v as NSNumber where CFNumberIsFloatType(v): self = .double(v.doubleValue)
        case let v as NSNumber: self = .int(v.intValue)
        case let v as [Any]: self = .array(v.map { JSONValue($0) })
        case let v as [String: Any]: self = .object(v.mapValues { JSONValue($0) })
        default: self = .null
        }
    }

    public var json: String {
        (try? JSONSerialization.data(withJSONObject: any, options: [.sortedKeys, .fragmentsAllowed])).map { String(decoding: $0, as: UTF8.self) } ?? "null"
    }

    public subscript(key: String) -> JSONValue? {
        guard case .object(let fields) = self, let value = fields[key], value != .null else { return nil }
        return value
    }

    public var string: String? { if case .string(let v) = self { v } else { nil } }
    public var isTrue: Bool { self == .bool(true) }
    public var list: [JSONValue]? {
        switch self {
        case .array(let v): v
        case .strings(let v): v.map { .string($0) }
        default: nil
        }
    }
    public var number: Double? {
        switch self {
        case .int(let v): Double(v)
        case .double(let v): v
        default: nil
        }
    }
}

/// Where an agent is: https anywhere, plain http only to this device or a private network (agents.py `url_problem`).
/// The token goes over this connection, so over plain http on the internet anyone on the path could read it.
public enum AgentAddress {
    public static let notHTTP = "The address must be an http or https URL."
    public static let plain = "Plain http only to this machine or a private network: use https for an agent on the internet."
    public static let credential = "Put the credential in its own field, not in the address."

    /// An address typed without a scheme ("192.168.1.20:18789") is http: what a gateway serves by itself.
    public static func normalized(_ typed: String) -> String {
        let url = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        return url.isEmpty || url.contains("://") ? url : "http://" + url
    }

    /// Why `url` (normalized) cannot be an agent's address, or nil.
    public static func problem(_ url: String) -> String? {
        guard url.count <= 300, let parts = URLComponents(string: url), let scheme = parts.scheme?.lowercased(),
              scheme == "http" || scheme == "https", let host = host(parts) else { return notHTTP }
        // A dashboard's link carries the token after ? or #: never kept in an address, which a screen shows.
        if parts.user != nil || parts.password != nil || parts.query != nil || parts.fragment != nil { return credential }
        if scheme == "http", !isPrivate(host) { return plain }
        return nil
    }

    /// The gateway's WebSocket at that address; nil when the address has a problem.
    public static func socket(_ url: String) -> URL? {
        guard problem(url) == nil, var parts = URLComponents(string: url) else { return nil }
        parts.scheme = parts.scheme?.lowercased() == "https" ? "wss" : "ws"
        while parts.path.hasSuffix("/") { parts.path.removeLast() }
        return parts.url
    }

    /// One form for one gateway, however it was typed: its token, its key and its approval are kept once.
    public static func key(_ url: String) -> String {
        guard var parts = URLComponents(string: url), let scheme = parts.scheme?.lowercased(), let host = parts.host?.lowercased() else { return url }
        parts.scheme = scheme
        parts.host = host
        if parts.port == (scheme == "https" ? 443 : 80) { parts.port = nil }
        while parts.path.hasSuffix("/") { parts.path.removeLast() }
        return parts.string ?? url
    }

    private static func host(_ parts: URLComponents) -> String? {
        guard var host = parts.host?.lowercased(), !host.isEmpty else { return nil }
        if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
        return host.isEmpty ? nil : host
    }

    /// A name or address no one on the internet can reach: this device, the LAN, a Twingate alias, Tailscale.
    static func isPrivate(_ host: String) -> Bool {
        if let v4 = IPv4(host) { return v4.isPrivate }
        if let v6 = IPv6(host) { return v6.isPrivate }
        // An address written as one number (134744072 is 8.8.8.8) is no name.
        if host.wholeMatch(of: /[0-9]+|0x[0-9a-f]+/) != nil { return false }
        return [".local", ".internal", ".ts.net"].contains { host.hasSuffix($0) } || host.wholeMatch(of: /[a-z0-9-]+/) != nil
    }

    private struct IPv4 {
        let value: UInt32

        init?(_ text: String) {
            var address = in_addr()
            guard inet_pton(AF_INET, text, &address) == 1 else { return nil }
            value = UInt32(bigEndian: address.s_addr)
        }

        init(value: UInt32) { self.value = value }

        /// Python's `ipaddress` is_private and is_loopback, and 100.64.0.0/10 (Tailscale, Twingate).
        private static let ranges: [(UInt32, Int)] = [
            (0x0000_0000, 8), (0x0A00_0000, 8), (0x6440_0000, 10), (0x7F00_0000, 8), (0xA9FE_0000, 16), (0xAC10_0000, 12),
            (0xC000_0200, 24), (0xC0A8_0000, 16), (0xC612_0000, 15), (0xC633_6400, 24), (0xCB00_7100, 24), (0xF000_0000, 4),
        ]

        var isPrivate: Bool { Self.ranges.contains { value >> (32 - $0.1) == $0.0 >> (32 - $0.1) } }
    }

    private struct IPv6 {
        let bytes: [UInt8]

        init?(_ text: String) {
            var address = in6_addr()
            guard inet_pton(AF_INET6, text, &address) == 1 else { return nil }
            bytes = withUnsafeBytes(of: &address) { Array($0) }
        }

        var isPrivate: Bool {
            if bytes.dropLast().allSatisfy({ $0 == 0 }) && bytes[15] <= 1 { return true }  // :: and ::1
            if bytes[0] & 0xFE == 0xFC { return true }                                      // fc00::/7
            if bytes[0] == 0xFE && bytes[1] & 0xC0 == 0x80 { return true }                  // fe80::/10
            if bytes.prefix(10).allSatisfy({ $0 == 0 }) && bytes[10] == 0xFF && bytes[11] == 0xFF {  // ::ffff:a.b.c.d
                return IPv4(value: bytes.suffix(4).reduce(0) { $0 << 8 | UInt32($1) }).isPrivate
            }
            return false
        }
    }
}

public enum AgentNameRule {
    public static let rule = "A name is 1 to 30 letters, digits, spaces or dashes, starting with a letter."

    /// Why an agent cannot be called `name`, or nil (agents.py `name_problem`).
    public static func problem(_ name: String) -> String? {
        name.trimmingCharacters(in: .whitespacesAndNewlines).wholeMatch(of: /[A-Za-z][\w \-]{0,29}/) == nil ? rule : nil
    }
}

/// The conversation on the gateway: one per person, so two people who give an agent the same name do not share one, and
/// one person's devices can. Separate, not private: anyone with access to the agent can open it.
public enum AgentConversationKey {
    /// 32 random hex digits: names a conversation and opens nothing (agents.py `person_id`).
    public static func newPerson() -> String {
        (0..<16).map { _ in String(format: "%02x", UInt8.random(in: .min ... .max)) }.joined()
    }

    public static func isPerson(_ id: String) -> Bool { id.wholeMatch(of: /[0-9a-f]{32}/) != nil }
    public static func own(person: String) -> String { "pointe-\(person.prefix(12))" }
    public static func key(agent: String, conversation: String) -> String { "agent:\(agent.isEmpty ? "main" : agent):\(conversation)" }
}

/// This device as a gateway knows it: an Ed25519 key its owner approves once, and the signature over each connect.
public struct AgentIdentity: Sendable {
    private let signer: Curve25519.Signing.PrivateKey

    /// `saved`: the 32 private-key bytes in base64url, as `newKey` made them. Nil when it is not one.
    public init?(saved: String) {
        guard let seed = Data(base64URL: saved), let signer = try? Curve25519.Signing.PrivateKey(rawRepresentation: seed) else { return nil }
        self.signer = signer
    }

    public static func newKey() -> String { Curve25519.Signing.PrivateKey().rawRepresentation.base64URL }

    public var publicKey: String { signer.publicKey.rawRepresentation.base64URL }
    public var deviceID: String { SHA256.hash(data: signer.publicKey.rawRepresentation).map { String(format: "%02x", $0) }.joined() }

    /// connect.params.device. `signedAt` is the gateway's own clock, from its challenge.
    func block(client: AgentClient, role: String, scopes: [String], token: String, nonce: String, signedAt: Int) -> JSONValue? {
        let text = AgentSignature.payload(deviceID: deviceID, client: client, role: role, scopes: scopes, token: token, nonce: nonce, signedAt: signedAt)
        guard let signature = try? signer.signature(for: Data(text.utf8)) else { return nil }
        return .object(["id": .string(deviceID), "publicKey": .string(publicKey), "signedAt": .int(signedAt), "nonce": .string(nonce),
                        "signature": .string(signature.base64URL)])
    }
}

public enum AgentSignature {
    /// OpenClaw's buildDeviceAuthPayloadV3.
    public static func payload(deviceID: String, client: AgentClient, role: String, scopes: [String], token: String, nonce: String, signedAt: Int) -> String {
        ["v3", deviceID, client.id, client.mode, role, scopes.joined(separator: ","), String(signedAt), token, nonce,
         lower(client.platform), lower(client.deviceFamily ?? "")].joined(separator: "|")
    }

    public static func verifies(_ signature: String, of text: String, publicKey: String) -> Bool {
        guard let raw = Data(base64URL: publicKey), let signed = Data(base64URL: signature),
              let key = try? Curve25519.Signing.PublicKey(rawRepresentation: raw) else { return false }
        return key.isValidSignature(signed, for: Data(text.utf8))
    }

    /// A to Z only, as the gateway lowers them.
    private static func lower(_ text: String) -> String {
        String(String.UnicodeScalarView(text.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.map {
            ("A"..."Z").contains($0) ? Unicode.Scalar($0.value + 32)! : $0
        }))
    }
}

/// Who connects. OpenClaw's list of client ids is closed and has none for another maker's app; `gateway-client` is the
/// one its own package for such apps sends. Never an id of OpenClaw's own apps.
public struct AgentClient: Codable, Equatable, Sendable {
    public var id = "gateway-client"
    public var displayName: String? = "Pointe"
    public var version: String
    public var platform = "ios"
    public var deviceFamily: String? = "iphone"
    public var mode = "backend"

    public init(version: String) { self.version = version }

    var json: JSONValue {
        var out: [String: JSONValue] = ["id": .string(id), "version": .string(version), "platform": .string(platform), "mode": .string(mode)]
        if let displayName { out["displayName"] = .string(displayName) }
        if let deviceFamily { out["deviceFamily"] = .string(deviceFamily) }
        return .object(out)
    }
}

/// The gateway's question before a connect: what this device signs.
public struct AgentChallenge: Equatable, Sendable {
    public let nonce: String
    public let at: Int

    public init?(_ frame: JSONValue) {
        guard frame["event"]?.string == "connect.challenge", let nonce = frame["payload"]?["nonce"]?.string, !nonce.isEmpty,
              case .int(let at)? = frame["payload"]?["ts"], at >= 0 else { return nil }
        (self.nonce, self.at) = (nonce, at)
    }
}

public enum AgentConnect {
    public static let protocolVersion = 4
    public static let role = "operator"
    /// Sorted: the order signed. No approvals: this app has no screen for them.
    public static let scopes = ["operator.read", "operator.write"]
    static let sendScope = "operator.write"

    /// What proves this device: the token everyone shares, or the one the gateway gave this device once approved.
    public enum Proof: Equatable, Sendable {
        case shared(String)
        case device(String)

        var token: String { switch self { case .shared(let t), .device(let t): t } }
        /// A device token goes in both fields, as OpenClaw's own client sends one: in `token` alone, a refusal would
        /// read as a wrong shared token.
        var auth: JSONValue {
            switch self {
            case .shared(let t): .object(["token": .string(t), "password": .string(t)])
            case .device(let t): .object(["token": .string(t), "deviceToken": .string(t)])
            }
        }
    }

    public static func frame(id: String, proof: Proof, identity: AgentIdentity, client: AgentClient, challenge: AgentChallenge) -> JSONValue? {
        guard let device = identity.block(client: client, role: role, scopes: scopes, token: proof.token, nonce: challenge.nonce,
                                          signedAt: challenge.at) else { return nil }
        return .object(["type": "req", "id": .string(id), "method": "connect", "params": .object([
            "minProtocol": .int(protocolVersion), "maxProtocol": .int(protocolVersion), "client": client.json, "role": .string(role),
            "scopes": .strings(scopes), "caps": .array([]), "commands": .array([]), "permissions": .object([:]), "auth": proof.auth,
            "device": device, "locale": "en-US", "userAgent": .string("pointe-ios/\(client.version)")])])
    }
}

extension AgentConnect.Proof: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public var description: String { switch self { case .shared: "the shared token"; case .device: "the device token" } }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(reflecting: description) }
}

/// What hello-ok gave this device.
public struct AgentGrant: Equatable, Sendable {
    /// The token the gateway issued to this device; nil where it issues none (an agent on this same device).
    public let deviceToken: String?
    public let scopes: [String]?
    /// How often the gateway says something, so silence means the link is gone.
    public let tick: TimeInterval

    public init(_ payload: JSONValue) {
        let token = payload["auth"]?["deviceToken"]?.string
        deviceToken = token?.isEmpty == false ? token : nil
        scopes = payload["auth"]?["scopes"]?.list?.compactMap(\.string)
        tick = max(1, (payload["policy"]?["tickIntervalMs"]?.number ?? 30_000) / 1000)
    }

    /// A gateway that does not report its grant is taken at its word.
    public var maySend: Bool { scopes?.contains(AgentConnect.sendScope) ?? true }
}

extension AgentGrant: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public var description: String { "a grant of \(scopes?.joined(separator: ", ") ?? "scopes it does not name")" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(reflecting: description) }
}

/// Why the gateway refused a connect, as what this app does about it (openclaw.py `hello`).
public enum AgentRefusal: Error, Equatable, Sendable {
    /// The token is right, and the agent's owner has to approve this device.
    case pairing(request: String, device: String)
    /// The device token was rotated, revoked, or the device removed: never sent again, and the shared token is, after a wait.
    case deviceTokenGone
    /// The shared token was changed: the person is asked for the new one, and this one is tried only now and then.
    case tokenRefused
    /// The device token is good and covers less than this app asks for: the shared token from then on until a connect is
    /// accepted, which gets a new device token or makes a request.
    case scopesChanged
    case signature
    case protocolVersion
    case other(String)

    public init(_ error: JSONValue?, sent proof: AgentConnect.Proof) {
        let details = error?["details"]
        let top = error?["code"]?.string ?? ""
        let code = details?["code"]?.string ?? top
        var sentDevice = false
        if case .device = proof { sentDevice = true }
        if code == "AUTH_SCOPE_MISMATCH" { self = .scopesChanged }
        else if sentDevice, ["AUTH_DEVICE_TOKEN_MISMATCH", "AUTH_TOKEN_MISMATCH", "PAIRING_REQUIRED", "NOT_PAIRED"].contains(code) { self = .deviceTokenGone }
        else if code == "PAIRING_REQUIRED" || top == "NOT_PAIRED" {
            self = .pairing(request: details?["requestId"]?.string ?? "", device: details?["deviceId"]?.string ?? "")
        }
        else if code.hasPrefix("DEVICE_AUTH") { self = .signature }
        else if code.contains("AUTH") || code.contains("TOKEN") || code.contains("UNAUTHORIZED") { self = .tokenRefused }
        else if code.contains("PROTOCOL") { self = .protocolVersion }
        else { self = .other(code.wholeMatch(of: /[A-Z0-9_]{1,60}/) == nil ? "" : code) }
    }
}

/// What the person sends to whoever runs the agent. It holds no secret.
public enum AgentApproval {
    public static func text(agent: String, request: String, device: String) -> String {
        // The gateway's id goes into a command somebody pastes in a terminal: nothing but an id gets there.
        // The command is a line of its own: a full stop after the id would be copied along with it.
        let run = isRequest(request) ? "openclaw devices approve \(request)\n" : "openclaw devices list\nThen approve this device's request. "
        return "Please approve my Pointe app on \(agent). Run:\n\(run)Check that the device id starts with \(device.prefix(12)). It asks for read and write only."
    }

    public static func isRequest(_ id: String) -> Bool { id.wholeMatch(of: /[A-Za-z0-9\-]{1,64}/) != nil }
}

extension Data {
    init?(base64URL text: String) {
        let plain = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        self.init(base64Encoded: plain + String(repeating: "=", count: (4 - plain.count % 4) % 4))
    }

    var base64URL: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
}
