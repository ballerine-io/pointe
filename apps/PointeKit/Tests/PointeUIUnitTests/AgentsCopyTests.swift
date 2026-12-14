import XCTest
@testable import PointeUI

/// An OpenClaw agent whose gateway has not approved this Mac answers, but takes no message: the Agents sheet says so
/// and shows the step on its server, never "answers".
final class AgentsCopyTests: XCTestCase {
    private let fix = "mika's gateway has not approved this Mac yet. On the server mika runs on, run: openclaw devices approve r-1 (this Mac is device d-1)."

    func testABlockedAgentIsConnectedNotAllowedToSendWithTheFix() {
        let a = API.Agent(name: "mika", kind: "openclaw", url: "http://127.0.0.1:28789", title: "OpenClaw", state: "blocked", why: fix)
        XCTAssertEqual(AgentsCopy.state(a), "connected, not allowed to send: \(fix)")
        XCTAssertFalse(AgentsCopy.facts(a).contains("answers"))
    }

    func testConnectSaysWhatTheServerStillHasToApprove() {
        XCTAssertEqual(AgentsCopy.added("mika", needs: fix), "mika is in your voice. Before it takes a message: \(fix)")
        XCTAssertEqual(AgentsCopy.added("mika", needs: nil), "mika is in your voice.")
        let answer = try! JSONDecoder().decode(API.Agent.self, from: Data("""
        {"name": "mika", "kind": "openclaw", "url": "http://127.0.0.1:28789", "title": "OpenClaw", "needs": "\(fix)"}
        """.utf8))
        XCTAssertEqual(answer.needs, fix)
    }
}
