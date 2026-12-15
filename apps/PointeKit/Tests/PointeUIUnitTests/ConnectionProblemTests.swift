import XCTest
import PointeKit
@testable import PointeUI

/// What the phone says when it can't reach its Mac (docs/phone.md): the route read from the paired address, the cause
/// read from what the phone saw, and one message and fix for each.
final class ConnectionProblemTests: XCTestCase {
    private let mac = "pointe.example.internal"

    func testTheRouteIsReadFromTheAddressAsPointePairWritesIt() {
        let cases: [(String, PhoneRoute)] = [
            ("192.168.1.20", .wifi), ("10.0.0.7", .wifi), ("172.20.1.4", .wifi), ("127.0.0.1", .wifi),
            ("100.101.102.103", .tailscale), ("studio.tail1234.ts.net", .tailscale), ("Studio.Tail1234.TS.net.", .tailscale),
            ("pointe.example.internal", .name), ("mac.corp.example", .name), ("100.example.com", .name),
        ]  // the same table as tests/test_phone_check.py
        for (host, route) in cases { XCTAssertEqual(PhoneRoute(host: host), route, host) }
    }

    // MARK: the system's error → the cause

    func testEachURLErrorIsOneCause() {
        let table: [(URLError.Code, ConnectionCause)] = [
            (.cannotFindHost, .nameNotFound), (.dnsLookupFailed, .nameNotFound),
            (.timedOut, .timedOut), (.networkConnectionLost, .timedOut),
            (.notConnectedToInternet, .offline), (.dataNotAllowed, .offline),
            (.serverCertificateUntrusted, .certificateChanged), (.secureConnectionFailed, .certificateChanged),
            (.serverCertificateHasUnknownRoot, .certificateChanged),
        ]
        for (code, cause) in table {
            XCTAssertEqual(ConnectionCause.of(URLError(code), route: .name), cause, "\(code)")
        }
        let odd = ConnectionCause.of(URLError(.badServerResponse), route: .name)
        guard case .other(let why) = odd else { return XCTFail("\(odd)") }
        XCTAssertFalse(why.isEmpty, "the system's own words are kept")
    }

