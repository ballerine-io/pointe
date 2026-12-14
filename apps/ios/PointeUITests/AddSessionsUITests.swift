import XCTest

/// Adding sessions the user already runs (docs/features/add-sessions.md), on the -demo fixtures (Demo.addListing): no
/// Mac needed. From the call, Sessions → Add sessions lists what can be joined by state and machine, searches it, and
/// joins the ticked ones after Face ID; the voice's read-back is a card with its exact words, Join after Face ID and
/// Cancel without; a "which one?" offers one button per choice. Screenshots go to PARITY_SHOTS.
@MainActor
final class AddSessionsUITests: XCTestCase {
    private var app: XCUIApplication!
    private let readBack = "Join pentest-recon, the Claude Code session in pentest-notes, and invoices, the Codex session in billing, on studio? Say yes or tap."

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-pointe.theme", "light"]
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    private func words(_ text: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", text)).firstMatch
    }

    /// Taps `button` and answers Face ID with the owner's face until `gone` goes: on a loaded runner a match posted
    /// before the system's prompt is up is lost, and the card stays with nothing asked.
    private func faceID(_ button: XCUIElement, until gone: XCUIElement) -> Bool {
        for _ in 0..<3 {
            if button.exists && button.isHittable { button.tap() }
            Biometry.allowFaceID()
            sleep(1)
            Biometry.match(true)
            if gone.waitForNonExistence(timeout: 6) { return true }
        }
        return false
    }

    /// The Sessions sheet opens at half height and draws its lower rows only when they come on screen: scroll to one.
    private func reveal(_ element: XCUIElement) {
        for _ in 0..<5 { guard !element.exists else { break }; app.swipeUp(velocity: .slow) }
    }

    func testTheSheetListsWhatCanBeJoinedSearchesAndJoinsTheTickedOnes() {
        Biometry.enrol()
        launch("call")
        let sessions = app.buttons["sessionsButton"]
        XCTAssertTrue(sessions.waitForExistence(timeout: 15))
        sessions.tap()
        let add = app.buttons["addSessions"]
        XCTAssertTrue(add.waitForExistence(timeout: 10), "Add sessions is in the Sessions sheet")
        XCTAssertEqual(add.label, "Add sessions")
        add.tap()

        let recon = any("addSessionsRow.pentest-recon"), invoices = any("addSessionsRow.invoices")
        XCTAssertTrue(recon.waitForExistence(timeout: 10), "the Mac's listing")
        XCTAssertTrue(invoices.exists && any("addSessionsRow.docs").exists)
        XCTAssertTrue(words("Open now · studio").exists && words("Open now · devbox").exists, "by state, then machine")
        XCTAssertTrue(recon.label.contains("pentest-notes · recon · 5 minutes ago"), recon.label)
        XCTAssertTrue(recon.label.contains("Plan the pentest of the login service"), "what was asked first: \(recon.label)")
        XCTAssertTrue(any("addSessionsRow.docs").label.contains("Its approvals stay in its terminal."), any("addSessionsRow.docs").label)
        let join = app.buttons["addSessionsJoin"]
        XCTAssertFalse(join.isEnabled, "nothing ticked, nothing to join")
        shot("iphone-add-sessions")

        let search = app.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 5), "a search over the listing")
        search.tap()
        search.typeText("invoice export")
        XCTAssertTrue(recon.waitForNonExistence(timeout: 5), "the search keeps what fits")
        XCTAssertTrue(invoices.exists)
        search.buttons["Clear text"].tap()
        XCTAssertTrue(recon.waitForExistence(timeout: 5), "cleared: the whole listing again")
        // A search in use covers the sheet's bar (Cancel and Join) on iOS 26: its own close button ends it.
        let close = app.buttons["close"]
        if close.exists { close.tap() }
        XCTAssertTrue(join.waitForExistence(timeout: 5), "the search ended: Join is back")

        recon.tap()
        invoices.tap()
        XCTAssertTrue(recon.isSelected && invoices.isSelected, "both ticked")
        XCTAssertEqual(join.label, "Join 2")
        XCTAssertTrue(join.isEnabled)
        XCTAssertTrue(faceID(join, until: join), "joined: the sheet closes")
        let joined = any("session.pentest-recon")
        reveal(joined)
        XCTAssertTrue(joined.waitForExistence(timeout: 5), "the joined sessions are on the voice")
        reveal(any("session.invoices"))
        XCTAssertTrue(any("session.invoices").exists)
        shot("iphone-add-sessions-joined")
    }

    func testTheReadBackIsACardWithItsExactWordsAndJoinNeedsFaceID() {
        Biometry.enrol()
        launch("attachPending")
        let line = any("attachLine")
        XCTAssertTrue(line.waitForExistence(timeout: 15))
        XCTAssertTrue(app.staticTexts["Add these sessions?"].exists)
        XCTAssertEqual(line.label, readBack, "the exact read-back")
        let confirm = app.buttons["attachConfirm"]
        XCTAssertEqual(confirm.label, "Join")
        XCTAssertTrue(app.buttons["attachCancel"].exists)
        XCTAssertFalse(app.buttons["attachPick"].exists, "not a which-one")
        shot("iphone-attach-card")
        XCTAssertTrue(faceID(confirm, until: line), "answered: the card goes")
        app.buttons["sessionsButton"].tap()
        let joined = any("session.pentest-recon")
        reveal(joined)
        XCTAssertTrue(joined.waitForExistence(timeout: 5), "and both read-back sessions joined")
        reveal(any("session.invoices"))
        XCTAssertTrue(any("session.invoices").exists)
    }

    func testAWhichOneHasAButtonPerChoiceAndCancelNeedsNoFaceID() {
        launch("attachChoose")
        let line = any("attachLine")
        XCTAssertTrue(line.waitForExistence(timeout: 15))
        XCTAssertTrue(line.label.hasSuffix("Which one?"), line.label)
        XCTAssertFalse(app.buttons["attachConfirm"].exists, "a which-one has no Join of its own")
        let picks = app.buttons.matching(identifier: "attachPick")
        XCTAssertEqual(picks.count, 2)
        XCTAssertEqual(picks.element(boundBy: 0).label, "Join invoices")
        XCTAssertEqual(picks.element(boundBy: 1).label, "Reopen billing-migration")
        shot("iphone-attach-which-one")
        app.buttons["attachCancel"].tap()
        XCTAssertTrue(line.waitForNonExistence(timeout: 5), "Cancel drops it at once")
        app.buttons["sessionsButton"].tap()
        XCTAssertTrue(app.navigationBars["Sessions"].waitForExistence(timeout: 10))
        XCTAssertFalse(any("session.invoices").exists, "and joins nothing")
    }
}
