import XCTest
@testable import PointeUI

/// "Since you were last here" in the Mac menu (GET /voice/since, since.home): the title and the rows the page's
/// sinceSection() draws (ui_since.html), word for word.
final class SinceTests: XCTestCase {
    static let block = #"""
    {"since_at": 1765530000.5, "since_label": "since 09:40",
     "sent": [{"to": ["billing"], "words": "the plan"}, {"to": ["docs", "shop"], "words": null}],
     "meeting_sends": 2,
     "approved": [{"session": "billing", "allow": 2, "deny": 1, "tools": ["Bash"]}, {"session": "docs", "allow": 1, "deny": 0, "tools": []}],
     "finished": ["docs", "shop"], "failed": ["api"],
     "stuck": [{"session": "billing", "why": "Billing has waited for your approval for 12 minutes."},
               {"session": "api", "why": "Api waits at a prompt in its terminal."}],
     "loops": [{"id": "l1", "session": "billing", "said": true, "label": "You said \"send the invoice\"", "by": "2026-12-14", "due": null},
               {"id": "l2", "session": "docs", "said": false, "label": "The notes of docs say you would \"fix the link\"", "by": null, "due": null}],
     "watching": [{"session": "shop", "since": 1765530100}], "armed": [{"session": "shop", "since": 1765530100}],
     "night": null}
    """#

    private func since(_ json: String) throws -> API.Since {
        try JSONDecoder().decode(API.Since.self, from: Data(json.utf8))
    }

    func testTheMacsBlockIsRead() throws {
        let s = try since(Self.block)
        XCTAssertEqual(s.since_label, "since 09:40")
        XCTAssertEqual(s.sent.map(\.to), [["billing"], ["docs", "shop"]])
        XCTAssertEqual(s.sent.map(\.words), ["the plan", nil])
        XCTAssertEqual(s.meeting_sends, 2)
        XCTAssertEqual(s.approved.map(\.session), ["billing", "docs"])
        XCTAssertEqual(s.finished, ["docs", "shop"])
        XCTAssertEqual(s.failed, ["api"])
        XCTAssertEqual(s.stuck.count, 2)
        XCTAssertEqual(s.loops.map(\.by), ["2026-12-14", nil])
    }

    func testTheRowsAreThePagesWords() throws {
        let s = try since(Self.block)
        XCTAssertEqual(s.title, "Since you were last here (since 09:40)")
        XCTAssertEqual(s.rows, [
            #"You sent: billing "the plan"; docs, shop; 2 from a meeting"#,
            "You approved: 2 (billing), denied 1; 1 (docs)",
            "Finished: docs, shop",
            "Failed: api",
            "Stuck: Billing has waited for your approval for 12 minutes.",
            "Stuck: Api waits at a prompt in its terminal.",
            "Things you said you would do:",
            #"You said "send the invoice" about billing, by 2026-12-14"#,
            #"The notes of docs say you would "fix the link" about docs"#,
        ])
    }

    func testOnlyAMeetingsSendsStillMakeTheSentRow() throws {
        XCTAssertEqual(try since(#"{"since_label": "since 09:40", "meeting_sends": 1}"#).rows, ["You sent: 1 from a meeting"])
    }

    func testAnEmptyBlockOrAnOlderMacsHasNoSection() throws {
        XCTAssertEqual(try since("{}").rows, [])
        let quiet = try since(#"{"since_at": 1, "since_label": "since 09:40", "sent": [], "meeting_sends": 0, "approved": [],"#
                              + #" "finished": [], "failed": [], "stuck": [], "loops": [], "watching": [{"session": "shop"}], "night": null}"#)
        XCTAssertEqual(quiet.rows, [], "watches are not this section's: the menu lists them under Working")
    }

    func testAnEntryThisAppCannotReadIsLeftOut() throws {
        let odd = try since(#"{"sent": [{"words": "no target"}, {"to": ["docs"]}], "stuck": [{"session": "x"}], "loops": null}"#)
        XCTAssertEqual(odd.rows, ["You sent: docs"])
    }

    func testTheCopyIsThePagesSinceCopy() {
        XCTAssertEqual(SinceCopy.title, "Since you were last here")
        XCTAssertEqual(SinceCopy.loops, "Things you said you would do")
    }
}