    /// "Could not connect" (-1004) is a refusal only when the socket says so (ECONNREFUSED): a sleeping Mac on the same
    /// Wi-Fi gives -1004 too, as host down or unreachable.
    func testCannotConnectIsReadFromTheSocketsOwnError() {
        func failed(_ posix: Int32?) -> NSError {
            var info: [String: Any] = [:]
            if let posix { info["_kCFStreamErrorDomainKey"] = 1; info["_kCFStreamErrorCodeKey"] = Int(posix) }
            return NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost, userInfo: info)
        }
        XCTAssertEqual(ConnectionCause.of(failed(ECONNREFUSED), route: .wifi, onMacNetwork: true), .refused)
        XCTAssertEqual(ConnectionCause.of(failed(ECONNREFUSED), route: .tailscale, host: "100.101.102.103", tunnelUp: true), .refused)
        for down in [EHOSTDOWN, EHOSTUNREACH] {
            XCTAssertEqual(ConnectionCause.of(failed(down), route: .wifi, onMacNetwork: true), .timedOut, "on its Wi-Fi: asleep")
        }
        let under = NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost,
                            userInfo: [NSUnderlyingErrorKey: NSError(domain: NSPOSIXErrorDomain, code: Int(ECONNREFUSED))])
        XCTAssertEqual(ConnectionCause.of(under, route: .name), .refused, "the POSIX error under it counts too")
        guard case .other = ConnectionCause.of(failed(nil), route: .wifi, onMacNetwork: true) else {
            return XCTFail("no socket error: no verdict")
        }
    }

    func testAnNSErrorInTheURLDomainIsReadTheSameWay() {
        let ns = NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotFindHost)
        XCTAssertEqual(ConnectionCause.of(ns, route: .name), .nameNotFound)
    }

    /// The pinned delegate cancels a certificate it was not paired with: the system calls that "cancelled".
    func testACertificateThePinRefusedIsAChangedCertificateWhateverTheErrorSays() {
        XCTAssertEqual(ConnectionCause.of(URLError(.cancelled), pinRefused: true, route: .tailscale), .certificateChanged)
        XCTAssertEqual(ConnectionCause.of(URLError(.timedOut), pinRefused: true, route: .wifi, onMacNetwork: false), .certificateChanged)
    }

    func testOnAWiFiRouteOffTheMacsNetworkTheCauseIsTheNetwork() {
        for code in [URLError.Code.timedOut, .cannotConnectToHost, .networkConnectionLost] {
            XCTAssertEqual(ConnectionCause.of(URLError(code), route: .wifi, onMacNetwork: false), .wrongNetwork, "\(code)")
            XCTAssertNotEqual(ConnectionCause.of(URLError(code), route: .wifi, onMacNetwork: true), .wrongNetwork, "\(code)")
            XCTAssertNotEqual(ConnectionCause.of(URLError(code), route: .name, onMacNetwork: false), .wrongNetwork, "only Wi-Fi")
        }
        XCTAssertEqual(ConnectionCause.of(URLError(.notConnectedToInternet), route: .wifi, onMacNetwork: false), .offline,
                       "no network at all is said as that")
        XCTAssertEqual(ConnectionCause.of(URLError(.notConnectedToInternet), route: .wifi, onMacNetwork: true), .localNetworkOff,
                       "on the Mac's own Wi-Fi, 'not connected' is iOS refusing Local Network access")
        XCTAssertEqual(ConnectionCause.of(URLError(.notConnectedToInternet), route: .tailscale, onMacNetwork: true), .offline)
    }

    func testTheHTTPAnswerThatRefusesIsOneCause() {
        XCTAssertEqual(ConnectionCause.of(status: 401, pairing: false), .notPaired)
        XCTAssertEqual(ConnectionCause.of(status: 403, pairing: false), .notPaired)
        XCTAssertEqual(ConnectionCause.of(status: 403, pairing: true), .codeSpent)
        XCTAssertEqual(ConnectionCause.of(status: 404, pairing: true), .macTooOld, "a Mac whose Pointe has no pairing route")
        XCTAssertNil(ConnectionCause.of(status: 404, pairing: false), "a missing route is that route's own problem")
        XCTAssertEqual(ConnectionCause.of(status: 429, pairing: true), .tooManyTries)
        XCTAssertNil(ConnectionCause.of(status: 200, pairing: false))
        XCTAssertNil(ConnectionCause.of(status: 500, pairing: false))
    }

    func testEitherSideTooOldIsSaidAndAMacFromBeforeTheCheckIsNot() {
        XCTAssertNil(ConnectionCause.of(macProtocol: nil, oldestApp: nil))
        XCTAssertNil(ConnectionCause.of(macProtocol: PhoneProtocol.app, oldestApp: 1))
        XCTAssertEqual(ConnectionCause.of(macProtocol: PhoneProtocol.oldestMac - 1, oldestApp: nil), .macTooOld)
        XCTAssertEqual(ConnectionCause.of(macProtocol: 4, oldestApp: nil), .macTooOld,
                       "the call is live on the Mac's answer to the hello, which protocol 5 brought: a 4 never answers")
        XCTAssertEqual(ConnectionCause.of(macProtocol: PhoneProtocol.app + 1, oldestApp: PhoneProtocol.app + 1), .appTooOld)
    }

    func testTheIPv4NetworksOfThisPhoneDecideWhetherTheMacsAddressIsOnThem() {
        let home = LocalNetwork.Interface(address: IPv4("192.168.1.31")!, netmask: IPv4("255.255.255.0")!)
        XCTAssertEqual(LocalNetwork.contains("192.168.1.20", in: [home]), true)
        XCTAssertEqual(LocalNetwork.contains("192.168.7.20", in: [home]), false)
        XCTAssertEqual(LocalNetwork.contains("192.168.1.20", in: []), false, "no Wi-Fi: not on the Mac's")
        XCTAssertEqual(LocalNetwork.contains("127.0.0.1", in: []), true, "this device")
        XCTAssertNil(LocalNetwork.contains(mac, in: [home]), "a name is not an address on a network")
        XCTAssertNil(IPv4("192.168.1"))
        XCTAssertNil(IPv4("192.168.1.256"))
        XCTAssertNil(IPv4("1.2.3.4.5"))
    }

    // MARK: the cause → the words

    func testEachCauseHasItsOwnTitleAndOneFix() {
        let causes: [ConnectionCause] = [.nameNotFound, .timedOut, .refused, .offline, .wrongNetwork, .localNetworkOff, .certificateChanged,
                                         .notPaired, .macTooOld, .appTooOld, .codeSpent, .tooManyTries, .tailnetOff, .other("x")]
        let titles = causes.map { ConnectionProblem(cause: $0, host: mac, port: 7443).title }
        XCTAssertEqual(Set(titles).count, causes.count, "one title each: \(titles)")
        for cause in causes {
            let p = ConnectionProblem(cause: cause, host: mac, port: 7443)
            XCTAssertFalse(p.detail.isEmpty || p.fix.isEmpty, "\(cause)")
            XCTAssertTrue(p.tried.hasPrefix("Tried pointe.example.internal:7443 · "), p.tried)
            XCTAssertTrue(p.actions.contains(.pairAgain) && p.actions.contains(.howToFix), "\(cause): a way forward and help")
        }
    }

    /// The owner's morning: the Twingate connector (Docker on Colima) had stopped, and the name did not resolve.
    func testANameThatDoesNotResolveSaysSoAndNamesTheConnector() {
        let p = ConnectionProblem(cause: .nameNotFound, host: mac, port: 7443)
        XCTAssertEqual(p.title, "Can't find your Mac")
        XCTAssertEqual(p.detail, "This phone can't look up pointe.example.internal.")
        XCTAssertEqual(p.tried, "Tried pointe.example.internal:7443 · a name you route yourself (Twingate, a VPN or a tunnel)")
        XCTAssertEqual(p.fix, "Is your VPN app on, on both devices? Is the connector on the Mac running?")
        XCTAssertEqual(p.route.more, "With Docker or Colima the connector stops after a restart: run `colima start`.",
                       "How to fix adds the Colima line; the card, read by everyone on this route, does not")
        XCTAssertEqual(p.actions, [.tryAgain, .pairAgain, .howToFix])
        XCTAssertEqual(p.route.help.host, "github.com")
    }

    func testEachRouteGivesItsOwnHint() {
        XCTAssertEqual(ConnectionProblem(cause: .timedOut, host: "studio.tail1234.ts.net", port: 7443).fix,
                       "Wake your Mac (open the lid, or press a key), then try again. Still nothing? Is Tailscale connected on both?")
        let wifi = ConnectionProblem(cause: .wrongNetwork, host: "192.168.1.20", port: 7443)
        XCTAssertEqual(wifi.title, "Not on your Mac's Wi-Fi")
        XCTAssertEqual(wifi.detail, "Your Mac is at 192.168.1.20 on its Wi-Fi, and this phone is not on that network.")
        XCTAssertEqual(wifi.fix, "Both must be on the same Wi-Fi. Away from that Wi-Fi, use Tailscale on both.")
        XCTAssertFalse(wifi.fix.contains("pointe pair"), "a phone has no terminal")
    }

    // MARK: the link's state, the first word on every surface (LinkCopy, phone_check.py STATES)

    /// L6's acceptance: a phone on cellular with no VPN, paired over Wi-Fi, gets one screen that says why and what to do.
    func testAPhoneOnCellularPairedOverWiFiIsTheWrongNetworkWithTheWayToReachItFromAnywhere() {
        let cause = ConnectionCause.of(URLError(.timedOut), route: .wifi, onMacNetwork: false)
        let p = ConnectionProblem(cause: cause, host: "192.168.1.20", port: 7443)
        XCTAssertEqual(p.state, .wrongNetwork)
        XCTAssertEqual(p.state?.label, "Wrong network")
        XCTAssertTrue(p.fix.contains("same Wi-Fi") && p.fix.contains("Tailscale") && !p.fix.contains("no relay"), p.fix)
        XCTAssertEqual(p.actions.first, .tryAgain)
    }

    func testEachCauseIsOneLinkState() {
        let table: [(ConnectionCause, LinkState?)] = [
            (.nameNotFound, .wrongNetwork), (.offline, .wrongNetwork), (.wrongNetwork, .wrongNetwork), (.tailnetOff, .wrongNetwork),
            (.timedOut, .asleep), (.other("x"), nil), (.refused, .stopped),
            (.certificateChanged, .needsPairing), (.notPaired, .needsPairing), (.codeSpent, .needsPairing), (.tooManyTries, .needsPairing),
            (.macTooOld, .needsUpdate), (.appTooOld, .needsUpdate), (.localNetworkOff, nil),
        ]
        for (cause, state) in table { XCTAssertEqual(ConnectionProblem(cause: cause, host: mac, port: 7443).state, state, "\(cause)") }
        XCTAssertEqual([LinkState.connected, .asleep, .wrongNetwork, .needsPairing].map(\.label),
                       ["Connected", "Mac asleep", "Wrong network", "Needs pairing"])
    }

    /// Tailscale off on the phone: no tunnel holds an address in 100.64.0.0/10, so the Mac's Tailscale route can't answer.
    func testATailscaleRouteWithNoTunnelOnThisPhoneSaysTailscaleIsOff() {
        for code in [URLError.Code.timedOut, .cannotFindHost, .cannotConnectToHost] {
            XCTAssertEqual(ConnectionCause.of(URLError(code), route: .tailscale, tunnelUp: false), .tailnetOff, "\(code)")
            XCTAssertNotEqual(ConnectionCause.of(URLError(code), route: .tailscale, tunnelUp: true), .tailnetOff, "\(code)")
            XCTAssertNotEqual(ConnectionCause.of(URLError(code), route: .tailscale), .tailnetOff, "not known: no verdict")
        }
        XCTAssertEqual(ConnectionCause.of(URLError(.notConnectedToInternet), route: .tailscale, tunnelUp: false), .offline)
        let p = ConnectionProblem(cause: .tailnetOff, host: "studio.tail1234.ts.net", port: 7443)
        XCTAssertEqual(p.title, "Tailscale is off on this phone")
        XCTAssertTrue(p.fix.contains("Tailscale app"), p.fix)
    }

    /// A tunnel in 100.64.0.0/10 may be Twingate's, not Tailscale's. A Tailscale name that resolved proves Tailscale is
    /// on (only its resolver answers .ts.net names), so a timeout there is the Mac; to a bare address it proves nothing.
    func testATimeoutIsTheMacAsleepOnlyWhereThePathIsKnownToWork() {
        XCTAssertEqual(ConnectionCause.of(URLError(.timedOut), route: .tailscale, host: "studio.tail1234.ts.net", tunnelUp: true), .timedOut)
        guard case .other = ConnectionCause.of(URLError(.timedOut), route: .tailscale, host: "100.101.102.103", tunnelUp: true) else {
            return XCTFail("a VPN is up, maybe not Tailscale: no verdict")
        }
        XCTAssertEqual(ConnectionCause.of(URLError(.timedOut), route: .wifi, onMacNetwork: true), .timedOut)
    }

    func testATunnelIsCountedOnlyWithAnAddressInTheSharedBlock() {
        let cgnatCellular = LocalNetwork.Named(name: "pdp_ip0", address: IPv4("100.70.1.2")!)
        let tailscale = LocalNetwork.Named(name: "utun4", address: IPv4("100.101.102.103")!)
        let otherVPN = LocalNetwork.Named(name: "utun2", address: IPv4("10.8.0.2")!)
        XCTAssertTrue(LocalNetwork.tunnelUp([otherVPN, tailscale]))
        XCTAssertFalse(LocalNetwork.tunnelUp([cgnatCellular, otherVPN]), "a carrier's CGNAT address is not a tunnel")
        XCTAssertFalse(LocalNetwork.tunnelUp([]))
    }

    /// Off the Mac's Wi-Fi, the Wi-Fi route says nothing about the Mac. A pairing that also has a Tailscale route is
    /// judged by it: Tailscale off on the phone, or the Mac not answering on it.
    func testOffTheWiFiAPairingsTailscaleRouteNamesTheCause() {
        let pairing = Pairing(host: "192.168.1.20", port: 7443, fingerprint: String(repeating: "ab", count: 32), key: "k",
                              via: "wifi", routes: [.init(kind: "tailscale", host: "studio.tail1234.ts.net", port: 7443)])
        let away = [LocalNetwork.Interface(address: IPv4("10.20.30.40")!, netmask: IPv4("255.255.255.0")!)]
        let off = ConnectionProblem.diagnose(URLError(.timedOut), pinRefused: false, pairing: pairing, interfaces: away, tunnelUp: false)
        XCTAssertEqual(off.cause, .tailnetOff)
        XCTAssertEqual(off.host, "studio.tail1234.ts.net", "the screen names the route that would have reached it")
        let on = ConnectionProblem.diagnose(URLError(.timedOut), pinRefused: false, pairing: pairing, interfaces: away, tunnelUp: true)
        XCTAssertEqual(on.cause, .other(URLError(.timedOut).localizedDescription),
                       "off the Wi-Fi, with a tunnel up, the Tailscale route may be the one that failed: no state")
        XCTAssertNil(on.state, "never Wrong network while the machines list may say Mac asleep")
        XCTAssertEqual(on.host, "studio.tail1234.ts.net")
        let viaTailscale = ConnectionProblem(cause: .timedOut, host: "studio.tail1234.ts.net", port: 7443)
        let wifiOff = ConnectionProblem(cause: .wrongNetwork, host: "192.168.1.20", port: 7443)
        XCTAssertEqual(ConnectionProblem.choose(wifiOff, tailscale: viaTailscale), viaTailscale, "the machines list tried it")
        let home = ConnectionProblem(cause: .refused, host: "192.168.1.20", port: 7443)
        XCTAssertEqual(ConnectionProblem.choose(home, tailscale: viaTailscale), home, "on its Wi-Fi the Wi-Fi's own cause stands")
        let alone = Pairing(host: "192.168.1.20", port: 7443, fingerprint: pairing.fingerprint, key: "k", via: "wifi")
        XCTAssertEqual(ConnectionProblem.diagnose(URLError(.timedOut), pinRefused: false, pairing: alone, interfaces: away,
                                                  tunnelUp: false).cause, .wrongNetwork)
    }

    /// What a failed request logs for the device check: its codes only, never a host or a text.
    func testAFailureTraceHoldsCodesOnly() {
        let inner = NSError(domain: NSPOSIXErrorDomain, code: 61)
        let error = NSError(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost, userInfo: [
            NSUnderlyingErrorKey: inner, "_kCFStreamErrorDomainKey": 1, "_kCFStreamErrorCodeKey": 61,
            NSURLErrorFailingURLStringErrorKey: "https://192.168.1.20:7443/voice/status", NSLocalizedDescriptionKey: "secret words"])
        XCTAssertEqual(ConnectionCause.trace(error), "NSURLErrorDomain -1004 stream 1/61 under NSPOSIXErrorDomain 61 posix 61")
    }

    func testARefusalOrANewCertificateLeadsWithPairAgain() {
        for cause in [ConnectionCause.certificateChanged, .notPaired, .codeSpent] {
            let p = ConnectionProblem(cause: cause, host: mac, port: 7443)
            XCTAssertEqual(p.actions.first, .pairAgain, "\(cause)")
            XCTAssertFalse(p.actions.contains(.tryAgain), "trying again cannot help: \(cause)")
            XCTAssertTrue(p.fix.hasPrefix("Pair again"), p.fix)
        }
        XCTAssertEqual(ConnectionProblem(cause: .macTooOld, host: mac, port: 7443).fix,
                       "Update Pointe on the Mac: pointe update in a terminal (it says how for the Claude Code plugin). Then try again.")
        XCTAssertEqual(ConnectionProblem(cause: .appTooOld, host: mac, port: 7443).fix, "Update Pointe from the App Store, or TestFlight if you test it there.")
        XCTAssertEqual(ConnectionProblem(cause: .refused, host: mac, port: 7443).detail,
                       "pointe.example.internal answered, but nothing listens on port 7443.")
    }
}

