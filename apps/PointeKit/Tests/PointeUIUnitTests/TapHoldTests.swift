import XCTest
@testable import PointeUI

/// When a request's Deny and Approve take a tap: `TapHold.wait` after they came on screen, live, where they are
/// (TapHold.swift; the page's rule is tests/test_card_waits.py).
final class TapHoldTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1000)
    private func at(_ secs: TimeInterval) -> Date { t0.addingTimeInterval(secs) }

    func testItWaitsFromTheMomentItIsOnScreen() {
        var hold = TapHold()
        XCTAssertFalse(hold.ready(at(9)), "not on screen yet")
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        XCTAssertFalse(hold.ready(at(0.65)))
        XCTAssertTrue(hold.ready(at(0.75)))
    }

    func testDrawnAgainInItsPlaceItNeitherWaitsAnewNorLess() {
        var hold = TapHold()
        for secs in stride(from: 0, through: 0.6, by: 0.1) { hold.seen(at: CGPoint(x: 20, y: 600 + secs * 10), now: at(secs)) }
        XCTAssertFalse(hold.ready(at(0.65)))
        XCTAssertTrue(hold.ready(at(0.75)))
    }

    func testMovedItWaitsAgainHoweverSlowlyItWent() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        hold.seen(at: CGPoint(x: 20, y: 540), now: at(5))
        XCTAssertFalse(hold.ready(at(5.6)))
        XCTAssertTrue(hold.ready(at(5.8)))
        hold.seen(at: CGPoint(x: 20, y: 546), now: at(9))
        hold.seen(at: CGPoint(x: 20, y: 552), now: at(9.1))
        XCTAssertFalse(hold.ready(at(9.2)), "two small steps are one move")
    }

    func testGoneAndBackItWaitsAgainInTheSamePlace() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        hold.left()
        XCTAssertFalse(hold.ready(at(9)))
        hold.back(now: at(10))
        XCTAssertFalse(hold.ready(at(10.6)))
        XCTAssertTrue(hold.ready(at(10.8)))
    }

    func testTheCallScreensCardAndItsMenuKeysUseIt() throws {
        let call = try Repo.source("CallView.swift")
        let card = try XCTUnwrap(call.range(of: "ViewThatFits(in: .horizontal) {  // side by side while both words fit whole"))
        XCTAssertTrue(call[card.lowerBound...].prefix(400).contains(".modifier(HeldTaps())"), "Deny and Approve, together")
        let keys = try XCTUnwrap(call.range(of: "case .approve, .deny:"))
        XCTAssertTrue(call[keys.lowerBound...].prefix(400).contains("keysProbe.shown, keysHold.ready(Date())"))
        let screen = try XCTUnwrap(call.range(of: "private var screen: some View {")), after = try XCTUnwrap(call.range(of: "onChange(of: keysAnswer"))
        XCTAssertFalse(call[screen.upperBound..<after.lowerBound].contains("private var "), "on every screen: a meeting's card has them too")
    }

    func testComeBackToItWaitsAgainThoughItWasOnScreenAllAlong() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        hold.again(now: at(60))
        XCTAssertFalse(hold.ready(at(60.6)))
        XCTAssertTrue(hold.ready(at(60.8)))
    }

    func testTheCardAndItsKeysWaitAgainWhenTheAppIsComeBackTo() throws {
        let hold = try Repo.source("TapHold.swift"), call = try Repo.source("CallView.swift")
        XCTAssertTrue(hold.contains("guard now == .active else { return }\n                hold.again(now: Date())"), "the iPhone: unlocked, or the app opened")
        XCTAssertTrue(hold.contains("didBecomeActiveNotification)) { _ in\n                hold.again(now: Date())"), "the Mac: the app in front")
        XCTAssertTrue(call.contains("didBecomeActiveNotification)) { _ in\n            if keysAnswer != nil { keysHold.again(now: Date()) }"), "and the Call menu's keys")
    }

    func testTheKeysAnswerTheCardAMeetingShows() throws {
        let call = try Repo.source("CallView.swift")
        let shown = try XCTUnwrap(call.range(of: "private var shownRequest: API.Session? {"))
        XCTAssertTrue(call[shown.lowerBound...].prefix(200).contains("if let meeting, meeting.isOn { return waiting.first }"))
    }

    func testAnActionOnANotificationThatHasOnlyJustComeAnswersNothing() {
        XCTAssertTrue(AlertAnswer.tooSoon(posted: t0, now: at(0.3)))
        XCTAssertFalse(AlertAnswer.tooSoon(posted: t0, now: at(0.8)))
    }

    func testUnderASheetOrInAWindowNobodySeesTheyAreNotOnScreen() throws {
        let hold = try Repo.source("TapHold.swift"), call = try Repo.source("CallView.swift")
        XCTAssertTrue(hold.contains("if !shown { hold.left() } else if !was { hold.again(now: Date()); live = false }"))
        XCTAssertTrue(hold.contains("screen.presentedViewController == nil") && hold.contains("occlusionState.contains(.visible) && window.attachedSheet == nil"))
        XCTAssertTrue(call.contains("NSWindow.didBecomeKeyNotification"), "the Mac's keys, when its window is opened again")
    }

    func testAnActionTakenTooSoonPutsItsNotificationBack() throws {
        XCTAssertTrue(try Repo.source("Alerts.swift").contains("do { try await self.center.add(request) }"))
    }

    #if os(macOS)
    @MainActor func testAViewInNoWindowIsNotShownNorOneInAWindowNotOnScreen() {
        let probe = ShownProbe(), view = NSView()
        XCTAssertFalse(probe.shown)
        probe.view = view
        XCTAssertFalse(probe.shown)
        let window = NSWindow(contentRect: .init(x: 0, y: 0, width: 10, height: 10), styleMask: [], backing: .buffered, defer: true)
        window.contentView = view
        XCTAssertFalse(probe.shown, "made, never ordered in")
        XCTAssertTrue(probe.isIn(window))
        XCTAssertFalse(probe.isIn(NSWindow(contentRect: .zero, styleMask: [], backing: .buffered, defer: true)), "a menu's, say")
        XCTAssertFalse(probe.isIn(nil))
    }
    #endif
}
