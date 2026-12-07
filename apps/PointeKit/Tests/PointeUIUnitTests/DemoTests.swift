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

    /// A session that waits on the user's words shows "needs you" on its chip; the Mac sends an attention entry with it,
    /// so the inbox lists it and every count counts it. Each demo screen does the same: no chip disagrees with a count.
    func testEveryDemoSessionThatNeedsYouIsAnItem() throws {
        for screen in Demo.Screen.allCases {
            let status = try XCTUnwrap(Demo.make(screen)?.status, "\(screen)")
            let listed = Set(InboxModel.make(status).needsYou.map(\.session))
            for s in status.sessions where !s.working && !s.waiting && !(s.needs ?? "").isEmpty {
                XCTAssertTrue(listed.contains(s.name), "\(screen): \(s.name) needs you, and is no item")
            }
        }
    }

    /// A held request comes with the permission entry a Mac sends: its answer names that digest, and ⌘↩ in the Mac's
    /// menu approves the first one, as in real use. A demo's answer still never leaves the device (CallView.answer,
    /// MacSession.answer).
    func testEveryDemoRequestHasItsPermissionEntry() throws {
        for screen in Demo.Screen.allCases {
            let status = try XCTUnwrap(Demo.make(screen)?.status, "\(screen)")
            for s in status.sessions where s.waiting && s.request_id != nil {
                let digest = status.digest(for: s)
                XCTAssertFalse((digest ?? "").isEmpty, "\(screen): \(s.name)'s request has no entry")
                XCTAssertEqual(status.attention?.filter { $0.request_id == s.request_id }.count, 1, "\(screen): one entry each")
            }
        }
        let request = try XCTUnwrap(Demo.make(.request)?.status)
        XCTAssertNotNil(InboxModel.make(request, forMenu: true).keyed, "⌘↩ approves the demo's request")
        let offline = try XCTUnwrap(Demo.make(.machinesOffline)?.status.attention?.first { $0.request_id == "r-lap-1" })
        XCTAssertEqual(offline.approvable, false, "its machine is offline: answered in its terminal")
        let devbox = try XCTUnwrap(Demo.make(.machines)?.status.attention?.first { $0.request_id == "r-dev-1" })
        XCTAssertEqual(devbox.title, "shop · devbox needs approval")
    }

    func testTheMachinesDemoCountsTheRequestAndTheQuestion() throws {
        let status = try XCTUnwrap(Demo.make(.machines)?.status)
        let machines = MachineView(status)
        XCTAssertEqual(machines.needingYou(), 2, "shop devbox's request and api's question")
        XCTAssertEqual(machines.needingYou("devbox"), 2)
        XCTAssertEqual(machines.needingYou("studio"), 0)
        XCTAssertEqual(Demo.make(.call)?.status.attention?.filter { $0.kind == "question" }.map(\.session), ["river-lantern"])
        XCTAssertEqual(Demo.make(.conflict)?.status.attention?.map(\.kind), ["conflict", "question"], "a screen's own entries stay")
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

    func testTheDemoPairsWithNothingReal() {
        XCTAssertTrue(Demo.pairing.host.hasSuffix(".invalid"), "a reserved name: it can never reach a machine")
    }
}
