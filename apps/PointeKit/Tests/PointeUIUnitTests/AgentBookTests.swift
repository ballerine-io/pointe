#if DEBUG
import XCTest
@testable import PointeKit
@testable import PointeUI

/// The agents on this iPhone: connecting one checks it first, the list comes back, and removing one takes its key along.
@MainActor
final class AgentBookTests: XCTestCase {
    private let vault = TestVault()
    private let stub = StubGateway()
    private let url = "https://agent.example.com", shared = "made-up-agent-token"
    private var books: [AgentBook] = []

    override func tearDown() async throws { books.forEach { $0.suspend() } }

    private func book(check: @escaping (String) async throws -> Bool = { _ in true }) -> AgentBook {
        let pace = AgentPace(first: .milliseconds(20), longest: .milliseconds(80), approval: .milliseconds(20), refused: .milliseconds(150),
                             hello: .milliseconds(300), request: .milliseconds(500))
        let book = AgentBook(vault: vault, client: AgentClient(version: "1"), pace: pace, dial: stub.dial, ownerCheck: check)
        books.append(book)
        book.resume()
        return book
    }

    private func until(_ what: String, file: StaticString = #filePath, line: UInt = #line, _ done: () -> Bool) async {
        for _ in 0..<600 {
            if done() { return }
            try? await Task.sleep(for: .milliseconds(5))
        }
        XCTFail("not in time: \(what)", file: file, line: line)
    }

    func testConnectingChecksTheAgentThenWaitsForTheApprovalWithTheSameKey() async {
        let book = book()
        XCTAssertEqual(book.shown, .list([]))
        let refused = await book.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        XCTAssertEqual(refused, [:])
        XCTAssertEqual(book.agents.map(\.name), ["mika"])
        await until("a request") { if case .waiting = book.state(of: book.agents[0]) { true } else { false } }
        XCTAssertEqual(stub.state.requests.count, 1, "one device, one request: the check and the connection use the same key")
        stub.approveAll()
        await until("online") { book.state(of: book.agents[0]) == .online }
    }

    func testARefusedTokenKeepsNothing() async {
        let book = book()
        let refused = await book.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): "made-up-wrong"])
        XCTAssertEqual(refused, ["mika": AgentCopy.wrongToken])
        XCTAssertEqual(book.agents, [])
        XCTAssertFalse(vault.items.keys.contains { $0.hasPrefix("gateway.") })
    }

    func testAnAddressThatDoesNotAnswerKeepsNothing() async {
        stub.down = true
        let book = book()
        let refused = await book.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        XCTAssertNotNil(refused["mika"])
        XCTAssertEqual(book.agents, [])
    }

    func testWhatCannotBeConnectedIsSaidBeforeAnythingIsSent() async {
        let book = book()
        _ = await book.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        let before = stub.connects.count
        let key = AgentAddress.key(url)
        for (draft, why) in [(AgentDraft(name: "1", url: url), AgentNameRule.rule),
                             (AgentDraft(name: "MIKA", url: url), AgentCopy.taken),
                             (AgentDraft(name: "luke", url: "http://8.8.8.8"), AgentAddress.plain),
                             (AgentDraft(name: "luke", url: "https://me:pw@agent.example.com"), AgentAddress.credential)] {
            let refused = await book.connect([draft], tokens: [key: shared])
            XCTAssertEqual(refused, [draft.name: why])
        }
        let none = await book.connect([AgentDraft(name: "luke", url: "https://other.example.com")], tokens: [:])
        XCTAssertEqual(none, ["luke": AgentCopy.noToken])
        XCTAssertEqual(stub.connects.dropFirst(before).filter { $0.json.contains("made-up-wrong") }.count, 0)
        XCTAssertEqual(book.agents.count, 1)
    }

    func testTheListComesBackAndConnectsByItself() async {
        let first = book()
        _ = await first.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        stub.approveAll()
        await until("online") { first.state(of: first.agents[0]) == .online }
        first.suspend()
        let before = stub.connects.count
        let second = book()
        XCTAssertEqual(second.agents, first.agents)
        await until("online again") { second.state(of: second.agents[0]) == .online }
        XCTAssertEqual(stub.proofs.dropFirst(before), ["device"])
    }

    func testALockedKeychainIsNotAnEmptyListAndIsReadAgain() async {
        _ = await book().connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        vault.locked = true
        let second = book()
        XCTAssertEqual(second.shown, .locked)
        let refused = await second.connect([AgentDraft(name: "luke", url: url)], tokens: [AgentAddress.key(url): shared])
        XCTAssertEqual(refused, ["luke": AgentCopy.locked], "a new list would be written over the one that is there")
        vault.locked = false
        second.resume()
        XCTAssertEqual(second.agents.map(\.name), ["mika"])
    }

    func testRemovingNeedsTheOwnerAndTakesTheTokensAlong() async {
        var allowed = false
        let book = book { _ in allowed }
        _ = await book.connect([AgentDraft(name: "mika", url: url)], tokens: [AgentAddress.key(url): shared])
        await book.remove(book.agents[0])
        XCTAssertEqual(book.agents.count, 1)
        allowed = true
        await book.remove(book.agents[0])
        XCTAssertEqual(book.agents, [])
        XCTAssertFalse(vault.items.keys.contains { $0.hasPrefix("gateway.") })
        let count = stub.connects.count
        try? await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(stub.connects.count, count, "its connection ended too")
    }

    func testTheWordsSayWhatIsHappeningAndWhatToDo() {
        let mika = PhoneAgent(name: "mika", url: "https://agent.example.com:8443/x", agent: "", person: AgentConversationKey.newPerson())
        XCTAssertEqual(AgentCopy.place(mika.url), "agent.example.com:8443")
        XCTAssertEqual(AgentCopy.state(.waiting(request: "r", device: "d")), "Waiting for approval")
        XCTAssertEqual(AgentCopy.state(.needsToken), "Needs the token again")
        XCTAssertEqual(AgentCopy.state(.readOnly), "Connected, not allowed to send")
        XCTAssertEqual(AgentCopy.state(.online), "Online")
    }
}
#endif
