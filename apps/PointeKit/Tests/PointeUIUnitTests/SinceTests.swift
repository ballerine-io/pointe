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

    /// The cases the page's test draws too (Fixtures/since-rows.json; tests/test_copy_parity.py): the same title and
    /// rows, separators and quotes included. The isolates around a record's words are the menu's <bdi>.
    func testTheRowsAreThePagesForEachSharedCase() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "since-rows", withExtension: "json", subdirectory: "Fixtures"))
        let file = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any]
        let cases = try XCTUnwrap(file?["cases"] as? [[String: Any]])
        XCTAssertEqual(cases.count, 4)
        for c in cases {
            let name = c["name"] as? String ?? ""
            let s = try JSONDecoder().decode(API.Since.self, from: JSONSerialization.data(withJSONObject: c["block"] as Any))
            XCTAssertEqual(s.rows.map(Self.plain), c["rows"] as? [String], name)
            if let title = c["title"] as? String { XCTAssertEqual(s.title, title, name) }
        }
    }

    private static func plain(_ row: String) -> String { row.replacingOccurrences(of: "\u{2068}", with: "").replacingOccurrences(of: "\u{2069}", with: "") }

    /// Each record's value keeps its own direction, as the page's <bdi> does: a Hebrew line does not reorder the label.
    func testEachValueIsIsolatedAsThePageIsolatesIt() throws {
        let s = try since(#"{"sent": [{"to": ["billing"], "words": "שלח את החשבונית"}], "finished": ["docs"],"#
                          + #" "loops": [{"session": "shop", "label": "You said \"ship it\"", "by": null}]}"#)
        XCTAssertEqual(s.rows, ["You sent: \u{2068}billing \"שלח את החשבונית\"\u{2069}", "Finished: \u{2068}docs\u{2069}",
                                "Things you said you would do:", "\u{2068}You said \"ship it\" about shop\u{2069}"])
    }

    /// A row is cut as the menu cuts an agent's line (InboxModel.menuLineChars): a menu cannot wrap or scroll it.
    func testALongRowIsCutAsTheMenusOtherLines() throws {
        let names = (1...40).map { "\"session-\($0)\"" }.joined(separator: ", ")
        let s = try since(#"{"finished": ["# + names + #"]}"#)
        let row = try XCTUnwrap(s.rows.first)
        XCTAssertEqual(Self.plain(row).count, InboxModel.menuLineChars + 1, "the line, then …")
        XCTAssertTrue(row.hasPrefix("Finished: \u{2068}session-1, session-2"))
        XCTAssertTrue(row.hasSuffix("…\u{2069}"), "the cut is inside the isolate, which still closes")
        XCTAssertEqual(try since(#"{"finished": ["docs"]}"#).rows, ["Finished: \u{2068}docs\u{2069}"], "a short row is whole")
    }

    func testOnlyAMeetingsSendsStillMakeTheSentRow() throws {
        XCTAssertEqual(try since(#"{"since_label": "since 09:40", "meeting_sends": 1}"#).rows, ["You sent: \u{2068}1 from a meeting\u{2069}"])
    }

    func testAnEmptyBlockOrAnOlderMacsHasNoSection() throws {
        XCTAssertEqual(try since("{}").rows, [])
        let quiet = try since(#"{"since_at": 1, "since_label": "since 09:40", "sent": [], "meeting_sends": 0, "approved": [],"#
                              + #" "finished": [], "failed": [], "stuck": [], "loops": [], "watching": [{"session": "shop"}], "night": null}"#)
        XCTAssertEqual(quiet.rows, [], "watches are not this section's: the menu lists them under Working")
    }

    func testAnEntryThisAppCannotReadIsLeftOut() throws {
        let odd = try since(#"{"sent": [{"words": "no target"}, {"to": ["docs"]}], "stuck": [{"session": "x"}], "loops": null}"#)
        XCTAssertEqual(odd.rows, ["You sent: \u{2068}a message to docs\u{2069}"])
    }

    // MARK: when the menu reads it (SinceMenu)

    private var shown: API.Since { get throws { try since(#"{"since_label": "since 09:40", "finished": ["docs"]}"#) } }

    func testItIsReadOnlyWithTheMenuOpenNeverInTheDemoAndOnlyForThisMac() {
        var m = SinceMenu()
        XCTAssertNil(m.due(demo: false, paired: false), "the menu is closed: never read")
        m.opened()
        XCTAssertNotNil(m.due(demo: false, paired: false))
        XCTAssertNil(m.due(demo: true, paired: false), "the demo reads nothing from the Mac")
        XCTAssertNil(m.due(demo: false, paired: true), "a paired machine refuses it")
    }

    func testAPairedMachineShowsNoneOfThisMacsBlock() throws {
        var m = SinceMenu()
        m.opened()
        m.landed(.success(try shown), read: try XCTUnwrap(m.due(demo: false, paired: false)))
        XCTAssertEqual(m.rows, ["Finished: \u{2068}docs\u{2069}"])
        _ = m.due(demo: false, paired: true)
        XCTAssertEqual(m.rows, [], "what this Mac said is not shown while another machine is the one in use")
    }

    func testClosingTheMenuClearsIt() throws {
        var m = SinceMenu()
        m.opened()
        m.landed(.success(try shown), read: try XCTUnwrap(m.due(demo: false, paired: false)))
        m.closed()
        XCTAssertEqual(m.rows, [])
        XCTAssertNil(m.due(demo: false, paired: false))
    }

    func testAReadThatLandsAfterTheMenuClosedIsDropped() throws {
        var m = SinceMenu()
        m.opened()
        let read = try XCTUnwrap(m.due(demo: false, paired: false))
        m.closed()
        m.landed(.success(try shown), read: read)
        XCTAssertEqual(m.rows, [], "closed during the read: it stays cleared")
        m.opened()
        m.landed(.success(try shown), read: read)
        XCTAssertEqual(m.rows, [], "opened again: a read from before the close is still not shown")
    }

    func testAFailedReadKeepsTheLastBlockAndAnOlderMacsAnswerHasNone() throws {
        var m = SinceMenu()
        m.opened()
        m.landed(.success(try shown), read: try XCTUnwrap(m.due(demo: false, paired: false)))
        m.landed(.failure(URLError(.timedOut)), read: try XCTUnwrap(m.due(demo: false, paired: false)))
        XCTAssertEqual(m.rows, ["Finished: \u{2068}docs\u{2069}"], "a read that failed keeps what was shown, as Done since does")
        m.landed(.failure(API.Failure.status(404, "Not Found")), read: try XCTUnwrap(m.due(demo: false, paired: false)))
        XCTAssertEqual(m.rows, [], "an older Mac has no such route: no section")
    }
}
