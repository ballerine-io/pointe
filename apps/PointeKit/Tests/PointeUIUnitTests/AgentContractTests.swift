import XCTest
@testable import PointeKit

/// What the app must do as the daemon does for an OpenClaw agent: every case of tests/fixtures/agent_contract.json,
/// which tests/test_agent_contract.py runs on the daemon's own code.
final class AgentContractTests: XCTestCase {
    private struct Contract: Decodable {
        struct Name: Decodable { let name: String; let problem: String? }
        struct Address: Decodable { let typed, url: String; let problem, socket, phone: String? }
        struct Conversation: Decodable { let agent, person, conversation, key: String }
        struct Identity: Decodable { let seed, publicKey, deviceId: String }
        struct Signature: Decodable { let client: AgentClient; let role: String; let scopes: [String]; let token, nonce: String; let signedAt: Int; let payload, signature: String }
        struct Approval: Decodable { let agent, request, device, text: String }
        struct Lines: Decodable {
            struct Refused: Decodable { let line: Int; let name, why: String }
            struct Agent: Decodable { let name, url, agent: String }
            let text: String
            let agents: [Agent]
            let refused: [Refused]
        }
        let lines: [Lines]
        let names: [Name]
        let addresses: [Address]
        let conversations: [Conversation]
        let identity: Identity
        let signatures: [Signature]
        let approvals: [Approval]
    }

    private func load() throws -> Contract {
        try JSONDecoder().decode(Contract.self, from: Data(Repo.text("tests/fixtures/agent_contract.json").utf8))
    }

    func testLines() throws {
        let contract = try load()
        XCTAssertGreaterThan(contract.lines.count, 25)
        for c in contract.lines {
            let read = AgentLines(c.text)
            XCTAssertEqual(read.agents.map { [$0.name, $0.url, $0.agent] }, c.agents.map { [$0.name, $0.url, $0.agent] }, c.text)
            XCTAssertEqual(read.refused.map { ["\($0.line)", $0.name, $0.why] }, c.refused.map { ["\($0.line)", $0.name, $0.why] }, c.text)
        }
    }

    func testNames() throws {
        let contract = try load()
        for c in contract.names { XCTAssertEqual(AgentNameRule.problem(c.name), c.problem, c.name) }
    }

    func testAddresses() throws {
        let contract = try load()
        for c in contract.addresses {
            let url = AgentAddress.normalized(c.typed)
            XCTAssertEqual(url, c.url)
            // `phone`: where the app is stricter than the daemon. It shows and keeps OpenClaw addresses only.
            XCTAssertEqual(AgentAddress.problem(url), c.phone ?? c.problem, c.typed)
            let socket = AgentAddress.socket(url)?.absoluteString
            XCTAssertEqual(socket, c.phone == nil ? c.socket : nil, c.typed)
        }
    }

    func testConversationsAreNamedAfterThePerson() throws {
        let contract = try load()
        for c in contract.conversations {
            XCTAssertTrue(AgentConversationKey.isPerson(c.person))
            XCTAssertEqual(AgentConversationKey.own(person: c.person), c.conversation)
            XCTAssertEqual(AgentConversationKey.key(agent: c.agent, conversation: c.conversation), c.key)
        }
        let made = AgentConversationKey.newPerson()
        XCTAssertTrue(AgentConversationKey.isPerson(made))
        XCTAssertNotEqual(made, AgentConversationKey.newPerson())
    }

    /// CryptoKit's Ed25519 signatures are not the same twice, so the daemon's is verified, and ours verifies.
    func testSignatures() throws {
        let contract = try load()
        let me = try XCTUnwrap(AgentIdentity(saved: contract.identity.seed))
        XCTAssertEqual(me.publicKey, contract.identity.publicKey)
        XCTAssertEqual(me.deviceID, contract.identity.deviceId)
        for c in contract.signatures {
            let text = AgentSignature.payload(deviceID: me.deviceID, client: c.client, role: c.role, scopes: c.scopes, token: c.token, nonce: c.nonce, signedAt: c.signedAt)
            XCTAssertEqual(text, c.payload)
            XCTAssertTrue(AgentSignature.verifies(c.signature, of: text, publicKey: me.publicKey))
            let block = try XCTUnwrap(me.block(client: c.client, role: c.role, scopes: c.scopes, token: c.token, nonce: c.nonce, signedAt: c.signedAt))
            XCTAssertTrue(AgentSignature.verifies(block["signature"]?.string ?? "", of: c.payload, publicKey: me.publicKey))
        }
        XCTAssertNil(AgentIdentity(saved: "c2hvcnQ"))
    }

    func testTheAppConnectsAsTheContractsPhone() throws {
        let contract = try load()
        let phone = try XCTUnwrap(contract.signatures.first)
        XCTAssertEqual(AgentClient(version: phone.client.version), phone.client)
        XCTAssertEqual(AgentConnect.scopes, phone.scopes)
        XCTAssertEqual(AgentConnect.role, phone.role)
    }

    func testTheWordsThatAskForTheApproval() throws {
        let contract = try load()
        for c in contract.approvals { XCTAssertEqual(AgentApproval.text(agent: c.agent, request: c.request, device: c.device), c.text) }
    }
}
