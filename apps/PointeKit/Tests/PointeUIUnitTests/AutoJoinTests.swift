import XCTest
@testable import PointeUI

/// Join every Claude Code session (auto_join.py): the Mac's setting "sessions.auto_join", one switch in Settings → New
/// sessions on the iPhone and the Mac, hidden for a Mac without it. The words are the daemon's and the page's.
final class AutoJoinTests: XCTestCase {
    private func model(_ json: String) throws -> CallSettingsModel {
        let prefs = try JSONDecoder().decode(API.Prefs.self, from: Data(json.utf8))
        return CallSettingsModel(status: nil, prefs: prefs, microphone: "always", talkStyle: .hold, live: true, dumping: false,
                                 driving: false, driveSuggest: false, demo: false)
    }

    func testTheSwitchShowsTheMacsValueAndIsHiddenForAMacWithoutIt() throws {
        XCTAssertEqual(try model(#"{"sessions.auto_join": true}"#).autoJoin, true)
        XCTAssertEqual(try model(#"{"sessions.auto_join": false}"#).autoJoin, false)
        XCTAssertNil(try model(#"{"microphone": "always"}"#).autoJoin, "a Mac from before the setting: no switch")
    }

    func testTheKeyAndTheWordsAreTheDaemonsAndThePages() throws {
        let prefs = try Repo.text("pointe/prefs.py"), daemon = try Repo.text("pointe/auto_join.py")
        let page = try Repo.text("pointe/ui.html"), view = try Repo.source("CallView.swift")
        XCTAssertTrue(prefs.contains("\"sessions.auto_join\": (True, bool)"), "on by default")
        XCTAssertTrue(view.contains("\"sessions.auto_join\": on"))
        XCTAssertTrue(daemon.contains("\"setting\": \"\(AutoJoinCopy.setting)\""))
        XCTAssertTrue(page.contains("setting: '\(AutoJoinCopy.setting)'"))
        XCTAssertTrue(page.contains("hint: '\(AutoJoinCopy.hint)'"))
    }
}
