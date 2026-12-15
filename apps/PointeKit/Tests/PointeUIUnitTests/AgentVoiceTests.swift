import SwiftUI
import XCTest
@testable import PointeUI

/// Talking to an agent from the iPhone itself, with no microphone and no loudspeaker: the fakes of AgentVoiceFake.swift
/// stand in for Apple's speech recognition and voice.
@MainActor
final class AgentVoiceTests: XCTestCase {
    private var ears = AgentVoiceFakeEars()
    private var mouth = AgentVoiceFakeMouth()
    private var sent: [String] = []
    private var commands: [AgentVoiceCommand.Kind] = []
    private var refusal: String?
    private var onCall = false
    private var defaults = UserDefaults(suiteName: "AgentVoiceTests")!

    override func setUp() async throws {
        defaults.removePersistentDomain(forName: "AgentVoiceTests")
        (ears, mouth, sent, commands, refusal, onCall) = (AgentVoiceFakeEars(), AgentVoiceFakeMouth(), [], [], nil, false)
    }

    private func make(longest: Duration = .seconds(60), settle: Duration = .seconds(5), language: AgentVoiceLanguage = .english) -> AgentVoice {
        let voice = AgentVoice(ears: ears, mouth: mouth, defaults: defaults, longest: longest, settle: settle, onCall: { self.onCall })
        voice.language = language
        voice.onSend = { words in
            self.sent.append(words)
            return self.refusal
        }
        voice.onCommand = { kind in
            self.commands.append(kind)
            return self.refusal
        }
        return voice
    }

    /// Waits for what a task of the voice does next; fails after two seconds.
    private func until(_ what: String, line: UInt = #line, _ done: () -> Bool) async {
        for _ in 0..<400 where !done() { try? await Task.sleep(for: .milliseconds(5)) }
        XCTAssertTrue(done(), what, line: line)
    }

    private func hold(_ voice: AgentVoice, line: UInt = #line) async {
        voice.press()
        await until("listening", line: line) { voice.phase == .listening }
    }

    /// One whole press: the words are heard, the finger lifts, and the recognizer says it is done.
    private func say(_ words: String, to voice: AgentVoice, line: UInt = #line) async {
        await hold(voice, line: line)
        ears.hear(words)
        voice.release()
        ears.end()
        await until("idle", line: line) { voice.phase == .idle }
    }

    // MARK: words

    func testTheWordsAreShownAndNothingIsSentBeforeSend() async {
        let voice = make()
        await hold(voice)
        ears.hear("move the call")
        XCTAssertEqual(voice.hearing, "move the call")
        ears.hear("Move the call with Dana to two.")
        voice.release()
        XCTAssertEqual(voice.phase, .finishing)
        ears.end()
        XCTAssertEqual([voice.draft, voice.hearing], ["Move the call with Dana to two.", ""])
        try? await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(sent, [])
        voice.draft = "Move the call with Dana to three."
        await voice.send()
        XCTAssertEqual(sent, ["Move the call with Dana to three."])
        XCTAssertEqual(voice.draft, "")
    }

    func testASecondPressAddsToTheWordsAlreadyThere() async {
        let voice = make()
        await say("Move the call.", to: voice)
        await say("And tell Dana.", to: voice)
        XCTAssertEqual(voice.draft, "Move the call. And tell Dana.")
    }

    func testWordsTheAgentDidNotTakeStayToSendAgain() async {
        let voice = make()
        refusal = "The agent is offline."
        voice.draft = "hello"
        await voice.send()
        XCTAssertEqual([voice.draft, voice.notice], ["hello", "The agent is offline."])
        XCTAssertFalse(voice.sending)
    }

    func testNothingIsSentFromAnEmptyField() async {
        let voice = make()
        voice.draft = " \n "
        await voice.send()
        XCTAssertEqual(sent, [])
    }

