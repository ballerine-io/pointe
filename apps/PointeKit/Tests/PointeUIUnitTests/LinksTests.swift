import Foundation
import SwiftUI
import XCTest
@testable import PointeUI

/// A web address in a reply is a link to tap, found and named by the rule the daemon and the page follow
/// (tests/fixtures/links.json). Only http and https open; the words around it stay words. Synthetic addresses.
final class LinksTests: XCTestCase {
    private struct Fixture: Decodable {
        let shown_max: Int
        let cases: [Case]
    }

    private struct Case: Decodable {
        let text: String
        let parts: [[String?]]
    }

    func testTheAppsFindAndNameLinksByTheSharedRule() throws {
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(try Repo.text("tests/fixtures/links.json").utf8))
        XCTAssertEqual(fixture.shown_max, Links.shownMax)
        XCTAssertGreaterThan(fixture.cases.count, 15)
        for c in fixture.cases {
            let got: [[String?]] = Links.parts(c.text).map {
                switch $0 {
                case .text(let words): return ["text", words]
                case .link(let url, let label, _): return ["link", url, label, Links.shown(url, label: label)]
                }
            }
            XCTAssertEqual(got, c.parts, c.text)
            let whole = Links.parts(c.text).map { if case .text(let w) = $0 { return w } else if case .link(_, _, let w) = $0 { return w }; return "" }
            XCTAssertEqual(whole.joined(), c.text, "nothing lost")
        }
    }

    func testAReplyShowsEachLinkTappableAndShortened() {
        let hashed = "https://pages.example.net/i/0123456789abcdef0123456789abcdef"
        let text = Links.attributed("Open [the notes](https://docs.example.org/n) or \(hashed).")
        XCTAssertEqual(String(text.characters), "Open the notes or pages.example.net/i/0123456789abcdef012….")
        let found = text.runs.compactMap { run in run.link.map { (String(text[run.range].characters), $0) } }
        XCTAssertEqual(found.map(\.0), ["the notes", "pages.example.net/i/0123456789abcdef012…"])
        XCTAssertEqual(found.map(\.1), [URL(string: "https://docs.example.org/n"), URL(string: hashed)])
    }

    func testOnlyAWebPageOpens() {
        let text = Links.attributed("[x](javascript:alert(1)) file:///etc/hosts pointe://open <b>bold</b>")
        XCTAssertTrue(text.runs.allSatisfy { $0.link == nil })
        XCTAssertEqual(String(text.characters), "[x](javascript:alert(1)) file:///etc/hosts pointe://open <b>bold</b>")
        for bad in ["javascript:alert(1)", "file:///etc/hosts", "pointe://open", "data:text/html,x", "ftp://example.com/f", "https://"] {
            if let url = URL(string: bad) { XCTAssertFalse(Links.opens(url), bad) }
        }
        XCTAssertTrue(Links.opens(URL(string: "https://example.com/a")!))
        XCTAssertTrue(Links.opens(URL(string: "HTTP://example.com")!))
    }

    func testHostileTextIsScannedInLinearTime() {
        for hostile in [String(repeating: "http://-", count: 8000), "https://a" + String(repeating: ")", count: 80000),
                        String(repeating: "[a](x", count: 10000)] {
            let started = Date()
            _ = Links.attributed(hostile)
            XCTAssertLessThan(Date().timeIntervalSince(started), 2.0, String(hostile.prefix(12)))
        }
    }

    func testWordsWithNoAddressAreTheSamePlainText() {
        XCTAssertEqual(Links.attributed("Billing finished: all 12 tests pass."), AttributedString("Billing finished: all 12 tests pass."))
    }
}
