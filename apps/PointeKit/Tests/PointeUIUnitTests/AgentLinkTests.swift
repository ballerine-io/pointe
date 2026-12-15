#if DEBUG
import Network
import XCTest
@testable import PointeKit
@testable import PointeUI

/// The iPhone's own connection to an OpenClaw gateway, against a stand-in that checks signatures and approvals as
/// OpenClaw does (StubGateway): which token goes when, and what a refusal, a locked Keychain or a redirect leads to.
@MainActor
final class AgentLinkTests: XCTestCase {
    private let url = "https://agent.example.com"
    private let shared = "made-up-agent-token"
    private let vault = TestVault()
    private let stub = StubGateway()
    private let refused = RefusedTokens()
    private var store: AgentStore { AgentStore(vault: vault) }
    private var links: [AgentLink] = []

    override func tearDown() async throws { links.forEach { $0.stop() } }

    private static let fast = AgentPace(first: .milliseconds(20), longest: .milliseconds(80), approval: .milliseconds(20), refused: .milliseconds(150),
                                        hello: .milliseconds(500), request: .milliseconds(500))

    private func link(pace: AgentPace = fast, save: Bool = true) -> AgentLink {
        if save, case .absent = store.gateway(url) { XCTAssertTrue(store.save(AgentGateway(url: url, shared: shared))) }
        let link = AgentLink(url: url, store: store, client: AgentClient(version: "1"), refused: refused, pace: pace, dial: stub.dial)
        links.append(link)
        link.start()
        return link
    }

    private func until(_ what: String, within: Duration = .seconds(5), file: StaticString = #filePath, line: UInt = #line, _ done: () -> Bool) async {
        let end = ContinuousClock.now + within
        while !done() {
            if ContinuousClock.now > end { return XCTFail("not within \(within): \(what)", file: file, line: line) }
            try? await Task.sleep(for: .milliseconds(5))
        }
    }

    private func saved() -> AgentGateway? { if case .found(let g) = store.gateway(url) { g } else { nil } }

    private func approved() async -> AgentLink {
        let link = link()
        await until("a request") { if case .waiting = link.state { true } else { false } }
        stub.approveAll()
        await until("online") { link.state == .online }
        return link
    }

    func testItWaitsForTheApprovalThenSendsOnlyTheDeviceToken() async {
        let first = link()
        await until("a request") { if case .waiting = first.state { true } else { false } }
        guard case .waiting(let request, let device) = first.state else { return XCTFail() }
        XCTAssertEqual(request, "req-1")
        XCTAssertEqual(device, saved()?.identity?.deviceID)
        let params = stub.connects[0]["params"]
        XCTAssertEqual(params?["scopes"]?.list, [.string("operator.read"), .string("operator.write")])
        XCTAssertEqual(params?["client"]?["id"], "gateway-client")
        stub.approveAll()
        await until("online") { first.state == .online }
        first.stop()
        let before = stub.connects.count
        let second = link()
        await until("online again") { second.state == .online }
        XCTAssertEqual(stub.proofs.dropFirst(before), ["device"])
        XCTAssertFalse(stub.connects.last!.json.contains(shared))
        XCTAssertEqual(saved()?.shared, shared, "kept, not sent")
    }

    func testARefusedDeviceTokenIsNeverSentAgainEvenWhenTheKeychainKeepsIt() async {
        let link = await approved()
        let old = stub.state.tokens.values.first!
        let before = stub.connects.count
        vault.readOnly = true  // the Keychain takes no write: the refused token is still in it
        stub.rotate()
        stub.dropAll()
        await until("online with the shared token") { link.state == .online && stub.connects.count >= before + 2 }
        XCTAssertEqual(Array(stub.proofs.dropFirst(before).prefix(2)), ["device", "shared"])
        link.stop()
        let again = self.link()  // the screen made it anew: it reads the old token from the Keychain
        await until("online once more") { again.state == .online }
        let sent = stub.connects.dropFirst(before).filter { $0.json.contains(old) }
        XCTAssertEqual(sent.count, 1, "the refused token went out once")
    }

