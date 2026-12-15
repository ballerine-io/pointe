import XCTest
@testable import PointeKit

/// What the iPhone keeps for an agent, and when it sends which token (docs/design/agents.md). No Keychain here: the
/// store runs on a vault in memory, and the Keychain's own item is checked by its attributes.
final class AgentStoreTests: XCTestCase {
    private let vault = TestVault()
    private var store: AgentStore { AgentStore(vault: vault) }
    private let url = "https://agent.example.com"
    private let phone = AgentClient(version: "1")

    private func grant(_ token: String?, scopes: [String] = AgentConnect.scopes) -> AgentGrant {
        var auth: [String: JSONValue] = ["role": "operator", "scopes": .strings(scopes)]
        if let token { auth["deviceToken"] = .string(token) }
        return AgentGrant(.object(["auth": .object(auth)]))
    }

    func testTheFirstConnectSendsTheSharedTokenAndEveryLaterOneOnlyTheDeviceToken() {
        var gateway = AgentGateway(url: url, shared: "made-up-shared")
        XCTAssertEqual(gateway.proof(), .shared("made-up-shared"))
        XCTAssertTrue(gateway.keep(grant("made-up-device")))
        XCTAssertEqual(gateway.proof(), .device("made-up-device"))
        XCTAssertEqual(gateway.shared, "made-up-shared", "kept, and not sent")
        let frame = AgentConnect.frame(id: "1", proof: gateway.proof(), identity: gateway.identity!, client: phone,
                                       challenge: AgentChallenge(JSONValue(json: #"{"event":"connect.challenge","payload":{"nonce":"n","ts":7}}"#)!)!)!
        XCTAssertFalse(frame.json.contains("made-up-shared"))
        XCTAssertNil(frame["params"]?["auth"]?["password"])
        XCTAssertFalse(gateway.keep(grant("made-up-device")), "the same token again changes nothing")
        XCTAssertFalse(gateway.keep(grant(nil)), "a gateway on this device issues none")
        XCTAssertEqual(gateway.proof(), .device("made-up-device"))
        XCTAssertEqual(gateway.proof(sharedNext: true), .shared("made-up-shared"), "after a scope mismatch")
        gateway.dropDeviceToken()
        XCTAssertEqual(gateway.proof(), .shared("made-up-shared"))
    }

    func testADeviceTokenOfAnotherKeyOrAddressIsNotSent() {
        var gateway = AgentGateway(url: url, shared: "made-up-shared")
        _ = gateway.keep(grant("made-up-device"))
        var moved = gateway
        moved.url = "https://other.example.com"
        XCTAssertEqual(moved.proof(), .shared("made-up-shared"))
        var rekeyed = gateway
        rekeyed.device = AgentIdentity.newKey()
        XCTAssertEqual(rekeyed.proof(), .shared("made-up-shared"))
    }

    func testTheListThePersonAndAGatewayComeBack() throws {
        XCTAssertEqual(store.book(), .absent)
        var book = AgentBookRecord()
        book.agents = [PhoneAgent(name: "mika", url: url, agent: "", person: book.person)]
        XCTAssertTrue(store.save(book))
        let gateway = AgentGateway(url: url, shared: "made-up-shared")
        XCTAssertTrue(store.save(gateway))
        XCTAssertEqual(store.book(), .found(book))
        XCTAssertEqual(store.gateway(url + "/"), .found(gateway), "one gateway, however its address was typed")
        XCTAssertEqual(book.agents[0].sessionKey, "agent:main:pointe-\(book.person.prefix(12))")
    }

    /// Before the first unlock, or while the phone is locked, the Keychain does not answer. That is not an empty list,
    /// and not a missing key: a new key would undo the approval the old one has.
    func testALockedKeychainIsNotAnEmptyOne() {
        XCTAssertTrue(store.save(AgentBookRecord()))
        vault.locked = true
        XCTAssertEqual(store.book(), .unavailable)
        XCTAssertEqual(store.gateway(url), .unavailable)
        XCTAssertFalse(store.save(AgentBookRecord()))
    }

    /// Nor is one it gives in a form this version cannot read: taken as "no device token", the shared one would be sent.
    func testADamagedRecordIsNotAMissingOne() {
        vault.items[AgentStore.account(url)] = Data(#"{"url":"https://agent.example.com","shared":"s"}"#.utf8)
        XCTAssertEqual(store.gateway(url), .unavailable)
        vault.items[AgentStore.bookAccount] = Data("{".utf8)
        XCTAssertEqual(store.book(), .unavailable)
    }

    func testEnteringTheTokenAgainReplacesOnlyTheToken() {
        var gateway = AgentGateway(url: url, shared: "made-up-old")
        _ = gateway.keep(grant("made-up-device"))
        let before = gateway
        gateway.shared = "made-up-new"
        XCTAssertEqual(gateway.device, before.device, "the key its owner approved")
        XCTAssertEqual(gateway.proof(), .device("made-up-device"))
        XCTAssertEqual(gateway.proof(refused: ["made-up-device"]), .shared("made-up-new"), "a refused device token is never sent again")
    }

    func testAWriteThatDoesNotReadBackIsNotSaved() {
        vault.forgets = true
        XCTAssertFalse(store.save(AgentGateway(url: url, shared: "made-up-shared")))
    }

    func testTheLastAgentOfAnAddressTakesItsTokenAndKeyAlong() {
        var book = AgentBookRecord()
        book.agents = [PhoneAgent(name: "mika", url: url, agent: "", person: book.person),
                       PhoneAgent(name: "luke", url: url + "/", agent: "support", person: book.person)]
        XCTAssertTrue(store.save(book) && store.save(AgentGateway(url: url, shared: "made-up-shared")))
        XCTAssertTrue(store.remove("mika", from: &book))
        XCTAssertNotEqual(store.gateway(url), .absent, "luke is at the same address")
        XCTAssertTrue(store.remove("luke", from: &book))
        XCTAssertEqual(store.gateway(url), .absent)
        XCTAssertEqual(store.book(), .found(book), "the person id stays, so a new agent finds its conversation")
    }

    func testTheKeychainItemStaysOnThisDeviceAndIsReadOnlyWhileUnlocked() {
        let item = KeychainAgentVault.item("gateway.x"), value = KeychainAgentVault.value(Data("x".utf8))
        XCTAssertEqual(item[kSecAttrService as String] as? String, "io.ballerine.pointe.agents")
        XCTAssertEqual(item[kSecAttrSynchronizable as String] as? Bool, false)
        XCTAssertEqual(value[kSecAttrAccessible as String] as? String, kSecAttrAccessibleWhenUnlockedThisDeviceOnly as String)
    }

    /// No token or key in anything a log, a crash report or an error line could print.
    func testNoSecretIsInADescription() {
        var gateway = AgentGateway(url: url, shared: "canary-shared")
        _ = gateway.keep(grant("canary-device"))
        var dumped = ""
        dump(gateway, to: &dumped)
        dump(gateway.proof(), to: &dumped)
        dump(grant("canary-device"), to: &dumped)
        for text in [dumped, "\(gateway)", String(reflecting: gateway), "\(gateway.proof())", "\(gateway.proof(sharedNext: true))",
                     String(reflecting: gateway.proof()), "\(grant("canary-device"))"] {
            XCTAssertFalse(text.contains("canary"), text)
            XCTAssertFalse(text.contains(gateway.device), text)
        }
    }

    func testARefusalSaysWhatToDo() {
        func refusal(_ code: String, top: String = "INVALID_REQUEST", device: Bool, extra: String = "") -> AgentRefusal {
            AgentRefusal(JSONValue(json: #"{"code":"\#(top)","details":{"code":"\#(code)"\#(extra)}}"#), sent: device ? .device("d") : .shared("s"))
        }
        XCTAssertEqual(refusal("PAIRING_REQUIRED", top: "NOT_PAIRED", device: false, extra: #","requestId":"r1","deviceId":"abc""#), .pairing(request: "r1", device: "abc"))
        for code in ["AUTH_DEVICE_TOKEN_MISMATCH", "AUTH_TOKEN_MISMATCH", "PAIRING_REQUIRED"] { XCTAssertEqual(refusal(code, device: true), .deviceTokenGone) }
        XCTAssertEqual(refusal("AUTH_TOKEN_MISMATCH", device: false), .tokenRefused)
        XCTAssertEqual(refusal("AUTH_SCOPE_MISMATCH", device: true), .scopesChanged, "never a bad token")
        XCTAssertEqual(refusal("DEVICE_AUTH_SIGNATURE_INVALID", device: false), .signature)
        XCTAssertEqual(refusal("canary secret text", device: false), .other(""), "only a code is kept of what a gateway says")
    }
}

final class TestVault: AgentVault, @unchecked Sendable {
    var items: [String: Data] = [:]
    var locked = false, forgets = false, readOnly = false

    func read(_ account: String) -> AgentRead<Data> { locked ? .unavailable : items[account].map { .found($0) } ?? .absent }
    func write(_ data: Data, _ account: String) -> Bool {
        if locked || readOnly { return false }
        if !forgets { items[account] = data }
        return true
    }
    func delete(_ account: String) -> Bool { items[account] = nil; return !locked }
}
