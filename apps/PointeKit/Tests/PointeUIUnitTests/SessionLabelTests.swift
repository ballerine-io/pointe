import XCTest
@testable import PointeUI

/// Each line says which session it is about (docs/features/sessions.md, "Labels"): a short label from the session's
/// work, as a chip over the orchestrator's lines and the session's replies in All sessions and Some sessions. A Mac
/// that sends no label gets today's display.
final class SessionLabelTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    private func status(_ name: String = "status-labels") throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: fixture(name))
    }

    private let all = Focus(entries: [], sets: true)

    func testTheLabelsDecodeAndAnOlderMacSendsNone() throws {
        let labelled = try status()
        XCTAssertEqual(labelled.sessions.map(\.label), ["retry on failed charges", "idempotency key header", "changelog for 0.13", "unified api hardening"])
        XCTAssertEqual(labelled.talk?.first?.session_label, "idempotency key header")
        XCTAssertEqual(labelled.talk?.first?.session_id, "s-shop")
        XCTAssertNil(labelled.talk?[3].session_label, "a line about no session")
        let page = try JSONDecoder().decode(API.HistoryPage.self, from: fixture("history-labels"))
        XCTAssertEqual(page.entries[1].session_label, "retry on failed charges")
        for name in ["status-busy", "status-daemon", "status-empty", "status-focus"] {
            let old = try status(name)
            XCTAssertTrue(old.sessions.allSatisfy { $0.label == nil }, name)
            XCTAssertTrue((old.talk ?? []).allSatisfy { $0.session_label == nil && $0.session_id == nil }, name)
        }
        let odd = try JSONDecoder().decode(API.Status.self, from: Data(#"""
        {"connected": true, "sessions": [{"name": "shop", "working": false, "waiting": false, "label": 7}],
         "talk": [{"id": 1, "who": "bot", "text": "hi", "session_label": ["x"], "session_id": 3}]}
        """#.utf8))
        XCTAssertNil(odd.sessions.first?.label)
        XCTAssertNil(odd.talk?.first?.session_label)
        XCTAssertEqual(odd.talk?.first?.text, "hi", "a label of another shape leaves the line")
    }

    func testEveryLineAboutASessionCarriesItsLabelInAllSessions() throws {
        let s = try status()
        let talk = s.talk ?? []
        let labels = talk.map { LineLabel.of($0, focus: all, sessions: s.sessions) }
        XCTAssertEqual(labels, ["idempotency key header", "idempotency key header", "unified api hardening", nil,
                                "retry on failed charges", "retry on failed charges"])
        // No label on the line: the session's own, by the line's session id, else by the sessions it is about.
        let bare = API.Turn(id: 50, who: "bot", text: "docs is done.", understood: nil, typed: nil, corrected: nil, about: ["s-docs"])
        XCTAssertEqual(LineLabel.of(bare, focus: all, sessions: s.sessions), "changelog for 0.13")
        var byId = bare
        byId.session_id = "s-quarry"
        XCTAssertEqual(LineLabel.of(byId, focus: all, sessions: s.sessions), "unified api hardening")
        let two = API.Turn(id: 51, who: "bot", text: "Two updates.", understood: nil, typed: nil, corrected: nil, about: ["s-bill", "s-shop"])
        XCTAssertEqual(LineLabel.chips(two, focus: all, sessions: s.sessions), ["retry on failed charges", "idempotency key header"],
                       "a line about two sessions: a chip each")
    }

    func testOneSessionNeedsNoChipAndSomeSessionsPrefersTheLabel() throws {
        let s = try status()
        let talk = s.talk ?? []
        let one = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        XCTAssertNil(LineLabel.of(talk[4], focus: one, sessions: s.sessions), "the pin says which session")
        let some = Focus(s)
        XCTAssertEqual(LineLabel.of(talk[0], focus: some, sessions: s.sessions), "idempotency key header")
        // A Mac with focus sets and no labels: Some sessions names the session, as before; All sessions shows nothing.
        let unlabelled = try status("status-focus")
        XCTAssertEqual(LineLabel.of((unlabelled.talk ?? [])[0], focus: Focus(unlabelled), sessions: unlabelled.sessions), "shop")
        XCTAssertNil(LineLabel.of((unlabelled.talk ?? [])[0], focus: all, sessions: unlabelled.sessions))
    }

    func testAllSessionsDrawsChipsOnlyWhenTheMacSendsLabels() throws {
        let s = try status()
        let rows = try XCTUnwrap(ConversationRows.labelled(s.talk ?? [], focus: all, sessions: s.sessions))
        XCTAssertEqual(rows.map(\.label), ["idempotency key header", "idempotency key header", "unified api hardening", nil,
                                           "retry on failed charges", "retry on failed charges"])
        let busy = try status("status-busy")
        XCTAssertNil(ConversationRows.labelled(busy.talk ?? [], focus: Focus(busy), sessions: busy.sessions), "today's display")
        let one = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        XCTAssertNil(ConversationRows.labelled(s.talk ?? [], focus: one, sessions: s.sessions), "One session: no chips")
    }

    func testAHistoryEntryCarriesItsLabelToo() throws {
        let s = try status()
        let page = try JSONDecoder().decode(API.HistoryPage.self, from: fixture("history-labels"))
        let some = Focus(s)
        let rows = ConversationRows.make(live: Focus.shown(s.talk ?? [], in: some), entries: page.entries, focus: some,
                                         agentWords: true, sessions: s.sessions)
        XCTAssertEqual(rows.first { $0.id == "h:r:s-bill:3" }?.label, "retry on failed charges")
        XCTAssertEqual(rows.first { $0.id == "t:41" }?.label, "idempotency key header")
    }

    /// A voice line about one session carries its label too; an older Mac's has none.
    func testAVoiceLineCarriesItsSessionsLabel() throws {
        let s = try JSONDecoder().decode(API.Status.self, from: Data(#"""
        {"connected": true, "sessions": [], "voice_lines": [
          {"id": 1, "kind": "quiet", "line": "Keeping quarry quiet.", "session_id": "s-quarry", "session_label": "unified api hardening"},
          {"id": 2, "kind": "busy", "line": "Not sent: shop is busy."}]}
        """#.utf8))
        XCTAssertEqual(s.voice_lines?.map(\.session_label), ["unified api hardening", nil])
        XCTAssertEqual(s.voice_lines?.first?.session_id, "s-quarry")
    }

    func testTheManagerShowsAndReadsTheLabel() throws {
        let s = try status()
        let row = ManagerRow(s.sessions[3], focus: Focus(s), isMac: true, now: 1765000030, twelveHour: false)
        XCTAssertEqual(row.label, "unified api hardening")
        XCTAssertEqual(row.spoken, "quarry, unified api hardening, OpenCode, needs you, 6 min ago, on hold")
        let old = try status("status-focus")
        let plain = ManagerRow(old.sessions[3], focus: Focus(old), isMac: true, now: 1765000030, twelveHour: false)
        XCTAssertNil(plain.label)
        XCTAssertEqual(plain.spoken, "quarry, OpenCode, needs you, 6 min ago, on hold")
        XCTAssertEqual(LineLabel.spoken("unified api hardening"), "About unified api hardening. ")
        var named = s.sessions[0]
        named.label = named.name  // a name the user gave is its label too
        XCTAssertNil(ManagerRow(named, focus: Focus(s), isMac: true).label, "said once, not twice")
    }
}
