import XCTest
@testable import PointeUI

/// The scoped yes (docs/features/approvals-record.md, "Yes for this session"): the Mac's setting
/// "approvals.never_for_session" as a row in Settings → Permissions on the iPhone and the Mac, and each request a scoped
/// yes approves again as a line with Stop. The words are the daemon's and the page's.
final class ScopedYesTests: XCTestCase {
    private func prefs(_ json: String) throws -> API.Prefs {
        try JSONDecoder().decode(API.Prefs.self, from: Data(json.utf8))
    }

    private func model(_ prefs: API.Prefs?) -> CallSettingsModel {
        CallSettingsModel(status: nil, prefs: prefs, microphone: "always", talkStyle: .hold, live: true, dumping: false,
                          driving: false, driveSuggest: false, demo: false)
    }

    func testTheRowShowsTheMacsValueAndIsHiddenForAMacWithoutIt() throws {
        XCTAssertEqual(model(try prefs(#"{"approvals.never_for_session": false}"#)).neverForSession, false)
        XCTAssertEqual(model(try prefs(#"{"approvals.never_for_session": true}"#)).neverForSession, true)
        XCTAssertNil(model(try prefs(#"{"microphone": "always"}"#)).neverForSession, "a Mac from before the setting: no row")
    }

    func testEachRequestApprovedAgainDecodesAndAnOlderMacSendsNone() throws {
        let session = try JSONDecoder().decode(API.Session.self, from: Data(#"""
        {"name": "shop", "working": false, "waiting": false, "request": null, "request_id": null, "voice_can_approve": false,
         "needs": null, "harness": "claude-code", "capabilities": null,
         "approving_again": [{"id": "a1b2c3d4", "request": "Bash\n{\"command\": \"rm -rf build\"}", "uses": 2}]}
        """#.utf8))
        XCTAssertEqual(session.approving_again, [API.ApprovingAgain(id: "a1b2c3d4", request: "Bash\n{\"command\": \"rm -rf build\"}", uses: 2)])
        XCTAssertEqual(ScopedYesCopy.line(session.approving_again![0]), "Approved again for this session · Approved again 2 times")
        XCTAssertEqual(ScopedYesCopy.line(API.ApprovingAgain(id: "x", request: "y", uses: 0)), "Approved again for this session · Not needed again yet")
        let older = try JSONDecoder().decode(API.Session.self, from: Data(#"{"name": "shop", "working": false, "waiting": false, "request": null, "request_id": null, "voice_can_approve": false, "needs": null, "harness": null, "capabilities": null}"#.utf8))
        XCTAssertNil(older.approving_again)
    }

    func testTheKeyIsTheDaemonsAndTheViewSavesIt() throws {
        let prefsSource = try Repo.text("pointe/prefs.py"), view = try Repo.source("CallView.swift")
        XCTAssertTrue(prefsSource.contains("\"approvals.never_for_session\": (False, bool)"), "off by default: scoped yes allowed")
        XCTAssertTrue(view.contains("\"approvals.never_for_session\": on"))
        XCTAssertTrue(try Repo.source("API.swift").contains("\"voice/scoped-yes/revoke\""))
    }
}