    func testASecondTapOnSendSendsNothingTwice() async {
        let voice = make()
        voice.draft = "hello"
        var arrived = false
        voice.onSend = { words in
            self.sent.append(words)
            for _ in 0..<400 where !arrived { try? await Task.sleep(for: .milliseconds(5)) }
            return nil
        }
        let first = Task { await voice.send() }
        await until("on its way") { !self.sent.isEmpty }
        await voice.send()
        voice.press()
        XCTAssertEqual(voice.phase, .idle, "no press while the words are on their way")
        arrived = true
        await first.value
        XCTAssertEqual(sent, ["hello"])
    }

    func testARecognizerThatNeverSaysItIsDoneDoesNotHoldTheWords() async {
        let voice = make(settle: .milliseconds(20))
        await hold(voice)
        ears.hear("Friday")
        voice.release()
        await until("the words are taken") { voice.draft == "Friday" }
        ears.hearLate("late words")
        XCTAssertEqual([voice.draft, voice.hearing], ["Friday", ""])
        voice.press()
        ears.hearLate("late words")
        await until("the next press") { voice.phase == .listening }
        ears.hearLate("late words")
        XCTAssertEqual(voice.phase, .listening)
        XCTAssertEqual([voice.draft, voice.hearing], ["Friday", ""])
        voice.leave()
    }

    // MARK: what Pointe catches itself

    func testAShortCommandIsCaughtAndNotPutInTheField() async {
        let voice = make()
        await say("Stop!", to: voice)
        await until("the stop is passed on") { self.commands == [.stop] }
        XCTAssertEqual([voice.draft, voice.caught?.said, voice.caught?.did], ["", "Stop!", "Stopped"])
        await say("פוינט, חזור", to: voice)
        await until("back") { self.commands == [.stop, .back] }
        XCTAssertEqual(sent, [])
    }

    func testCaughtWordsGoToTheAgentOnATap() async {
        let voice = make()
        await say("stop", to: voice)
        await voice.sendCaught()
        XCTAssertEqual(sent, ["stop"])
        XCTAssertNil(voice.caught)
    }

    func testWordsForPointeAreWordsForTheAgentHere() async {
        let voice = make()
        await say("Pointe, what needs me?", to: voice)
        XCTAssertEqual(voice.draft, "Pointe, what needs me?")
        voice.draft = ""
        await say("send that to luke", to: voice)
        XCTAssertEqual(voice.draft, "send that to luke")
        XCTAssertEqual(commands, [])
    }

    func testAgainWithNothingToSayAgainIsWordsForTheAgent() async {
        let voice = make()
        await say("again", to: voice)
        XCTAssertEqual(voice.draft, "again")
        XCTAssertNil(voice.caught)
        voice.draft = ""
        await say("go on", to: voice)
        XCTAssertEqual(voice.draft, "go on")
    }

    func testWordsACallCutShortAreNeverACommand() async {
        let voice = make()
        await hold(voice)
        ears.hear("go back")  // "... to the second option"
        ears.end(.interrupted(reading: false))
        XCTAssertEqual(voice.draft, "go back")
        XCTAssertEqual(commands, [])
    }

    // MARK: the reply, read aloud

    private func reading() async -> AgentVoice {
        let voice = make()
        await say("what is on Friday?", to: voice)
        await voice.send()
        return voice
    }

    func testAReplyIsReadSentenceBySentenceAsItArrives() async {
        let voice = await reading()
        voice.reply("r1", "Friday is cl", final: false)
        XCTAssertEqual(mouth.said, [])
        voice.reply("r1", "Friday is clear. Saturd", final: false)
        XCTAssertEqual(mouth.said, ["Friday is clear."])
        XCTAssertTrue(voice.speaking)
        voice.reply("r1", "Friday is clear. Saturday has one call.", final: true)
        voice.reply("r1", "Friday is clear. Saturday has one call.", final: true)
        XCTAssertEqual(mouth.said, ["Friday is clear.", "Saturday has one call."])
        let shown = voice.shown(API.DirectReply(id: "r1", text: "Friday is clear. Saturday has one call.", final: true))
        XCTAssertEqual(shown.sentences?.map(\.state), ["speaking", "speaking"])
        mouth.endOne()
        mouth.endOne()
        XCTAssertFalse(voice.speaking)
        XCTAssertEqual(voice.shown(shown).sentences?.map(\.state), ["heard", "heard"])
    }

