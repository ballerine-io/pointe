import XCTest
@testable import PointeUI

final class AgentVoiceTextTests: XCTestCase {
    // MARK: what is read of a sentence

    func testASentenceIsReadWithoutItsMarks() {
        for (written, read) in [("**Two** flights fit.", "Two flights fit."), ("- The early one.", "The early one."),
                                ("## Friday", "Friday"), ("1. Call Dana.", "Call Dana."), ("Run `dedupe_rows` first.", "Run dedupe rows first."),
                                ("It is in `src/app/hero.js` now.", "It is in hero now."), ("Two\nlines.", "Two lines."),
                                ("יום **שישי** פנוי.", "יום שישי פנוי.")] {
            XCTAssertEqual(AgentVoiceText.speakable(written), read, written)
        }
    }

    func testCodeTablesLinksAndSecretsAreNotRead() {
        for written in ["```", "See https://example.com/x.", "At www.example.com.", "| a | b |", "", "  ", "**", "Run `ls -la | wc`.",
                        "The key is sk-live-abcdefghijkl1234.", "password: hunter22", "The token is Kite-4412.", "הסיסמה היא Kite-4412.",
                        "Use Bearer abcdef123456.", "ghp_abcdefghijklmnopqrstuvwx1234", "-----BEGIN PRIVATE KEY-----"] {
            XCTAssertNil(AgentVoiceText.speakable(written), written)
        }
        XCTAssertEqual(AgentVoiceText.speakable("The token is expired."), "The token is expired.")
    }

    // MARK: the words heard, put together

    /// Apple's recognizer on the device starts its text again after a pause: what came before must not be lost.
    func testWordsBeforeAPauseAreKept() {
        var heard = AgentVoiceTranscript()
        heard.take("Move the")
        heard.take("Move the call", ended: true)
        heard.take("and")
        XCTAssertEqual(heard.text, "Move the call and")
        heard.take("and tell Dana", ended: true)
        heard.take("And tell Dana.", ended: true)
        XCTAssertEqual(heard.text, "Move the call And tell Dana.")
    }

    func testACorrectionReplacesWhatItCorrects() {
        var heard = AgentVoiceTranscript()
        for piece in ["I", "Ice", "I scream for", "Ice cream for Dana"] { heard.take(piece) }
        XCTAssertEqual(heard.text, "Ice cream for Dana")
        heard.take("Ice cream for Dana.", ended: true)
        heard.take("Ice cream for Dana.", ended: true)
        XCTAssertEqual(heard.text, "Ice cream for Dana.")
    }

    func testAPauseThatWasNotToldIsSeenWhenTheTextStartsAgain() {
        var heard = AgentVoiceTranscript()
        heard.take("please move the meeting to Friday")
        heard.take("and")
        heard.take("and tell Dana")
        XCTAssertEqual(heard.text, "please move the meeting to Friday and tell Dana")
    }

    func testALastResultThatHoldsEveryPieceIsNotAddedToThem() {
        var heard = AgentVoiceTranscript()
        heard.take("move the call", ended: true)
        heard.take("and tell Dana", ended: true)
        heard.take("Move the call, and tell Dana.", ended: true)
        XCTAssertEqual(heard.text, "Move the call, and tell Dana.")
    }

    func testAnEmptyResultTakesNothingAway() {
        var heard = AgentVoiceTranscript()
        heard.take("Friday")
        heard.take("", ended: true)
        XCTAssertEqual(heard.text, "Friday")
    }

    func testHebrewIsPutTogetherTheSameWay() {
        var heard = AgentVoiceTranscript()
        heard.take("תזיז את השיחה", ended: true)
        heard.take("לשתיים")
        XCTAssertEqual(heard.text, "תזיז את השיחה לשתיים")
    }
}
