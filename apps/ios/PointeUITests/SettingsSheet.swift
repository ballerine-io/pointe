import XCTest

/// Settings, the sheet behind the ••• button: a list longer than a screen, so an item may need scrolling to.
extension XCUIApplication {
    var settingsOpen: Bool { navigationBars["Settings"].exists }

    /// Opens Settings from the ••• button. On a loaded CI simulator one tap in a few hundred is dropped (the nightly full
    /// tier failed on it now and then, each test passing alone): the button is waited for until it takes a tap, the
    /// sheet is waited for by its title, and a tap that opened nothing is made once more.
    func openSettings() {
        guard !settingsOpen else { return }
        let button = buttons["settingsButton"].exists ? buttons["settingsButton"] : buttons["Settings"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 15), "the ••• button")
        for attempt in 0..<2 {
            XCTAssertTrue(waitUntil(button, \.isHittable, timeout: 5), "the ••• button takes a tap")
            button.tap()
            if navigationBars["Settings"].waitForExistence(timeout: attempt == 0 ? 5 : 10) { return }
            // Slow, not dropped: the sheet may still be on its way. Tap again only when nothing came.
            if navigationBars["Settings"].waitForExistence(timeout: 2) { return }
        }
        XCTFail("Settings opens")
    }

    /// Waits until `element` has `property`, or `timeout` seconds pass.
    func waitUntil(_ element: XCUIElement, _ property: KeyPath<XCUIElement, Bool>, timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if element.exists && element[keyPath: property] { return true }
            usleep(200_000)
        }
        return element.exists && element[keyPath: property]
    }

    /// An item of Settings by its identifier or its words, opened and scrolled to.
    func settingsItem(_ id: String, _ type: XCUIElement.ElementType = .any) -> XCUIElement {
        openSettings()
        let item = descendants(matching: type)[id].firstMatch
        let list = collectionViews.firstMatch
        let screen = windows.firstMatch.frame
        let bottom = screen.maxY - 60  // clear of the screen's edge, where a tap can miss
        // A row scrolled up under the title bar still reads as hittable, but a tap there reaches the sheet's edge.
        let top = navigationBars["Settings"].frame.maxY
        // isHittable records a failure, not false, for a row the list still holds outside the window, as while it glides
        // after a swipe ("Activation point invalid"): only a row whose middle is on the screen is asked. Each read of the
        // row is a query of the app (about half a second on CI): its frame is read once per look.
        func place() -> (below: Bool, shown: Bool) {
            guard item.exists else { return (false, false) }
            let frame = item.frame
            let middle = CGPoint(x: frame.midX, y: frame.midY)
            guard screen.contains(middle), frame.minY >= top, item.isHittable else { return (false, false) }
            return (true, frame.maxY < bottom)
        }
        var swiped = false
        for _ in 0..<6 {  // the last row stays near the edge
            guard !place().shown else { break }
            list.swipeUp(velocity: .slow)
            swiped = true
        }
        for _ in 0..<6 {
            guard !place().below else { break }
            list.swipeDown(velocity: .slow)
            swiped = true
        }
        if swiped { sleep(1) }  // a tap while the list still glides stops it instead of reaching the item
        return item
    }

    /// A switch in Settings: the tap goes to the switch itself, not to the words beside it. On a loaded CI simulator a tap
    /// at the switch's centre is now and then dropped (the app idle, the switch never moves): tap until its value changes.
    func flipSetting(_ id: String) {
        let row = settingsItem(id, .switch)
        XCTAssertTrue(row.exists, "Settings has \(id)")
        let control = row.switches.firstMatch
        let moved = NSPredicate(format: "value != %@", (row.value as? String) ?? "")
        for _ in 0..<3 {
            (control.exists ? control : row).tap()
            if XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: moved, object: row)], timeout: 3) == .completed { return }
        }
    }

    /// Done, with the same care as opening: one tap more if the sheet stayed.
    func closeSettings() {
        guard settingsOpen else { return }
        let done = navigationBars["Settings"].buttons["Done"]
        for _ in 0..<2 {
            if waitUntil(done, \.isHittable, timeout: 5) { done.tap() }
            if navigationBars["Settings"].waitForNonExistence(timeout: 5) { return }
        }
        XCTFail("Settings closes")
    }
}

extension XCUIElement {
    /// Picks this item of an open menu. A tap while the menu is still opening is dropped and the menu stays up:
    /// tap until the item is gone, then wait for what it opens by that view's identifier.
    func pick() {
        for _ in 0..<3 {
            tap()
            if waitForNonExistence(timeout: 3) { return }
        }
    }
}
