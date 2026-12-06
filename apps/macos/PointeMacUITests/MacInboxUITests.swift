import XCTest

/// The inbox in the menu bar item's menu (InboxMenu.swift, docs/features/inbox.md), on a demo status given at launch
/// (`-demoStatus`): nothing is fetched or sent. A held request shows its exact text with Deny and Approve; what an agent
/// reported never shows the word "approve"; Deny takes the request out of the menu. Approve asks for Touch ID, which a
/// runner cannot give, so it is not pressed here: InboxTests holds the digest it sends.
final class MacInboxUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    private static func status(held: Bool) -> String {
        let request = #"git push --force-with-lease origin retry-fix"#
        let sessions = [
            #"{"name": "billing/main", "working": true, "waiting": false}"#,
            #"{"name": "docs", "working": false, "waiting": false, "needs": "Should I approve the release notes or rewrite them?"}"#,
            #"{"name": "mobile", "working": false, "waiting": false}"#,
        ] + (held ? [#"{"name": "api", "working": true, "waiting": true, "request": "\#(request)", "request_id": "ab12cd34", "voice_can_approve": true}"#] : [])
        let attention = [
            #"{"id": "question:docs:1", "kind": "question", "session": "docs", "title": "docs needs you", "body": "Should I approve the release notes or rewrite them?", "at": 900, "trust": "reported", "action_digest": "bbbb"}"#,
            #"{"id": "terminal:mobile:1", "kind": "terminal", "session": "mobile", "title": "mobile waits in its terminal", "body": "A permission prompt waits in its terminal. Answer it there.", "at": 800, "trust": "reported"}"#,
        ] + (held ? [#"{"id": "permission:ab12cd34", "kind": "permission", "session": "api", "request_id": "ab12cd34", "title": "api needs approval", "body": "Bash", "at": 1000, "trust": "held", "action_digest": "aaaa"}"#] : [])
        return #"{"active": "billing/main", "connected": false, "mode": "orchestrator", "polish": false, "hearing": "", "sessions": [\#(sessions.joined(separator: ","))], "attention": [\#(attention.joined(separator: ","))], "talk": []}"#
    }

    /// `dark`: the app's own Appearance setting at Dark (its menus follow), for the dark screenshot; the system is left as it is.
    @MainActor private func launch(held: Bool, dark: Bool = false) {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-demoStatus", Self.status(held: held), "-PointeOpenWindow", "YES",
                               "-ApplePersistenceIgnoreState", "YES"] + (dark ? ["-pointe.theme", "dark"] : [])
        app.launch()
    }

    /// The menu bar item's menu, open, and the titles of its items.
    @MainActor private func openMenu() -> (XCUIElement, [String]) {
        let item = app.descendants(matching: .statusItem).firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "the menu bar item is there")
        item.click()
        let menu = item.descendants(matching: .menu).firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 5), "its menu opens")
        let titles = menu.descendants(matching: .menuItem).allElementsBoundByIndex.map(\.title)
        return (menu, titles)
    }

    @MainActor private func shot(_ name: String) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
    }

    @MainActor func testNoReportedItemInTheMenuSaysApprove() {
        launch(held: false)
        let (_, titles) = openMenu()
        XCTAssertTrue(titles.contains("Needs you") || titles.contains { $0.hasPrefix("docs: Asks you") }, "\(titles)")
        XCTAssertTrue(titles.contains { $0.hasPrefix("docs: Asks you") } && titles.contains { $0.hasPrefix("mobile: Waiting at its terminal") },
                      "\(titles)")
        // Pointe's own words: every item but the agent's quoted question, which asks it in its own words
        let ours = titles.filter { !$0.hasPrefix("Should I approve") }
        XCTAssertFalse(ours.contains { $0.range(of: "approv", options: .caseInsensitive) != nil && $0 != "Pointe does not hold this request. A reply goes to the agent as words." },
                       "no reported item says approve: \(ours)")
        // the submenus too: what each reported item offers
        for name in ["docs: Asks you", "mobile: Waiting at its terminal"] {
            let sub = app.menuItems.matching(NSPredicate(format: "title BEGINSWITH %@", name)).firstMatch
            sub.hover()
            let offered = sub.descendants(matching: .menuItem).allElementsBoundByIndex.map(\.title)
            XCTAssertTrue(offered.contains("Dismiss"), "\(name): \(offered)")
            XCTAssertFalse(offered.contains { $0 == "Approve" || $0 == "Deny" }, "\(name): \(offered)")
        }
        shot("inbox-menu-reported-light")
        app.typeKey(.escape, modifierFlags: [])
    }

    @MainActor func testAHeldRequestShowsItsExactTextWithDenyAndApproveAndDenyTakesItOut() {
        launch(held: true, dark: true)
        _ = openMenu()
        shot("inbox-menu-held-dark")
        app.typeKey(.escape, modifierFlags: [])
        launch(held: true)
        let (menu, titles) = openMenu()
        XCTAssertTrue(titles.contains("api: Needs approval"), "\(titles)")
        XCTAssertTrue(titles.contains("git push --force-with-lease origin retry-fix"), "the exact request: \(titles)")
        XCTAssertTrue(titles.contains("Approve") && titles.contains("Deny"), "\(titles)")
        shot("inbox-menu-held-light")
        menu.menuItems["Deny"].firstMatch.click()  // Deny needs no one
        let (_, after) = openMenu()
        XCTAssertFalse(after.contains("api: Needs approval"), "answered: out of the menu: \(after)")
        app.typeKey(.escape, modifierFlags: [])
    }
}
