import XCTest
@testable import PointeUI

final class VersionTests: XCTestCase {
    func testAppAloneWhenTheMacIsUnknownOrTheSame() {
        XCTAssertEqual(AppVersion.line(app: "1.2.0 (2)", mac: nil), "1.2.0 (2)")
        XCTAssertEqual(AppVersion.line(app: "1.2.0 (2)", mac: ""), "1.2.0 (2)")
        XCTAssertEqual(AppVersion.line(app: "1.2.0 (2)", mac: "1.2.0"), "1.2.0 (2)")
    }

    func testTheMacIsNamedWhenItRunsAnotherBuild() {
        XCTAssertEqual(AppVersion.line(app: "1.2.0 (2)", mac: "1.1.0"), "1.2.0 (2) · Mac 1.1.0")
    }

    /// Major version 0 is the beta: the version line says so, and a 1.x line does not.
    func testABetaVersionSaysBeta() {
        XCTAssertEqual(AppVersion.line(app: "0.8.0 (46)", mac: nil, store: false), "0.8.0 (46) · beta")
        XCTAssertEqual(AppVersion.line(app: "0.8.0 (46)", mac: "0.7.0", store: false), "0.8.0 (46) · beta · Mac 0.7.0")
        XCTAssertEqual(AppVersion.line(app: "1.0.0 (50)", mac: nil, store: false), "1.0.0 (50)")
        XCTAssertEqual(AppVersion.line(app: "10.0.0", mac: nil, store: false), "10.0.0")
    }

    /// The iPhone app ships through the App Store, where a beta is refused (App Review 2.2; TestFlight marks its own
    /// builds): its line never says beta. The Mac app, a download, does.
    func testTheStoreAppDoesNotSayBeta() {
        XCTAssertEqual(AppVersion.line(app: "0.8.6 (66)", mac: nil, store: true), "0.8.6 (66)")
        XCTAssertEqual(AppVersion.line(app: "0.8.6 (66)", mac: "0.8.5", store: true), "0.8.6 (66) · Mac 0.8.5")
        XCTAssertEqual(AppVersion.line(app: "0.8.6 (66)", mac: nil, store: false), "0.8.6 (66) · beta")
    }

    /// A header with little room drops the build number before it cuts a word; a dev build keeps which build it is.
    func testTheShortVersionHasNoBuildNumber() {
        XCTAssertFalse(AppVersion.short.contains("("))
        XCTAssertTrue(AppVersion.app.hasPrefix(String(AppVersion.short.split(separator: "+").first ?? "")))
    }

    /// Every build said 0.12.6: the release, main and a branch. A build from a checkout carries its commit in its
    /// build number (`<n>.dev.<sha>`, given on xcodebuild's line), the Mac's status says its own (`build`: "" on a
    /// release, "+g<sha7>" from a checkout, "+dev" otherwise), and the line names the Mac whenever the two differ.
    func testADevBuildIsToldFromTheReleaseAndFromAnotherCommit() {
        XCTAssertEqual(AppVersion.identity("0.12.6 (81)"), "0.12.6")
        XCTAssertEqual(AppVersion.identity("0.12.6 (82.dev.abc1234)"), "0.12.6+gabc1234")
        XCTAssertEqual(AppVersion.identity("0.12.6 (82.dev.abc1234def5678)"), "0.12.6+gabc1234", "seven characters, as the Mac says it")
        XCTAssertEqual(AppVersion.identity("0.12.6 (82.dev.)"), "0.12.6+dev")
        XCTAssertEqual(AppVersion.identity("0.12.6 (82.dev)"), "0.12.6+dev",
                       "a build from a checkout whose commit could not be told (pointe apps: \"<n>.dev\") is not the release")
        XCTAssertEqual(AppVersion.identity("0.12.6 (82.devices)"), "0.12.6", "only the word .dev")
        XCTAssertEqual(AppVersion.identity("0.12.6+gabc1234"), "0.12.6+gabc1234", "already the short form")
        XCTAssertEqual(AppVersion.identity("dev"), "dev")
        XCTAssertEqual(AppVersion.short(of: "0.12.6 (82.dev.abc1234)"), "0.12.6+gabc1234")

        let dev = "0.12.6 (82.dev.abc1234)"
        XCTAssertEqual(AppVersion.line(app: dev, mac: "0.12.6+gabc1234", store: true), dev, "the same commit on both")
        XCTAssertEqual(AppVersion.line(app: dev, mac: "0.12.6+gdef5678", store: true), "\(dev) · Mac 0.12.6+gdef5678")
        XCTAssertEqual(AppVersion.line(app: dev, mac: "0.12.6", store: true), "\(dev) · Mac 0.12.6", "the Mac runs the release")
        XCTAssertEqual(AppVersion.line(app: "0.12.6 (81)", mac: "0.12.6+gabc1234", store: true), "0.12.6 (81) · Mac 0.12.6+gabc1234")
        XCTAssertEqual(AppVersion.line(app: "0.12.6 (81)", mac: "0.12.6", store: true), "0.12.6 (81)", "both the release")
        XCTAssertEqual(AppVersion.line(app: "0.12.6+gabc1234", mac: "0.12.6+gabc1234", store: true), "0.12.6+gabc1234", "the short form")

        func status(_ extra: String) throws -> API.Status {
            try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": [], "version": "0.12.6"\#(extra)}"#.utf8))
        }
        XCTAssertEqual(try status(#", "build": "+gabc1234""#).macBuild, "0.12.6+gabc1234")
        XCTAssertEqual(try status(#", "build": """#).macBuild, "0.12.6")
        XCTAssertEqual(try status("").macBuild, "0.12.6", "a Mac from before the build key")
    }
}