/// The pin is the identity: once the certificate is the paired one, the name the phone dialled does not have to be in it
/// (a route added beside the one paired, under the same certificate, still connects).
final class PinnedTrustTests: XCTestCase {
    /// A synthetic self-signed certificate naming only 192.168.1.20 (no key anywhere; made for this test).
    private let der = Data(base64Encoded: "MIIBaDCCAQ6gAwIBAgIULBT+r+GTy9KhIOpw7oo/foL/Ok4wCgYIKoZIzj0EAwIwFzEVMBMGA1UEAwwMMTkyLjE2OC4xLjIwMCAXDTI2MDEwMTAwMDAwMFoYDzIxMjUwMTAxMDAwMDAwWjAXMRUwEwYDVQQDDAwxOTIuMTY4LjEuMjAwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAAS0KUnrfrrAj6zdfld1Jyn0avXA9gasw3nWUj//HO6AjK0Zn77ll5XokQ292qa/iVuQDeI5f6Xl/4i0hI5D5/reozYwNDAPBgNVHREECDAGhwTAqAEUMAwGA1UdEwEB/wQCMAAwEwYDVR0lBAwwCgYIKwYBBQUHAwEwCgYIKoZIzj0EAwIDSAAwRQIgOdZkzvdbUZqiqCnWiDv38FqmwvQZ7R8EAG0CtT4ZUqsCIQDa2l/0NaqLtIbMi+5iGUV+kg1QoPxkGZEhB2jHkhwFMA==")!

