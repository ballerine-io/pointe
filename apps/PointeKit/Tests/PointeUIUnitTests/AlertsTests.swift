import UserNotifications
import XCTest
@testable import PointeUI

/// Feature 7: which notifications the app posts and withdraws from a status poll, and what an action on one does.
final class AlertsTests: XCTestCase {
    private func attention(_ json: String) -> [API.Attention] {
        try! JSONDecoder().decode([API.Attention].self, from: Data(json.utf8))
    }

    private let readable = """
    [{"id": "permission:a1b2c3d4", "kind": "permission", "session": "river-lantern", "request_id": "a1b2c3d4",
      "title": "river-lantern needs approval", "body": "run: git push origin dev", "text": "run: git push origin dev",
      "approvable": true, "at": 1000, "action_digest": "d1"}]
    """
    private let unreadable = """
    [{"id": "permission:c0ffee01", "kind": "permission", "session": "river-lantern", "request_id": "c0ffee01",
      "title": "river-lantern needs approval", "body": "Bash: open Pointe to see the exact request", "approvable": false}]
    """

    private func plan(_ items: [API.Attention], posted: Set<String> = [], delivered: Set<String> = [], active: Bool = false,
                      enabled: Bool = true, watch: Bool = true) -> AlertPlan.Result {
        AlertPlan.plan(items, posted: posted, delivered: delivered, appActive: active, enabled: enabled, watchApprove: watch)
    }

    func testAReadableRequestInTheBackgroundIsOneNotificationWithApproveBoundToItsId() {
        let r = plan(attention(readable))
        XCTAssertEqual(r.post.count, 1)
        let n = r.post[0]
        XCTAssertEqual(n.id, "permission:a1b2c3d4")
        XCTAssertEqual(n.title, "river-lantern needs approval")
        XCTAssertEqual(n.body, "run: git push origin dev", "exactly the Mac's body: what Approve answers")
        XCTAssertEqual(n.category, AlertPlan.approveCategory)
        XCTAssertEqual(n.session, "river-lantern")
        XCTAssertEqual(n.requestId, "a1b2c3d4")
        XCTAssertEqual(r.posted, [AlertPlan.key(n)])
        XCTAssertEqual(plan(attention(readable), posted: r.posted).post, [], "never posted twice")
        XCTAssertEqual(plan(attention(readable), posted: r.posted, watch: false).post, [],
                       "a later poll that did not read the setting does not post it again with fewer actions")
        XCTAssertEqual(plan(attention(readable), posted: ["permission:a1b2c3d4"]).post, [], "an older build's entry counts")
    }

    func testAfterAnActionTheLastGoodStatusIsKeptWhenTheFetchFails() throws {
        let source = try Repo.source("CallView.swift")
        XCTAssertFalse(source.contains("status = try? await"), "a failed fetch would blank the Machines list")
        XCTAssertTrue(source.contains("if let fresh = try? await call.api.status() {\n            status = fresh"))
    }

    func testWithoutTheSettingOrForAnUnreadableRequestThereIsNoApprove() {
        XCTAssertEqual(plan(attention(readable), watch: false).post.first?.category, AlertPlan.denyCategory)
        XCTAssertEqual(plan(attention(unreadable)).post.first?.category, AlertPlan.denyCategory)
    }

    func testWhileTheAppIsOnScreenTheCardIsEnoughAndTheItemWaitsForTheBackground() {
        let r = plan(attention(readable), active: true)
        XCTAssertEqual(r.post, [])
        XCTAssertEqual(r.posted, [])
        XCTAssertEqual(plan(attention(readable), posted: r.posted).post.count, 1, "posted once the app leaves the screen")
    }