    func testNothingIsReadToAPersonWhoOnlyTypes() async {
        let voice = make()
        voice.draft = "hello"
        await voice.send()
        voice.reply("r1", "Hello. How are you?", final: true)
        XCTAssertEqual(mouth.said, [])
        let reply = API.DirectReply(id: "r1", text: "Hello. How are you?", final: true)
        XCTAssertEqual(voice.shown(reply), reply, "a reply that is not read is shown as it came")
        voice.readsAloud = true
        XCTAssertEqual(mouth.said, [], "turned on, it starts with the next reply")
        voice.reply("r2", "Fine.", final: true)
        XCTAssertEqual(mouth.said, ["Fine."])
    }

    func testReadingTurnedOffStaysOffWhenThePersonTalks() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Two is here.", final: true)
        voice.readsAloud = false
        XCTAssertEqual(mouth.stops, 1)
        await say("and Sunday?", to: voice)
        voice.reply("r2", "Sunday is free.", final: true)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here."])
    }

    func testReadingTurnedOffInTheMiddleLeavesTheWholeReplyOnTheScreen() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Tw", final: false)
        voice.readsAloud = false
        voice.reply("r1", "One is here. Two is here.", final: true)
        let shown = voice.shown(API.DirectReply(id: "r1", text: "One is here. Two is here.", final: true))
        XCTAssertEqual(shown.sentences?.map(\.text), ["One is here.", "Two is here."])
        XCTAssertEqual(mouth.said, ["One is here."])
    }

    func testTheSystemDoesNotGiveTheSound() async {
        let voice = await reading()
        mouth.broken = true
        voice.reply("r1", "One is here. Two is here.", final: true)
        XCTAssertEqual(voice.issue, .interrupted(reading: true))
        XCTAssertFalse(voice.speaking)
        XCTAssertEqual(mouth.said, [], "nor the sentence after it")
        XCTAssertTrue(voice.canContinue)
        _ = await voice.act("continue")
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here."])
    }

    func testHoldingToTalkStopsTheReadingAtOnceAndItStaysStopped() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Two is here. Thr", final: false)
        mouth.endOne()
        voice.press()
        XCTAssertEqual(mouth.stops, 1, "before the microphone is asked for")
        XCTAssertFalse(voice.speaking)
        voice.reply("r1", "One is here. Two is here. Three is here. Fo", final: false)
        await until("listening") { voice.phase == .listening }
        voice.release()
        ears.end()
        voice.reply("r1", "One is here. Two is here. Three is here. Four is here.", final: true)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here."])
        XCTAssertTrue(voice.canContinue)
        await say("go on", to: voice)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here.", "Two is here.", "Three is here.", "Four is here."])
        XCTAssertEqual(voice.caught?.did, "Went on with the reply")
    }

    func testAReplyThatComesWhileThePersonTalksWaitsUntilTheyFinish() async {
        let voice = await reading()
        await hold(voice)
        voice.reply("r1", "Friday is clear.", final: true)
        XCTAssertEqual(mouth.said, [])
        ears.hear("and what about")
        voice.release()
        XCTAssertEqual(mouth.said, [])
        ears.end()
        XCTAssertEqual(mouth.said, ["Friday is clear."])
    }

    func testOneReplyIsReadAfterAnotherAndNeverOverIt() async {
        let voice = await reading()
        voice.reply("r1", "One is here.", final: true)
        voice.reply("r2", "Two is here.", final: true)
        XCTAssertEqual(mouth.said, ["One is here."])
        mouth.endOne()
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here."])
        XCTAssertEqual(voice.shown(API.DirectReply(id: "r1")).sentences?.map(\.state), ["heard"])
    }

    func testAgainSaysTheLastReplyAgainEvenOneThatWasNotRead() async {
        let voice = make()
        voice.reply("r1", "Friday is clear.", final: true)
        let problem = await voice.act("again")
        XCTAssertNil(problem)
        XCTAssertEqual(mouth.said, ["Friday is clear."])
        await say("say that again", to: voice)
        XCTAssertEqual(mouth.said, ["Friday is clear.", "Friday is clear."])
    }

    func testWordsSentLeaveTheRestOfTheOldReplyUnread() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Two is here.", final: true)
        voice.draft = "thanks"
        await voice.send()
        XCTAssertEqual(mouth.stops, 1)
        voice.reply("r2", "You are welcome.", final: true)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here.", "You are welcome."])
        voice.reply("r2", "You are welcome.", final: true)
        XCTAssertEqual(mouth.said.count, 3)
    }

    func testATurnThatGoesOnAfterNewWordsIsReadFromThere() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Two is h", final: false)
        await say("make it Friday", to: voice)
        await voice.send()
        voice.reply("r1", "One is here. Two is here. Friday then. ", final: true)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here.", "Friday then."])
    }

    func testAStopThatWasNotConfirmedIsNeverRead() async {
        let voice = await reading()
        voice.reply("r1", "Working on it. I wi", final: false)
        _ = await voice.act("stop")
        XCTAssertEqual(commands, [.stop])
        voice.silence("r1")
        voice.reply("r1", "Working on it. I deleted the folder.", final: true)
        XCTAssertEqual(mouth.said, ["Working on it."])
        XCTAssertEqual(voice.shown(API.DirectReply(id: "r1")).silenced, true)
        XCTAssertFalse(voice.canContinue)
        let problem = await voice.act("again")
        XCTAssertNotNil(problem)
        XCTAssertEqual(mouth.said.count, 1)
    }

    func testCodeLinksAndSecretsAreShownAndNotRead() async {
        let voice = await reading()
        voice.reply("r1", "The **page** is up. See https://example.com/x for it.", final: true)
        XCTAssertEqual(mouth.said, ["The page is up."])
        XCTAssertEqual(voice.shown(API.DirectReply(id: "r1")).screen, "See https://example.com/x for it.")
    }

    func testEachSentenceIsReadInItsOwnLanguage() async {
        let voice = await reading()
        voice.reply("r1", "יום שישי פנוי. Saturday has one call.", final: true)
        XCTAssertEqual(mouth.languages, [.hebrew, .english])
    }

    func testWithNoVoiceForTheLanguageTheReplyIsOnlyShownAndAPlainLineSaysWhy() async {
        let voice = await reading()
        mouth.speaks = [.english]
        voice.reply("r1", "יום שישי פנוי.", final: true)
        XCTAssertEqual(mouth.said, [])
        XCTAssertEqual(voice.issue, .voiceMissing(.hebrew))
        XCTAssertEqual(voice.shown(API.DirectReply(id: "r1")).screen, "יום שישי פנוי.")
    }

    // MARK: what can go wrong: a plain line each, and text still works

    func testEachTroubleHasItsOwnPlainLineAndTypingStillWorks() async {
        for (trouble, say) in [(AgentVoiceIssue.micRefused, "microphone"), (.speechRefused, "Speech Recognition"), (.speechBlocked, "blocked")] {
            let voice = make()
            (ears.permitted, ears.refusal) = (false, trouble)
            voice.press()
            await until("\(trouble)") { voice.issue == trouble }
            XCTAssertEqual(voice.phase, .idle)
            XCTAssertTrue(voice.notice?.contains(say) == true && voice.notice?.contains("type") == true, voice.notice ?? "")
            voice.draft = "typed"
            await voice.send()
            XCTAssertEqual(sent.last, "typed")
        }
        XCTAssertEqual(ears.starts, 0, "the microphone is never opened without a yes")
    }

    func testEveryLineIsPlainAndNamesNoCompanyButApple() {
        let all: [AgentVoiceIssue] = [.micRefused, .speechRefused, .speechBlocked, .noMicrophone, .missing(.hebrew), .offline,
                                      .dictationOff, .noSpeech, .tooShort, .tooLong, .interrupted(reading: true),
                                      .interrupted(reading: false), .headphones(reading: true), .headphones(reading: false),
                                      .onCall, .ready, .goesToApple(.hebrew), .voiceMissing(.hebrew), .failed]
        let lines = all.map(AgentVoiceCopy.line)
        XCTAssertEqual(Set(lines).count, all.count, "each its own")
        for line in lines {
            XCTAssertTrue(line.hasSuffix(".") && !line.contains("\u{2014}") && line.count < 160, line)
        }
        XCTAssertEqual(AgentVoiceCopy.line(.notTaken("Offline.")), "Offline.")
    }

    func testTheFirstPressAsksAndTheNextOneListens() async {
        let voice = make()
        ears.permitted = nil
        voice.press()
        voice.release()  // the system's question takes the touch away
        await until("ready") { voice.issue == .ready }
        XCTAssertEqual(ears.starts, 0)
        await say("hello", to: voice)
        XCTAssertEqual(voice.draft, "hello")
    }

    func testATapSaysToHold() async {
        let voice = make()
        voice.press()
        voice.release()
        await until("a tap") { voice.issue == .tooShort }
        XCTAssertEqual([voice.phase == .idle, ears.isOpen], [true, false])
        await hold(voice)
        voice.release()  // at once, with nothing heard
        XCTAssertEqual(voice.issue, .tooShort)
        XCTAssertFalse(ears.isOpen)
    }

    func testNoSpeechHeardSaysSo() async {
        let voice = make()
        await hold(voice)
        ears.end(.noSpeech)
        XCTAssertEqual(voice.issue, .noSpeech)
        XCTAssertEqual(voice.draft, "")
    }

    func testAnErrorAfterTheFingerLiftedDoesNotSpoilTheWords() async {
        let voice = make()
        await hold(voice)
        ears.hear("Friday")
        voice.release()
        ears.end(.failed)
        XCTAssertEqual(voice.draft, "Friday")
        XCTAssertNil(voice.issue)
    }

    func testACallOrSiriKeepsTheWordsSoFarAndSaysWhy() async {
        let voice = make()
        await hold(voice)
        ears.hear("move the call")
        ears.end(.interrupted(reading: false))
        XCTAssertEqual([voice.phase == .idle, ears.isOpen], [true, false])
        XCTAssertEqual(voice.draft, "move the call")
        XCTAssertEqual(voice.issue, .interrupted(reading: false))
        voice.release()  // the finger lifts after it ended
        XCTAssertEqual(voice.issue, .interrupted(reading: false))
    }

    func testHeadphonesPulledOutStopTheReadingAndItCanGoOn() async {
        let voice = await reading()
        voice.reply("r1", "One is here. Two is here.", final: true)
        mouth.endOne()
        mouth.lose(.headphones(reading: true))
        XCTAssertEqual(voice.issue, .headphones(reading: true))
        XCTAssertFalse(voice.speaking)
        voice.reply("r2", "Not over the loudspeaker.", final: true)
        XCTAssertEqual(mouth.said, ["One is here.", "Two is here."], "nothing starts by itself on the loudspeaker")
        XCTAssertTrue(voice.canContinue)
    }

    func testAPressIsClosedAfterAMinuteWithItsWords() async {
        let voice = make(longest: .milliseconds(30))
        await hold(voice)
        ears.hear("a long story")
        await until("closed") { voice.phase == .idle }
        XCTAssertEqual(voice.draft, "a long story")
        XCTAssertEqual(voice.issue, .tooLong)
    }

    func testAMicrophoneThatDoesNotOpenSaysSo() async {
        let voice = make()
        ears.opens = false
        voice.press()
        await until("no microphone") { voice.issue == .noMicrophone }
        XCTAssertEqual(voice.phase, .idle)
    }

    func testOnACallWithPointeTheMicrophoneIsTheCalls() async {
        let voice = await reading()
        onCall = true
        voice.press()
        XCTAssertEqual([voice.phase == .idle, voice.issue == .onCall], [true, true])
        voice.reply("r1", "Friday is clear.", final: true)
        XCTAssertEqual(mouth.said, [], "two voices at once")
    }

    func testLeavingTheScreenClosesTheMicrophoneAndStopsTheReading() async {
        let voice = await reading()
        voice.reply("r1", "One is here.", final: true)
        voice.leave()
        XCTAssertFalse(voice.speaking)
        await hold(voice)
        ears.hear("half a")
        voice.reply("r2", "Not to an empty screen.", final: true)
        voice.leave()
        XCTAssertEqual([voice.phase == .idle, ears.isOpen], [true, false])
        XCTAssertEqual(voice.draft, "half a", "the words are kept, and not sent")
        XCTAssertEqual(mouth.said, ["One is here."])
    }

    // MARK: where the sound goes

    func testOnTheIPhoneWhereItCanAndToldFirstWhereItCannot() async {
        let voice = make(language: .hebrew)
        ears.has = [.english: .onDevice, .hebrew: .online]
        voice.press()
        await until("told first") { voice.issue == .goesToApple(.hebrew) }
        XCTAssertEqual(ears.starts, 0, "no sound before the person agrees")
        XCTAssertTrue(voice.notice?.contains("Hebrew") == true && voice.notice?.contains("Apple") == true)
        voice.release()
        XCTAssertEqual(voice.issue, .goesToApple(.hebrew))
        voice.agree()
        XCTAssertNil(voice.issue)
        await say("שלום", to: voice)
        XCTAssertEqual(voice.draft, "שלום")
        XCTAssertEqual(ears.lastOnDevice, false)
        voice.language = .english
        await hold(voice)
        XCTAssertEqual(ears.lastOnDevice, true)
        voice.leave()
        let next = make(language: .hebrew)  // asked once, not in every conversation
        await hold(next)
        XCTAssertNil(next.issue)
        next.leave()
    }

    func testALanguageTheIPhoneCannotHear() async {
        let voice = make(language: .hebrew)
        for (has, issue) in [(AgentVoiceSupport.missing, AgentVoiceIssue.missing(.hebrew)), (.offline, .offline)] {
            ears.has = [.hebrew: has]
            voice.press()
            await until("\(issue)") { voice.issue == issue }
        }
        XCTAssertEqual(ears.starts, 0)
    }

    func testTheLanguageIsThePhonesFirstOneAndIsKept() {
        XCTAssertEqual(AgentVoiceLanguage.first(of: ["he-IL", "en-US"]), .hebrew)
        XCTAssertEqual(AgentVoiceLanguage.first(of: ["fr-FR", "he-IL"]), .hebrew)
        XCTAssertEqual(AgentVoiceLanguage.first(of: ["en-GB", "he-IL"]), .english)
        XCTAssertEqual(AgentVoiceLanguage.first(of: ["fr-FR"]), .english)
        XCTAssertEqual(AgentVoiceLanguage.english.locale(of: ["he-IL", "en-GB"]), "en-GB")
        XCTAssertEqual(AgentVoiceLanguage.english.locale(of: ["he-IL"]), "en-US")
        XCTAssertEqual(AgentVoiceLanguage.hebrew.locale(of: ["iw"]), "he-IL")
        make().language = .hebrew
        XCTAssertEqual(AgentVoice(ears: ears, mouth: mouth, defaults: defaults).language, .hebrew)
    }

    // MARK: the bar

    /// Each state draws, and in a fraction of an iPhone's main thread (ViewStackTests has the reason).
    func testTheBarDrawsEveryState() async {
        let voice = make(language: .hebrew)
        func drawn(_ what: String) -> Data? {
            var image: CGImage?
            let used = ViewStackTests.stackUsed {
                image = ImageRenderer(content: AgentVoiceBar(voice: voice, name: "mika").frame(width: 390)).cgImage
            }
            XCTAssertLessThan(used, ViewStackTests.budget, what)
            XCTAssertNotNil(image, what)
            return image?.dataProvider?.data as Data?
        }
        let idle = drawn("idle")
        ears.has = [.hebrew: .online]
        voice.press()
        await until("told first") { voice.issue == .goesToApple(.hebrew) }
        let told = drawn("told that the sound goes to Apple")
        voice.agree()
        await hold(voice)
        ears.hear("תזיז את השיחה")
        let listening = drawn("listening")
        XCTAssertEqual(Set([idle, told, listening]).count, 3)
        voice.leave()
    }
}
