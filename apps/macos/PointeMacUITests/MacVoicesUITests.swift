import XCTest

/// Voices in the Mac app (docs/features/voices.md), on the demo fixtures: the shared sheet, and the one thing only a
/// Mac does there: speak with another vendor from the next call. The daemon allows that change at the Mac only.
final class MacVoicesUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    @MainActor private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    @MainActor func testTheSheetNamesEachVoiceAndAnotherVendorIsUsedFromTheNextCall() {
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-sheet", "voices", "-PointeOpenWindow", "YES", "-ApplePersistenceIgnoreState", "YES"]
        app.launch()
        app.activate()
        let english = any("voicesWho.pointe.en")
        XCTAssertTrue(english.waitForExistence(timeout: 15), "the Voices sheet opens")
        XCTAssertTrue(english.label.contains("Eric"), english.label)
        XCTAssertTrue(any("voicesWho.agent.juniper").exists, "each agent has its voice")
        let use = any("voiceVendorUse.gemini:gemini-3.8-flash-lite-tts")
        let sheet = any("voicesSheet")
        for _ in 0..<12 where !(use.exists && use.isHittable) { (sheet.exists ? sheet : app.windows.firstMatch).scroll(byDeltaX: 0, deltaY: -300) }
        XCTAssertTrue(use.exists, "a vendor whose key is saved can be used")
        use.click()
        let next = any("voicesNextCall")
        for _ in 0..<6 where !next.exists { (sheet.exists ? sheet : app.windows.firstMatch).scroll(byDeltaX: 0, deltaY: -300) }
        XCTAssertTrue(next.waitForExistence(timeout: 5), "it says when the new vendor speaks")
        XCTAssertFalse(use.exists, "the vendor in use has no Use button")
    }
}
