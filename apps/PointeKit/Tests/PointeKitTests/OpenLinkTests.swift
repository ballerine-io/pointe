import Foundation
import Testing
@testable import PointeKit

/// The link a sink's message opens (pointe/sinks.py LINK): the app, and nothing else.
@Suite struct OpenLinkTests {
    @Test func onlyPointeOpenOpensTheApp() {
        #expect(OpenLink.matches(URL(string: "pointe://open")!))
        #expect(OpenLink.matches(URL(string: "POINTE://Open")!))
        #expect(!OpenLink.matches(URL(string: "pointe://pair?v=1")!))
        #expect(!OpenLink.matches(URL(string: "pointe://talk/mika")!))
        #expect(!OpenLink.matches(URL(string: "https://open")!))
    }
}