    /// A gateway that hands the refused token out again: kept, it would go out once more after the app starts anew.
    func testARefusedTokenHandedOutAgainIsNotKept() async {
        let link = await approved()
        let before = stub.connects.count
        stub.deviceRefusal = "AUTH_DEVICE_TOKEN_MISMATCH"
        stub.dropAll()
        await until("online with the shared token") { link.state == .online && stub.connects.count >= before + 2 }
        XCTAssertEqual(saved()?.proof(), .shared(shared))
    }

    /// OpenClaw locks an address out after ten refusals in a minute.
    func testNoWaitIsShortEnoughForTheGatewaysLockout() {
        let pace = AgentPace()
        XCTAssertGreaterThan(pace.approval, .seconds(6))
        XCTAssertGreaterThanOrEqual(pace.refused, .seconds(60))
    }

    func testARetryAfterARefusalWaits() async {
        var pace = Self.fast
        pace.first = .milliseconds(400)
        let link = link(pace: pace)
        await until("a request") { if case .waiting = link.state { true } else { false } }
        stub.approveAll()
        await until("online") { link.state == .online }
        stub.deviceRefusal = "AUTH_DEVICE_TOKEN_MISMATCH"
        let before = stub.connects.count
        stub.dropAll()
        await until("the refusal") { stub.connects.count == before + 1 }
        try? await Task.sleep(for: .milliseconds(150))
        XCTAssertEqual(stub.connects.count, before + 1, "no second try at once")
        await until("the retry") { stub.connects.count == before + 2 }
        XCTAssertEqual(stub.proofs.last, "shared")
    }

    func testARefusedSharedTokenIsTriedSlowlyAndAtOnceWhenEnteredAgain() async {
        let link = await approved()
        let key = saved()!.device
        stub.change { $0.shared = "made-up-new-token"; $0.tokens = [:] }
        stub.dropAll()
        await until("it asks for the token") { link.state == .needsToken }
        let before = stub.connects.count
        try? await Task.sleep(for: .milliseconds(60))
        XCTAssertEqual(stub.connects.count, before, "not in a loop")
        await until("a slow retry") { stub.connects.count > before }
        XCTAssertTrue(link.enter(token: "made-up-new-token"))
        await until("online, with no restart") { link.state == .online }
        XCTAssertEqual(saved()?.device, key, "the key and its approval stay")
        XCTAssertEqual(saved()?.shared, "made-up-new-token")
        XCTAssertEqual(stub.state.requests, [:], "no new request to approve")
    }

    /// The form goes away while a new token is tried, and comes back when that one is refused too.
    func testEnteringAnotherWrongTokenShowsThatItWasTried() async {
        let link = await approved()
        stub.change { $0.shared = "made-up-new-token"; $0.tokens = [:] }
        stub.dropAll()
        await until("it asks for the token") { link.state == .needsToken }
        XCTAssertTrue(link.enter(token: "made-up-wrong"))
        XCTAssertNotEqual(link.state, .needsToken)
        await until("asked again") { link.state == .needsToken }
    }

    func testTheOwnerPuttingTheOldTokenBackRecoversByItself() async {
        let link = await approved()
        stub.change { $0.shared = "made-up-new-token"; $0.tokens = [:] }
        stub.dropAll()
        await until("it asks for the token") { link.state == .needsToken }
        stub.change { $0.shared = shared }
        await until("the slow retry is accepted") { link.state == .online }
    }

    func testALockedKeychainIsReadAgainAndNeverLeadsToTheSharedToken() async {
        let first = await approved()
        first.stop()
        let before = stub.connects.count
        vault.locked = true
        let second = link(save: false)
        await until("it says so") { second.state == .locked }
        XCTAssertEqual(stub.connects.count, before, "nothing is sent on a guess")
        XCTAssertFalse(second.enter(token: "made-up-other"), "nor is a new key made over the one that may be there")
        vault.locked = false
        await until("online") { second.state == .online }
        XCTAssertEqual(stub.proofs.dropFirst(before), ["device"])
    }