    private func trust(dialled host: String) -> (SecTrust, SecCertificate) {
        let leaf = SecCertificateCreateWithData(nil, der as CFData)!
        var trust: SecTrust?
        XCTAssertEqual(SecTrustCreateWithCertificates(leaf, SecPolicyCreateSSL(true, host as CFString), &trust), errSecSuccess)
        return (trust!, leaf)
    }

    func testThePinnedCertificateIsTrustedOnARouteItDoesNotName() {
        let (t, leaf) = trust(dialled: "studio.tail1234.ts.net")
        XCTAssertTrue(PinnedDelegate.trusts(t, pinned: leaf))
        let (home, homeLeaf) = trust(dialled: "192.168.1.20")
        XCTAssertTrue(PinnedDelegate.trusts(home, pinned: homeLeaf))
    }
}

/// Trading a one-time code with a Mac that is not there fails with the cause, not a guess.
final class RedeemProblemTests: XCTestCase {
    func testACodeForAPortNobodyListensOnIsRefusedWithWhereItLooked() async {
        let invite = PairingInvite(host: "127.0.0.1", port: 1, fingerprint: String(repeating: "ab", count: 32), code: "AB12-CD34")
        do {
            _ = try await invite.redeem(device: "Test iPhone", id: "t")
            XCTFail("nothing listens on port 1")
        } catch let problem as ConnectionProblem {
            XCTAssertEqual(problem.cause, .refused)
            XCTAssertEqual(problem.place, "127.0.0.1:1")
        } catch {
            XCTFail("a ConnectionProblem, not \(error)")
        }
    }
}

