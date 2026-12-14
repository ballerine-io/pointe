import XCTest
@testable import PointeUI

/// The call screen when the paired Mac can't be reached: the status poll's failure, read into one cause with the
/// route's fix, on the stage until the Mac answers or the person acts (docs/phone.md).
final class ConnectTroubleTests: XCTestCase {
    private let fp = String(repeating: "a", count: 64)
    private lazy var named = DaemonLink(Pairing(host: "pointe.example.internal", port: 7443, fingerprint: fp, key: String(repeating: "k", count: 32)))

    func testThePhonesFailedPollIsReadIntoOneCauseWithWhereItLooked() {
        let p = named.problem(URLError(.cannotFindHost), pinRefused: false)
        XCTAssertEqual(p?.cause, .nameNotFound)
        XCTAssertEqual(p?.place, "pointe.example.internal:7443")
        XCTAssertEqual(p?.route, .name)
        XCTAssertEqual(named.problem(URLError(.cancelled), pinRefused: true)?.cause, .certificateChanged)
        XCTAssertEqual(named.problem(status: 401)?.cause, .notPaired)
        XCTAssertEqual(named.problem(status: 403)?.cause, .notPaired)
        XCTAssertNil(named.problem(status: 500), "not about the connection")
    }

    func testAMacThatAnswersButIsTooOldOrTooNewIsSaid() throws {
        func status(_ extra: String) throws -> API.Status {
            try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": []\#(extra)}"#.utf8))
        }
        XCTAssertNil(named.problem(version: try status("")), "a Mac from before the check")
        XCTAssertNil(named.problem(version: try status(#", "phone_protocol": 5, "oldest_phone_protocol": 1"#)))
        XCTAssertEqual(named.problem(version: try status(#", "phone_protocol": 4"#))?.cause, .macTooOld, "it never answers the hello")
        XCTAssertEqual(named.problem(version: try status(#", "phone_protocol": 9, "oldest_phone_protocol": 9"#))?.cause, .appTooOld)
    }

    func testTheMacAppKeepsItsOwnWords() {
        let local = DaemonLink(local: LocalDaemon(endpoint: { nil }))
        XCTAssertNil(local.problem(URLError(.cannotConnectToHost), pinRefused: false), "the Mac app looks at its own Mac: MacCopy")
        XCTAssertNil(local.problem(status: 403))
    }

    func testTheStageShowsTheProblemInsteadOfTheOldGuessAndOffersTheWayForward() {
        let p = ConnectionProblem(cause: .nameNotFound, host: "pointe.example.internal", port: 7443)
        let face = ConnectFace.make(phase: .off, reach: .unreachable, host: "pointe.example.internal:7443", problem: nil,
                                    macOnACall: false, trouble: p)
        XCTAssertEqual(face.trouble, p)
        XCTAssertEqual(face.why, p.detail)
        XCTAssertTrue(face.bad)
        XCTAssertEqual(face.button, "Try again")
        let dialling = ConnectFace.make(phase: .connecting, reach: .unreachable, host: "h:1", problem: nil, macOnACall: false, trouble: p)
        XCTAssertEqual(dialling.trouble, p, "a Try again in flight keeps the cause on screen")
        XCTAssertEqual(dialling.button, "Cancel")
        let back = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false, trouble: nil)
        XCTAssertNil(back.trouble, "the Mac answered: nothing to fix")
        let old = ConnectionProblem(cause: .macTooOld, host: "h", port: 1)
        let answering = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false, trouble: old)
        XCTAssertEqual(answering.trouble, old, "a Mac that answers and is too old is still a problem")
        XCTAssertEqual(answering.why, old.detail)
    }
    /// A paired machine that refuses this device's key (unpaired on the Mac, its pairing turned over) is asked again
    /// twice a minute, not each second with a key that is dead; the Mac app's own daemon, whose key it reads from
    /// disk, keeps the usual pace, and so does a call that is up.
    func testARefusedKeyIsAskedAgainSlowly() {
        XCTAssertEqual(PollPace.wait(live: false, refusals: 2, paired: true), 30)
        XCTAssertEqual(PollPace.wait(live: false, refusals: 1, paired: true), 1, "one refusal may be the Mac's passing state")
        XCTAssertEqual(PollPace.wait(live: false, refusals: 0, paired: true), 1)
        XCTAssertEqual(PollPace.wait(live: true, refusals: 0, paired: true), 0.4)
        XCTAssertEqual(PollPace.wait(live: true, refusals: 5, paired: true), 0.4, "a call that is up keeps its pace")
        XCTAssertEqual(PollPace.wait(live: false, refusals: 5, paired: false), 1, "the Mac app's own daemon")
    }

    /// A status this app cannot decode (a field it reads changed shape) read as "not reachable", with advice about the
    /// network. It is said as what it is, the way out is an update, and the log names the field.
    func testAStatusThisAppCannotReadAsksForAnUpdateNotTheNetwork() {
        var thrown: Error?
        do { _ = try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": [], "ptt": {"open": "yes"}}"#.utf8)) }
        catch { thrown = error }
        XCTAssertEqual(Reach.of(thrown!), .unreadable)
        XCTAssertEqual(API.codingPath(thrown!), "ptt.open")
        XCTAssertEqual(Reach.of(URLError(.timedOut)), .unreachable)
        XCTAssertEqual(Reach.of(API.Failure.status(403, "no")), .rejected)
        XCTAssertEqual(Reach.of(API.Failure.status(401, "no")), .rejected)
        XCTAssertEqual(Reach.of(API.Failure.status(500, "boom")), .unreachable)
        XCTAssertEqual(ConnectCopy.offTitle(reach: .unreadable, macOnACall: false), ConnectCopy.unreadableTitle)
        let face = ConnectFace.make(phase: .off, reach: .unreadable, host: "h:1", problem: nil, macOnACall: false)
        XCTAssertEqual(face.why, ConnectCopy.unreadable)
        XCTAssertTrue(face.bad)
        XCTAssertFalse(face.why.contains("Tailscale"), "no network advice: the Mac answered")
        XCTAssertEqual(ConnectCopy.unreadableTitle, "Update the app or Pointe")
    }
}