    func testAfterAScopeMismatchEveryConnectSendsTheSharedTokenUntilOneIsAccepted() async {
        let link = await approved()
        stub.deviceRefusal = "AUTH_SCOPE_MISMATCH"
        stub.change { $0.approved = [] }
        let before = stub.connects.count
        stub.dropAll()
        await until("four tries") { stub.connects.count >= before + 4 }
        XCTAssertEqual(Array(stub.proofs.dropFirst(before).prefix(4)), ["device", "shared", "shared", "shared"])
        stub.approveAll()
        await until("online") { link.state == .online }
    }

    func testARemovedDeviceAsksForTheApprovalAgainWithTheSameKey() async {
        let link = await approved()
        let key = saved()!.device
        stub.removeDevices()
        stub.dropAll()
        await until("a request") { if case .waiting = link.state { true } else { false } }
        XCTAssertEqual(saved()?.device, key)
        XCTAssertNotNil(stub.state.requests[saved()!.identity!.deviceID])
    }

    func testAnApprovalWithoutWriteIsNotOnline() async {
        stub.change { $0.scopes = ["operator.read"] }
        let link = link()
        await until("a request") { if case .waiting = link.state { true } else { false } }
        stub.approveAll()
        await until("it says it may not send") { link.state == .readOnly }
    }

    func testAGatewayThatIsAwayIsTriedAgainAndARequestFailsWhileItIs() async throws {
        let link = await approved()
        stub.down = true
        stub.dropAll()
        await until("offline") { if case .offline = link.state { true } else { false } }
        do { _ = try await link.request("chat.history", [:]); XCTFail("nothing answers") } catch {}
        stub.down = false
        await until("back") { link.state == .online }
        _ = try await link.request("chat.history", ["sessionKey": "agent:main:pointe-x"])
    }

    /// A new key would undo the approval; a missing record is the one case that has none.
    func testNoRecordAtAllAsksForTheToken() async {
        let link = link(save: false)
        await until("it asks for the token") { link.state == .needsToken }
        XCTAssertEqual(stub.connects.count, 0)
        XCTAssertTrue(link.enter(token: shared))
        await until("a request") { if case .waiting = link.state { true } else { false } }
    }

    // MARK: the socket

    /// A gateway address that answers with a redirect would hand the connect, with its token, to another server.
    func testTheSocketFollowsNoRedirect() async throws {
        let second = try await Loopback(reply: "HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
        let first = try await Loopback(reply: "HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:\(second.port)/\r\nContent-Length: 0\r\n\r\n")
        defer { first.stop(); second.stop() }
        let socket = GatewaySocket.dial(URL(string: "ws://127.0.0.1:\(first.port)")!)
        do { _ = try await socket.receive(); XCTFail("no gateway there") } catch {}
        socket.close()
        XCTAssertEqual(first.connections, 1)
        try await Task.sleep(for: .milliseconds(200))
        XCTAssertEqual(second.connections, 0, "the second server never hears of it")
    }
}

/// A server on this machine's loopback that answers every request with one fixed reply.
private final class Loopback: @unchecked Sendable {
    private let listener: NWListener
    private let lock = NSLock()
    private var count = 0
    var connections: Int { lock.withLock { count } }
    var port: UInt16 { listener.port!.rawValue }

    init(reply: String) async throws {
        let options = NWParameters.tcp
        options.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        listener = try NWListener(using: options)
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { return }
            self.lock.withLock { self.count += 1 }
            connection.start(queue: .global())
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65_536) { _, _, _, _ in
                connection.send(content: Data(reply.utf8), completion: .contentProcessed { _ in connection.cancel() })
            }
        }
        await withCheckedContinuation { (ready: CheckedContinuation<Void, Never>) in
            listener.stateUpdateHandler = { [listener] state in
                if case .ready = state { listener.stateUpdateHandler = nil; ready.resume() }
            }
            listener.start(queue: .global())
        }
    }

    func stop() { listener.cancel() }
}
#endif
