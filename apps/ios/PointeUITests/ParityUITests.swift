import Darwin
import XCTest

/// What the page did and the app now does too, on the -demo fixtures. No Mac needed.
/// Screenshots go to PARITY_SHOTS when it names a folder.
@MainActor
final class ParityUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen]
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    func testSettingsShowTheMacsLocalModeReadOnly() throws {
        launch("call")
        app.openSettings()
        let line = app.descendants(matching: .any)
            .matching(NSPredicate(format: "label CONTAINS %@", "Voice stays on your Mac · models here")).firstMatch
        // A read-only line takes no tap, so settingsItem, which scrolls until its item is hittable, scrolled past it
        // and back: scroll until the line is drawn on the screen.
        let bottom = app.windows.firstMatch.frame.maxY
        for _ in 0..<10 {
            guard !(line.exists && line.frame.maxY < bottom) else { break }
            app.collectionViews.firstMatch.swipeUp(velocity: .slow)
        }
        shot("settings-local")
        XCTAssertTrue(line.waitForExistence(timeout: 5), "the local mode line is in Settings")
    }

    /// The page's "Memory paused" chip, under the call's state: the phone cannot open the Mac's page, so a tap says where
    /// Memory is. A call whose memory runs has no chip.
    func testMemoryPausedShowsUnderTheCallsStateAndATapSaysWhereMemoryIs() throws {
        launch("memoryPaused")
        let chip = app.buttons["memoryPaused"].firstMatch
        XCTAssertTrue(chip.waitForExistence(timeout: 15))
        XCTAssertEqual(chip.label, "Memory paused for this call")
        XCTAssertGreaterThan(chip.frame.minY, any("statusLine").frame.minY, "under the call's state")
        shot("memory-paused")
        chip.tap()
        let alert = app.alerts["Memory paused for this call"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        XCTAssertTrue(alert.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "open Pointe's page there, then Settings, Memory")).firstMatch.exists)
        shot("memory-paused-tapped")
        alert.buttons["OK"].tap()
        app.terminate()
        launch("call")
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["memoryPaused"].exists, "memory runs: no chip")
    }

    /// "Tell me when it's done": the phone is not a screen for the list of watches, so its home says how many sessions are
    /// watched, and never which. None armed, no line.
    func testTheHomeSaysHowManySessionsAreWatchedAndNoName() throws {
        launch("armed")
        let line = any("armedCount")
        XCTAssertTrue(line.waitForExistence(timeout: 15))
        XCTAssertEqual(line.label, "Watching 2 sessions")
        XCTAssertFalse(app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "Watching \"")).firstMatch.exists,
                       "no session's name on the phone")
        shot("armed-count")
        app.terminate()
        launch("call")
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        XCTAssertFalse(any("armedCount").exists, "nothing armed: no line")
    }

    private func launch(_ screen: String, _ more: [String]) {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish"] + more
        app.launch()
    }

    /// As the page: once after Pointe on the Mac changed version, "Pointe was updated to 0.13.0: <subject>", What's new
    /// on the changelog, and Dismiss, which this app remembers. A first look only remembers.
    func testAfterAnUpdateTheLineIsSaidOnceWithWhatsNewAndDismissKeepsItAway() throws {
        launch("updated", ["-demoUpdateSeen", "0.12.6"])
        let line = any("updateLineText")
        XCTAssertTrue(line.waitForExistence(timeout: 15))
        XCTAssertEqual(line.label, "Pointe was updated to 0.13.0: The inbox on the iPhone, and a line when Pointe was updated")
        XCTAssertTrue(any("updateWhatsNew").exists, "What's new")
        let dismiss = app.buttons["updateDismiss"]
        XCTAssertEqual(dismiss.label, "Dismiss: Pointe was updated to 0.13.0")
        shot("update-line")
        dismiss.tap()
        XCTAssertTrue(any("updateLine").waitForNonExistence(timeout: 5), "dismissed")
        launch("updated", [])
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        XCTAssertFalse(any("updateLine").exists, "remembered: not said again")
    }

    func testAFirstLookSaysNothingAboutAnUpdate() throws {
        launch("updated", ["-demoUpdateSeen", ""])
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        sleep(1)
        XCTAssertFalse(any("updateLine").exists, "a first install is not an update")
    }

    /// This app older than Pointe on the Mac: one line that says so and how to update it.
    func testAnAppOlderThanPointeOnTheMacSaysUpdateIt() throws {
        launch("appOlder", [])
        let older = any("appOlder")
        XCTAssertTrue(older.waitForExistence(timeout: 15))
        XCTAssertTrue(older.label.hasPrefix("Update the Pointe app: Pointe on your Mac is 0.99.0; this app is "), older.label)
        XCTAssertTrue(older.label.hasSuffix("Update Pointe from the App Store, or TestFlight if you test it there."), older.label)
        shot("app-older")
        launch("call", [])
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 15))
        XCTAssertFalse(any("appOlder").exists)
    }

    /// Two sessions in a side chat: the strip over the dock with Open and Stop, then the panel with each message said as
    /// whose, when and what, who writes now, and the state's buttons. Stop takes the strip away.
    func testASideChatShowsItsStripAndItsPanel() throws {
        launch("sideChat", [])
        let strip = any("sideChatStrip")
        XCTAssertTrue(strip.waitForExistence(timeout: 15))
        XCTAssertEqual(any("sideChatStripLine").label, "Side chat: billing and shop · 3 of 6 · working")
        let stop = app.buttons["sideChatStop"]
        XCTAssertTrue(stop.exists)
        XCTAssertEqual(stop.label, "Stop")
        shot("side-chat-strip")
        app.buttons["sideChatOpen"].tap()
        XCTAssertTrue(any("sideChatPanel").waitForExistence(timeout: 5), "Open shows the panel")
        XCTAssertEqual(any("sideChatTopic").label, "billing and shop, about: the retry contract for failed charges")
        XCTAssertEqual(any("sideChatCounters").label, "message 3 of 6 · 4:10 left")
        let shop = any("sideChatMessage.3")
        XCTAssertTrue(shop.waitForExistence(timeout: 5))
        XCTAssertTrue(shop.label.hasPrefix("shop, "), shop.label)
        XCTAssertTrue(shop.label.hasSuffix("should shop hold the second request until the first ends?"), "whose, when, then the words: \(shop.label)")
        XCTAssertTrue(any("sideChatShowAll.2").exists, "billing's long message shows its first part, with Show all")
        XCTAssertEqual(any("sideChatWriting").label, "billing is writing…")
        for id in ["sideChatStop", "sideChatPause", "sideChatTell"] { XCTAssertTrue(app.buttons[id].exists, id) }
        XCTAssertFalse(app.buttons["sideChatContinue"].exists, "it runs: Pause, not Continue")
        shot("side-chat-panel")
        app.buttons["sideChatDone"].tap()
        XCTAssertTrue(stop.waitForExistence(timeout: 5), "closed: the strip again")
        stop.tap()
        XCTAssertTrue(strip.waitForNonExistence(timeout: 5), "stopped: the strip goes")
    }

    /// A side chat read back and waiting: the exact words, No and Start. Start asks for Face ID, so this stops before it.
    func testASideChatsReadBackHasStartAndNo() throws {
        launch("sideChatPending", [])
        let start = app.buttons["sideChatStart"]
        XCTAssertTrue(start.waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["sideChatNo"].exists)
        XCTAssertTrue(any("sideChatLine").label.hasSuffix("I approve nothing: a request for approval comes to you. Start?"), any("sideChatLine").label)
        XCTAssertFalse(any("sideChatStrip").exists, "nothing runs yet")
        shot("side-chat-pending")
        sleep(1)  // its buttons wait a moment after the card is drawn
        app.buttons["sideChatNo"].tap()
        XCTAssertTrue(any("sideChatCard").waitForNonExistence(timeout: 5), "No takes the card away, with no Face ID")
    }

    /// An ended side chat keeps its strip until its panel was opened: Pointe's summary over the transcript. Erase is the
    /// page's and the Mac's (the route takes a screen of the Mac only), so the phone has none.
    func testAnEndedSideChatShowsPointesSummaryOverTheTranscript() throws {
        launch("sideChatEnded", [])
        XCTAssertTrue(any("sideChatStrip").waitForExistence(timeout: 15))
        XCTAssertEqual(any("sideChatStripLine").label, "Side chat: billing and shop · 5 of 6 · ended")
        XCTAssertFalse(app.buttons["sideChatStop"].exists, "nothing to stop")
        app.buttons["sideChatOpen"].tap()
        let summary = any("sideChatSummary")
        XCTAssertTrue(summary.waitForExistence(timeout: 5))
        XCTAssertTrue(summary.label.contains("Pointe's summary") && summary.label.contains("Open: whether shop logs the key for support."), summary.label)
        XCTAssertEqual(any("sideChatTranscript").label, "Transcript (5 messages)")
        XCTAssertTrue(any("sideChatEnded").label.hasSuffix(": shop said it is done."), any("sideChatEnded").label)
        XCTAssertFalse(app.buttons["sideChatErase"].exists, "no Erase on the phone")
        XCTAssertFalse(app.buttons["sideChatStop"].exists)
        XCTAssertLessThan(summary.frame.minY, any("sideChatTranscript").frame.minY, "the summary first")
        shot("side-chat-ended")
        app.buttons["sideChatDone"].tap()
        XCTAssertTrue(any("sideChatStrip").waitForNonExistence(timeout: 5), "read once: the strip goes")
    }

    /// A screenshot for the eye: XCUITest cannot see where a glyph lands. Hebrew and Arabic end at the left edge.
    func testRightToLeftMessagesSnapshot() throws {
        launch("rtl")
        let bot = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "הבדיקות עוברות")).firstMatch
        XCTAssertTrue(bot.waitForExistence(timeout: 15))
        shot("rtl-conversation")
    }

    /// The Sessions sheet opens at half height: on an SE its lazy list has not drawn the lower rows yet. Pull it up.
    private func expandSessionsSheet() {
        let bar = app.navigationBars["Sessions"]
        XCTAssertTrue(bar.waitForExistence(timeout: 15))
        let top = app.windows.firstMatch.frame.height * 0.2
        for _ in 0..<4 {  // a swipe now and then only scrolls: until the sheet is full height
            guard bar.frame.minY > top else { break }
            bar.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
                .press(forDuration: 0.1, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.02)))
            sleep(1)
        }
        XCTAssertLessThanOrEqual(bar.frame.minY, top, "the Sessions sheet is full height")
    }

    func testDisconnectingASessionAsksFirst() throws {
        launch("sessions")
        expandSessionsSheet()
        let row = app.cells.containing(.staticText, identifier: "docs").firstMatch  // the sheet's row, not the chip under it
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        row.swipeLeft()
        app.buttons["Disconnect"].firstMatch.tap()
        let ask = app.staticTexts["Disconnect docs from the voice? It keeps running in its terminal."]
        XCTAssertTrue(ask.waitForExistence(timeout: 5), "a swipe asks before it disconnects")
        shot("disconnect-confirm")
        // outside the popover: cancel. The region that dismisses it covers the screen; above the popover is the status
        // bar on a tall iPhone, where a tap reaches nothing.
        let outside = app.otherElements["PopoverDismissRegion"]
        if outside.exists {
            outside.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.9)).tap()
        } else {
            app.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: ask.frame.midX, dy: max(30, ask.frame.minY - 80))).tap()
        }
        XCTAssertTrue(ask.waitForNonExistence(timeout: 5))
        XCTAssertTrue(row.exists, "Cancel keeps the session")
    }

    func testTheSessionsSheetShowsRecentRequestsAndTheContextCount() throws {
        launch("sessions")
        expandSessionsSheet()
        XCTAssertTrue(app.staticTexts["Recent requests"].waitForExistence(timeout: 15) || app.otherElements["Recent requests"].exists)
        app.swipeUp()
        let routed = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "→ docs (named)")).firstMatch
        XCTAssertTrue(routed.waitForExistence(timeout: 5), "where the request went")
        XCTAssertTrue(app.descendants(matching: .any)["contextTokens"].waitForExistence(timeout: 5))
        shot("sessions-recent")
    }

    /// The mic is the call's one primary control: in the middle of the screen, in every state (owner's 1.0 feedback).
    /// Screenshots of each state, per device, go to PARITY_SHOTS for the eye.
    func testTheMicSitsInTheMiddleInEveryState() throws {
        let device = (ProcessInfo.processInfo.environment["SIMULATOR_DEVICE_NAME"] ?? "device").replacingOccurrences(of: " ", with: "-")
        var off: [String] = []
        func measure(_ name: String) {
            let mic = app.buttons.matching(NSPredicate(format: "label IN %@", ["Turn mic off", "Turn mic on", "Microphone", "Talking", "Hold to talk"])).firstMatch
            XCTAssertTrue(mic.waitForExistence(timeout: 15), name)
            shot("mic-\(device)-\(name)")
            let width = app.windows.firstMatch.frame.width
            let gap = mic.frame.midX - width / 2
            if abs(gap) > 1 { off.append("\(name): \(Int(gap)) pt from the middle") }
        }
        for screen in ["call", "talking", "meeting", "machines", "drive"] {
            launch(screen)
            measure(screen)
        }
        app.buttons["driveButton"].firstMatch.tap()  // drive mode off: the bar the Mac's 1.0 shows most of the time
        sleep(1)
        measure("drive-off")
        XCTAssertTrue(off.isEmpty, off.joined(separator: "; "))
    }

    func testASessionChipCanBeRenamed() throws {
        launch("call")
        let chip = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "river-lantern")).firstMatch
        XCTAssertTrue(chip.waitForExistence(timeout: 15))
        chip.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).press(forDuration: 1.2)  // under the header material: not "hittable", still on screen
        // One tap only, once the menu is fully open: the alert has a "Rename" button too, so a second tap would submit it.
        let rename = app.buttons["Rename"].firstMatch
        XCTAssertTrue(app.waitUntil(rename, \.isHittable, timeout: 5), "Rename in the chip's menu")
        var frame = rename.frame
        for _ in 0..<10 { usleep(200_000); if rename.frame == frame { break }; frame = rename.frame }  // still opening: it moves
        rename.tap()
        let field = app.alerts.textFields.firstMatch
        let opened = field.waitForExistence(timeout: 5)
        shot("rename")
        XCTAssertTrue(opened, "the rename box opens")
        XCTAssertEqual(field.value as? String, "river-lantern", "with the current name")
        app.alerts.buttons["Cancel"].tap()
        XCTAssertTrue(field.waitForNonExistence(timeout: 5))
    }

    // MARK: focus, history and the Sessions manager (docs/features/sessions.md), on the -demo fixtures

    /// Outside a dialog: cancel it. The region that dismisses it covers the screen; above it is the status bar on a tall
    /// iPhone, where a tap reaches nothing.
    private func cancelDialog(_ ask: XCUIElement) {
        let outside = app.otherElements["PopoverDismissRegion"]
        if outside.exists {
            outside.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.9)).tap()
        } else if app.buttons["Cancel"].exists {
            app.buttons["Cancel"].firstMatch.tap()
        } else {
            app.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: ask.frame.midX, dy: max(30, ask.frame.minY - 80))).tap()
        }
    }

    /// The manager: each row says its agent, state, last activity and notes, never which sessions are watched (the phone
    /// gets the count); Select ticks two and the bar offers Focus on 2; Forget on a session that left asks first.
    func testTheSessionsManagerSelectsSeveralAndForgetAsksFirst() throws {
        launch("sessionsManager", [])
        XCTAssertTrue(app.navigationBars["Sessions"].waitForExistence(timeout: 15))
        let billing = any("session.billing")
        XCTAssertTrue(billing.waitForExistence(timeout: 10))
        XCTAssertTrue(billing.label.hasPrefix("billing, retry on failed charges, Claude, approve, now"), billing.label)
        XCTAssertTrue(billing.label.contains("in focus"), billing.label)
        XCTAssertFalse(billing.label.contains("Watching"), "the phone never says which sessions are watched")
        XCTAssertTrue(any("managerCounts").label.contains("Watching 1"), "the count only")
        XCTAssertTrue(any("session.docs").label.contains("kept quiet"))
        XCTAssertEqual(app.segmentedControls["modePicker"].buttons.count, 3, "All, One and Some")
        shot("sessions-manager")
        app.buttons["managerSelect"].tap()
        billing.tap()
        any("session.shop").tap()
        XCTAssertTrue(any("selectCount").waitForExistence(timeout: 5))
        XCTAssertEqual(any("selectCount").label, "2 selected")
        XCTAssertEqual(app.buttons["selectFocus"].label, "Focus on 2")
        XCTAssertTrue(app.buttons["selectFocus"].isEnabled)
        shot("sessions-manager-select")
        app.buttons["managerSelect"].tap()  // Cancel
        XCTAssertTrue(any("selectBar").waitForNonExistence(timeout: 5))
        let lantern = any("managerDeparted.lantern")
        for _ in 0..<5 { guard !(lantern.exists && lantern.isHittable) else { break }; app.swipeUp() }
        XCTAssertTrue(lantern.waitForExistence(timeout: 5), "Left the voice lists it")
        XCTAssertTrue(app.buttons["managerReopen.lantern"].exists, "with Reopen")
        lantern.swipeLeft()
        app.buttons["Forget"].firstMatch.tap()
        let ask = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Forget lantern?")).firstMatch
        XCTAssertTrue(ask.waitForExistence(timeout: 5), "Forget asks first")
        shot("sessions-manager-forget")
        cancelDialog(ask)
        XCTAssertTrue(ask.waitForNonExistence(timeout: 5))
        XCTAssertTrue(lantern.exists, "Cancel forgets nothing")
    }

    /// Some sessions: the conversation keeps the focus's lines, each under its session's name (VoiceOver says the name
    /// first); a row's History narrows it to that session without changing the focus, and Back returns.
    func testSomeSessionsShowsOnlyTheirLinesAndARowsHistoryComesBack() throws {
        launch("someSessions", [])
        let shop = label("shop is running them now")
        XCTAssertTrue(shop.waitForExistence(timeout: 15))
        XCTAssertTrue(shop.label.hasPrefix("About idempotency key header. "), "the session's label first: \(shop.label)")
        XCTAssertFalse(label("quarry asks which branch to use").exists, "out of focus: not in this view")
        shot("some-sessions")
        app.buttons["Sessions"].firstMatch.tap()
        let history = app.buttons["managerHistory.docs"]
        XCTAssertTrue(history.waitForExistence(timeout: 10))
        history.tap()
        let viewing = any("historyViewing")
        XCTAssertTrue(viewing.waitForExistence(timeout: 10))
        XCTAssertTrue(label("Viewing docs's history.").exists)
        shot("history-viewing")
        app.buttons["historyBack"].tap()
        XCTAssertTrue(viewing.waitForNonExistence(timeout: 5))
        XCTAssertTrue(shop.waitForExistence(timeout: 5), "back to the focus")
    }

    /// All sessions on a Mac that labels its lines: each line about a session says which, the orchestrator's and the
    /// session's own, by the short label of its work; the manager shows it under the name.
    func testEveryLineSaysWhichSessionItIsAbout() throws {
        launch("sessionLabels", [])
        let quarry = label("quarry asks which branch to use")
        XCTAssertTrue(quarry.waitForExistence(timeout: 15))
        XCTAssertTrue(quarry.label.hasPrefix("About unified api hardening. Pointe: "), quarry.label)
        XCTAssertTrue(label("shop is running them now").label.hasPrefix("About idempotency key header. "))
        shot("session-labels")
        app.buttons["Sessions"].firstMatch.tap()
        let row = any("session.quarry")
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(row.label.hasPrefix("quarry, unified api hardening, "), row.label)
        shot("session-labels-manager")
    }

    /// One session's own history: your words, the agent's own reply with Pointe's report folded under it, a prompt typed
    /// in its terminal, and Earlier messages for what came before.
    func testOneSessionShowsItsOwnHistoryAndEarlierLines() throws {
        launch("focusHistory", [])
        let reply = any("historyEntry.d:r:bill:1")
        XCTAssertTrue(reply.waitForExistence(timeout: 15), "the agent's own reply")
        XCTAssertTrue(reply.label.hasPrefix("billing: Added three retries"), reply.label)
        XCTAssertTrue(label("Pointe said: billing added the retries").exists, "Pointe's report, folded under it")
        XCTAssertTrue(label("billing · In its terminal").exists || any("historyEntry.d:t:bill:2").label.contains("In its terminal"))
        XCTAssertFalse(any("historyEntry.d:r:shop:1").exists, "another session's reply is not this focus's")
        shot("focus-history")
        let earlier = app.buttons["historyEarlier"]
        for _ in 0..<4 { guard !(earlier.exists && earlier.isHittable) else { break }; app.swipeDown() }
        XCTAssertTrue(earlier.waitForExistence(timeout: 5))
        earlier.tap()
        XCTAssertTrue(any("historyEntry.d:c:1").waitForExistence(timeout: 5), "the earlier page")
        shot("focus-history-earlier")
    }

    /// The manager at an accessibility size: names wrap whole, the state word stays whole, Done stays in reach.
    func testTheSessionsManagerAtAccessibilityXXL() throws {
        launch("sessionsManager", ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXL"])
        let billing = any("session.billing")
        XCTAssertTrue(billing.waitForExistence(timeout: 15))
        XCTAssertTrue(app.navigationBars["Sessions"].buttons["Done"].isHittable)
        XCTAssertLessThanOrEqual(billing.frame.maxX, app.windows.firstMatch.frame.maxX + 1, "nothing runs off the edge")
        shot("sessions-manager-ax-xxl")
    }

    // MARK: machines (docs/design/multi-machine.md, "iPhone app"), on the -demo machines fixtures

    private func label(_ text: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
    }

    private func chip(_ name: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name + ",")).firstMatch
    }

    /// docs/design/brand-v6.md, section 9: the Sessions sheet groups by named machine, and each row says its agent.
    func testTheSessionsSheetGroupsByMachineAndMarksEachSessionsAgent() throws {
        launch("machinesSessions")
        XCTAssertTrue(any("machineSection.studio").waitForExistence(timeout: 15))
        XCTAssertTrue(any("machineChip.devbox").exists, "the machine filter is in the sheet")
        XCTAssertTrue(label("runs on Claude").exists && label("runs on Codex").exists, "a harness mark on each row")
        shot("machines-sessions")
        app.swipeUp()  // a list draws its rows as they come on screen
        XCTAssertTrue(any("machineSection.devbox").waitForExistence(timeout: 5))
        XCTAssertTrue(any("machineSection.devbox").label.contains("devbox · Linux · 23 ms"))
        XCTAssertTrue(label("runs on OpenCode").waitForExistence(timeout: 5))
        XCTAssertTrue(any("machineSection.laptop").waitForExistence(timeout: 5))
    }

    func testOneMachineHasOneSectionAndNoMachineHeader() throws {
        launch("sessions")
        XCTAssertTrue(app.staticTexts["On the voice"].waitForExistence(timeout: 15))
        XCTAssertFalse(any("machineSection.studio").exists)
        XCTAssertTrue(label("runs on Codex").exists, "the mark shows with one machine too")
    }

    /// Appearance is in Settings with the page's three choices; System is the one in force until another is picked.
    func testSettingsOfferSystemLightAndDark() throws {
        launch("call")
        let item = app.settingsItem("appearanceSetting", .button)
        XCTAssertTrue(item.waitForExistence(timeout: 5), "Appearance is in Settings")
        XCTAssertTrue(item.label.contains("Appearance"), item.label)
        item.tap()
        for choice in ["System", "Light", "Dark"] {
            XCTAssertTrue(app.buttons[choice].waitForExistence(timeout: 5), choice)
        }
        shot("settings-appearance")
        app.buttons["System"].tap()
    }

    /// The machine filter lives in the Sessions sheet (one row of chips on the call screen): open it, pick, close it.
    private func filterMachine(_ id: String) {
        app.buttons["Sessions"].firstMatch.tap()
        XCTAssertTrue(any("machineChip.\(id)").waitForExistence(timeout: 10), "the filter is in the Sessions sheet")
        any("machineChip.\(id)").tap()
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(any("machineChip.\(id)").waitForNonExistence(timeout: 5))
    }

    func testOneMachineShowsNoMachineChipsOrBadges() throws {
        launch("machinesOne")
        XCTAssertTrue(chip("billing/main").waitForExistence(timeout: 15))
        XCTAssertFalse(any("machineDivider.studio").exists, "no machine divider with one machine")
        app.buttons["Sessions"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["On the voice"].waitForExistence(timeout: 10))
        XCTAssertFalse(any("machineChip.all").exists, "no filter with one machine")
        XCTAssertFalse(label("on studio").exists, "no machine badge with one machine")
        shot("machines-one")
    }

    func testMachineChipsFilterTheSessionsAndSendNothing() throws {
        launch("machines")
        XCTAssertTrue(chip("billing/main").waitForExistence(timeout: 15))
        XCTAssertFalse(any("machineChip.all").exists, "one row of chips on the call screen: no machine filter there")
        for name in ["studio", "devbox", "laptop"] { XCTAssertTrue(any("machineDivider.\(name)").exists, "the strip is grouped by \(name)") }
        app.buttons["Sessions"].firstMatch.tap()
        for id in ["all", "studio", "devbox", "laptop"] {
            XCTAssertTrue(any("machineChip.\(id)").waitForExistence(timeout: 10), id)
        }
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(chip("shop devbox, on devbox").exists, "a machine badge on each chip while machines mix")
        XCTAssertTrue(label("6 sessions · 2 need you").exists, "shop devbox's request and api's question")
        shot("machines-all")
        filterMachine("devbox")
        XCTAssertTrue(chip("billing/main").waitForNonExistence(timeout: 5), "devbox only")
        XCTAssertTrue(chip("api").exists)
        XCTAssertTrue(label("3 sessions on devbox · 2 need you").waitForExistence(timeout: 5), "the line is filtered too")
        XCTAssertTrue(app.buttons["All sessions mode, on"].exists, "a chip changes no mode")
        shot("machines-filter-devbox")
        filterMachine("all")
        XCTAssertTrue(chip("billing/main").waitForExistence(timeout: 5))
    }

    func testAnOfflineSessionIsDimmedAndSaysSo() throws {
        launch("machines")
        let notes = chip("notes")
        XCTAssertTrue(notes.waitForExistence(timeout: 15))
        XCTAssertTrue(notes.label.contains("on laptop") && notes.label.contains("offline"), notes.label)
        XCTAssertTrue(any("machineDivider.laptop").label.contains("offline"))
    }

    func testTheApprovalCardSaysShopDotDevbox() throws {
        launch("machines")
        XCTAssertTrue(label("shop · devbox needs approval").waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["Approve"].exists && app.buttons["Deny"].exists)
        shot("machines-request")
    }

    func testTheDriveCardSaysShopDotDevboxToo() throws {
        launch("machinesDrive")
        let card = any("driveRequest")
        XCTAssertTrue(card.waitForExistence(timeout: 15))
        XCTAssertTrue(card.label.contains("shop · devbox needs approval"), card.label)
        shot("machines-drive")
    }

    func testAnOfflineRequestHasNoApproveOrDeny() throws {
        launch("machinesOffline")
        XCTAssertTrue(label("notes · laptop needs approval").waitForExistence(timeout: 15))
        XCTAssertTrue(any("requestOffline").exists, "offline: answer it in its terminal")
        XCTAssertFalse(app.buttons["Approve"].exists)
        XCTAssertFalse(app.buttons["Deny"].exists)
        shot("machines-offline-request")
    }

    func testAChipOpensTheSessionsSheetOnItsMachine() throws {
        launch("machines")
        XCTAssertTrue(chip("billing/main").waitForExistence(timeout: 15))
        filterMachine("laptop")  // the strip scrolls: on its own machine, the chip is on screen
        let notes = chip("notes")
        XCTAssertTrue(notes.waitForExistence(timeout: 5))
        notes.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).press(forDuration: 1.2)
        let sessionsOn = app.buttons["Sessions on laptop"].firstMatch
        XCTAssertTrue(sessionsOn.waitForExistence(timeout: 5), "Sessions on laptop in the chip's menu")
        sessionsOn.pick()
        XCTAssertTrue(any("machineChip.all").waitForExistence(timeout: 5))
        any("machineChip.all").tap()  // every machine again: the one asked for still comes first
        let section = any("machineSection.laptop")
        XCTAssertTrue(section.waitForExistence(timeout: 5))
        let studio = any("machineSection.studio")
        XCTAssertTrue(studio.waitForExistence(timeout: 5))
        XCTAssertLessThan(section.frame.minY, studio.frame.minY, "the laptop's section comes first")
        XCTAssertTrue(label("offline since").exists)
        shot("machines-sheet-laptop")
        for name in ["studio", "devbox"] { XCTAssertTrue(any("machineSection.\(name)").exists, name) }
    }

    func testAHebrewSessionNameOnAMachine() throws {
        launch("machines")
        XCTAssertTrue(chip("billing/main").waitForExistence(timeout: 15))
        filterMachine("devbox")
        let hebrew = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "חנות")).firstMatch
        XCTAssertTrue(hebrew.waitForExistence(timeout: 5), app.buttons.allElementsBoundByIndex.map(\.label).joined(separator: " | "))
        shot("machines-rtl")
    }

    // Face ID in the simulator: enrol, then match or not, through the simulator's own notifications.
    // notify(3) is not in Swift's Darwin module: looked up by name.
    private func openMachines() {
        app.settingsItem("machinesItem", .button).tap()
        XCTAssertTrue(any("machine.devbox").waitForExistence(timeout: 5))
        if !any("inviteMachine").exists { app.swipeUp() }  // a small screen: the invite sits under the list
    }

    func testSettingsMachinesListsEachMachine() throws {
        launch("machines")
        openMachines()
        XCTAssertTrue(label("studio (this Mac)").exists)
        XCTAssertTrue(label("Linux · online · 23 ms · 3 sessions · key 3f2a9c41d07be215").exists)
        XCTAssertTrue(label("macOS · offline since").exists)
        XCTAssertFalse(any("revoke.studio").exists, "this Mac cannot be revoked")
        XCTAssertTrue(any("revoke.devbox").exists)
        shot("settings-machines")
    }

    func testInvitingAMachineNeedsFaceIDThenShowsTheCodeCountingDown() throws {
        Biometry.enrol()
        launch("machines")
        openMachines()
        any("inviteMachine").tap()
        Biometry.allowFaceID()
        sleep(1)
        XCTAssertFalse(any("inviteCode").exists, "no code before Face ID")
        Biometry.match(false)
        sleep(2)
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        if springboard.buttons["Cancel"].firstMatch.exists { springboard.buttons["Cancel"].firstMatch.tap() }
        XCTAssertTrue(any("inviteCode").waitForNonExistence(timeout: 3), "a failed Face ID shows no code")
        any("inviteMachine").tap()
        sleep(1)
        Biometry.match(true)
        let code = any("inviteCode")
        XCTAssertTrue(code.waitForExistence(timeout: 10), "the code after Face ID")
        XCTAssertEqual(code.label, "K7PQ-2MXD")
        XCTAssertTrue(label("pointe node join 'pointe://hub?v=1&host=demo.invalid&port=7443").exists, "the whole line to paste")
        let first = any("inviteCountdown").label
        XCTAssertTrue(first.range(of: #"^Expires in (10:00|9:[3-5][0-9])$"#, options: .regularExpression) != nil,
                      "about ten minutes (a slow simulator takes a few seconds to read it): \(first)")
        sleep(2)
        let later = any("inviteCountdown").label
        XCTAssertNotEqual(first, later, "it counts down")
        shot("settings-machines-invite")
        any("cancelInvite").tap()
        XCTAssertTrue(any("inviteMachine").waitForExistence(timeout: 5), "Cancel withdraws the code")
    }

    func testRevokingAMachineAsksThenNeedsFaceID() throws {
        Biometry.enrol()
        launch("machines")
        openMachines()
        any("revoke.devbox").tap()
        XCTAssertTrue(label("Revoke devbox? Its sessions leave the voice").waitForExistence(timeout: 5), "it asks first")
        shot("settings-machines-revoke")
        any("confirmRevoke").tap()
        Biometry.allowFaceID()
        sleep(1)
        XCTAssertTrue(any("machine.devbox").exists, "nothing revoked before Face ID")
        Biometry.match(true)
        XCTAssertTrue(any("machinesDone").waitForExistence(timeout: 10))
        XCTAssertTrue(any("machine.devbox").waitForNonExistence(timeout: 5), "revoked")
    }
}
