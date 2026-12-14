import XCTest
@testable import PointeUI

/// A session's history in focus (docs/features/sessions.md, "History"): the page of GET /voice/history decodes, it merges
/// with the live conversation once per turn, the phone keeps an agent's own words to Show on phone, and a Mac without the
/// route is asked nothing more.
@MainActor
final class HistoryTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    private func page() throws -> API.HistoryPage { try JSONDecoder().decode(API.HistoryPage.self, from: fixture("history-page")) }

    func testThePageDecodes() throws {
        let page = try page()
        XCTAssertEqual(page.entries.map(\.who), ["you", "agent", "terminal", "you", "agent"])
        XCTAssertEqual(page.entries[1].folded?.first?.turn_id, 13)
        XCTAssertEqual(page.entries[1].folded?.first?.text, "billing added the retries; the tests pass.")
        XCTAssertEqual(page.entries[4].cut, true)
        XCTAssertEqual(page.before, "1764990000.0:c:12")
        let last = try JSONDecoder().decode(API.HistoryPage.self, from: Data(#"{"entries": [], "before": null}"#.utf8))
        XCTAssertNil(last.before)
        let odd = try JSONDecoder().decode(API.HistoryPage.self, from: Data(#"{"entries": [{"key": "x", "who": "robot", "text": "hi", "at": "noon"}, {"nonsense": 1}]}"#.utf8))
        XCTAssertEqual(odd.entries.map(\.key), ["x"], "an entry of an unknown shape is left out, the rest kept")
        XCTAssertNil(odd.entries.first?.at)
    }

    func testTheHistoryMergesWithTheLiveConversationOncePerTurn() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-focus"))
        let focus = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        let live = Focus.shown(status.talk ?? [], in: focus)
        var talk = live
        talk.append(API.Turn(id: 13, who: "bot", text: "billing added the retries; the tests pass.", understood: nil, typed: nil,
                             corrected: nil, about: ["s-bill"], at: 1764990601))
        let rows = ConversationRows.make(live: talk, entries: try page().entries, focus: focus, agentWords: true)
        XCTAssertEqual(rows.map(\.id), ["h:c:12", "h:r:s-bill:3", "h:t:s-bill:4", "t:44", "t:45", "h:r:s-shop:9"],
                       "by time; turn 44 once (the live one); turn 13 folded under the agent's reply")
        XCTAssertEqual(rows.map(\.label), [nil, nil, nil, nil, nil, nil], "One session labels nothing")
        // Some sessions: each line carries its session's name.
        let some = Focus(status)
        let labelled = ConversationRows.make(live: Focus.shown(status.talk ?? [], in: some), entries: try page().entries, focus: some, agentWords: true)
        XCTAssertEqual(labelled.first { $0.id == "t:41" }?.label, "shop")
        XCTAssertEqual(labelled.first { $0.id == "h:t:s-bill:4" }?.label, "billing")
    }

    func testThePhoneKeepsAnAgentsOwnWordsToShowOnPhone() throws {
        let focus = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        let rows = ConversationRows.make(live: [], entries: try page().entries, focus: focus, agentWords: false)
        XCTAssertEqual(rows.map(\.id), ["h:c:12", "h:c:44"], "your words always; the agent's and its terminal's only with Show on phone")
        XCTAssertTrue(ConversationRows.agentWords(isMac: true, showOnPhone: nil))
        XCTAssertFalse(ConversationRows.agentWords(isMac: false, showOnPhone: nil))
        XCTAssertFalse(ConversationRows.agentWords(isMac: false, showOnPhone: false))
        XCTAssertTrue(ConversationRows.agentWords(isMac: false, showOnPhone: true))
    }

    /// The phone without Show on phone hides an agent's reply: Pointe's own report of it stays, as a live turn.
    func testOnThePhoneAHiddenReplyKeepsPointesReportOfIt() throws {
        let focus = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        let report = API.Turn(id: 13, who: "bot", text: "billing added the retries; the tests pass.", understood: nil, typed: nil,
                              corrected: nil, about: ["s-bill"], at: 1764990601)
        let phone = ConversationRows.make(live: [report], entries: try page().entries, focus: focus, agentWords: false)
        XCTAssertTrue(phone.contains { $0.id == "t:13" }, "the report stays when the reply it folds under is hidden")
        let mac = ConversationRows.make(live: [report], entries: try page().entries, focus: focus, agentWords: true)
        XCTAssertFalse(mac.contains { $0.id == "t:13" }, "and folds under the reply where the reply shows")
    }

    /// Turn ids start again when Pointe on the Mac restarts: an entry is the live turn only at the same time.
    func testATurnIdFromAnEarlierRunIsAnotherTurn() throws {
        let focus = Focus(entries: [API.FocusEntry(id: "s-bill", name: "billing")], sets: true)
        let old = API.HistoryEntry(key: "c:44-yesterday", at: 1764900000, who: "you", session: "billing", session_id: "s-bill",
                                   text: "an older line", turn_id: 44)
        let live = API.Turn(id: 44, who: "user", text: "run the release check in billing", understood: nil, typed: nil,
                            corrected: nil, about: ["s-bill"], at: 1764999900)
        XCTAssertEqual(ConversationRows.make(live: [live], entries: [old], focus: focus, agentWords: true).map(\.id),
                       ["h:c:44-yesterday", "t:44"])
        XCTAssertEqual(HistoryCopy.viewing("docs"), "Viewing docs's history.", "the page's words, as they are")
        XCTAssertEqual(FocusCopy.header(["billing", "shop"]), "In focus: billing and shop")
    }

    func testAllSessionsIsTheConversationAsBefore() throws {
        let busy = try JSONDecoder().decode(API.Status.self, from: fixture("status-busy"))
        let rows = ConversationRows.make(live: busy.talk ?? [], entries: [], focus: Focus(busy), agentWords: true)
        XCTAssertEqual(rows.map(\.id), (busy.talk ?? []).map { "t:\($0.id)" })
    }

    func testEachEntrySaysWhoSaidItAndWhere() throws {
        let entries = try page().entries
        XCTAssertEqual(HistoryCopy.speaker(entries[1]), "billing")
        XCTAssertEqual(HistoryCopy.speaker(entries[2]), "billing · In its terminal")
        XCTAssertEqual(HistoryCopy.folded(entries[1].folded![0]), "Pointe said: billing added the retries; the tests pass.")
        XCTAssertEqual(HistoryCopy.viewing("billing"), "Viewing billing's history.")
        XCTAssertEqual(HistoryCopy.back, "Back")
        XCTAssertEqual(HistoryCopy.showAll, "Show all")
        XCTAssertEqual(HistoryCopy.earlier, "Earlier messages")
        XCTAssertEqual(HistoryCopy.accessibility(entries[1]), "billing: Added three retries with backoff. The tests pass.")
        XCTAssertEqual(HistoryCopy.accessibility(entries[0]), "You: add a retry to the charge call")
    }

    func testTheFeedLoadsNewestThenEarlierAndStopsOnAnOlderMac() async throws {
        let feed = HistoryFeed()
        let first = try page()
        var asked: [(ids: [String], before: String?)] = []
        await feed.load(ids: ["s-bill"]) { ids, before in
            asked.append((ids, before))
            return first
        }
        XCTAssertEqual(feed.entries.count, 5)
        XCTAssertTrue(feed.hasEarlier)
        let older = API.HistoryPage(entries: [API.HistoryEntry(key: "c:2", at: 1764900000, who: "you", text: "start the billing work")], before: nil)
        await feed.earlier { ids, before in
            asked.append((ids, before))
            return older
        }
        XCTAssertEqual(asked.map(\.before), [nil, "1764990000.0:c:12"])
        XCTAssertEqual(feed.entries.first?.key, "c:2", "the earlier page goes first")
        XCTAssertFalse(feed.hasEarlier)
        // Loading the newest again keeps what was loaded earlier and takes each entry once.
        await feed.load(ids: ["s-bill"]) { _, _ in first }
        XCTAssertEqual(feed.entries.count, 6)
        // Another focus starts clean.
        await feed.load(ids: ["s-shop"]) { _, _ in API.HistoryPage(entries: [], before: nil) }
        XCTAssertTrue(feed.entries.isEmpty)
        // A Mac without the route answers 404: nothing is asked again, and nothing older is offered.
        var calls = 0
        let missing: HistoryFeed.Fetch = { _, _ in calls += 1; throw API.Failure.status(404, "HTTP 404") }
        await feed.load(ids: ["s-bill"], fetch: missing)
        await feed.load(ids: ["s-bill"], fetch: missing)
        XCTAssertEqual(calls, 1)
        XCTAssertTrue(feed.absent)
        XCTAssertFalse(feed.hasEarlier)
    }

    func testTheRequestNamesTheSessionsAndThePage() {
        let link = DaemonLink(Pairing(host: "studio.local", port: 7443, fingerprint: String(repeating: "a", count: 64), key: String(repeating: "k", count: 32)))
        let api = API(link: link, session: .shared)
        let r = api.historyRequest(ids: ["s-bill", "s-shop"], before: "c:12")
        let items = URLComponents(url: r.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
        XCTAssertTrue(r.url!.path.hasSuffix("/voice/history"))
        XCTAssertEqual(items.first { $0.name == "sessions" }?.value, "s-bill,s-shop")
        XCTAssertEqual(items.first { $0.name == "before" }?.value, "c:12")
        XCTAssertEqual(items.first { $0.name == "limit" }?.value, "30")
        let whole = api.historyEntryRequest("r:s-shop:9")
        XCTAssertEqual(URLComponents(url: whole.url!, resolvingAgainstBaseURL: false)?.queryItems?.first?.value, "r:s-shop:9")
    }
}
