import XCTest
@testable import PointeUI

/// The inbox (Inbox.swift, docs/features/inbox.md) from one status: held requests with Deny and Approve, what agents
/// reported with no Approve and no "approve" in any word Pointe puts on it, the sessions at work in words, the answer's
/// body with the action digest, and what a refused answer says. The page has the same (tests/test_inbox_page.py).
final class InboxTests: XCTestCase {
    private static let held = String(repeating: "a", count: 64)
    private static let asked = String(repeating: "b", count: 64)

    private func status(request: String = "Bash: Run the tests again\n{\"command\": \"rm -rf build && make test\"}",
                        question: String = "which branch should it target?", truncated: Bool = false) -> API.Status {
        let sessions: [[String: Any]] = [
            ["name": "shop", "working": true, "waiting": false],
            ["name": "api", "working": true, "waiting": true, "request": request, "request_id": "perm-1", "voice_can_approve": true,
             "request_truncated": truncated],
            ["name": "mobile", "working": false, "waiting": false],
            ["name": "docs", "working": false, "waiting": false, "needs": question],
            ["name": "infra", "working": true, "waiting": false, "online": false],
            ["name": "web", "working": false, "waiting": false],
        ]
        let attention: [[String: Any]] = [
            ["id": "permission:perm-1", "kind": "permission", "session": "api", "request_id": "perm-1", "title": "api needs approval",
             "body": "Bash: rm -rf build", "at": 1000, "item": "0a1b2c3d4e5f", "trust": "held", "action_digest": Self.held],
            ["id": "question:docs:1", "kind": "question", "session": "docs", "title": "docs needs you", "body": question,
             "at": 900, "item": "1a1b2c3d4e5f", "trust": "reported", "action_digest": Self.asked],
            ["id": "terminal:mobile:1", "kind": "terminal", "session": "mobile", "title": "mobile waits in its terminal",
             "body": "A permission prompt waits in its terminal. Answer it there.", "at": 800, "trust": "reported"],
            ["id": "agent_reply:web:3", "kind": "agent_reply", "session": "web", "title": "web replied", "body": "Open Pointe to read it.",
             "at": 950, "trust": "reported"],
        ]
        let json: [String: Any] = ["active": "shop", "connected": false, "sessions": sessions, "attention": attention]
        return try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
    }

    func testHeldFirstThenWhatAgentsReportedOldestFirst() {
        let inbox = InboxModel.make(status())
        XCTAssertEqual(inbox.needsYou.map(\.session), ["api", "mobile", "docs", "web"])
        XCTAssertEqual(inbox.needsYou.map(\.trust), [.held, .reported, .reported, .reported])
        XCTAssertEqual(inbox.needsYou.map(\.state), ["Needs approval", "Waiting at its terminal", "Asks you", "Replied"])
        XCTAssertEqual(inbox.working, ["shop"], "in words: the others need you, or are offline")
        XCTAssertEqual(inbox.offline, ["infra"])
        XCTAssertEqual(inbox.topHeld?.session, "api")
    }

    func testAHeldCardShowsExactlyWhatApproveLetsRunWithDenyAndApprove() {
        let item = InboxModel.make(status()).needsYou[0]
        XCTAssertEqual(item.detail, "Bash: Run the tests again\n{\"command\": \"rm -rf build && make test\"}")
        XCTAssertEqual(item.actions, [.deny, .approve])
        XCTAssertEqual(InboxModel.menuLines(item), ["Bash: Run the tests again", "{\"command\": \"rm -rf build && make test\"}"],
                       "the menu shows it whole, line by line")
    }

