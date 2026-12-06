import XCTest
@testable import PointeUI

/// The "Memory paused" chip under the call's state (memory.py, /voice/status `memory_paused`): "all" while memory is
/// paused, "call" while it is paused for this call; nothing when it runs, from an older Mac, or with no call on the Mac.
final class MemoryPausedTests: XCTestCase {
    private func status(_ json: String) -> API.Status {
        try! JSONDecoder().decode(API.Status.self, from: Data(json.utf8))
    }

    func testTheChipSaysWhichPauseItIsAsThePageDoes() {
        XCTAssertEqual(MemoryCopy.chip(status(#"{"connected": true, "sessions": [], "memory_paused": "all"}"#)), "Memory paused")
        XCTAssertEqual(MemoryCopy.chip(status(#"{"connected": true, "sessions": [], "memory_paused": "call"}"#)),
                       "Memory paused for this call")
    }

    func testNoChipWhenMemoryRunsFromAnOlderMacOrWithNoCall() {
        XCTAssertNil(MemoryCopy.chip(status(#"{"connected": true, "sessions": [], "memory_paused": null}"#)))
        XCTAssertNil(MemoryCopy.chip(status(#"{"connected": true, "sessions": []}"#)), "an older Mac sends no key")
        XCTAssertNil(MemoryCopy.chip(status(#"{"connected": false, "sessions": [], "memory_paused": "all"}"#)),
                     "the page shows it only on a call, and so do the apps")
        XCTAssertNil(MemoryCopy.chip(nil))
    }

    func testAValueThisAppDoesNotKnowShowsNothingAndBreaksNothing() {
        let odd = status(#"{"connected": true, "sessions": [], "memory_paused": {"until": 5}}"#)
        XCTAssertTrue(odd.connected, "the rest of the status still decodes")
        XCTAssertNil(MemoryCopy.chip(odd))
        XCTAssertNil(MemoryCopy.chip(status(#"{"connected": true, "sessions": [], "memory_paused": "later"}"#)))
    }

    func testTheWordsHaveNoEmDash() {
        for line in [MemoryCopy.paused, MemoryCopy.pausedForCall, MemoryCopy.why, MemoryCopy.whereOnPhone] {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }
}
