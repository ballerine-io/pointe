import XCTest
@testable import PointeUI

/// The Sessions manager (docs/features/sessions.md): every session with its machine, agent, state, last activity, watch,
/// focus and quiet; select several; the row's menu; the sessions that left. What the Mac sends decodes, and a Mac
/// without the new fields shows the list as before.
final class SessionsManagerTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    private var focusStatus: API.Status { get throws { try JSONDecoder().decode(API.Status.self, from: fixture("status-focus")) } }

    func testTheSessionsListDecodesWithTheSessionsThatLeft() throws {
        let page = try JSONDecoder().decode(API.SessionsPage.self, from: fixture("sessions-page"))
        XCTAssertEqual(page.departed.map(\.name), ["lantern", "old-api"])
        XCTAssertEqual(page.departed.first?.reopen, "k-lantern")
        XCTAssertNil(page.departed.last?.reopen, "no key: no Reopen")
        XCTAssertEqual(page.departed.last?.machine, "devbox")
        let bare = try JSONDecoder().decode(API.SessionsPage.self, from: Data(#"{"sessions": []}"#.utf8))
        XCTAssertTrue(bare.departed.isEmpty)
        let odd = try JSONDecoder().decode(API.SessionsPage.self, from: Data(#"{"departed": [{"id": "a", "name": "x", "left_at": "noon"}, {"oops": true}]}"#.utf8))
        XCTAssertEqual(odd.departed.map(\.name), ["x"])
    }

    func testEachRowSaysItsAgentStateLastActivityAndNotes() throws {
        let status = try focusStatus
        let now = 1765000030.0
        let rows = status.sessions.map { ManagerRow($0, focus: Focus(status), isMac: true, now: now, twelveHour: false) }
        XCTAssertEqual(rows.map(\.agent), ["Claude", "Codex", "Claude", "OpenCode"])
        XCTAssertEqual(rows.map(\.state), ["approve", "working", "idle", "needs you"])
        XCTAssertEqual(rows.map(\.waits), [true, false, false, true], "orange in any state")
        XCTAssertEqual(rows.map(\.last), ["now", "2 min ago", "41 min ago", "6 min ago"])
        #if os(macOS)  // the watch mark is compiled for the Mac alone: the phone never shows which sessions are watched
        XCTAssertEqual(rows.map(\.watch), ["Watching", nil, nil, nil])
        XCTAssertEqual(rows[0].spoken, "billing, Claude, approve, now, Watching, in focus")
        #else
        XCTAssertEqual(rows.map(\.watch), [nil, nil, nil, nil])
        XCTAssertEqual(rows[0].spoken, "billing, Claude, approve, now, in focus")
        #endif
        XCTAssertEqual(rows.map(\.notes), [[], [], ["kept quiet"], ["on hold"]])
        XCTAssertEqual(rows.map(\.inFocus), [true, true, false, false])
        XCTAssertEqual(rows[3].why, "Asked which branch to use.")
        XCTAssertEqual(rows[2].spoken, "docs, Claude, idle, 41 min ago, kept quiet")
    }

    func testThePhoneShowsNoWatchMark() throws {
        let status = try focusStatus
        let row = ManagerRow(status.sessions[0], focus: Focus(status), isMac: false, now: 1765000030, twelveHour: false)
        XCTAssertNil(row.watch, "the list of watches never crosses the phone's connection")
        XCTAssertEqual(SessionsManagerCopy.counts(need: 3, watching: 1), "3 need you · Watching 1")
        XCTAssertEqual(SessionsManagerCopy.counts(need: 0, watching: 2), "Watching 2")
        XCTAssertEqual(SessionsManagerCopy.counts(need: 1, watching: 0), "1 needs you")
        XCTAssertNil(SessionsManagerCopy.counts(need: 0, watching: 0))
    }

    func testAnOlderMacShowsTheListAsBefore() throws {
        let busy = try JSONDecoder().decode(API.Status.self, from: fixture("status-busy"))
        let row = ManagerRow(busy.sessions[0], focus: Focus(busy), isMac: true, now: 1765000030, twelveHour: false)
        XCTAssertNil(row.last, "no last activity from a Mac that sends none")
        XCTAssertNil(row.watch)
        XCTAssertEqual(row.notes, [])
        XCTAssertTrue(row.inFocus, "All sessions: every row is heard")
        let menu = ManagerMenu.items(busy.sessions[0], focus: Focus(busy), isMac: true, people: false, renames: true)
        XCTAssertEqual(menu, [.rename, .disconnect], "no focus, history, quiet or watch on a Mac without them")
    }

    func testLastActivitySaysNowMinutesTodayYesterdayAndTheDay() {
        let now = Date(timeIntervalSince1970: 1765000000)  // a Saturday, 05:46 UTC
        let cal = Calendar.current
        func said(_ secondsAgo: Double) -> String { SessionsManagerCopy.ago(now.timeIntervalSince1970 - secondsAgo, now: now, twelveHour: false) }
        XCTAssertEqual(said(10), "now")
        XCTAssertEqual(said(59), "now")
        XCTAssertEqual(said(60), "1 min ago")
        XCTAssertEqual(said(41 * 60), "41 min ago")
        let yesterday = cal.date(byAdding: .day, value: -1, to: now)!
        XCTAssertTrue(SessionsManagerCopy.ago(yesterday.timeIntervalSince1970, now: now, twelveHour: false).hasPrefix("yesterday "))
        let startOfToday = cal.startOfDay(for: now)
        if now.timeIntervalSince(startOfToday) > 3600 {  // an hour or more into the day: earlier today is a time
            XCTAssertFalse(SessionsManagerCopy.ago(startOfToday.timeIntervalSince1970 + 1, now: now, twelveHour: false).contains("ago"))
        }
        let lastWeek = cal.date(byAdding: .day, value: -5, to: now)!
        XCTAssertFalse(SessionsManagerCopy.ago(lastWeek.timeIntervalSince1970, now: now, twelveHour: false).hasPrefix("yesterday"))
        XCTAssertEqual(SessionsManagerCopy.left(nil, now: now), "left")
        let justLeft = SessionsManagerCopy.left(now.timeIntervalSince1970 - 30, now: now, twelveHour: false)
        XCTAssertTrue(justLeft.hasPrefix("left ") && !justLeft.contains("ago") && !justLeft.contains("now"), "a time: \(justLeft)")
    }

    func testTheRowMenuOffersWhatThisMacAndThisDeviceCanDo() throws {
        let status = try focusStatus
        let focus = Focus(status)
        let docs = status.sessions[2], billing = status.sessions[0]
        XCTAssertEqual(ManagerMenu.items(docs, focus: focus, isMac: true, people: false, renames: true),
                       [.focus(add: true), .history("s-docs"), .rename, .quiet(on: false), .watch(on: true), .disconnect],
                       "each item names what it sets: docs is kept quiet and not watched")
        XCTAssertEqual(ManagerMenu.items(billing, focus: focus, isMac: true, people: true, renames: true),
                       [.focus(add: false), .history("s-bill"), .rename, .quiet(on: true), .watch(on: false), .share, .disconnect])
        XCTAssertEqual(ManagerMenu.items(docs, focus: focus, isMac: false, people: false, renames: true),
                       [.focus(add: true), .history("s-docs"), .rename, .quiet(on: false), .disconnect],
                       "no watch on the phone")
        XCTAssertEqual(ManagerMenu.title(.quiet(on: false)), "Stop keeping quiet")
        XCTAssertEqual(ManagerMenu.title(.quiet(on: true)), "Keep quiet")
        XCTAssertEqual(ManagerMenu.title(.watch(on: true)), "Tell me when done")
        XCTAssertEqual(ManagerMenu.title(.watch(on: false)), "Stop watching")
        XCTAssertEqual(ManagerMenu.title(.focus(add: true)), "Add to focus")
        XCTAssertEqual(ManagerMenu.title(.history("x")), "History")
        XCTAssertEqual(ManagerMenu.title(.disconnect), "Disconnect")
    }

    func testTheSelectBarCountsAndSaysWhyFocusWaits() {
        XCTAssertEqual(SelectBar(count: 0).label, "Tick the sessions to focus on.")
        XCTAssertEqual(SelectBar(count: 2).label, "2 selected")
        XCTAssertEqual(SelectBar(count: 2).focus, "Focus on 2")
        XCTAssertTrue(SelectBar(count: 2).canFocus)
        XCTAssertFalse(SelectBar(count: 0).canFocus)
        XCTAssertTrue(SelectBar(count: 6).canFocus)
        XCTAssertFalse(SelectBar(count: 7).canFocus)
        XCTAssertEqual(SelectBar(count: 7).why, "A focus holds 6: untick 1.")
        XCTAssertEqual(SelectBar(count: 9).why, "A focus holds 6: untick 3.")
        XCTAssertNil(SelectBar(count: 3).why)
        XCTAssertTrue(SelectBar(count: 2).canSideChat)
        XCTAssertFalse(SelectBar(count: 3).canSideChat)
        XCTAssertEqual(SelectBar(count: 2).disconnect, "Disconnect 2")
    }

    func testTwoTapsAskFirstAndSayWhatStays() {
        XCTAssertEqual(SessionsManagerCopy.forgetAsk("lantern"),
                       "Forget lantern? Pointe drops the name it kept and its notes. The session's own record stays.")
        XCTAssertEqual(SessionsManagerCopy.disconnectAsk(["billing", "shop"]),
                       "Disconnect billing and shop from the voice? They keep running in their terminals.")
        XCTAssertEqual(SessionsManagerCopy.emptyTitle, "No sessions on the voice yet")
        XCTAssertEqual(SessionsManagerCopy.leftVoice, "Left the voice")
    }

    func testRowsGroupByMachineWithNoHeaderForOneMachine() throws {
        let status = try focusStatus
        let machines = MachineView(status)
        XCTAssertEqual(machines.groups(nil).map(\.machine), ["studio", "devbox"])
        XCTAssertEqual(byAttention(machines.onMachine("studio")).map(\.name), ["billing", "shop", "docs"], "waiting, then working, then idle")
        let one = MachineView(try JSONDecoder().decode(API.Status.self, from: fixture("status-night-shift")))
        XCTAssertFalse(one.multi, "one machine: one group, no machine header")
    }

    func testTheRequestsEachActionSends() throws {
        let status = try focusStatus
        XCTAssertEqual(ManagerBody.quiet(status.sessions[2], on: true) as NSDictionary, ["session": "s-docs", "on": true] as NSDictionary)
        XCTAssertEqual(ManagerBody.forget("s-lant") as NSDictionary, ["id": "s-lant"] as NSDictionary)
        XCTAssertEqual(ManagerBody.watch(status.sessions[0]) as NSDictionary, ["session": "s-bill"] as NSDictionary)
    }
}