    func testNoReportedItemSaysApproveAnywhere() {
        for question in ["which branch should it target?", "Should I approve deleting the users table?"] {
            for item in InboxModel.make(status(question: question)).needsYou where item.trust == .reported {
                XCTAssertFalse(item.actions.contains(.approve), item.id)
                let ours = [item.state, item.headline.replacingOccurrences(of: item.label, with: ""), item.note ?? ""]
                    + item.actions.map(InboxItem.label)
                for words in ours { XCTAssertNil(words.range(of: "approv", options: .caseInsensitive), "\(item.id): \(words)") }
                XCTAssertEqual(item.actions.last, .dismiss)
            }
        }
        let asks = InboxModel.make(status(question: "Should I approve deleting the users table?")).needsYou.first { $0.session == "docs" }
        XCTAssertEqual(asks?.note, InboxCopy.notHeld, "its own words ask for approval: Pointe says it holds nothing")
        XCTAssertEqual(asks?.actions, [.reply, .dismiss])
    }

    func testApproveSendsTheDigestTheCardShowed() {
        let item = InboxModel.make(status()).needsYou[0]
        let body = InboxAnswer.body(item, allow: true)
        XCTAssertEqual(body["session"] as? String, "api")
        XCTAssertEqual(body["request_id"] as? String, "perm-1")
        XCTAssertEqual(body["decision"] as? String, "allow")
        XCTAssertEqual(body["action_digest"] as? String, Self.held)
        XCTAssertEqual(InboxAnswer.body(item, allow: false)["decision"] as? String, "deny")
    }

    func testAChangedRequestSaysSoAndOtherRefusalsSayTheMacsWords() {
        let changed = API.Failure.status(409, "that request changed: look at it again before you answer")
        XCTAssertEqual(InboxAnswer.problem(changed), InboxCopy.changed)
        XCTAssertTrue(InboxAnswer.isChanged(InboxAnswer.problem(changed)))
        XCTAssertEqual(InboxAnswer.problem(API.Failure.status(409, "that request is no longer pending")),
                       "Not answered: That request is no longer pending.")
        XCTAssertEqual(InboxAnswer.problem(URLError(.cannotConnectToHost)), AlertCopy.unreachable)
        XCTAssertNil(InboxAnswer.problem(nil))
    }

    func testARequestTooLongForTheMenuIsDeniedThereAndApprovedInTheWindow() {
        let long = (1...12).map { "line \($0)" }.joined(separator: "\n")
        let menu = InboxModel.make(status(request: long), forMenu: true).needsYou[0]
        XCTAssertEqual(menu.actions, [.deny])
        XCTAssertEqual(menu.note, InboxCopy.tooLong)
        XCTAssertEqual(InboxModel.menuLines(menu), ["line 1…"])
        XCTAssertEqual(InboxModel.make(status(request: long)).needsYou[0].actions, [.deny, .approve], "the window shows all of it")
        let cut = InboxModel.make(status(truncated: true)).needsYou[0]
        XCTAssertEqual(cut.actions, [.deny])
        XCTAssertEqual(cut.note, InboxCopy.cutShort)
    }

    func testAnItemAnsweredHereStaysOutOfViewUntilTheStatusDropsIt() {
        let inbox = InboxModel.make(status(), hidden: ["p:perm-1"])
        XCTAssertFalse(inbox.needsYou.contains { $0.trust == .held })
        XCTAssertNil(inbox.topHeld)
    }

    func testDoneSinceSaysTurnsAndTimes() {
        let clock: (Double) -> String = { _ in "10:42" }
        XCTAssertEqual(InboxDone(session: "shop", machine: "", turns: 3, last_at: 1).line(clock), "shop: 3 turns, last at 10:42")
        XCTAssertEqual(InboxDone(session: "api", machine: "devbox", turns: 1, last_at: 1).line(clock), "api · devbox: Finished at 10:42")
        let list = try? JSONDecoder().decode(InboxDoneList.self, from: Data("""
        {"since": 5, "done": [{"session": "shop", "machine": "", "source": "session", "turns": 2, "first_at": 1, "last_at": 4}],
         "epoch": "e1", "seq": 3}
        """.utf8))
        XCTAssertEqual(list?.done.first?.turns, 2)
    }

    func testTheWordsHaveNoEmDash() {
        let words = [InboxCopy.tagline, InboxCopy.notHeld, InboxCopy.changed, InboxCopy.cutShort, InboxCopy.tooLong, InboxCopy.keys]
        XCTAssertFalse(words.contains { $0.contains("\u{2014}") })
    }
}
