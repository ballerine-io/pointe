import XCTest
@testable import PointeUI

/// "Tell me when it's done" on the Mac (handoffs.py, GET /voice/handoffs): each armed watch with Cancel, named by
/// Pointe's own name exactly as the Mac sends it (`said`, already quoted), never by a session's title.
final class HandoffsTests: XCTestCase {
    static let view = #"""
    {"armed": [
       {"id": "h1", "source": "s-shop", "name": "Fix checkout", "harness": "claude_code", "armed_at": 1000, "armed_how": "page",
        "expires_at": 44200, "said": "\"shop\""},
       {"id": "h2", "source": "s-api", "name": "api", "harness": "codex", "armed_at": 1100, "armed_how": "voice",
        "expires_at": 44300, "said": "\"api\" (started 14:02)"}],
     "proposals": [{"id": "p1", "source": "s-docs", "name": "docs", "harness": "opencode", "at": 900, "by": "token", "said": "\"docs\""}],
     "outcomes": [], "changed_outside": false}
    """#

    private func view(_ json: String) throws -> API.Handoffs {
        try JSONDecoder().decode(API.Handoffs.self, from: Data(json.utf8))
    }

    func testEachWatchIsNamedByPointesOwnNameAsTheMacSendsIt() throws {
        let armed = try view(Self.view).armed
        XCTAssertEqual(armed.map(\.id), ["h1", "h2"])
        XCTAssertEqual(armed.map(HandoffsCopy.watching), [#"Watching "shop""#, #"Watching "api" (started 14:02)"#])
        XCTAssertFalse(HandoffsCopy.watching(armed[0]).contains("Fix checkout"), "never the session's title")
    }

    func testAProposalIsNotAWatch() throws {
        XCTAssertFalse(try view(Self.view).armed.contains { $0.id == "p1" }, "a command line's proposal arms nothing")
    }

    func testAWatchWithNoNameOfPointesIsNotShownUnderAnotherName() throws {
        let odd = try view(#"{"armed": [{"id": "h9", "source": "s", "name": "Billing title", "said": ""}, {"id": "h8", "source": "s"},"#
                           + #" {"id": 7}], "outcomes": []}"#)
        XCTAssertEqual(odd.armed.map(HandoffsCopy.watching), [HandoffsCopy.watchingUnnamed, HandoffsCopy.watchingUnnamed],
                       "no `said`: Pointe's fixed words, not the title; an entry with no id is left out")
    }

    func testAnOlderMacOrAnEmptyAnswerIsNoWatch() throws {
        XCTAssertEqual(try view("{}").armed, [])
        XCTAssertEqual(try view(#"{"armed": null}"#).armed, [])
    }

    func testStopWatchingIsTheScreensAndNamesTheWatchById() throws {
        XCTAssertEqual(API.Handoffs.cancelBody(try view(Self.view).armed[1]), ["id": "h2"])
        XCTAssertEqual(HandoffsCopy.stop, "Stop watching", "one word for one action, as the page says it")
        XCTAssertEqual(HandoffsCopy.armed, "Armed")
    }

    func testTheDemoShowsWatchesAndNeedsNoNetwork() throws {
        let demo = try XCTUnwrap(Demo.make(.armed))
        XCTAssertEqual(demo.handoffs?.armed.map(HandoffsCopy.watching), [#"Watching "shop""#, #"Watching "billing""#])
    }

    func testTheWordsHaveNoEmDash() throws {
        for line in [HandoffsCopy.armed, HandoffsCopy.stop, HandoffsCopy.watchingUnnamed, HandoffsCopy.notStopped]
            + (try view(Self.view).armed.map(HandoffsCopy.watching)) {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }
}
