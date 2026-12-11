import XCTest

/// A direct conversation with an agent, and the agent's profile (docs/features/direct-conversation.md), on the -demo
/// fixtures: no Mac and no agent needed. The conversation shows her words with the part being said marked and the part
/// that is only on screen, Stop and Again in the bar, Continue on a reply that was cut, what Pointe caught with "Send to
/// mika instead", the other sessions' updates in one strip, and a request for a yes as Pointe's. It opens from a tap on
/// the agent and from a link (which only asks). Screenshots go to PARITY_SHOTS (the ui workflow's parity folder).
@MainActor
final class DirectUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String, dark: Bool = false, english: Bool = true, _ extra: [String] = []) {
        app = XCUIApplication()
        // The open-microphone notice is dismissed once and for all on a real phone: here every launch starts with it.
        app.launchArguments = ["-demo", screen, "-pointe.theme", dark ? "dark" : "light", "-pointe.direct.micNotice", "NO"]
            + (english ? ["-demoEnglish"] : []) + extra
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// A row further down a form: scrolled to, since a form draws a row only as it comes into view.
    private func reach(_ id: String) -> XCUIElement {
        let element = any(id)
        for _ in 0..<8 where !(element.exists && element.isHittable) { app.swipeUp(velocity: .slow) }
        return element
    }

    /// As another app or a web page: the system opens the link, and may ask first whether to open it in Pointe.
    private func open(_ url: String) {
        XCUIDevice.shared.system.open(URL(string: url)!)
        let confirm = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Open"]
        if confirm.waitForExistence(timeout: 3) { confirm.tap() }
    }

    func testTheConversationShowsHerWordsWhatIsOnlyOnScreenAndItsButtons() {
        for dark in [false, true] {
            launch("direct", dark: dark)
            XCTAssertTrue(any("directName").waitForExistence(timeout: 15), "her name is the header")
            XCTAssertEqual(any("directName").label, "mika")
            XCTAssertTrue(any("directState").label.hasPrefix("mika, speaking"), any("directState").label)
            XCTAssertEqual(any("directFacts").label, "OpenClaw · online")
            XCTAssertTrue(any("directPipe").exists, "how the words reach her: word for word")
            XCTAssertTrue(any("directMine").exists, "your words, as you said them")
            let said = any("directSaid.r1")
            XCTAssertTrue(said.exists)
            XCTAssertTrue(said.label.contains("Being said now: The first is at nine"), "the sentence being said is marked for VoiceOver too: \(said.label)")
            XCTAssertTrue(any("directOnScreen.r1").exists, "the part that is on screen, not read aloud")
            XCTAssertTrue(any("directHeld").exists && any("directHeldTell").exists, "2 updates from other sessions, Tell me")
            XCTAssertFalse(any("heldBadge").exists, "once, in the header: not again in the dock")
            XCTAssertTrue(any("voiceLine.quiet").exists, "what \"keep billing quiet\" did stays on screen")
            XCTAssertTrue(any("directStop").isEnabled && any("directAgain").isEnabled)
            XCTAssertFalse(any("dumpButton").exists || any("sessionsButton").exists, "Stop and Again stand where they were")
            XCTAssertTrue(any("micRing").exists && any("hangUp").exists)
            shot("iphone-direct-\(dark ? "dark" : "light")")
            app.terminate()
        }
    }

