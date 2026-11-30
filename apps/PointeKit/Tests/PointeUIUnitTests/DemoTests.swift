import XCTest
@testable import PointeUI

final class DemoTests: XCTestCase {
    func testTryADemoIsACallWithARequestWaiting() throws {
        let demo = try XCTUnwrap(Demo.tryIt, "the fixture decodes in every build")
        XCTAssertTrue(demo.tried)
        XCTAssertEqual(demo.screen, .request)
        let waiting = demo.status.sessions.filter(\.waiting)
        XCTAssertEqual(waiting.count, 1)
        XCTAssertEqual(waiting.first?.request, "git push --force-with-lease origin retry-fix")
        XCTAssertFalse(demo.status.talk?.isEmpty ?? true, "a conversation shows, not the empty Connect stage")
    }

    func testALaunchArgumentDemoIsNotTried() throws {
        XCTAssertFalse(try XCTUnwrap(Demo.make(.call)).tried)
        XCTAssertNil(Demo.fromLaunch(), "the test host passes no -demo")
    }

    /// The site's pictures are in English only: `-demoEnglish` leaves no Hebrew in the screens they are taken from.
    func testTheEnglishDemoHasNoHebrewOnTheScreensTheSiteShows() throws {
        let hebrew: (String) -> Bool = { $0.unicodeScalars.contains { (0x0590...0x05FF).contains($0.value) } }
        for screen in [Demo.Screen.call, .machines, .machinesSessions, .challenge, .startPending, .brainDumpReview, .drive, .briefing] {
            XCTAssertFalse(hebrew(Demo.inEnglish(Demo.source(screen))), "\(screen)")
            XCTAssertNotNil(Demo.make(screen, english: true), "\(screen) still decodes")
        }
        XCTAssertTrue(hebrew(Demo.source(.machines)), "the default keeps its Hebrew session: the right-to-left checks read it")
    }

    /// The scoped yes's UI tests: two requests approved again, one used three times and one not yet.
    func testTheScopedYesScreenHasTwoRequestsApprovedAgain() throws {
        let scoped = try XCTUnwrap(Demo.make(.scopedYes)?.status.sessions.first?.approving_again)
        XCTAssertEqual(scoped.map(\.uses), [3, 0])
        XCTAssertEqual(ScopedYesCopy.line(scoped[0]), "Approved again for this session · Approved again 3 times")
        XCTAssertEqual(ScopedYesCopy.line(scoped[1]), "Approved again for this session · Not needed again yet")
    }

    /// The add-sessions read-backs name sessions the demo's listing has, and the which-one offers each as a button.
    func testTheAttachScreensReadBackSessionsTheListingHas() throws {
        let join = try XCTUnwrap(Demo.make(.attachPending)?.status.attach_pending)
        XCTAssertFalse(join.choose)
        let listed = Set((Demo.addListing.open + Demo.addListing.recent).map(\.key))
        XCTAssertTrue((join.items ?? []).allSatisfy { listed.contains($0.key) }, "the read-back names sessions the listing has")
        let choose = try XCTUnwrap(Demo.make(.attachChoose)?.status.attach_pending)
        XCTAssertEqual(choose.choices.map(\.label), ["Join invoices", "Reopen billing-migration"])
    }

    /// A voice with no speed number: the quick settings' speed is greyed, with the daemon's reason.
    func testTheGreyedSpeedScreenHasNoSpeedAndSaysWhy() {
        let quick = QuickModel(status: Demo.make(.speedGreyed)?.status, microphone: "always")
        XCTAssertFalse(quick.speedShown)
        XCTAssertEqual(quick.speedWhy?.reason, "Gemini Flash has no speed number, only a style prompt, so a speed would be a guess.")
    }

    func testTheDemoPairsWithNothingReal() {
        XCTAssertTrue(Demo.pairing.host.hasSuffix(".invalid"), "a reserved name: it can never reach a machine")
    }
}
