import XCTest

/// The Mac's side of flows the iPhone suite covers on the same -demo fixtures: the scoped yes (its line on the call,
/// Stop, and its switch in Settings), quick settings' chips with a greyed speed, and Add sessions
/// with its read-back card. Join and Start ask for Touch ID or the password, which a hosted runner cannot give, so the
/// Mac tests stop before them; the iPhone suite answers Face ID in the simulator. Screenshots as PointeMacUITests.
final class MacParityUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    @MainActor private func launch(_ screen: String, _ extra: [String] = []) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-PointeOpenWindow", "YES", "-ApplePersistenceIgnoreState", "YES"] + extra
        app.launch()
        app.activate()
        XCTAssertTrue(app.windows["pointe.main"].waitForExistence(timeout: 10), "the call window opens")
    }

    @MainActor private func shot(_ name: String) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? app.windows.firstMatch.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
    }

    @MainActor private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// The window says it as the page and the iPhone do, once after Pointe on this Mac changed version.
    @MainActor func testAfterAnUpdateTheWindowSaysSoOnceAndDismissKeepsItAway() {
        launch("updated", ["-demoUpdateSeen", "0.12.6"])
        let line = any("updateLineText")
        XCTAssertTrue(line.waitForExistence(timeout: 10))
        XCTAssertTrue(said(line).contains("Pointe was updated to 0.13.0: The inbox on the iPhone"), said(line))
        XCTAssertTrue(any("updateWhatsNew").exists, "What's new")
        shot("update-line-light")
        any("updateDismiss").click()
        XCTAssertTrue(any("updateLine").waitForNonExistence(timeout: 5), "dismissed")
        app.terminate()
        launch("updated")
        sleep(1)
        XCTAssertFalse(any("updateLine").exists, "remembered: not said again")
    }

    /// Words on screen, under `root`: macOS gives a text its words as its value, and some elements as their label.
    @MainActor private func text(_ words: String, in root: XCUIElement? = nil) -> XCUIElement {
        (root ?? app).descendants(matching: .any).matching(NSPredicate(format: "value == %@ OR label == %@", words, words)).firstMatch
    }

    /// What VoiceOver reads for an element: its label, or its words when it has no label.
    @MainActor private func said(_ element: XCUIElement) -> String { [element.label, (element.value as? String) ?? ""].joined(separator: " ") }

    @MainActor private func value(_ element: XCUIElement) -> String { element.value.map { "\($0)" } ?? "" }

    /// The element's value once it is no longer `old`, or `old` after five seconds.
    @MainActor private func settled(_ element: XCUIElement, from old: String) -> String {
        for _ in 0..<20 where value(element) == old { usleep(250_000) }
        return value(element)
    }

    /// A click inside the element: click() first scrolls it into view, and in a scroll view that has no hit point it fails.
    @MainActor private func press(_ element: XCUIElement) { element.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).click() }

    /// An element of an open sheet's list, scrolled to until it can be clicked.
    @MainActor private func reveal(_ element: XCUIElement) -> XCUIElement {
        let list = app.sheets.firstMatch.exists ? app.sheets.firstMatch : app.windows["pointe.main"]
        for _ in 0..<8 where !(element.exists && element.isHittable) { list.scroll(byDeltaX: 0, deltaY: -250) }
        for _ in 0..<8 where !(element.exists && element.isHittable) { list.scroll(byDeltaX: 0, deltaY: 250) }
        return element
    }

    @MainActor func testAScopedYesIsALineWithWhoHowOftenTheRequestAndStop() {
        launch("scopedYes")
        let used = any("scopedYes.5c0ffee1"), unused = any("scopedYes.5c0ffee2")
        XCTAssertTrue(used.waitForExistence(timeout: 10), "a line for each request a scoped yes approves again")
        XCTAssertTrue(unused.exists)
        XCTAssertTrue(text("Approved again for this session · Approved again 3 times", in: used).exists, "how often")
        XCTAssertTrue(text("Approved again for this session · Not needed again yet", in: unused).exists)
        XCTAssertTrue(text("Bash: Run the pricing tests\n{\"command\": \"uv run pytest -q tests/test_pricing.py\"}", in: used).exists,
                      "the exact request")
        XCTAssertTrue(text("billing/main", in: used).exists, "who asked")
        // The dock rests on its bottom, where the last card's button is: the lower line's Stop is whole and takes a click
        // at launch, with nothing scrolled (ballerine-io/pointe#32: it sat half under the dock's edge and a click did nothing).
        let stop = unused.descendants(matching: .any)["scopedYesStop"].firstMatch
        XCTAssertTrue(stop.waitForExistence(timeout: 5))
        let bar = any("micRing").frame
        shot("09-scoped-yes")
        // Its frame is where it is laid out, clipped or not: under the dock's edge it reached down past the mic's top.
        // (isHittable is no use here: XCUITest answers false for a button in this scroll view wherever it is.)
        XCTAssertLessThanOrEqual(stop.frame.maxY, bar.minY, "the lower Stop approving is whole, above the bar: \(stop.frame), the mic at \(bar)")
        press(stop)
        XCTAssertTrue(unused.waitForNonExistence(timeout: 5), "stopped: the line goes")
        XCTAssertTrue(used.exists, "the other stays")
        XCTAssertFalse(any("scopedYesFailed").exists)

        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5))
        let setting = reveal(any("neverForSessionSetting"))
        XCTAssertTrue(setting.exists, "Settings → Permissions has the switch")
        XCTAssertTrue(said(setting).contains("Never approve for the whole session") || text("Never approve for the whole session").exists,
                      said(setting))
        XCTAssertEqual(value(setting), "0", "off on a new Mac: a scoped yes is allowed")
        // That it flips is the Mac smoke's: it presses every switch in Settings through the Accessibility API. A click
        // from XCUITest at the switch's centre does not move it, and one at its right end lands outside the sheet.
        shot("10-scoped-yes-setting")
    }

    @MainActor func testQuickChipsSetALengthAndEveryVoiceHasASpeed() {
        launch("call")
        let length = any("quickLength")
        XCTAssertTrue(length.waitForExistence(timeout: 10))
        XCTAssertEqual(value(length), "Concise")
        XCTAssertTrue(any("quickSpeed").exists, "the speed chip, whatever the voice")
        press(length)
        let detailed = app.menuItems.matching(NSPredicate(format: "title BEGINSWITH %@", "Detailed")).firstMatch
        XCTAssertTrue(detailed.waitForExistence(timeout: 5), "the levels")
        detailed.click()
        XCTAssertEqual(settled(length, from: "Concise"), "Detailed")
    }

    @MainActor func testAddSessionsListsTicksAndTheReadBackIsACard() {
        launch("call")
        let add = any("addSessions")
        XCTAssertTrue(add.waitForExistence(timeout: 10), "the sessions column's Add sessions")
        press(add)
        let recon = any("addSessionsRow.pentest-recon"), invoices = any("addSessionsRow.invoices")
        XCTAssertTrue(recon.waitForExistence(timeout: 10), "the Mac's listing")
        XCTAssertTrue(invoices.exists && any("addSessionsRow.docs").exists && any("addSessionsRow.billing-migration").exists)
        let join = app.buttons.matching(identifier: "addSessionsJoin").firstMatch
        XCTAssertFalse(join.isEnabled, "nothing ticked")
        press(recon)
        press(invoices)
        XCTAssertTrue(join.wait(for: \.isEnabled, toEqual: true, timeout: 5))
        XCTAssertTrue(said(join).contains("Join 2") || join.title == "Join 2", said(join))
        shot("14-add-sessions")
        press(app.buttons.matching(identifier: "addSessionsCancel").firstMatch)
        XCTAssertTrue(recon.waitForNonExistence(timeout: 5), "Cancel closes the sheet")
        app.terminate()

        launch("attachPending")
        let line = any("attachLine")
        XCTAssertTrue(line.waitForExistence(timeout: 10))
        let readBack = "Join pentest-recon, the Claude Code session in pentest-notes, and invoices, the Codex session in billing, on studio? Say yes or tap."
        XCTAssertTrue(said(line).contains(readBack), "the exact read-back: \(said(line))")
        XCTAssertTrue(any("attachConfirm").exists)
        shot("15-attach-card")
        press(any("attachCancel"))
        XCTAssertTrue(line.waitForNonExistence(timeout: 5), "Cancel drops it, with no Touch ID")
    }
}
