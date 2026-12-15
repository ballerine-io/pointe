import Foundation
import Security

// What the iPhone keeps for the agents it connected itself: the list, and for each gateway its tokens and this device's
// key. All of it in the Keychain, on this device only and never synchronized; no file holds any of it.

/// An agent this phone talks to itself.
public struct PhoneAgent: Codable, Equatable, Identifiable, Sendable {
    public let name: String
    public let url: String
    /// The agent inside the gateway; "" for its default.
    public let agent: String
    /// The end of its conversation key, set when it was added and kept.
    public let conversation: String

    public init(name: String, url: String, agent: String, person: String) {
        (self.name, self.url, self.agent) = (name, url, agent)
        conversation = AgentConversationKey.own(person: person)
    }

    public var id: String { name.lowercased() }
    public var sessionKey: String { AgentConversationKey.key(agent: agent, conversation: conversation) }
}

/// The agents, and the id of the person this phone belongs to, which names their conversations.
public struct AgentBookRecord: Codable, Equatable, Sendable {
    public var person = AgentConversationKey.newPerson()
    public var agents: [PhoneAgent] = []
    public init() {}
}

/// One gateway: the agents at one address share its token, this device's key and the approval.
public struct AgentGateway: Codable, Equatable, Sendable {
    struct Issued: Codable, Equatable, Sendable {
        let token: String
        let role: String
        let scopes: [String]
        /// The address and the device it was issued for: it is sent nowhere else.
        let url: String
        let device: String
    }

    public internal(set) var url: String
    /// The token the agent's owner gave out. Kept, and not sent once this device has a token of its own.
    public var shared: String
    /// This device's private key for the gateway (AgentIdentity).
    public internal(set) var device: String
    private(set) var issued: Issued?

    private enum CodingKeys: String, CodingKey { case url, shared, device, issued }

    public init(url: String, shared: String) {
        (self.url, self.shared) = (url, shared)
        device = AgentIdentity.newKey()
    }

    public var identity: AgentIdentity? { AgentIdentity(saved: device) }

    /// The token the next connect sends: the device token alone while this device has one for this address. `refused`:
    /// device tokens the gateway turned down since the app started, never sent again whatever the Keychain still holds.
    public func proof(sharedNext: Bool = false, refused: Set<String> = []) -> AgentConnect.Proof {
        guard !sharedNext, let issued, !refused.contains(issued.token), issued.url == url, issued.role == AgentConnect.role,
              issued.device == identity?.deviceID else { return .shared(shared) }
        return .device(issued.token)
    }

    /// The device token of a hello-ok. False when there is nothing new to save.
    public mutating func keep(_ grant: AgentGrant) -> Bool {
        guard let token = grant.deviceToken, token != issued?.token, let me = identity?.deviceID else { return false }
        issued = Issued(token: token, role: AgentConnect.role, scopes: grant.scopes ?? [], url: url, device: me)
        return true
    }

    public mutating func dropDeviceToken() { issued = nil }
}

extension AgentGateway: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public var description: String { "the gateway at \(url)" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(reflecting: description) }
}

/// What a read of the Keychain says. `unavailable` (locked, an error, a record this version cannot read) is never taken
/// for `absent`: a new key would undo an approval, and "no device token" would send the shared one again.
public enum AgentRead<Value> {
    case found(Value), absent, unavailable
}

extension AgentRead: Equatable where Value: Equatable {}
extension AgentRead: Sendable where Value: Sendable {}

public protocol AgentVault: Sendable {
    func read(_ account: String) -> AgentRead<Data>
    func write(_ data: Data, _ account: String) -> Bool
    func delete(_ account: String) -> Bool
}

/// In memory, gone with the process: a connection being tried, before anything is kept.
public final class MemoryAgentVault: AgentVault, @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String: Data] = [:]
    public init() {}

    public func read(_ account: String) -> AgentRead<Data> { lock.withLock { items[account].map { .found($0) } ?? .absent } }
    public func write(_ data: Data, _ account: String) -> Bool { lock.withLock { items[account] = data }; return true }
    public func delete(_ account: String) -> Bool { lock.withLock { items[account] = nil }; return true }
}

public struct AgentStore: Sendable {
    static let bookAccount = "agents"
    static func account(_ url: String) -> String { "gateway.\(AgentAddress.key(url))" }

    private let vault: any AgentVault
    public init(vault: any AgentVault) { self.vault = vault }

    public func book() -> AgentRead<AgentBookRecord> { read(Self.bookAccount) }
    public func save(_ book: AgentBookRecord) -> Bool { write(book, Self.bookAccount) }
    public func gateway(_ url: String) -> AgentRead<AgentGateway> { read(Self.account(url)) }
    public func save(_ gateway: AgentGateway) -> Bool { write(gateway, Self.account(gateway.url)) }

    /// Takes an agent out; the last one at an address takes its tokens and this device's key along. False when the
    /// Keychain did not take it, and then the agent stays in the list.
    public func remove(_ id: String, from book: inout AgentBookRecord) -> Bool {
        guard let gone = book.agents.first(where: { $0.id == id }) else { return true }
        var next = book
        next.agents.removeAll { $0.id == id }
        let address = AgentAddress.key(gone.url)
        if !next.agents.contains(where: { AgentAddress.key($0.url) == address }), !vault.delete(Self.account(gone.url)) { return false }
        guard save(next) else { return false }
        book = next
        return true
    }

    private func read<T: Decodable>(_ account: String) -> AgentRead<T> {
        switch vault.read(account) {
        case .found(let data): (try? JSONDecoder().decode(T.self, from: data)).map { .found($0) } ?? .unavailable
        case .absent: .absent
        case .unavailable: .unavailable
        }
    }

    /// Saved means it reads back.
    private func write<T: Encodable>(_ value: T, _ account: String) -> Bool {
        let coder = JSONEncoder()
        coder.outputFormatting = .sortedKeys
        guard let data = try? coder.encode(value), vault.write(data, account), case .found(data) = vault.read(account) else { return false }
        return true
    }
}

/// The Keychain: generic passwords of one service, readable only while this device is unlocked, in no backup that can be
/// put on another device and not in iCloud Keychain.
public struct KeychainAgentVault: AgentVault {
    static let service = "io.ballerine.pointe.agents"
    public init() {}

    static func item(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account,
         kSecAttrSynchronizable as String: false]
    }

    static func value(_ data: Data) -> [String: Any] {
        [kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly, kSecValueData as String: data]
    }

    public func read(_ account: String) -> AgentRead<Data> {
        var out: AnyObject?
        let status = SecItemCopyMatching(Self.item(account).merging([kSecReturnData as String: true]) { $1 } as CFDictionary, &out)
        if status == errSecItemNotFound { return .absent }
        guard status == errSecSuccess, let data = out as? Data else { return .unavailable }
        return .found(data)
    }

    /// Written over the item, never deleted first: a write that fails leaves what was there.
    public func write(_ data: Data, _ account: String) -> Bool {
        var status = SecItemUpdate(Self.item(account) as CFDictionary, Self.value(data) as CFDictionary)
        if status == errSecItemNotFound { status = SecItemAdd(Self.item(account).merging(Self.value(data)) { $1 } as CFDictionary, nil) }
        return status == errSecSuccess
    }

    public func delete(_ account: String) -> Bool {
        [errSecSuccess, errSecItemNotFound].contains(SecItemDelete(Self.item(account) as CFDictionary))
    }
}
