import SwiftUI
import XCTest
@testable import PointeUI

/// Hold without a call (pointe/presence.py): an app reports itself when it comes up, then every 10 s, well inside the
/// 30 s the Mac counts it live, and once when it leaves (the iPhone going to the background).
final class PresenceTests: XCTestCase {
    func testAReportAtOnceThenEveryTenSecondsWhileInFront() {
        var beat = PresenceBeat(surface: "phone", id: "p1")
        let t = Date(timeIntervalSince1970: 1_000)
        let first = beat.due(t, foreground: true)
        XCTAssertEqual(first?["surface"] as? String, "phone")
        XCTAssertEqual(first?["foreground"] as? Bool, true)
        XCTAssertEqual(first?["id"] as? String, "p1")
        XCTAssertNil(beat.due(t.addingTimeInterval(9.9), foreground: true))
        XCTAssertNotNil(beat.due(t.addingTimeInterval(10), foreground: true))
        XCTAssertLessThanOrEqual(PresenceBeat.every * 3, 30, "three chances inside the Mac's 30 s")
    }

    func testLeavingSaysSoOnceAndComingBackReportsAtOnce() {
        var beat = PresenceBeat(surface: "phone")
        let t = Date(timeIntervalSince1970: 1_000)
        XCTAssertNil(beat.due(t, foreground: false), "never shown: nothing to take back")
        _ = beat.due(t, foreground: true)
        let gone = beat.due(t.addingTimeInterval(1), foreground: false)
        XCTAssertEqual(gone?["foreground"] as? Bool, false)
        XCTAssertNil(beat.due(t.addingTimeInterval(2), foreground: false))
        XCTAssertEqual(beat.due(t.addingTimeInterval(3), foreground: true)?["foreground"] as? Bool, true)
    }

    func testFaceIDOrABannerKeepsThePhoneInFront() {
        XCTAssertTrue(PresenceBeat.inFront(.active))
        XCTAssertTrue(PresenceBeat.inFront(.inactive), "Face ID, the passcode, a banner: still in front")
        XCTAssertFalse(PresenceBeat.inFront(.background))
    }
}