    func testACaughtWordCanBeSentToHerAndStopLeavesTheRestToContinue() {
        launch("direct")
        XCTAssertTrue(any("directCaught").waitForExistence(timeout: 15), "a catch can be wrong: it shows, with the way to send it")
        XCTAssertTrue(app.staticTexts["directCaughtLine"].label.contains("Caught by Pointe"), app.staticTexts["directCaughtLine"].label)
        XCTAssertEqual(app.buttons["directSend"].label, "Send to mika instead")
        app.buttons["directSend"].tap()
        XCTAssertTrue(any("directCaught").waitForNonExistence(timeout: 5), "sent: the caught line goes")
        XCTAssertTrue(any("directState").label.hasPrefix("mika is working"), "she has the words now")
        app.buttons["directStop"].tap()
        XCTAssertTrue(app.buttons["directContinue"].waitForExistence(timeout: 5), "what was not heard stays, with Continue")
        XCTAssertFalse(app.buttons["directStop"].isEnabled, "nothing left to stop")
        app.buttons["directContinue"].tap()
        XCTAssertTrue(app.buttons["directContinue"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(any("directState").label.hasPrefix("mika, speaking"))
    }

    func testWhileSheWorksPointeAsksForTheYesAndSaysWhatItAnswers() {
        for dark in [false, true] {
            launch("directWorking", dark: dark)
            XCTAssertTrue(any("directState").waitForExistence(timeout: 15))
            XCTAssertTrue(any("directState").label.contains("mika is working") && any("directState").label.contains("using her calendar tool"),
                          any("directState").label)
            XCTAssertTrue(any("requestAsks").exists, "the request is Pointe's to ask, never hers")
            XCTAssertTrue(any("requestAsks").label.lowercased().contains("pointe asks"), any("requestAsks").label)
            XCTAssertEqual(app.buttons["requestDeny"].label, "No")
            XCTAssertTrue(app.buttons["requestApprove"].label.contains("Yes, once"), app.buttons["requestApprove"].label)
            XCTAssertTrue(any("requestScoped").exists, "where a scoped yes is allowed the card says the words: only a voice gives one")
            XCTAssertTrue(any("requestCommand").exists)
            XCTAssertTrue(any("directMic").exists, "an open microphone with no voice lock is said once, with both ways out")
            XCTAssertTrue(any("directPointe.r2").exists, "Pointe's own line is drawn as Pointe's")
            shot("iphone-direct-working-\(dark ? "dark" : "light")")
            if !dark {
                XCTAssertTrue(app.buttons["requestDeny"].wait(for: \.isEnabled, toEqual: true, timeout: 5), "it takes a tap a moment after it shows (TapHold)")
                app.buttons["requestDeny"].tap()  // a no needs nobody's face
                XCTAssertTrue(any("requestCommand").waitForNonExistence(timeout: 5), "answered: the card goes")
            }
            app.terminate()
        }
    }

    func testHebrewReadsFromTheRight() {
        launch("directRTL", english: false)
        let said = any("directSaid.r1")
        XCTAssertTrue(said.waitForExistence(timeout: 15))
        XCTAssertTrue(said.label.contains("שלוש פגישות"), said.label)
        XCTAssertTrue(any("directMine").exists)
        shot("iphone-direct-rtl")
    }

    func testBackLeavesAndATapOnAnAgentOpensItsConversation() {
        launch("direct")
        XCTAssertTrue(app.buttons["directBack"].waitForExistence(timeout: 15))
        app.buttons["directBack"].tap()
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5), "back with Pointe: the call screen")
        XCTAssertFalse(any("directName").exists)
        app.buttons["sessionsButton"].tap()
        let luke = any("session.luke")
        XCTAssertTrue(luke.waitForExistence(timeout: 10), "the agents are among the sessions")
        luke.tap()
        XCTAssertTrue(any("directName").waitForExistence(timeout: 10), "a tap on an agent opens the conversation with it")
        XCTAssertEqual(any("directName").label, "luke")
        XCTAssertTrue(any("directEmpty").exists, "nothing was sent on the way in")
        shot("iphone-direct-entered")
    }