    func testWhileTheUserIsAtTheMacNothingIsPostedAndItIsPostedOnceTheyLeave() {
        let quiet = attention(readable.replacingOccurrences(of: #""approvable": true"#, with: #""approvable": true, "quiet": true"#))
        XCTAssertEqual(quiet[0].quiet, true)
        let r = plan(quiet)
        XCTAssertEqual(r.post, [])
        XCTAssertEqual(r.posted, [], "not recorded as posted: it is still to come")
        XCTAssertEqual(r.withdraw, [])
        let later = plan(attention(readable), posted: r.posted)  // the Mac idle for a minute, or the approval near its timeout
        XCTAssertEqual(later.post.map(\.id), ["permission:a1b2c3d4"])
        XCTAssertNil(attention(readable)[0].quiet, "an older Mac sends none: posted as before")
    }

    func testAnAlreadyPostedItemIsNotWithdrawnWhenTheUserSitsDown() {
        let r = plan(attention(readable))
        let quiet = attention(readable.replacingOccurrences(of: #""approvable": true"#, with: #""approvable": true, "quiet": true"#))
        let then = plan(quiet, posted: r.posted, delivered: ["permission:a1b2c3d4"])
        XCTAssertEqual(then.withdraw, [])
        XCTAssertEqual(then.posted, r.posted)
    }

    func testAnsweredElsewhereIsWithdrawn() {
        let r = plan([], posted: ["permission:a1b2c3d4"], delivered: ["permission:a1b2c3d4", "hand:m1:2"])
        XCTAssertEqual(r.withdraw, ["hand:m1:2", "permission:a1b2c3d4"])
        XCTAssertEqual(r.posted, [])
    }

    func testAMacWithoutSafeBodiesGetsNoNotificationsAtAll() {
        let old = attention("""
        [{"id": "permission:p1", "kind": "permission", "session": "pricing", "text": "Bash: tidy\\nrm -rf build"}]
        """)
        XCTAssertEqual(plan(old).post, [], "an older Mac sends the full text: it never reaches a lock screen")
    }

    /// Notifications turned off in iOS Settings still read as on: the inbox promised them, and the switch showed on.
    /// iOS's own answer, read when the app comes forward, wins; not read yet, the app's own switch stands.
    func testASystemDenialTurnsTheSwitchOff() {
        XCTAssertFalse(AlertCenter.isOn(stored: true, system: .denied))
        XCTAssertFalse(AlertCenter.isOn(stored: true, system: .notDetermined))
        XCTAssertTrue(AlertCenter.isOn(stored: true, system: .authorized))
        XCTAssertTrue(AlertCenter.isOn(stored: true, system: .provisional))
        XCTAssertTrue(AlertCenter.isOn(stored: true, system: nil), "not read yet")
        XCTAssertFalse(AlertCenter.isOn(stored: false, system: .authorized), "turned off in the app")
    }

    func testTurnedOffPostsNothingAndWithdrawsWhatIsShown() {
        let r = plan(attention(readable), posted: ["permission:a1b2c3d4"], delivered: ["permission:a1b2c3d4"], enabled: false)
        XCTAssertEqual(r.post, [])
        XCTAssertEqual(r.withdraw, ["permission:a1b2c3d4"])
    }

    func testAQuestionOrAHandOnlyOpensTheApp() {
        let items = attention("""
        [{"id": "question:docs:1000", "kind": "question", "session": "docs", "title": "docs needs you",
          "body": "a decision on the retry budget", "approvable": false},
         {"id": "hand:m1:1", "kind": "hand", "title": "Pointe wants to speak", "body": "The p95 is 300 ms",
          "text": "The p95 is 300 ms", "approvable": false, "at": 1000},
         {"id": "hand:m0:1", "kind": "hand", "text": "from an older Mac", "at": 900}]
        """)
        let r = plan(items)
        XCTAssertEqual(r.post.map(\.category), [AlertPlan.openCategory, AlertPlan.openCategory])
        XCTAssertEqual(r.post[1].title, "Pointe wants to speak")
        XCTAssertNil(r.post[0].requestId)
        XCTAssertFalse(r.post.contains { $0.id == "hand:m0:1" }, "no title and body from the Mac: nothing posted")
    }

    // MARK: actions

    func testANotificationCarriesItsRequestsDigestAndItsApproveSendsItBack() {
        let n = plan(attention(readable)).post[0]
        XCTAssertEqual(n.digest, "d1")
        let info = AlertPlan.userInfo(n)
        XCTAssertEqual(info["action_digest"], "d1")
        let d = AlertAnswer.decision(action: AlertAnswer.approve, userInfo: info)
        XCTAssertEqual(d?.digest, "d1")
        let body = AlertAnswer.body(session: d!.session, requestId: d!.requestId, digest: d!.digest, allow: true)
        XCTAssertEqual(body, ["session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow", "via": "notification",
                              "action_digest": "d1"])
        XCTAssertNil(AlertAnswer.body(session: "s", requestId: "r", digest: nil, allow: false)["action_digest"])
    }

    /// A request the Mac marks masked or cut short: its Approve is refused there, so the notification offers only Deny.
    func testAMaskedRequestGetsNoApproveOnItsNotification() throws {
        for field in ["request_masked", "request_truncated"] {
            let status = try JSONDecoder().decode(API.Status.self, from: Data("""
            {"active": "river-lantern", "connected": false, "sessions": [{"name": "river-lantern", "working": true,
             "waiting": true, "request": "Bash\\n{}", "request_id": "a1b2c3d4", "\(field)": true}]}
            """.utf8))
            let n = AlertPlan.plan(attention(readable), posted: [], delivered: [], appActive: false, enabled: true,
                                   watchApprove: true, machines: MachineView(status)).post[0]
            XCTAssertEqual(n.category, AlertPlan.denyCategory, field)
        }
    }

    func testARequestWithNoDigestGetsNoApproveOnItsNotification() {
        let noDigest = readable.replacingOccurrences(of: #", "action_digest": "d1""#, with: "")
        let n = plan(attention(noDigest)).post[0]
        XCTAssertEqual(n.category, AlertPlan.denyCategory, "the Mac refuses an Approve that names no digest: only Deny is offered")
        XCTAssertNil(AlertPlan.userInfo(n)["action_digest"])
    }

    func testApproveAndDenyCarryTheirSessionAndRequestId() {
        let info: [AnyHashable: Any] = ["session": "river-lantern", "request_id": "a1b2c3d4"]
        XCTAssertEqual(AlertAnswer.decision(action: AlertAnswer.approve, userInfo: info),
                       .init(session: "river-lantern", requestId: "a1b2c3d4", allow: true))
        XCTAssertEqual(AlertAnswer.decision(action: AlertAnswer.deny, userInfo: info)?.allow, false)
        XCTAssertNil(AlertAnswer.decision(action: "com.apple.UNNotificationDefaultActionIdentifier", userInfo: info),
                     "a tap on the notification opens the app; it answers nothing")
        XCTAssertNil(AlertAnswer.decision(action: AlertAnswer.approve, userInfo: ["session": "river-lantern"]))
    }

    func testWhatTheUserIsToldAfterAnAction() {
        func told(_ code: Int, _ detail: String) -> AnswerOutcome { AlertAnswer.outcome(API.Failure.status(code, detail)) }
        XCTAssertEqual(AlertAnswer.outcome(nil), .accepted)
        XCTAssertNil(AlertAnswer.message(.accepted))
        for detail in ["that request is no longer pending", "it was answered in its terminal", "answered in its terminal", "HTTP 409"] {
            XCTAssertEqual(told(409, detail), .refused(AlertCopy.alreadyAnswered), detail)
        }
        XCTAssertEqual(told(403, "approve this one in the app or on the page"), .refused(AlertCopy.approveInApp))
        XCTAssertEqual(AlertAnswer.outcome(URLError(.cannotConnectToHost)), .refused(AlertCopy.unreachable))
        XCTAssertEqual(AlertAnswer.outcome(URLError(.timedOut)), .unconfirmed, "it may have arrived")
        XCTAssertEqual(AlertAnswer.message(.unconfirmed), AlertCopy.unconfirmed)
    }

    /// Any 409 said "Already answered", also for a request that still waited: on an offline machine, or asked of
    /// somebody else first. It says the Mac's reason, and the request's notification comes back.
    func testARequestThatStillWaitsIsNeverCalledAnsweredAndIsPostedAgain() {
        for detail in ["devbox is offline: answer it in its terminal", "Dana is asked first. You can answer in a moment.",
                       "this request came cut short: approve it in its terminal, or deny it here"] {
            let outcome = AlertAnswer.outcome(API.Failure.status(409, detail))
            XCTAssertEqual(AlertAnswer.message(outcome)?.hasPrefix("Not answered: "), true, detail)
            XCTAssertTrue(AlertAnswer.postAgain(outcome), detail)
        }
        let changed = AlertAnswer.outcome(API.Failure.status(409, "that request changed: look at it again before you answer"))
        XCTAssertEqual(AlertAnswer.message(changed), InboxCopy.changed)
        for outcome in [changed, .unconfirmed, .refused(AlertCopy.unreachable)] { XCTAssertTrue(AlertAnswer.postAgain(outcome), "\(outcome)") }
        for outcome in [AnswerOutcome.accepted, .refused(AlertCopy.alreadyAnswered), .refused(AlertCopy.approveInApp)] {
            XCTAssertFalse(AlertAnswer.postAgain(outcome), "\(outcome)")
        }
    }

    func testTheSettingDecodesFromPrefsAndDefaultsOff() throws {
        let off = try JSONDecoder().decode(API.Prefs.self, from: Data("{}".utf8))
        XCTAssertFalse(off.watchApprove)
        let on = try JSONDecoder().decode(API.Prefs.self, from: Data(#"{"alerts.watch_approve": true}"#.utf8))
        XCTAssertTrue(on.watchApprove)
    }
}
