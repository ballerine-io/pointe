import XCTest
@testable import PointeUI

/// Several sessions in focus (docs/features/sessions.md, "Focus"): what the Mac sends decodes, a Mac without focus sets
/// still reads as before, and which lines the conversation keeps in focus.
final class FocusTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    private func status(_ json: String) throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: Data(json.utf8))
    }

    func testTheStatusCarriesTheFocusAndEachSessionsMarks() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-focus"))
        XCTAssertEqual(status.focus?.map(\.name), ["billing", "shop"])
        XCTAssertEqual(status.mode_shown, "Some sessions")
        XCTAssertEqual(status.sessions.map(\.uid), ["s-bill", "s-shop", "s-docs", "s-quarry"], "each row's id is the session's own")
        XCTAssertEqual(status.sessions.map(\.name), ["billing", "shop", "docs", "quarry"], "the name stays its Identifiable id")
        XCTAssertEqual(status.sessions.map(\.in_focus), [true, true, false, false])
        XCTAssertEqual(status.talk?.first?.about, ["s-shop"])
        XCTAssertEqual(status.talk?.first?.at, 1764999700)
        let focus = Focus(status)
        XCTAssertTrue(focus.sets)
        XCTAssertEqual(focus.kind, .some)
        XCTAssertEqual(focus.names, ["billing", "shop"])
        XCTAssertTrue(focus.has(status.sessions[0]))
        XCTAssertFalse(focus.has(status.sessions[2]))
    }

    func testAMacWithoutFocusSetsReadsAsBefore() throws {
        for name in ["status-busy", "status-daemon", "status-empty", "status-night-shift"] {
            let old = try JSONDecoder().decode(API.Status.self, from: fixture(name))
            XCTAssertNil(old.focus, name)
            XCTAssertNil(old.mode_shown, name)
            XCTAssertFalse(Focus(old).sets, name)
            XCTAssertTrue((old.talk ?? []).allSatisfy { $0.about == nil && $0.at == nil }, name)
            XCTAssertTrue(old.sessions.allSatisfy { $0.in_focus == nil && $0.quiet == nil && $0.last_active_at == nil }, name)
        }
        let busy = try JSONDecoder().decode(API.Status.self, from: fixture("status-busy"))
        XCTAssertEqual(Focus.shown(busy.talk ?? [], in: Focus(busy)), busy.talk ?? [], "an untagged conversation shows whole")
        // An older Mac's session mode is a focus of one: the pin, by name.
        let pinned = try status(#"{"connected": true, "mode": "session", "active": "shop", "sessions": [{"name": "shop", "working": false, "waiting": false, "request": null, "request_id": null, "voice_can_approve": false, "needs": null, "harness": null, "capabilities": null}]}"#)
        XCTAssertEqual(Focus(pinned).kind, .one)
        XCTAssertEqual(Focus(pinned).names, ["shop"])
        XCTAssertFalse(Focus(pinned).sets)
        XCTAssertEqual(Focus(try status(#"{"connected": true, "mode": "orchestrator", "sessions": []}"#)).kind, .all)
    }

    func testAFieldOfAnUnknownShapeLeavesTheRestOfTheStatus() throws {
        let odd = try status(#"""
        {"connected": true, "focus": "billing", "mode_shown": 3,
         "sessions": [{"id": 7, "name": "shop", "working": false, "waiting": false, "request": null, "request_id": null,
                       "voice_can_approve": false, "needs": null, "harness": null, "capabilities": null,
                       "in_focus": "yes", "last_active_at": "now", "quiet": 1}],
         "talk": [{"id": 1, "who": "user", "text": "hi", "about": "s-1", "at": "noon"}]}
        """#)
        XCTAssertNil(odd.focus)
        XCTAssertNil(odd.mode_shown)
        XCTAssertEqual(odd.sessions.first?.name, "shop")
        XCTAssertNil(odd.sessions.first?.uid)
        XCTAssertNil(odd.sessions.first?.in_focus)
        XCTAssertNil(odd.talk?.first?.about)
        XCTAssertEqual(odd.talk?.first?.text, "hi")
    }

    /// The coding keys are written out (the row's `id` is the session's own id, while its Identifiable id is the name): a
    /// field added to the row without its key would never be read.
    func testEverySessionFieldIsReadFromTheStatus() {
        let row = API.Session(name: "x", working: false, waiting: false, request: nil, request_id: nil, voice_can_approve: nil,
                              needs: nil, harness: nil, capabilities: nil)
        let stored = Set(Mirror(reflecting: row).children.compactMap { $0.label.map { $0.hasPrefix("_") ? String($0.dropFirst()) : $0 } })
        let keys = Set(API.Session.CodingKeys.allCases.map { $0 == .uid ? "uid" : $0.stringValue })
        XCTAssertEqual(stored, keys)
    }

    func testInFocusTheConversationKeepsTheFocusAndTheNewestExchange() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-focus"))
        let some = Focus(status)
        XCTAssertEqual(Focus.shown(status.talk ?? [], in: some).map(\.id), [40, 41, 44, 45],
                       "quarry's line and an old untagged line leave the view")
        let one = Focus(entries: [API.FocusEntry(id: "s-quarry", name: "quarry")], sets: true)
        XCTAssertEqual(Focus.shown(status.talk ?? [], in: one).map(\.id), [42], "only quarry's line: the newest exchange is billing's")
        // An untagged line in the newest exchange stays until the next exchange begins.
        var talk = status.talk ?? []
        talk.append(API.Turn(id: 46, who: "user", text: "and the docs?", understood: nil, typed: nil, corrected: nil, about: []))
        talk.append(API.Turn(id: 47, who: "bot", text: "Which session?", understood: nil, typed: nil, corrected: nil, about: []))
        XCTAssertEqual(Focus.shown(talk, in: one).map(\.id), [42, 46, 47])
        talk.append(API.Turn(id: 48, who: "user", text: "quarry, use main", understood: nil, typed: nil, corrected: nil, about: ["s-quarry"]))
        XCTAssertEqual(Focus.shown(talk, in: one).map(\.id), [42, 48])
        // All sessions shows everything again: nothing was deleted.
        XCTAssertEqual(Focus.shown(talk, in: Focus(entries: [], sets: true)).map(\.id), talk.map(\.id))
    }

    /// Pointe's one line made of several sessions' updates cannot be cut to the focus (a model wrote it): it shows in a
    /// focus only when every session it is about is in it.
    func testALineOfSeveralSessionsShowsOnlyWhenAllOfThemAreInFocus() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: Data(#"""
        {"connected": true, "sessions": [], "talk": [
          {"id": 1, "who": "user", "text": "updates?", "about": []},
          {"id": 2, "who": "bot", "text": "billing passed and shop is still running.", "about": ["s-bill", "s-shop"], "several": true},
          {"id": 3, "who": "bot", "text": "billing passed.", "about": ["s-bill"]}]}
        """#.utf8))
        let talk = status.talk ?? []
        XCTAssertEqual(talk[1].several, true)
        let one = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        XCTAssertEqual(Focus.shown(talk, in: one).map(\.id), [1, 3], "shop's part would be shown in billing's focus")
        let both = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing"), API.FocusEntry(id: "s-shop", name: "shop")], sets: true)
        XCTAssertEqual(Focus.shown(talk, in: both).map(\.id), [1, 2, 3])
        let entry = API.HistoryEntry(key: "c:2", at: 10, who: "pointe", text: "billing passed and shop is still running.",
                                     about: ["s-bill", "s-shop"], several: true)
        XCTAssertTrue(ConversationRows.make(live: [], entries: [entry], focus: one, agentWords: true).isEmpty)
        XCTAssertEqual(ConversationRows.make(live: [], entries: [entry], focus: both, agentWords: true).count, 1)
    }

    func testSomeSessionsLabelsEachLineWithItsSessionAndOneSessionDoesNot() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-focus"))
        let some = Focus(status), talk = status.talk ?? [], rows = status.sessions
        XCTAssertEqual(LineLabel.of(talk[0], focus: some, sessions: rows), "shop")
        XCTAssertEqual(LineLabel.of(talk[4], focus: some, sessions: rows), "billing")
        XCTAssertNil(LineLabel.of(talk[3], focus: some, sessions: rows), "an untagged line has no session")
        let both = API.Turn(id: 9, who: "bot", text: "both pass", understood: nil, typed: nil, corrected: nil, about: ["s-shop", "s-bill", "s-x"])
        XCTAssertEqual(LineLabel.chips(both, focus: some, sessions: rows), ["billing", "shop"], "in the focus's order, only the sessions in it")
        let one = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        XCTAssertNil(LineLabel.of(talk[4], focus: one, sessions: rows))
    }

    func testTheModeControlSaysTheThreeStates() {
        XCTAssertEqual(FocusCopy.shown(.all), "All sessions")
        XCTAssertEqual(FocusCopy.shown(.one), "One session")
        XCTAssertEqual(FocusCopy.shown(.some), "Some sessions")
        XCTAssertEqual(FocusCopy.someSegment(2), "Some sessions · 2")
        XCTAssertEqual(FocusCopy.someShort(2), "Some · 2")
        XCTAssertEqual(FocusCopy.someShort(0), "Some")
        XCTAssertEqual(FocusCopy.someFooter(["billing", "shop"]),
                       "Some sessions: billing and shop. You hear and see only these; the others wait behind the badge.")
        XCTAssertEqual(FocusCopy.someFooter(["billing", "shop", "docs"]),
                       "Some sessions: billing, shop and docs. You hear and see only these; the others wait behind the badge.")
        XCTAssertEqual(FocusCopy.menuLine(["billing", "shop"]), "In Focus: billing, shop")
    }

    /// The mode control's words: whole where there is room (the Mac's sheet), short in a narrow place (the phone, the Mac
    /// window's 288-point column, where the whole ones ran past both edges), with the whole names said by VoiceOver.
    func testTheModeControlIsShortWhereItIsNarrow() {
        let some = Focus(entries: [API.FocusEntry(id: "a", name: "a"), API.FocusEntry(id: "b", name: "b")], sets: true)
        let narrow = FocusCopy.segments(some, compact: true)
        XCTAssertEqual(narrow.map(\.value), ["orchestrator", "session", "some"])
        XCTAssertEqual(narrow.map(\.label), ["All", "One", "Some · 2"])
        XCTAssertEqual(narrow.map(\.spoken), ["All sessions", "One session", "Some sessions"])
        XCTAssertEqual(FocusCopy.segments(some, compact: false).map(\.label), ["All sessions", "One session", "Some sessions · 2"])
        XCTAssertEqual(FocusCopy.segments(Focus(entries: [], sets: true), compact: true).map(\.label), ["All", "One", "Some"])
        let old = Focus(entries: [], sets: false)
        XCTAssertEqual(FocusCopy.segments(old, compact: true).map(\.label), ["All sessions", "One session"], "an older Mac: as before")
    }

    func testTheChipsMenuAddsOrDropsAndOnlyOnAMacWithFocusSets() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-focus"))
        let focus = Focus(status)
        XCTAssertEqual(focus.menuItem(status.sessions[0]), FocusCopy.drop)
        XCTAssertEqual(focus.menuItem(status.sessions[2]), FocusCopy.add)
        XCTAssertEqual(FocusCopy.add, "Add to focus")
        XCTAssertEqual(FocusCopy.drop, "Drop from focus")
        let full = Focus(entries: (1...6).map { API.FocusEntry(id: "s\($0)", name: "n\($0)") }, sets: true)
        XCTAssertNil(full.menuItem(status.sessions[2]), "a focus of six takes no seventh")
        let old = try JSONDecoder().decode(API.Status.self, from: fixture("status-busy"))
        XCTAssertNil(Focus(old).menuItem(old.sessions[0]), "an older Mac has no /voice/focus")
        // The body each sends, by id when the row has one.
        XCTAssertEqual(Focus.body("add", [status.sessions[2]]) as NSDictionary, ["action": "add", "sessions": ["s-docs"]] as NSDictionary)
        XCTAssertEqual(Focus.body("set", old.sessions.prefix(2).map { $0 }) as NSDictionary,
                       ["action": "set", "sessions": ["s0-shop", "s1-api"]] as NSDictionary, "by name without an id")
    }
}