final class PairCopyTests: XCTestCase {
    /// A first-time user learns how the phone reaches the Mac before scanning: Wi-Fi, then Tailscale.
    func testThePairingScreenLeadsWithWiFiAndTailscale() {
        let wifi = PairCopy.lead.range(of: "same Wi-Fi"), tailscale = PairCopy.lead.range(of: "Tailscale")
        XCTAssertNotNil(wifi); XCTAssertNotNil(tailscale)
        XCTAssertLessThan(wifi!.lowerBound, tailscale!.lowerBound)
        XCTAssertTrue(PairCopy.lead.hasPrefix("Your phone reaches your Mac"))
    }
}

final class ProblemCardTests: XCTestCase {
    /// The command in a fix shows as code: the two backticks were drawn as marks around "colima start".
    func testACommandInAFixIsDrawnAsCodeWithoutItsBackticks() {
        let line = ProblemCard.rich(RouteCopy.nameMore)
        XCTAssertEqual(String(line.characters), "With Docker or Colima the connector stops after a restart: run colima start.")
        XCTAssertTrue(line.runs.contains { $0.inlinePresentationIntent?.contains(.code) == true })
    }
}

/// A Linux hub is a computer, not a Mac: the connection lines name the hub by what its status says it runs on, as the
/// page does (ui.html onHub). Before any status, and on a Mac, the words are the Mac's, unchanged.
final class HubKindTests: XCTestCase {
    private let causes: [ConnectionCause] = [
        .nameNotFound, .timedOut, .refused, .offline, .wrongNetwork, .localNetworkOff, .tailnetOff, .certificateChanged,
        .notPaired, .macTooOld, .appTooOld, .codeSpent, .tooManyTries, .waitingForAllow("blue otter"), .other("The request timed out."),
    ]
    private let hosts = ["192.168.1.20", "studio.tail1234.ts.net", "pointe.example.internal"]

