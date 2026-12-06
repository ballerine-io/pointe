import XCTest

/// A Mac with no model key yet (status `no_voice`, tests/test_no_voice.py), on a demo status given at launch
/// (`-demoStatus`): nothing is fetched or sent. The window's stage says Add a voice with the line and its one button, and
/// the menu bar item's menu and the Call menu say Add a voice where they say Connect. A press is not made here: it opens
/// the key window through Pointe on this Mac, which a demo has none of (NoVoiceTests holds where it goes).
final class MacNoVoiceUITests: XCTestCase {
    private var app: XCUIApplication!
    private static let line = "No voice yet: Pointe needs a Gemini key for its speech service. Approvals, holds and sessions waiting at a terminal work without it."

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    private static var status: String {
        let sessions = [#"{"name": "billing/main", "working": true, "waiting": false}"#, #"{"name": "docs", "working": false, "waiting": false}"#]
        return #"{"active": "billing/main", "connected": false, "mode": "orchestrator", "polish": false, "hearing": "", "sessions": [\#(sessions.joined(separator: ","))], "attention": [], "talk": [], "no_voice": {"vendor": "gemini", "line": "\#(line)"}}"#
    }

    @MainActor private func launch(dark: Bool = false) {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-demoNoCall", "-demoStatus", Self.status, "-PointeOpenWindow", "YES",
                               "-ApplePersistenceIgnoreState", "YES"] + (dark ? ["-pointe.theme", "dark"] : [])
        app.launch()
    }

    /// A Mac text's words are its value; a button's, its label.
    @MainActor private func words(_ element: XCUIElement) -> String {
        [element.label, (element.value as? String) ?? ""].filter { !$0.isEmpty }.joined(separator: " ")
    }

    @MainActor private func shot(_ name: String, _ element: XCUIElement? = nil) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let picture = element?.screenshot() ?? XCUIScreen.main.screenshot()
        try? picture.pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
    }

    @MainActor func testTheWindowAndTheMenusSayAddAVoiceInsteadOfConnect() {
        launch()
        let window = app.windows.firstMatch
        let button = window.descendants(matching: .any)["connectButton"]
        XCTAssertTrue(button.waitForExistence(timeout: 10), "the stage's one button")
        XCTAssertEqual(words(window.descendants(matching: .any)["connectTitle"]), "Add a voice")
        XCTAssertEqual(words(window.descendants(matching: .any)["connectWhy"]), Self.line)
        XCTAssertTrue(words(button).contains("Add a voice") || window.staticTexts["Add a voice"].exists, "the button says it: \(words(button))")
        XCTAssertFalse(window.staticTexts["Connect"].exists, "no Connect while there is no voice")
        shot("nokey-mac-window-light", window)
        let item = app.descendants(matching: .statusItem).firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10))
        item.click()
        let menu = item.descendants(matching: .menu).firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 5))
        let titles = menu.descendants(matching: .menuItem).allElementsBoundByIndex.map(\.title)
        // A menu item is in title case (MacMenu.title): Add a Voice.
        XCTAssertTrue(titles.contains("Add a Voice"), "\(titles)")
        XCTAssertFalse(titles.contains { $0.hasPrefix("Connect") } || titles.contains("Listening"), "\(titles)")
        XCTAssertTrue(titles.contains("Add a voice"), "the state line at the top says it too: \(titles)")
        shot("nokey-mac-menu-light")
        app.typeKey(.escape, modifierFlags: [])
        launch(dark: true)
        XCTAssertTrue(app.windows.firstMatch.descendants(matching: .any)["connectButton"].waitForExistence(timeout: 10))
        shot("nokey-mac-window-dark", app.windows.firstMatch)
    }
}
