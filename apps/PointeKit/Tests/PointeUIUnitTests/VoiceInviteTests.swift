import XCTest
@testable import PointeUI

/// The voice invite in the apps: the Mac's offer decodes (and its absence, from an older Mac), an answered offer hides
/// at once, each kind is said seen once, and the words are the page's.
final class VoiceInviteTests: XCTestCase {
    func testTheOfferDecodes() throws {
        let invite = try JSONDecoder().decode(API.VoiceInvite.self, from: Data(#"{"kind": "fallback"}"#.utf8))
        XCTAssertEqual(invite.kind, "fallback")
    }

    func testAnAnsweredOfferHidesAtOnceAndOnlyThatKind() {
        var follow = VoiceInviteFollow()
        let first = API.VoiceInvite(kind: "first")
        XCTAssertEqual(follow.shown(first), first)
        follow.answer("first")
        XCTAssertNil(follow.shown(first), "before the Mac's next status drops it")
        XCTAssertEqual(follow.shown(API.VoiceInvite(kind: "fallback")), API.VoiceInvite(kind: "fallback"))
        XCTAssertNil(follow.shown(nil))
    }

    func testEachKindIsSaidSeenOnce() {
        var follow = VoiceInviteFollow()
        XCTAssertTrue(follow.see("first"))
        XCTAssertFalse(follow.see("first"), "the card drawn again (a meeting came and went) is not a new sighting")
        XCTAssertTrue(follow.see("fallback"))
    }

    /// The page and the app say the same thing (docs/design/parity.md).
    func testTheCopyIsThePagesWordForWord() throws {
        let html = try Repo.text("pointe/ui_voice_invite.html")
        for copy in [VoiceInviteCopy.title, VoiceInviteCopy.body, VoiceInviteCopy.how, VoiceInviteCopy.fallback,
                     VoiceInviteCopy.teach, VoiceInviteCopy.notNow, VoiceInviteCopy.skip, VoiceInviteCopy.later] {
            XCTAssertTrue(html.contains("'\(copy)'"), "the page says: \(copy)")
        }
    }
}
