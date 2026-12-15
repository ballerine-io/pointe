#if DEBUG
import XCTest
@testable import PointeKit
@testable import PointeUI

/// Several agents from the lines somebody sent: what the form shows, and what Connect does with them.
@MainActor
final class AgentLinesTests: XCTestCase {
    private let vault = TestVault()
    private let stub = StubGateway()
    private let line = "pointe://agent/openclaw?name="
    private let one = "https://agent.example.com", two = "https://other.example.com"

    private func model() -> ConnectAgentModel {
        let pace = AgentPace(first: .milliseconds(20), longest: .milliseconds(80), approval: .milliseconds(20), refused: .milliseconds(150),
                             hello: .milliseconds(300), request: .milliseconds(500))
        return ConnectAgentModel(book: AgentBook(vault: vault, client: AgentClient(version: "1"), pace: pace, dial: stub.dial, ownerCheck: { _ in true }))
    }

    func testOneLineFillsTheFormAndSendsNothing() {
        let m = model()
        m.paste("\(line)mika&url=\(one)&agent=support")
        XCTAssertEqual(m.draft, AgentDraft(name: "mika", url: one, agent: "support"))
        XCTAssertFalse(m.several)
        XCTAssertFalse(m.canConnect, "the token is still missing")
        XCTAssertEqual(stub.connects.count, 0)
    }

    func testSeveralLinesAskForOneTokenPerAddress() async {
        let m = model()
        m.paste("\(line)mika&url=\(one)\n\(line)kite&url=\(one)/&agent=kite\n\(line)ops&url=\(two)")
        XCTAssertTrue(m.several)
        XCTAssertEqual(m.drafts.map(\.name), ["mika", "kite", "ops"])
        XCTAssertEqual(m.addresses.map(\.key), [one, two], "one address however it is written")
        XCTAssertEqual(m.addresses.map(\.agents), [["mika", "kite"], ["ops"]])
        m.tokens[one] = "made-up-agent-token"
        XCTAssertFalse(m.canConnect, "each address needs its own")
        m.tokens[two] = "made-up-agent-token"
        XCTAssertTrue(m.canConnect)
        let opened = await m.connect()
        XCTAssertEqual(opened, .list, "several: the list, where each says what it waits for")
        XCTAssertEqual(m.book.agents.map(\.name), ["mika", "kite", "ops"])
        XCTAssertEqual(stub.connects.count, 2, "each address was asked once")
        XCTAssertEqual(m.tokens, [:], "no token stays in the form")
    }

    /// One address refuses its token: the others are in, and the form keeps what is left with the reason.
    func testARefusedTokenLeavesOnlyItsOwnAgentsInTheForm() async {
        let m = model()
        m.paste("\(line)mika&url=\(one)\n\(line)ops&url=\(two)\n\(line)kite&url=\(two)")
        m.tokens = [one: "made-up-agent-token", two: "made-up-wrong"]
        let opened = await m.connect()
        XCTAssertNil(opened)
        XCTAssertEqual(m.book.agents.map(\.name), ["mika"])
        XCTAssertEqual(m.drafts.map(\.name), ["ops", "kite"])
        XCTAssertEqual(m.why, ["ops": AgentCopy.wrongToken, "kite": AgentCopy.wrongToken])
        m.tokens[two] = "made-up-agent-token"
        let again = await m.connect()
        XCTAssertEqual(again, .list)
        XCTAssertEqual(m.book.agents.map(\.name), ["mika", "ops", "kite"])
    }

    func testAnAddressThisIPhoneHasTheTokenForAsksForNone() async {
        let m = model()
        _ = await m.book.connect([AgentDraft(name: "mika", url: one)], tokens: [one: "made-up-agent-token"])
        m.paste("\(line)kite&url=\(one)\n\(line)luke&url=\(one)")
        XCTAssertEqual(m.addresses.map(\.saved), [true])
        XCTAssertTrue(m.canConnect)
    }

    func testRefusedLinesAreShownWithTheReasonAndNeverTheirSecret() {
        let m = model()
        m.paste("\(line)mika&url=\(one)\n\(line)kite&url=\(one)&token=made-up-agent-token\nhello")
        XCTAssertTrue(m.several, "with a refused line the person sees what happened to each")
        XCTAssertEqual(m.drafts.map(\.name), ["mika"])
        XCTAssertEqual(m.refused.map(AgentCopy.refused), ["kite: \(AgentLines.secret)", "Line 3: \(AgentLines.none)"])
        XCTAssertFalse("\(m.refused) \(m.drafts) \(m.tokens)".contains("made-up"))
        m.byHand()
        XCTAssertFalse(m.several)
        XCTAssertEqual(m.refused, [])
    }

    func testNothingButRefusedLinesCannotConnect() {
        let m = model()
        m.paste("hello")
        XCTAssertTrue(m.several)
        XCTAssertFalse(m.canConnect)
    }

    /// Any app or web page can open a link: it fills the form, says where it came from, and sends nothing.
    func testALinkFromOutsideOnlyFillsTheForm() throws {
        let url = try XCTUnwrap(URL(string: "\(line)mika&url=\(one)"))
        let text = try XCTUnwrap(AgentLines.link(url))
        let m = model()
        m.paste(text, outside: true)
        XCTAssertTrue(m.outside)
        XCTAssertEqual(m.draft.name, "mika")
        XCTAssertEqual(stub.connects.count, 0)
        XCTAssertEqual(m.book.agents, [])
        for other in ["pointe://talk/mika", "pointe://pair?v=1", "pointe://machine?host=a", "https://agent/openclaw"] {
            XCTAssertNil(AgentLines.link(try XCTUnwrap(URL(string: other))), other)
        }
    }
}
#endif
