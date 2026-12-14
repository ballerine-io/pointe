import XCTest
@testable import PointeUI

/// A Mac reached through its relay (door.py): the code's `r` carries the relay's route with the door's own certificate,
/// the phone pins that certificate on that route and the Mac's own on the others, and a damaged list is refused whole.
final class DoorTests: XCTestCase {
    private let fp = String(repeating: "ab", count: 32)
    private let doorFp = String(repeating: "cd", count: 32)
    private let key = String(repeating: "k", count: 43)

    /// `r` as the Mac writes it (nodelink.encode_routes): JSON, base64url, no padding.
    private func r(_ routes: [[String: Any]]) -> String {
        let data = try! JSONSerialization.data(withJSONObject: routes)
        return data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    private lazy var relay: [String: Any] = ["kind": "relay", "host": "relay.example.net", "port": 443, "fp": doorFp]

    private func code(_ extra: String) -> String {
        "pointe://pair?v=2&host=studio.example.internal&port=7443&fp=\(fp)&code=ABCD-EFGH&via=host\(extra)"
    }

    func testACodeCarriesTheRelaysRouteWithTheDoorsOwnCertificate() throws {
        let invite = try XCTUnwrap(PairingInvite(link: code("&r=\(r([relay]))")))
        XCTAssertEqual(invite.host, "studio.example.internal", "the direct route first")
        XCTAssertEqual(invite.routes, [Pairing.Route(kind: "relay", host: "relay.example.net", port: 443, fp: doorFp)])
        let pairing = try XCTUnwrap(invite.pairing(from: ["key": key, "mac": "Studio"]))
        XCTAssertEqual(pairing.host, "studio.example.internal")
        XCTAssertEqual(pairing.fingerprint, fp)
        XCTAssertEqual(pairing.allRoutes.map(\.kind), ["host", "relay"])
        XCTAssertNil(pairing.waiting)
    }

    func testOtherDirectRoutesComeInTheirOwnKeyBeforeTheRelays() throws {
        let tailnet: [String: Any] = ["kind": "tailscale", "host": "studio.tail1234.ts.net", "port": 7443, "fp": fp]
        let invite = try XCTUnwrap(PairingInvite(link: code("&d=\(r([tailnet]))&r=\(r([relay]))")))
        XCTAssertEqual(invite.routes.map(\.kind), ["tailscale", "relay"])
        XCTAssertNil(PairingInvite(link: code("&r=\(r([tailnet]))")), "a direct kind in r is not one Pointe writes there")
    }

    func testACodeWithoutRoutesReadsAsBefore() throws {
        let invite = try XCTUnwrap(PairingInvite(link: code("")))
        XCTAssertEqual(invite.routes, [])
        XCTAssertNil(try XCTUnwrap(invite.pairing(from: ["key": key])).routes)
    }

    func testOneBadRouteRefusesTheWholeCode() {
        for bad: [String: Any] in [["kind": "relay", "host": "relay.example.net", "port": 443],  // no certificate
                                   ["kind": "ssh", "host": "192.168.1.2", "port": 7443, "fp": doorFp],
                                   ["kind": "relay", "host": "relay.example.net", "port": 0, "fp": doorFp],
                                   ["kind": "relay", "host": "relay.example.net", "port": 443, "fp": "zz"],
                                   ["kind": "relay", "host": "evil host", "port": 443, "fp": doorFp]] {
            XCTAssertNil(PairingInvite(link: code("&r=\(r([relay, bad]))")), "\(bad)")
        }
        XCTAssertNil(PairingInvite(link: code("&r=" + r(Array(repeating: relay, count: 7)))), "at most six")
        XCTAssertNil(PairingInvite(link: code("&r=%21%21")), "not base64 JSON")
    }

    func testTheRelaysRoutePinsTheDoorAndTheOthersKeepTheMacsOwnCertificate() throws {
        let invite = try XCTUnwrap(PairingInvite(link: code("&r=\(r([relay]))")))
        let home = try XCTUnwrap(invite.pairing(from: ["key": key]))
        let away = home.using(try XCTUnwrap(home.allRoutes.last))
        XCTAssertEqual(away.host, "relay.example.net")
        XCTAssertEqual(away.fingerprint, doorFp, "through the relay the phone pins the door")
        let back = away.using(try XCTUnwrap(away.allRoutes.first { $0.kind == "host" }))
        XCTAssertEqual(back.host, "studio.example.internal")
        XCTAssertEqual(back.fingerprint, fp, "and the Mac's own listener again on the way back")
        XCTAssertEqual(back.key, home.key)
    }

    func testARouteChangeWithTheSamePinLeavesTheOtherRoutesAsTheyWere() {
        let p = Pairing(host: "192.168.1.20", port: 7443, fingerprint: fp, key: key, via: "wifi",
                        routes: [Pairing.Route(kind: "tailscale", host: "studio.tail1234.ts.net", port: 7443)])
        let moved = p.using(Pairing.Route(kind: "tailscale", host: "studio.tail1234.ts.net", port: 7443))
        XCTAssertEqual(moved.routes, [Pairing.Route(kind: "wifi", host: "192.168.1.20", port: 7443)])
    }

    func testARelayRouteLearntFromTheStatusNeedsItsOwnCertificate() {
        let p = Pairing(host: "studio.example.internal", port: 7443, fingerprint: fp, key: key, via: "host")
        let learnt = p.learning([Pairing.Route(kind: "relay", host: "relay.example.net", port: 443, fp: doorFp),
                                 Pairing.Route(kind: "relay", host: "no-pin.example.net", port: 443)])
        XCTAssertEqual(learnt.routes, [Pairing.Route(kind: "relay", host: "relay.example.net", port: 443, fp: doorFp)])
    }

    func testAnAnswerThatWaitsCarriesTheWordsAndTheyAreNeverStored() throws {
        let invite = try XCTUnwrap(PairingInvite(link: code("&r=\(r([relay]))")))
        let p = try XCTUnwrap(invite.pairing(from: ["key": key, "waiting": true, "words": "plum grape beach puffin"]))
        XCTAssertEqual(p.waiting, "plum grape beach puffin")
        let stored = try JSONDecoder().decode(Pairing.self, from: try JSONEncoder().encode(p))
        XCTAssertNil(stored.waiting)
        XCTAssertEqual(stored.routes, p.routes, "the relay's route and its certificate are kept")
        XCTAssertTrue(DoorCopy.paired("Studio", words: "plum grape beach puffin").contains("plum grape beach puffin"))
    }

    func testOnlyNoAnswerMovesToTheNextRouteNeverARefusal() {
        for cause: ConnectionCause in [.nameNotFound, .timedOut, .refused, .offline, .wrongNetwork, .tailnetOff, .other("The network connection was lost.")] {
            XCTAssertTrue(ConnectionProblem(cause: cause, host: "h", port: 1).unanswered, "\(cause)")
        }
        for cause: ConnectionCause in [.certificateChanged, .codeSpent, .tooManyTries, .notPaired, .macTooOld, .other("HTTP 500")] {
            XCTAssertFalse(ConnectionProblem(cause: cause, host: "h", port: 1).unanswered, "\(cause)")
        }
    }

    func testTheMacAsksWithTheWordsTheDeviceShows() throws {
        let json = #"{"kind": "phone", "id": "p1", "name": "Dana's iPhone", "what": "phone", "words": "plum grape beach puffin", "since": 1.0}"#
        let w = try JSONDecoder().decode(API.LinkWaiting.self, from: Data(json.utf8))
        XCTAssertEqual(DoorCopy.asks(w), "A phone named Dana's iPhone asks to join through the relay")
        XCTAssertTrue(DoorCopy.check(w).hasSuffix("plum grape beach puffin."))
    }

    func testAPhoneThatWaitsForAllowIsToldSoWithTheWordsNeverThatItIsNotPaired() {
        let p = ConnectionProblem(cause: .waitingForAllow("plum grape beach puffin"), host: "relay.example.net", port: 443)
        XCTAssertEqual(p.title, "Waiting for Allow")
        XCTAssertTrue(p.detail.contains("plum grape beach puffin"))
        XCTAssertFalse(p.actions.contains(.pairAgain), "pairing again would only wait again")
        XCTAssertFalse(p.unanswered, "the Mac answered: no other route is tried")
        XCTAssertNil(p.state)
        XCTAssertEqual(ConnectCopy.offTitle(reach: .waiting, macOnACall: false), "Waiting for Allow")
        let face = ConnectFace.make(phase: .off, reach: .waiting, host: "relay.example.net", problem: nil, macOnACall: false, trouble: p)
        XCTAssertEqual(face.why, p.detail)
        XCTAssertNotEqual(face.why, ConnectCopy.notPairedHere)
    }

    func testACallWhileWaitingSaysTheWordsAndEveryOtherRefusalIsAsBefore() {
        let said = Call.refusal(code: 4403, http: nil, reason: "plum grape beach puffin", firstDial: true, place: "relay.example.net:443")
        XCTAssertEqual(said, ProblemCopy.waiting("plum grape beach puffin"))
        XCTAssertEqual(Call.refusal(code: 4401, http: nil, reason: "", firstDial: true, place: "x"), ConnectCopy.notPairedHere)
    }

    func testAConnectorThatWaitsIsAskedForAsOneThatCameWithItsFleetsToken() throws {
        let json = #"{"kind": "connector", "id": "i1", "name": "prod/pod-7", "what": "connector", "words": "acorn alder alpha amber", "since": 1.0}"#
        let w = try JSONDecoder().decode(API.LinkWaiting.self, from: Data(json.utf8))
        XCTAssertEqual(DoorCopy.asks(w), "A connector named prod/pod-7 asks to join with its fleet's token")
    }
}
