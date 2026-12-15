import XCTest

/// The iPhone's first minute (docs/features/inbox.md, docs/phone.md): with no call up the home is the inbox the Mac and
/// the page show, on the -demo fixtures (`inbox`, `inboxEmpty`: no Mac, nothing sent); the pairing screen says where to
/// install Pointe. VoiceOver reads each card whole, in screen order, and every button says whose item it acts on; at
/// XXL text every answer is still reached. Screenshots go to INBOX_SHOTS, light and dark.
@MainActor
final class InboxUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String, dark: Bool = false, more: [String] = []) {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-pointe.theme", dark ? "dark" : "light"] + more
        app.launch()
        XCTAssertTrue(any("inboxHome").waitForExistence(timeout: 15), "\(screen): the home is the inbox")
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["INBOX_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    /// Scrolls the inbox toward `element`, a third of its height at a time, until it can be tapped: at XXL text the inbox
    /// is short, and a whole swipe carried a button from below the view to above it.
    private func reach(_ element: XCUIElement) {
        let box = any("inboxHome")
        for _ in 0..<16 {
            guard !(element.exists && element.isHittable) else { break }
            let below = element.frame.minY > box.frame.midY
            box.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: below ? 0.7 : 0.3))
                .press(forDuration: 0.05, thenDragTo: box.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: below ? 0.37 : 0.63)))
        }
        XCTAssertTrue(element.exists && element.isHittable, "\(element) can be reached")
    }

    func testWithNoCallTheHomeListsWhatNeedsYouWhatWorksAndWhatFinished() {
        launch("inbox")
        let api = any("inboxItem.api")
        XCTAssertTrue(api.waitForExistence(timeout: 5))
        XCTAssertGreaterThanOrEqual(any("inboxNeedsYou").frame.minY, any("inboxHome").frame.minY,
                                    "it opens at its top: Needs you, then the first card, on the screen")
        XCTAssertGreaterThanOrEqual(api.frame.minY, any("inboxHome").frame.minY)
        XCTAssertTrue(api.label.hasPrefix("api, Needs approval. Tool: Bash in /work/other-repo. What runs: git push --force-with-lease origin retry-fix"),
                      api.label)
        XCTAssertTrue(any("inboxItem.docs").label.hasPrefix("docs, Asks you. Its words: Should the changelog"), any("inboxItem.docs").label)
        XCTAssertTrue(any("inboxItem.mobile").label.hasPrefix("mobile, Replied. Its words: The release build passes"), any("inboxItem.mobile").label)
        XCTAssertTrue(app.buttons["Approve api's request"].exists && app.buttons["Deny api's request"].exists)
        XCTAssertTrue(app.buttons["Reply, docs"].exists && app.buttons["Dismiss, docs"].exists)
        XCTAssertTrue(app.buttons["Hear it, mobile"].exists && app.buttons["Dismiss, mobile"].exists)
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@ AND NOT (label CONTAINS %@)", "Approve", "api")).firstMatch.exists,
                       "a reported item never says approve")
        XCTAssertEqual(any("armedCount").label, "Watching 2 sessions")
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "armedCount").count, 1, "said once")
        XCTAssertGreaterThan(any("armedCount").frame.minY, any("inboxWorking").frame.minY,
                             "the watches sit under Working, with the work they wait on, not in the header")
        shot("inbox-light")
        reach(any("inboxDone"))
        XCTAssertTrue(app.staticTexts["billing/main: Working"].exists)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "shop: 3 turns, last at")).firstMatch.exists)
        shot("inbox-light-done")
        launch("inbox", dark: true)
        XCTAssertTrue(any("inboxItem.api").waitForExistence(timeout: 5))
        shot("inbox-dark")
    }

    /// VoiceOver goes down the screen: the sections in order, each a heading, each card before its own answers.
    func testVoiceOverReadsTheSectionsInOrderAsHeadingsAndEveryControlHasAName() {
        launch("inbox")
        XCTAssertTrue(any("inboxItem.api").waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Nothing said yet"].exists, "the empty conversation under the inbox is not read")
        let needs = any("inboxNeedsYou")
        XCTAssertEqual(needs.label.lowercased(), "needs you")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "identifier == 'inboxNeedsYou'")).firstMatch.exists)
        XCTAssertLessThan(needs.frame.minY, any("inboxItem.api").frame.minY)
        XCTAssertLessThan(any("inboxItem.api").frame.minY, app.buttons["Approve api's request"].frame.minY, "the card, then its answers")
        XCTAssertLessThan(any("inboxItem.api").frame.minY, any("inboxItem.docs").frame.minY, "held first")
        reach(any("inboxDone"))
        XCTAssertLessThan(any("inboxWorking").frame.minY, any("inboxDone").frame.minY)
        for button in app.buttons.allElementsBoundByIndex where button.exists && button.identifier.hasPrefix("inbox.") {
            XCTAssertFalse(button.label.trimmingCharacters(in: .whitespaces).isEmpty, "\(button.identifier) has a name")
        }
    }

    func testDenyAndDismissTakeTheirItemOut() {
        launch("inbox")
        let deny = app.buttons["Deny api's request"]
        XCTAssertTrue(deny.waitForExistence(timeout: 5))
        deny.tap()
        XCTAssertTrue(any("inboxItem.api").waitForNonExistence(timeout: 5), "denied: out of the inbox")
        app.buttons["Dismiss, docs"].tap()
        XCTAssertTrue(any("inboxItem.docs").waitForNonExistence(timeout: 5), "dismissed: out of the inbox")
        XCTAssertTrue(any("inboxItem.mobile").exists)
    }

    func testApproveAsksForFaceIDFirst() {
        Biometry.enrol()
        launch("inbox")
        let approve = app.buttons["Approve api's request"]
        XCTAssertTrue(approve.waitForExistence(timeout: 5))
        sleep(1)  // an Approve waits a moment after the request appears (InboxArming)
        approve.tap()
        Biometry.allowFaceID()
        sleep(1)
        XCTAssertTrue(any("inboxItem.api").exists, "nothing approved before Face ID")
        Biometry.match(true)
        XCTAssertTrue(any("inboxItem.api").waitForNonExistence(timeout: 10), "approved after Face ID: out of the inbox")
    }

    /// Cancelling Face ID took the request out of the inbox, with nothing approved: it stays, says so, and can be
    /// answered. "Cancel" comes with "Face Not Recognized", seconds after the mismatch on a loaded runner.
    func testCancellingFaceIDKeepsTheRequestAndSaysNoAnswerWasSent() {
        Biometry.enrol()
        launch("inbox")
        let approve = app.buttons["Approve api's request"]
        XCTAssertTrue(approve.waitForExistence(timeout: 5))
        XCTAssertTrue(approve.waitToBeLive(), "it takes a tap a moment after it shows (TapHold)")
        approve.tap()
        Biometry.allowFaceID()
        let cancel = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Cancel"].firstMatch
        for _ in 0..<5 {  // a mismatch sent before the sheet is up is lost: send it again
            guard !cancel.exists else { break }
            sleep(1)
            Biometry.match(false)
            _ = cancel.waitForExistence(timeout: 5)
        }
        XCTAssertTrue(cancel.exists, "Face ID's own Cancel")
        cancel.tap()
        let line = any("inboxAnswer.api")
        XCTAssertTrue(line.waitForExistence(timeout: 10), "what came of it")
        XCTAssertEqual(line.label, "Cancelled. No answer sent.")
        XCTAssertTrue(any("inboxItem.api").exists, "nothing was approved: the request stays")
        shot("inbox-cancelled")
        XCTAssertTrue(approve.waitToBeLive(), "and can be answered")
        app.buttons["Deny api's request"].tap()
        XCTAssertTrue(any("inboxItem.api").waitForNonExistence(timeout: 5), "denied: out of the inbox")
    }

    /// Notifications are off until turned on: the empty inbox says so, and its button opens Settings, Notifications.
    /// Off is pinned at launch: an earlier test in the same simulator may have turned them on.
    func testNothingWaitingSaysWhereNewsWillCome() {
        launch("inboxEmpty", more: ["-pointe.alerts", "NO"])
        let empty = any("inboxEmpty")
        XCTAssertTrue(empty.waitForExistence(timeout: 5))
        XCTAssertTrue(empty.label.contains("Nothing needs you.") && empty.label.contains("Pointe will tell you here. Notifications are off."),
                      empty.label)
        XCTAssertFalse(any("armedCount").exists, "nothing watched: no count")
        shot("inbox-empty-light")
        let turnOn = app.buttons["inboxTurnOnAlerts"]
        XCTAssertTrue(turnOn.exists, "the way to turn them on")
        turnOn.tap()
        XCTAssertTrue(any("alertsPhone").waitForExistence(timeout: 5), "Settings, Notifications")
        launch("inboxEmpty", dark: true, more: ["-pointe.alerts", "NO"])
        XCTAssertTrue(any("inboxEmpty").waitForExistence(timeout: 5))
        shot("inbox-empty-dark")
    }

    /// At XXL text every card is whole and every answer can still be reached and tapped.
    func testAtXXLTextEveryAnswerIsReached() {
        launch("inbox", more: ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryXXL"])
        XCTAssertTrue(any("inboxItem.api").waitForExistence(timeout: 5))
        shot("inbox-xxl")
        for name in ["Approve api's request", "Deny api's request", "Reply, docs", "Dismiss, docs", "Hear it, mobile", "Dismiss, mobile"] {
            reach(app.buttons[name])
        }
        shot("inbox-xxl-scrolled")
    }

    /// Opened before Pointe is on the computer: the pairing screen says where to get it.
    func testThePairingScreenSaysWhereToInstallPointeFirst() {
        app = XCUIApplication()
        app.launchEnvironment["POINTE_FORGET"] = "1"
        app.launchArguments = ["-pointe.theme", "light"]
        app.launch()
        XCTAssertTrue(app.buttons["tryDemo"].waitForExistence(timeout: 15), "the pairing screen")
        let install = app.links["installPointe"].exists ? app.links["installPointe"] : any("installPointe")
        for _ in 0..<4 { guard !(install.exists && install.isHittable) else { break }; app.swipeUp() }
        XCTAssertTrue(install.isHittable)
        XCTAssertEqual(install.label, "Install Pointe on your Mac")
        XCTAssertEqual(any("installPointeCommand").label, "/pointe:setup phone", "the command whole, on its own line")
        shot("pair-install-light")
    }
}