    func testALinkOnlyAsksAndATapEnters() {
        launch("direct")
        XCTAssertTrue(app.buttons["directBack"].waitForExistence(timeout: 15))
        app.buttons["directBack"].tap()
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5))
        open("pointe://talk/luke")
        XCTAssertTrue(any("directAskTitle").waitForExistence(timeout: 15), "a link never enters by itself: it asks")
        XCTAssertEqual(any("directAskTitle").label, "Talk to luke?")
        XCTAssertFalse(any("directName").exists, "not in the conversation until a tap here")
        shot("iphone-direct-link-asks")
        app.buttons["directAskTalk"].tap()
        XCTAssertTrue(any("directName").waitForExistence(timeout: 10))
        XCTAssertEqual(any("directName").label, "luke")
    }

    func testALinkToNobodyAndNotNowChangeNothing() {
        launch("direct")
        XCTAssertTrue(app.buttons["directBack"].waitForExistence(timeout: 15))
        app.buttons["directBack"].tap()
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5))
        open("pointe://talk/nobody")
        XCTAssertFalse(any("directAskTitle").waitForExistence(timeout: 4), "no agent by that name: nothing to ask")
        open("pointe://talk/luke")
        XCTAssertTrue(app.buttons["directAskNotNow"].waitForExistence(timeout: 15))
        app.buttons["directAskNotNow"].tap()
        XCTAssertTrue(any("directAskTitle").waitForNonExistence(timeout: 5))
        XCTAssertFalse(any("directName").exists, "Not now: still with Pointe")
    }

    func testTheProfileHasTheFieldsAndTheExactTextSheReceives() {
        for dark in [false, true] {
            launch("direct", dark: dark, ["-sheet", "agentProfile"])
            XCTAssertTrue(any("agentProfileName").waitForExistence(timeout: 15), "the profile opens")
            XCTAssertTrue(app.navigationBars["mika's profile"].exists)
            for id in ["agentProfile.say_as", "agentProfile.refer", "agentProfile.voice"] { XCTAssertTrue(any(id).exists, id) }
            XCTAssertTrue(any("agentProfileVoices").exists, "her voice is chosen in Voices, where it is heard first")
            shot("iphone-agent-profile-\(dark ? "dark" : "light")")
            for id in ["agentProfile.language", "agentProfileSent.language", "agentProfile.length"] {  // further down: the form draws a row as it comes into view
                XCTAssertTrue(reach(id).exists, id)
            }
            shot("iphone-agent-profile-answers-\(dark ? "dark" : "light")")
            let brief = reach("agentProfileBrief")
            XCTAssertTrue(brief.exists, "the exact brief")
            XCTAssertTrue(brief.label.contains("[Pointe voice brief v1 #a41c]") && brief.label.contains("about 30 words, 2 sentences"), brief.label)
            // The rows under the brief are drawn as they come into view, like the rest of the form.
            XCTAssertTrue(reach("agentProfileCopy").exists, "Copy for AGENTS.md")
            XCTAssertTrue(reach("agentProfileAdherence").exists, "how often she followed it")
            shot("iphone-agent-profile-brief-\(dark ? "dark" : "light")")
            app.terminate()
        }
    }

    func testAChangeIsSavedAndTheBriefFollowsIt() {
        launch("direct", ["-sheet", "agentProfile"])
        XCTAssertTrue(any("agentProfileName").waitForExistence(timeout: 15))
        let length = reach("agentProfileChoice.length")
        XCTAssertTrue(length.exists)
        length.buttons["Brief"].tap()
        let brief = reach("agentProfileBrief")
        // The brief is the Mac's answer to the change, drawn when it arrives: read at once it was still the old one on a
        // loaded runner (v0.12.4's tag run, attempt 1).
        let followed = expectation(for: NSPredicate(format: "label CONTAINS %@", "about 15 words, 1 sentence"), evaluatedWith: brief)
        XCTAssertEqual(XCTWaiter.wait(for: [followed], timeout: 10), .completed, "the text she receives is the Mac's new one: \(brief.label)")
        app.buttons["agentProfileDone"].firstMatch.tap()
        XCTAssertTrue(any("directName").waitForExistence(timeout: 5), "Done: back in the conversation")
    }

    func testTheProfileOpensFromTheConversationAndFromSettingsAgents() {
        launch("direct")
        XCTAssertTrue(app.buttons["directProfile"].waitForExistence(timeout: 15))
        app.buttons["directProfile"].tap()
        XCTAssertTrue(any("agentProfileName").waitForExistence(timeout: 10), "the sliders button opens her profile")
        app.terminate()
        launch("call", ["-sheet", "agents"])
        XCTAssertTrue(app.buttons["agentProfile.juniper"].waitForExistence(timeout: 15), "each agent's row has its profile")
        XCTAssertTrue(app.buttons["agentTalk.juniper"].exists && !app.buttons["agentTalk.hermes"].isEnabled, "and Talk, off for one that is offline")
        shot("iphone-agents-talk-profile")
        app.buttons["agentProfile.juniper"].tap()
        XCTAssertTrue(app.navigationBars["juniper's profile"].waitForExistence(timeout: 10))
    }

    func testTheRepliesOfANotificationOfferTheConversation() {
        launch("direct", ["-sheet", "agentReply"])
        XCTAssertTrue(app.navigationBars["hermes replied"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["agentReplyTalk"].exists, "from the replies into the conversation")
        XCTAssertEqual(app.buttons["agentReplyTalk"].label, "Talk to hermes")
    }
}
