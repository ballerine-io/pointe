import XCTest

/// The scoped yes (docs/features/approvals-record.md, "Yes for this session"), on the -demo fixtures: no Mac needed.
/// Each request a scoped yes approves again is a line on the call with who asked, how often it was approved again, the
/// exact request and Stop; Settings → Permissions has the switch that turns the scoped yes off. Screenshots go to
/// PARITY_SHOTS (the ui workflow's parity folder).
@MainActor
final class ScopedYesUITests: XCTestCase {
    private var app: XCUIApplication!
    private let tests = "Bash: Run the pricing tests\n{\"command\": \"uv run pytest -q tests/test_pricing.py\"}"

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String = "scopedYes", dark: Bool = false) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-pointe.theme", dark ? "dark" : "light"]
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// A line the dock may hold above its fold: scrolled to, so its Stop can be tapped.
    private func reveal(_ line: XCUIElement) {
        for _ in 0..<4 {
            guard !line.buttons["scopedYesStop"].isHittable else { break }
            line.swipeDown(velocity: .slow)
        }
    }

    func testEachRequestApprovedAgainIsALineWithWhoHowOftenAndTheExactRequest() {
        for dark in [false, true] {
            launch(dark: dark)
            let used = any("scopedYes.5c0ffee1"), unused = any("scopedYes.5c0ffee2")
            XCTAssertTrue(used.waitForExistence(timeout: 15), "a line for each request a scoped yes approves again")
            XCTAssertTrue(unused.exists)
            XCTAssertTrue(used.staticTexts["Approved again for this session · Approved again 3 times"].exists, "how often")
            XCTAssertTrue(unused.staticTexts["Approved again for this session · Not needed again yet"].exists, "not used yet")
            XCTAssertTrue(used.staticTexts[tests].exists, "the exact request, as the card showed it")
            XCTAssertTrue(unused.staticTexts["Edit\nbilling/pricing.py"].exists)
            XCTAssertTrue(used.staticTexts["billing/main"].exists && unused.staticTexts["billing/main"].exists, "who asked")
            XCTAssertEqual(used.buttons["scopedYesStop"].label, "Stop approving")
            XCTAssertFalse(any("scopedYesFailed").exists)
            shot("iphone-scoped-yes-\(dark ? "dark" : "light")")
            app.terminate()
        }
        launch("call")
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        XCTAssertFalse(any("scopedYesStop").exists, "no scoped yes, no line")
    }

    func testStopTakesTheLineAwayAndLeavesTheOther() {
        launch()
        let used = any("scopedYes.5c0ffee1"), unused = any("scopedYes.5c0ffee2")
        XCTAssertTrue(unused.waitForExistence(timeout: 15))
        reveal(unused)
        unused.buttons["scopedYesStop"].tap()
        XCTAssertTrue(unused.waitForNonExistence(timeout: 5), "stopped: the line goes")
        XCTAssertTrue(used.exists, "the other request is still approved again")
        XCTAssertFalse(any("scopedYesFailed").exists, "no failure line when it stopped")
        reveal(used)
        used.buttons["scopedYesStop"].tap()
        XCTAssertTrue(used.waitForNonExistence(timeout: 5))
        XCTAssertFalse(any("scopedYesStop").exists, "nothing is approved again any more")
    }

    func testThePermissionsSettingHasItsWordsAndTurnsTheScopedYesOff() {
        launch()
        let setting = app.settingsItem("neverForSessionSetting", .switch)
        XCTAssertTrue(setting.waitForExistence(timeout: 5), "Settings → Permissions has the switch")
        XCTAssertTrue(setting.label.contains("Never approve for the whole session"), setting.label)
        XCTAssertEqual(setting.value as? String, "0", "off on a new Mac: a scoped yes is allowed")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", "Permissions")).firstMatch.exists, "under Permissions")
        // longer than an identifier query takes (128 characters): matched by its label
        let hint = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Off: answer a request with “yes for this session”")).firstMatch
        XCTAssertTrue(hint.exists, "the footer says what each position does")
        XCTAssertTrue(hint.label.hasSuffix("or you say “stop approving that”. On: every request is asked."), hint.label)
        app.flipSetting("neverForSessionSetting")
        XCTAssertEqual(app.settingsItem("neverForSessionSetting", .switch).value as? String, "1", "it switches on")
        shot("iphone-scoped-yes-setting")
        app.flipSetting("neverForSessionSetting")
        XCTAssertEqual(app.settingsItem("neverForSessionSetting", .switch).value as? String, "0", "and off again")
    }
}
