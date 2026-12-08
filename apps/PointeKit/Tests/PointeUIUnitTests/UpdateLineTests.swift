import XCTest
@testable import PointeUI

/// "Pointe was updated to 0.13.0: <subject>" on the iPhone and the Mac window, once after the Mac's Pointe changes
/// version (/voice/status `changelog`, CHANGELOG.md), as the page says it; and on the iPhone, a line when this app is
/// older than Pointe on the Mac.
final class UpdateLineTests: XCTestCase {
    private func status(version: String?, line: Bool = true) -> API.Status {
        let v = version.map { "\"\($0)\"" } ?? "null"
        let changelog = line && version != nil ? #"{"version": \#(v), "subject": "The inbox on the iPhone", "anchor": "013-beta"}"# : "null"
        return try! JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": [], "version": \#(v), "changelog": \#(changelog)}"#.utf8))
    }

    func testAFirstLookSaysNothingAndRemembersTheVersion() {
        XCTAssertEqual(UpdateNotice.decide(status(version: "0.13.0"), seen: nil), .init(line: nil, remember: "0.13.0"))
    }

    func testAfterAnUpdateTheLineIsSaidUntilDismissed() {
        let d = UpdateNotice.decide(status(version: "0.13.0"), seen: "0.12.6")
        XCTAssertEqual(d.line, "Pointe was updated to 0.13.0: The inbox on the iPhone")
        XCTAssertNil(d.remember, "remembered when dismissed, not before")
        XCTAssertEqual(UpdateNotice.decide(status(version: "0.13.0"), seen: "0.13.0"), .init(line: nil, remember: nil))
    }

    func testNoLineForTheVersionIsRememberedQuietly() {
        XCTAssertEqual(UpdateNotice.decide(status(version: "0.13.0", line: false), seen: "0.12.6"), .init(line: nil, remember: "0.13.0"))
        XCTAssertEqual(UpdateNotice.decide(status(version: "dev"), seen: "0.12.6"), .init(line: nil, remember: nil), "a checkout: nothing")
        XCTAssertEqual(UpdateNotice.decide(status(version: nil), seen: "0.12.6"), .init(line: nil, remember: nil), "an older Mac")
    }

    func testWhatsNewIsTheVersionsSectionOfTheChangelogOnTheRepository() {
        XCTAssertEqual(UpdateNotice.whatsNew(status(version: "0.13.0"))?.absoluteString,
                       "https://github.com/ballerine-io/pointe/blob/main/CHANGELOG.md#013-beta")
        XCTAssertEqual(UpdateCopy.whatsNew, "What's new")
        XCTAssertEqual(UpdateCopy.dismissLabel("0.13.0"), "Dismiss: Pointe was updated to 0.13.0")
    }

    func testThePhoneSaysWhenItIsOlderThanPointeOnTheMac() {
        XCTAssertEqual(UpdateNotice.appOlder(app: "0.12.6", status: status(version: "0.13.0")),
                       "Update the Pointe app: Pointe on your Mac is 0.13.0; this app is 0.12.6. Update Pointe from the App Store, or TestFlight if you test it there.")
        XCTAssertNil(UpdateNotice.appOlder(app: "0.13.0", status: status(version: "0.13.0")))
        XCTAssertNil(UpdateNotice.appOlder(app: "0.13.1", status: status(version: "0.13.0")), "a newer app: the Mac's to update")
        XCTAssertNil(UpdateNotice.appOlder(app: "0.12.6", status: status(version: "dev")))
    }

    func testTheDemoScreensAreAnUpdatedMacAndANewerMac() throws {
        let updated = try XCTUnwrap(Demo.make(.updated)).status
        XCTAssertEqual(UpdateNotice.decide(updated, seen: "0.12.6").line, "Pointe was updated to 0.13.0: The inbox on the iPhone, and a line when Pointe was updated")
        let newer = try XCTUnwrap(Demo.make(.appOlder)).status
        XCTAssertNotNil(UpdateNotice.appOlder(app: "0.12.6", status: newer))
        XCTAssertNil(try XCTUnwrap(Demo.make(.call)).status.version, "other demos say nothing about versions")
    }

    func testTheReleasePageIsOnTheRepository() {
        XCTAssertEqual(AppLinks.releases.absoluteString, "https://github.com/ballerine-io/pointe/releases/latest")
    }

    func testTheWordsHaveNoEmDash() {
        for line in [UpdateCopy.updated("0.13.0", "x"), UpdateCopy.whatsNew, UpdateCopy.dismiss, UpdateNotice.appOlder(app: "0.1", status: status(version: "0.2")) ?? ""] {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }
}