    private func status(_ machines: String) throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": [], "machines": \#(machines)}"#.utf8))
    }

    func testTheHubIsTheMachineHereAndWithNoStatusItIsAMac() throws {
        XCTAssertEqual(HubKind(nil), .mac)
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "box", "here": true, "os": "linux"}]"#)), .computer)
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "studio", "here": true, "os": "macos"}]"#)), .mac)
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "studio", "here": true, "os": "macos"}, {"id": "n1", "name": "box", "here": false, "os": "linux"}]"#)),
                       .mac, "a Linux node is not the hub")
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "box", "here": true}]"#)), .mac, "a hub that names no OS")
        XCTAssertEqual(HubKind(try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": []}"#.utf8))), .mac)
    }

    /// Before the first status (a cold launch, a machine that is not answering) the hub is what its pairing kept from
    /// an earlier status; a pairing saved before that keeps the Mac's words. A status that names the OS wins.
    func testBeforeAnyStatusTheHubIsWhatThePairingKept() throws {
        let key = String(repeating: "k", count: 43), fp = String(repeating: "a", count: 64)
        var linux = Pairing(host: "box.example.internal", port: 7443, fingerprint: fp, key: key)
        linux.os = "linux"
        let older = Pairing(host: "studio.example.internal", port: 7443, fingerprint: fp, key: key)
        XCTAssertEqual(HubKind(nil, paired: linux), .computer)
        XCTAssertEqual(HubKind(nil, paired: older), .mac)
        XCTAssertEqual(HubKind(os: "linux"), .computer)
        XCTAssertEqual(HubKind(os: "macos"), .mac)
        XCTAssertEqual(HubKind(os: nil), .mac)
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "studio", "here": true, "os": "macos"}]"#), paired: linux), .mac)
        XCTAssertEqual(HubKind(try status(#"[{"id": "hub", "name": "box", "here": true}]"#), paired: linux), .computer,
                       "a status that names no OS leaves the kept one")
        let down = ConnectionProblem(cause: .timedOut, host: "box.example.internal", port: 7443).on(HubKind(nil, paired: linux))
        XCTAssertEqual(MachineCopy.state(.down(down, since: Date())).hasSuffix(": Computer asleep"), true)
        XCTAssertEqual(MachineCopy.state(.down(ConnectionProblem(cause: .timedOut, host: "h", port: 1), since: Date())).hasSuffix(": Mac asleep"), true)
    }

    /// The meeting's line while the hub does not answer, and a notification's answer that did not get through.
    func testTheMeetingAndAlertLinesNameTheHub() {
        XCTAssertEqual(MeetingCopy.unreachable, "Mac not reachable. The meeting goes on there; the notes catch up when it answers.")
        XCTAssertEqual(HubKind.computer.says(MeetingCopy.unreachable),
                       "Computer not reachable. The meeting goes on there; the notes catch up when it answers.")
        XCTAssertEqual(AlertAnswer.outcome(URLError(.cannotConnectToHost)).line, "Mac not reachable. It is still waiting on the Mac and in the app.")
        XCTAssertEqual(AlertAnswer.outcome(URLError(.cannotConnectToHost), hub: .computer).line,
                       "Computer not reachable. It is still waiting on the computer and in the app.")
        XCTAssertEqual(AlertAnswer.outcome(API.Failure.status(409, "that request is no longer pending"), hub: .computer), .refused(AlertCopy.alreadyAnswered))
    }

    func testOnAMacEveryLineIsTheOneItWasByteForByte() {
        let hint = "Is your VPN app on, on both devices? Is the connector on the Mac running?"
        let pairAgain = "Pair again: on the Mac, Settings → Phone → Connect your phone, then scan the new code."
        let table: [(ConnectionCause, String, String, String)] = [
            (.nameNotFound, "Can't find your Mac", "This phone can't look up pointe.example.internal.", hint),
            (.timedOut, "Your Mac did not answer", "Nothing answered at pointe.example.internal:7443.",
             "Wake your Mac (open the lid, or press a key), then try again. Still nothing? \(hint)"),
            (.refused, "Pointe is not answering", "pointe.example.internal answered, but nothing listens on port 7443.",
             "On the Mac, open the Pointe app and press Start Pointe, or run pointe open in a terminal. Then try again."),
            (.offline, "This phone is offline", "This phone has no network connection.", "Turn off Airplane Mode or join a network, then try again."),
            (.wrongNetwork, "Not on your Mac's Wi-Fi", "Your Mac is at pointe.example.internal on its Wi-Fi, and this phone is not on that network.", hint),
            (.localNetworkOff, "Pointe can't use your local network", "This phone is on your Mac's Wi-Fi, but iOS keeps Pointe off the local network.",
             "On this iPhone: Settings → Privacy & Security → Local Network, turn Pointe on, then try again."),
            (.tailnetOff, "Tailscale is off on this phone", "Your Mac is on Tailscale, and this phone's Tailscale is not connected.",
             "Open the Tailscale app on this phone and connect, then try again."),
            (.certificateChanged, "Your Mac's certificate changed", "pointe.example.internal answered with a certificate this phone was not paired with.", pairAgain),
            (.notPaired, "Not paired", "This phone is no longer paired with your Mac.", pairAgain),
            (.macTooOld, "Pointe on your Mac is too old", "Pointe on your Mac is older than this app.",
             "Update Pointe on the Mac: pointe update in a terminal (it says how for the Claude Code plugin). Then try again."),
            (.appTooOld, "This app is too old", "This app is older than Pointe on your Mac.", "Update Pointe from the App Store, or TestFlight if you test it there."),
            (.codeSpent, "The code was used", "This code has expired or was already used.", pairAgain),
            (.tooManyTries, "Too many tries", "Your Mac refused this phone after too many wrong codes.", "Wait a minute, then scan the code again."),
            (.waitingForAllow("blue otter"), "Waiting for Allow",
             "Your Mac has not allowed \(Surface.thisDevice) yet. Allow it there if it shows the words blue otter.",
             "On your Mac: Allow on the page or in the Mac app, or run pointe link allow."),
            (.other("The request timed out."), "Your Mac is not answering", "Nothing got through to pointe.example.internal:7443: The request timed out.", hint),
        ]
        for paired in [nil, Pairing(host: "pointe.example.internal", port: 7443, fingerprint: String(repeating: "a", count: 64),
                                    key: String(repeating: "k", count: 43))] {
            let hub = HubKind(nil, paired: paired)
            for (cause, title, detail, fix) in table {
                let p = ConnectionProblem(cause: cause, host: "pointe.example.internal", port: 7443, hub: hub)
                XCTAssertEqual([p.title, p.detail, p.fix], [title, detail, fix], "\(cause)")
            }
        }
        XCTAssertEqual(Set(table.map { "\($0.0)".prefix(while: { $0 != "(" }) }).count, causes.count, "every cause has its row")
        let asleep = ConnectionProblem(cause: .timedOut, host: "192.168.1.20", port: 7443)
        XCTAssertEqual(asleep.stateLine, "Mac asleep")
        XCTAssertEqual(asleep.title, "Your Mac did not answer")
        XCTAssertEqual(asleep.fix, "Wake your Mac (open the lid, or press a key), then try again. Still nothing? "
                       + "Both must be on the same Wi-Fi. Away from that Wi-Fi, use Tailscale on both.")
        XCTAssertEqual(ConnectionProblem(cause: .refused, host: "h", port: 1).fix,
                       "On the Mac, open the Pointe app and press Start Pointe, or run pointe open in a terminal. Then try again.")
        XCTAssertEqual(ConnectionProblem(cause: .waitingForAllow("w"), host: "h", port: 1).fix,
                       "On your Mac: Allow on the page or in the Mac app, or run pointe link allow.")
        XCTAssertEqual(HubKind.mac.says(ConnectCopy.unreachableTitle), "Mac not reachable")
        XCTAssertEqual(ConnectCopy.unreachable("192.168.1.20:7443"), HubKind.mac.says(ConnectCopy.unreachable("192.168.1.20:7443")))
    }

    func testOnLinuxNoConnectionLineNamesAMacOrThePointeApp() {
        for host in hosts {
            for cause in causes {
                let p = ConnectionProblem(cause: cause, host: host, port: 7443, hub: .computer)
                for line in [p.title, p.detail, p.fix, p.hint, p.stateLine ?? ""] {
                    XCTAssertFalse(line.replacingOccurrences(of: Surface.thisDevice, with: "").contains("Mac"), "\(cause): \(line)")
                    XCTAssertFalse(line.contains("Pointe app"), "\(cause): \(line)")
                }
            }
        }
        for line in [ConnectCopy.unreachable("h"), ConnectCopy.unreachableTitle, ProblemCopy.pairAgainHow, LinkCopy.asleep] {
            XCTAssertFalse(HubKind.computer.says(line).contains("Mac"), line)
        }
    }

    func testOnLinuxTheLinesSayComputerAsThePageDoes() {
        let asleep = ConnectionProblem(cause: .timedOut, host: "192.168.1.20", port: 7443, hub: .computer)
        XCTAssertEqual(asleep.stateLine, "Computer asleep")
        XCTAssertEqual(asleep.title, "Your computer did not answer")
        XCTAssertEqual(asleep.fix, "Wake your computer (open the lid, or press a key), then try again. Still nothing? "
                       + "Both must be on the same Wi-Fi. Away from that Wi-Fi, use Tailscale on both.")
        func line(_ cause: ConnectionCause, _ host: String = "pointe.example.internal") -> ConnectionProblem {
            ConnectionProblem(cause: cause, host: host, port: 7443, hub: .computer)
        }
        XCTAssertEqual(line(.nameNotFound).title, "Can't find your computer")
        XCTAssertEqual(line(.nameNotFound).fix, RouteCopy.linuxNameHint)
        XCTAssertEqual(line(.wrongNetwork, "192.168.1.20").title, "Not on your computer's Wi-Fi")
        XCTAssertEqual(line(.wrongNetwork, "192.168.1.20").detail, "Your computer is at 192.168.1.20 on its Wi-Fi, and this phone is not on that network.")
        XCTAssertEqual(line(.certificateChanged).title, "Your computer's certificate changed")
        XCTAssertEqual(line(.certificateChanged).fix, "Pair again: on the computer, Settings → Phone → Connect your phone, then scan the new code.")
        XCTAssertEqual(line(.notPaired).detail, "This phone is no longer paired with your computer.")
        XCTAssertEqual(line(.macTooOld).title, "Pointe on your computer is too old")
        XCTAssertEqual(line(.other("x")).title, "Your computer is not answering")
        // there is no Pointe app on Linux: Pointe starts with pointe open (the page's ", or pointe open.")
        XCTAssertEqual(line(.refused).fix, "On the computer, run pointe open in a terminal. Then try again.")
        XCTAssertEqual(line(.waitingForAllow("w")).fix, "On your computer: Allow on the page, or run pointe link allow.")
        XCTAssertEqual(line(.offline).detail, "This phone has no network connection.", "the device keeps its own name")
        // the page's own Linux title, and its unreachable line's words where the sentence is the same
        XCTAssertEqual(HubKind.computer.says(ConnectCopy.unreachableTitle), "Computer not reachable")
        let away = HubKind.computer.says(ConnectCopy.unreachable("192.168.1.20:7443"))
        XCTAssertTrue(away.hasPrefix("Can't reach your computer at 192.168.1.20:7443."), away)
        XCTAssertTrue(away.contains("Is the computer awake?") && away.hasSuffix("on the computer, Settings → Phone → Connect your phone."), away)
        XCTAssertEqual(HubKind.computer.says("Pointe on this Mac is not running. Start it again: /pointe:voice in a Claude Code session, or open the Pointe app."),
                       "Pointe on this Mac is not running. Start it again: /pointe:voice in a Claude Code session, or pointe open.",
                       "this Mac is the device itself in the apps: only the page, served by the hub, makes it the computer")
    }

    /// How to fix on a Linux hub says what `pointe doctor` says there: the Linux connector's hint, and no Colima line,
    /// which is a Mac's. On a Mac both are as before.
    func testOnLinuxANameRoutesHintIsTheLinuxConnectorsAndColimaIsNotSaid() {
        XCTAssertEqual(RouteCopy.linuxNameHint, "Is your VPN app on, on both devices? Is the connector on the computer running? "
                       + "`docker ps` lists it; if not, run `docker start <its name>`, or `sudo systemctl start twingate-connector` "
                       + "with Twingate's Linux package.")
        let linux = ConnectionProblem(cause: .nameNotFound, host: "pointe.example.internal", port: 7443, hub: .computer)
        XCTAssertEqual(linux.hint, RouteCopy.linuxNameHint)
        XCTAssertEqual(linux.fix, RouteCopy.linuxNameHint)
        XCTAssertNil(linux.more)
        let asleep = ConnectionProblem(cause: .timedOut, host: "pointe.example.internal", port: 7443, hub: .computer)
        XCTAssertEqual(asleep.fix, "Wake your computer (open the lid, or press a key), then try again. Still nothing? \(RouteCopy.linuxNameHint)")
        let mac = ConnectionProblem(cause: .nameNotFound, host: "pointe.example.internal", port: 7443)
        XCTAssertEqual(mac.hint, RouteCopy.nameHint)
        XCTAssertEqual(mac.fix, RouteCopy.nameHint)
        XCTAssertEqual(mac.more, RouteCopy.nameMore)
        for host in hosts {
            for cause in causes {
                let p = ConnectionProblem(cause: cause, host: host, port: 7443, hub: .computer)
                XCTAssertNil(p.more, "\(cause)")
                XCTAssertFalse((p.fix + p.hint).lowercased().contains("colima"), "\(cause)")
                XCTAssertEqual(ConnectionProblem(cause: cause, host: host, port: 7443).more, PhoneRoute(host: host).more, "\(cause)")
            }
        }
    }

    /// The call screen's lines: its title, the reason under Connect and the line under the title say computer too.
    func testTheCallScreensLinkLinesSayComputerOnLinux() {
        XCTAssertEqual(ConnectCopy.offTitle(reach: .unreachable, macOnACall: false, hub: .computer),
                       Surface.isMac ? MacCopy.notAnswering : "Computer not reachable")
        XCTAssertEqual(ConnectCopy.offTitle(reach: .unreachable, macOnACall: false), Surface.isMac ? MacCopy.notAnswering : "Mac not reachable")
        let away = ConnectFace.make(phase: .off, reach: .unreachable, host: "192.168.1.20:7443", problem: nil, macOnACall: false, hub: .computer)
        XCTAssertEqual(away.why, Surface.isMac ? MacCopy.daemonDown : HubKind.computer.says(ConnectCopy.unreachable("192.168.1.20:7443")))
        let trouble = ConnectionProblem(cause: .timedOut, host: "192.168.1.20", port: 7443)
        let face = ConnectFace.make(phase: .off, reach: .unreachable, host: "192.168.1.20:7443", problem: nil, macOnACall: false,
                                    trouble: trouble, hub: .computer)
        XCTAssertEqual(face.trouble?.hub, .computer, "the problem card names the hub as the face does")
        XCTAssertEqual(face.why, "Nothing answered at 192.168.1.20:7443.")
        XCTAssertEqual(ConnectCopy.linkLine(reach: .waiting, hub: .computer), "On your computer: Allow on the page, or run pointe link allow.")
        XCTAssertEqual(ConnectCopy.linkLine(reach: .waiting, hub: .mac), ProblemCopy.allowOnTheMac)
        XCTAssertEqual(ConnectCopy.linkLine(reach: .rejected, hub: .computer), Surface.isMac ? MacCopy.keyRefused
                       : "Pair again: on the computer, Settings → Phone → Connect your phone, then scan the new code.")
        XCTAssertEqual(ConnectCopy.linkLine(reach: .unreadable, hub: .computer), Surface.isMac ? ConnectCopy.unreadable
                       : "Pointe on your computer sent a status this app can't read. Update the app, or Pointe on the computer.")
        XCTAssertNil(ConnectCopy.linkLine(reach: .ok, hub: .computer))
    }
}
