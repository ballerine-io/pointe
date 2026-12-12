import XCTest
@testable import PointeUI

/// When a request's Deny and Approve take a tap: `TapHold.wait` after they came on screen, live, where they are
/// (TapHold.swift; the page's rule is tests/test_card_waits.py).
final class TapHoldTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1000)
    private func at(_ secs: TimeInterval) -> Date { t0.addingTimeInterval(secs) }

    /// A card whose buttons now answer another thing (a voice's second proposal in the place of the first) waits anew,
    /// though it stands where the first stood and was never off screen; the same one drawn again does not.
    func testButtonsThatAnswerAnotherThingWaitAnewInTheSamePlace() {
        var hold = TapHold()
        let place = CGPoint(x: 20, y: 600)
        hold.answers("p-a", now: t0)
        hold.seen(at: place, now: t0)
        XCTAssertFalse(hold.ready(at(0.6)))
        XCTAssertTrue(hold.ready(at(0.8)))
        hold.answers("p-a", now: at(5))
        hold.seen(at: place, now: at(5))
        XCTAssertTrue(hold.ready(at(5)), "the same proposal, drawn again: no new wait")
        hold.answers("p-b", now: at(9))
        hold.seen(at: place, now: at(9))
        XCTAssertFalse(hold.ready(at(9.6)), "another proposal where the first was: a tap under way was meant for the first")
        XCTAssertTrue(hold.ready(at(9.8)))
        hold.answers(nil, now: at(20))
        XCTAssertFalse(hold.ready(at(30)), "answering nothing: not live")
    }

    /// The proposal card's buttons say what they answer: the wait above, never the view's identity alone.
    func testTheWatchProposalCardsButtonsSayWhichProposalTheyAnswer() throws {
        let handoffs = try Repo.source("Handoffs.swift"), hold = try Repo.source("TapHold.swift")
        XCTAssertTrue(handoffs.contains(".modifier(HeldTaps(key: proposal.id))"))
        XCTAssertTrue(hold.contains(".onChange(of: key, initial: true) { _, now in\n                hold.answers(now, now: Date())"))
    }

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
        let body = try XCTUnwrap(call.range(of: "    var body: some View {\n        framed.background {"))
        XCTAssertTrue(call[body.lowerBound...].prefix(200).contains("KeysWatch(answer: keysAnswer"), "on every screen: a meeting's card has them too")
    }

    func testComeBackToItWaitsAgainThoughItWasOnScreenAllAlong() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        hold.again(now: at(60))
        XCTAssertFalse(hold.ready(at(60.6)))
        XCTAssertTrue(hold.ready(at(60.8)))
    }

    /// Face ID's sheet over the app: while it comes up and while it goes, a tap is not the owner's at the card; once it
    /// is gone, the card waits again before it takes one.
    func testATapThroughASystemSheetThatIsPresentingOrClosingCountsForNothing() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        XCTAssertTrue(hold.ready(at(1)), "live before the sheet")
        hold.scene(active: false, now: at(1))  // the sheet presenting
        XCTAssertFalse(hold.ready(at(1)))
        XCTAssertFalse(hold.ready(at(3)), "nor while it closes, however long")
        hold.scene(active: true, now: at(3.2))  // gone
        XCTAssertFalse(hold.ready(at(3.8)), "the wait after it is gone")
        XCTAssertTrue(hold.ready(at(4)))
    }

    /// Under the sheet nothing arms the wait: a card that moved, came on screen or was looked at again stays held until
    /// the app has the screen back; then it waits from that moment, however long it had waited before.
    func testWhileTheAppIsAwayNothingArmsTheWaitAndComingBackWaitsAnew() {
        var hold = TapHold()
        hold.seen(at: CGPoint(x: 20, y: 600), now: t0)
        hold.scene(active: false, now: at(1))
        hold.seen(at: CGPoint(x: 20, y: 400), now: at(1.5))  // another request's card took the place
        hold.back(now: at(1.6))
        hold.again(now: at(1.7))
        XCTAssertFalse(hold.ready(at(9)), "held under the sheet")
        hold.scene(active: true, now: at(10))
        XCTAssertFalse(hold.ready(at(10.6)))
        XCTAssertTrue(hold.ready(at(10.8)))
        hold.seen(at: CGPoint(x: 20, y: 400), now: at(11))
        hold.scene(active: true, now: at(11.5))  // given back again while already waiting: it waits from now
        XCTAssertFalse(hold.ready(at(12)))
        XCTAssertTrue(hold.ready(at(12.3)))
    }

    func testTheCardTakesNoTapWhileASystemSheetIsOverTheApp() throws {
        let hold = try Repo.source("TapHold.swift")
        XCTAssertTrue(hold.contains("hold.scene(active: now == .active, now: Date())\n                live = false"),
                      "the iPhone: Face ID or the passcode over the app, presenting or closing, holds the card")
        XCTAssertTrue(hold.contains("if scene != .active { hold.scene(active: false, now: Date()) }"), "and a card that comes under one")
        XCTAssertTrue(hold.contains("""
            guard note.name == NSApplication.didResignActiveNotification || probe.isIn(note.object) else { return }
                            hold.scene(active: false, now: Date())
            """), "the Mac: the app, or the card's own window, gives way to another (Touch ID's among them)")
        XCTAssertTrue(hold.contains("if front != (wasFront ?? true) { hold.scene(active: front, now: Date()); live = false }"),
                      "and comes back by what is so, not only by a notice")
        XCTAssertTrue(hold.contains("var front: Bool { NSApp.isActive && view?.window?.isKeyWindow == true }"))
    }

    func testTheCardAndItsKeysWaitAgainWhenTheAppIsComeBackTo() throws {
        let hold = try Repo.source("TapHold.swift"), call = try Repo.source("CallView.swift")
        XCTAssertTrue(hold.contains("hold.scene(active: now == .active, now: Date())"), "the iPhone: unlocked, or the app opened")
        XCTAssertTrue(hold.contains("didBecomeActiveNotification)) { _ in\n                hold.scene(active: probe.front, now: Date())"), "the Mac: the app in front")
        XCTAssertTrue(hold.contains("didBecomeActiveNotification)) { _ in again() }") && call.contains("KeysWatch("), "and the Call menu's keys")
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
        let hold = try Repo.source("TapHold.swift")
        XCTAssertTrue(hold.contains("if !shown { hold.left() } else if !was { hold.again(now: Date()); live = false }"))
        XCTAssertTrue(hold.contains("screen.presentedViewController == nil") && hold.contains("occlusionState.contains(.visible) && window.attachedSheet == nil"))
        XCTAssertTrue(hold.contains("if probe.isIn(note.object) { again() }  // reopened, or its sheet gone"), "the Mac's keys, when its window is opened again")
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
