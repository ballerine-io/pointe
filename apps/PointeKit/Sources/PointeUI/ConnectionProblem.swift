import Foundation
import PointeKit
#if canImport(Darwin)
import Darwin
#endif

/// How the phone reaches its Mac, read from the paired address the way `pointe pair` writes it (phone_check.py
/// `route_kind`): an IPv4 address is the Mac's on its Wi-Fi, unless it is in Tailscale's 100.64.0.0/10; a `.ts.net` name
/// is Tailscale's; any other name is one the owner routes (Twingate, a VPN, a tunnel).
enum PhoneRoute: String, Equatable, Sendable {
    case wifi, tailscale, name

    init(host: String) {
        let h = host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        if let ip = IPv4(h) { self = IPv4.tailscale.contains(ip) ? .tailscale : .wifi }
        else { self = h.hasSuffix(".ts.net") ? .tailscale : .name }
    }

    var label: String {
        switch self {
        case .wifi: RouteCopy.wifiLabel
        case .tailscale: RouteCopy.tailscaleLabel
        case .name: RouteCopy.nameLabel
        }
    }

    var hint: String {
        switch self {
        case .wifi: RouteCopy.wifiHint
        case .tailscale: RouteCopy.tailscaleHint
        case .name: RouteCopy.nameHint
        }
    }

    /// The route's further fix, for those it fits: How to fix shows it under the hint; the card does not.
    var more: String? {
        switch self {
        case .name: RouteCopy.nameMore
        case .wifi, .tailscale: nil
        }
    }

    /// The hint as it names the hub. A name route to a Linux hub gets that connector's own, as `pointe doctor` says it
    /// there (phone_check.py LINUX_NAME_HINT).
    func hint(_ hub: HubKind) -> String { hub == .computer && self == .name ? RouteCopy.linuxNameHint : hub.says(hint) }

    /// The further fix for this hub: Colima is a Mac's.
    func more(_ hub: HubKind) -> String? { hub == .computer ? nil : more }

    var help: URL {
        let link: String = switch self {
        case .wifi: RouteCopy.wifiHelp
        case .tailscale: RouteCopy.tailscaleHelp
        case .name: RouteCopy.nameHelp
        }
        return URL(string: link)!
    }
}

/// The words for each route, the Mac's own (phone_check.py LABELS, HINTS and HELP): tests/test_phone_check.py holds the
/// two to the same text, so the page, the Mac app, `pointe doctor` and the phone say one thing.
enum RouteCopy {
    static let wifiLabel = "Wi-Fi"
    static let tailscaleLabel = "Tailscale"
    static let nameLabel = "a name you route yourself (Twingate, a VPN or a tunnel)"
    static let nameHint = "Is your VPN app on, on both devices? Is the connector on the Mac running?"
    static let nameMore = "With Docker or Colima the connector stops after a restart: run `colima start`."
    /// `pointe doctor`'s on Linux, where it says "this computer" on the hub itself.
    static let linuxNameHint = "Is your VPN app on, on both devices? Is the connector on the computer running? `docker ps` lists it; if not, run `docker start <its name>`, or `sudo systemctl start twingate-connector` with Twingate's Linux package."
    static let tailscaleHint = "Is Tailscale connected on both?"
    static let wifiHint = "Both must be on the same Wi-Fi. Away from that Wi-Fi, use Tailscale on both."
    static let wifiHelp = "https://github.com/ballerine-io/pointe/blob/main/docs/phone/wifi.md#when-it-stops-working"
    static let tailscaleHelp = "https://github.com/ballerine-io/pointe/blob/main/docs/phone/tailscale.md#when-it-stops-working"
    static let nameHelp = "https://github.com/ballerine-io/pointe/blob/main/docs/phone/twingate.md#when-it-stops-working"
}

/// The iPhone pairing screen's words (PairView). They lead with the two ways a phone reaches its Mac with nothing more to run.
enum PairCopy {
    /// For someone who opens the app before Pointe is on their computer: where to get it. The README's own "## Install"
    /// section, on the repository the app already links to (About): no host the app did not reach before.
    static let install = "Install Pointe on your Mac"
    static let installURL = URL(string: "\(AboutCopy.repoURL)#install")!
    static let installNote = "Pointe runs on your computer. Install it there first; then this, in Claude Code there, shows the code to scan here:"
    static let setupCommand = "/pointe:setup phone"
    static let lead = "Your phone reaches your Mac on the same Wi-Fi, or from anywhere with Tailscale on both. On the Mac, open Pointe (the app or its page): Settings, then Phone, then Connect your phone, and scan the code here. On Linux: pointe pair wifi or pointe pair tailscale."
}

/// The link's state in one or two words, first on every surface (phone_check.py STATES; tests/test_phone_check.py holds
/// the two to the same text).
enum LinkCopy {
    static let connected = "Connected"
    static let asleep = "Mac asleep"
    static let wrongNetwork = "Wrong network"
    static let needsPairing = "Needs pairing"
    static let stopped = "Pointe stopped"
    static let needsUpdate = "Needs an update"
}

enum LinkState: Equatable, Sendable {
    case connected, asleep, wrongNetwork, needsPairing, stopped, needsUpdate

    var label: String {
        switch self {
        case .connected: LinkCopy.connected
        case .asleep: LinkCopy.asleep
        case .wrongNetwork: LinkCopy.wrongNetwork
        case .needsPairing: LinkCopy.needsPairing
        case .stopped: LinkCopy.stopped
        case .needsUpdate: LinkCopy.needsUpdate
        }
    }
}

/// What the paired hub runs on, from its status (`machines`, the entry `here`, its `os`): a Mac, or a computer (Linux).
/// The connection lines name it so, as the page does (ui.html onHub, held to this by tests/test_phone_check.py); with no
/// status yet they keep the Mac's words.
enum HubKind: Equatable, Sendable {
    case mac, computer

    init(os: String?) { self = os == "linux" ? .computer : .mac }

    /// `paired`: before the first status, or from one that names no OS, what the pairing kept from an earlier one.
    init(_ status: API.Status?, paired: Pairing? = nil) {
        self.init(os: status?.machines?.first(where: \.isHere)?.os ?? paired?.os)
    }

    /// A connection line as it names this hub. "this Mac" is left: in the apps it is the Mac app's own device.
    func says(_ line: String) -> String {
        guard self == .computer else { return line }
        let words = Self.linux.reduce(line) { $0.replacingOccurrences(of: $1.0, with: $1.1) }
        return words.replacingOccurrences(of: #"\b(the|your|Your) Mac\b"#, with: "$1 computer", options: .regularExpression)
    }

    /// The Mac's words that change whole on Linux, before "your Mac" becomes "your computer": there is no Pointe app or
    /// Mac app there, and a state or title starts with the hub.
    private static let linux = [
        (", or open the Pointe app.", ", or pointe open."),
        ("open the Pointe app and press Start Pointe, or run pointe open", "run pointe open"),
        (" or in the Mac app,", ","),
        ("Mac not reachable", "Computer not reachable"),
        ("Mac asleep", "Computer asleep"),
    ]
}

/// Why the phone did not get through, from what it can see: the system's error, the HTTP answer, the certificate the
/// pinned connection was offered, and whether this phone is on the Mac's Wi-Fi.
enum ConnectionCause: Equatable, Sendable {
    case nameNotFound, timedOut, refused, offline, wrongNetwork, localNetworkOff, tailnetOff
    case certificateChanged, notPaired
    case macTooOld, appTooOld
    case codeSpent, tooManyTries
    /// Paired through the Mac's relay, and not allowed there yet: the words the Mac shows beside this device.
    case waitingForAllow(String)
    case other(String)

    /// A request that got no HTTP answer. `pinRefused`: the pinned delegate was offered a certificate other than the
    /// paired one. `host`: the address dialled. `onMacNetwork`: whether a Wi-Fi route's address is on one of this phone's
    /// networks (nil: not known). `tunnelUp`: whether a tunnel on this phone holds an address in 100.64.0.0/10, as
    /// Tailscale's does (and Twingate's may): false proves Tailscale is off, true proves nothing (nil: not known).
    static func of(_ error: Error, pinRefused: Bool = false, route: PhoneRoute, host: String = "", onMacNetwork: Bool? = nil,
                   tunnelUp: Bool? = nil) -> ConnectionCause {
        if pinRefused { return .certificateChanged }
        let ns = error as NSError
        let code = (error as? URLError)?.code ?? (ns.domain == NSURLErrorDomain ? URLError.Code(rawValue: ns.code) : nil)
        switch code {
        case .serverCertificateUntrusted?, .serverCertificateHasBadDate?, .serverCertificateHasUnknownRoot?,
             .serverCertificateNotYetValid?, .secureConnectionFailed?:
            return .certificateChanged
        // iOS refuses a request to the local network as "not connected" while the app's Local Network access is off
        // (it asks once): on the Mac's own Wi-Fi that is the switch, not a phone with no network.
        case .notConnectedToInternet? where route == .wifi && onMacNetwork == true:
            return .localNetworkOff
        case .notConnectedToInternet?, .dataNotAllowed?, .internationalRoamingOff?:
            return .offline
        default: break
        }
        // Off the Mac's Wi-Fi, a timeout or a refusal says nothing about the Mac: the phone is looking on another network.
        if route == .wifi, onMacNetwork == false { return .wrongNetwork }
        // A Tailscale route with Tailscale off on this phone: the address goes out on cellular, or the name has no answer.
        if route == .tailscale, tunnelUp == false { return .tailnetOff }
        let socket = posix(ns)
        if socket == ECONNREFUSED { return .refused }  // the Mac answered: nothing listens on the port
        switch code {
        case .cannotFindHost?, .dnsLookupFailed?: return .nameNotFound
        case .timedOut?, .networkConnectionLost?:
            return reachable(route, host: host, onMacNetwork: onMacNetwork) ? .timedOut : .other(ns.localizedDescription)
        case .cannotConnectToHost? where socket == EHOSTDOWN || socket == EHOSTUNREACH || socket == ETIMEDOUT:
            return reachable(route, host: host, onMacNetwork: onMacNetwork) ? .timedOut : .other(ns.localizedDescription)
        default: return .other(ns.localizedDescription)
        }
    }

    /// Whether the way to the Mac is known to work, so silence is the Mac's: its own Wi-Fi; a Tailscale name that
    /// resolved (only Tailscale's resolver answers .ts.net names); a name the owner routes, which resolved. A Tailscale
    /// address dialled with some tunnel up proves nothing: the tunnel may be another VPN's.
    private static func reachable(_ route: PhoneRoute, host: String, onMacNetwork: Bool?) -> Bool {
        switch route {
        case .wifi: onMacNetwork == true
        case .tailscale: IPv4(host.lowercased()) == nil && !host.isEmpty
        case .name: true
        }
    }

    /// The socket's own error under a URL error (CFNetwork's stream error, or an NSPOSIXErrorDomain error under it).
    static func posix(_ error: NSError) -> Int32? {
        if error.domain == NSPOSIXErrorDomain { return Int32(error.code) }
        if (error.userInfo["_kCFStreamErrorDomainKey"] as? Int) == 1, let code = error.userInfo["_kCFStreamErrorCodeKey"] as? Int {
            return Int32(code)
        }
        return (error.userInfo[NSUnderlyingErrorKey] as? NSError).flatMap(posix)
    }

    /// A failed request's codes, for the log: its domain and code, the stream's, the one under it, and the POSIX code
    /// read from them. No host and no text, so it may be logged in public.
    static func trace(_ error: NSError) -> String {
        let stream = (error.userInfo["_kCFStreamErrorDomainKey"] as? Int).map { d in
            " stream \(d)/\((error.userInfo["_kCFStreamErrorCodeKey"] as? Int).map(String.init) ?? "-")" } ?? ""
        let under = (error.userInfo[NSUnderlyingErrorKey] as? NSError).map { " under \($0.domain) \($0.code)" } ?? ""
        return "\(error.domain) \(error.code)\(stream)\(under) posix \(posix(error).map(String.init) ?? "-")"
    }

    /// An HTTP answer that is a refusal: nil for one that is not about the connection. `pairing`: the answer to the
    /// one-time code (POST /voice/phone/pair), where 403 is a spent code and 404 a Mac whose Pointe has no such route.
    static func of(status: Int, pairing: Bool) -> ConnectionCause? {
        switch status {
        case 401, 403: pairing ? .codeSpent : .notPaired
        case 404: pairing ? .macTooOld : nil
        case 429: .tooManyTries
        default: nil
        }
    }

    /// The Mac's status names the call protocol it speaks and the oldest app it still serves (daemon.py `phone`):
    /// either side can be too old for the other. A Mac that names neither is from before this check: no verdict.
    static func of(macProtocol: Int?, oldestApp: Int?) -> ConnectionCause? {
        if let oldestApp, oldestApp > PhoneProtocol.app { return .appTooOld }
        if let macProtocol, macProtocol < PhoneProtocol.oldestMac { return .macTooOld }
        return nil
    }
}

/// The call protocol this app speaks (its hello), and the oldest Mac protocol it still works with.
enum PhoneProtocol {
    static let app = Wire.protocolVersion
    static let oldestMac = 5  // the call goes live on the answer to the hello (protocol 5)
}

/// What the phone says when it can't reach its Mac: a plain cause, where it looked and over what, the fix for that
/// route, and the way forward. It stays on screen until the person acts on it (PairingFlow, CallView).
struct ConnectionProblem: Equatable, Sendable, Error {
    enum Action: Equatable, Sendable { case tryAgain, pairAgain, howToFix }

    let cause: ConnectionCause
    let host: String
    let port: Int
    /// The hub the lines name: a computer once its status says it runs Linux.
    var hub: HubKind = .mac
    var route: PhoneRoute { PhoneRoute(host: host) }

    /// The same problem, its lines naming `hub`.
    func on(_ hub: HubKind) -> ConnectionProblem {
        var named = self
        named.hub = hub
        return named
    }

    /// Nothing answered on that route (no name, no network, a timeout, a refused port): another route may. Never a
    /// refusal the Mac or the pin gave, which another route must not get past.
    var unanswered: Bool {
        switch cause {
        case .nameNotFound, .timedOut, .refused, .offline, .wrongNetwork, .localNetworkOff, .tailnetOff: true
        case .other(let text): !text.hasPrefix("HTTP")
        default: false
        }
    }

    /// The state in words, over the title. Nil where none of them is known to be true: Local Network access is a switch
    /// on the phone, and an error the phone cannot read says nothing of the Mac.
    var state: LinkState? {
        switch cause {
        case .nameNotFound, .offline, .wrongNetwork, .tailnetOff: .wrongNetwork
        case .timedOut: .asleep
        case .other: nil
        case .refused: .stopped
        case .certificateChanged, .notPaired, .codeSpent, .tooManyTries: .needsPairing
        case .macTooOld, .appTooOld: .needsUpdate
        case .localNetworkOff, .waitingForAllow: nil
        }
    }

    /// The state's words, as they name this hub.
    var stateLine: String? { state.map { hub.says($0.label) } }

    var title: String { hub.says(macTitle) }

    private var macTitle: String {
        switch cause {
        case .nameNotFound: ProblemCopy.nameNotFoundTitle
        case .waitingForAllow: ProblemCopy.waitingTitle
        case .timedOut: ProblemCopy.timedOutTitle
        case .refused: ProblemCopy.refusedTitle
        case .offline: ProblemCopy.offlineTitle
        case .wrongNetwork: ProblemCopy.wrongNetworkTitle
        case .localNetworkOff: ProblemCopy.localNetworkOffTitle
        case .tailnetOff: ProblemCopy.tailnetOffTitle
        case .certificateChanged: ProblemCopy.certificateTitle
        case .notPaired: ProblemCopy.notPairedTitle
        case .macTooOld: ProblemCopy.macTooOldTitle
        case .appTooOld: ProblemCopy.appTooOldTitle
        case .codeSpent: ProblemCopy.codeSpentTitle
        case .tooManyTries: ProblemCopy.tooManyTriesTitle
        case .other: ProblemCopy.otherTitle
        }
    }

    /// The cause in one sentence, naming the address.
    var detail: String { hub.says(macDetail) }

    private var macDetail: String {
        switch cause {
        case .nameNotFound: ProblemCopy.nameNotFound(host)
        case .waitingForAllow(let words): ProblemCopy.waiting(words)
        case .timedOut: ProblemCopy.timedOut(place)
        case .refused: ProblemCopy.refused(host, port)
        case .offline: ProblemCopy.offline
        case .wrongNetwork: ProblemCopy.wrongNetwork(host)
        case .localNetworkOff: ProblemCopy.localNetworkOff
        case .tailnetOff: ProblemCopy.tailnetOff
        case .certificateChanged: ProblemCopy.certificate(host)
        case .notPaired: ProblemCopy.notPaired
        case .macTooOld: ProblemCopy.macTooOld
        case .appTooOld: ProblemCopy.appTooOld
        case .codeSpent: ProblemCopy.codeSpent
        case .tooManyTries: ProblemCopy.tooManyTries
        case .other(let why): ProblemCopy.other(place, why)
        }
    }

    /// What to do: the route's own hint for a road that did not get through, the one fix for the rest.
    var fix: String { hub.says(macFix) }

    /// The route's own hint and its further fix, for this hub (How to fix).
    var hint: String { route.hint(hub) }
    var more: String? { route.more(hub) }

    private var macFix: String {
        switch cause {
        case .timedOut: ProblemCopy.wake(hint)
        case .waitingForAllow: ProblemCopy.allowOnTheMac
        case .nameNotFound, .wrongNetwork, .other: hint
        case .tailnetOff: ProblemCopy.turnOnTailscale
        case .refused: ProblemCopy.startPointe
        case .offline: ProblemCopy.goOnline
        case .localNetworkOff: ProblemCopy.allowLocalNetwork
        case .certificateChanged, .notPaired, .codeSpent: ProblemCopy.pairAgainHow
        case .macTooOld: ProblemCopy.updatePlugin
        case .appTooOld: ProblemCopy.updateApp
        case .tooManyTries: ProblemCopy.waitAMinute
        }
    }

    var place: String { "\(host):\(port)" }

    /// "Tried pointe.example.internal:7443 · a name you route yourself (…)".
    var tried: String { ProblemCopy.tried(place, route.label) }

    /// The first is the one to press. A Mac that refuses this phone, or a certificate that changed, needs a new
    /// pairing: trying again cannot help.
    var actions: [Action] {
        switch cause {
        case .certificateChanged, .notPaired, .codeSpent: [.pairAgain, .howToFix]
        case .waitingForAllow: [.tryAgain, .howToFix]  // pairing again would only wait again
        default: [.tryAgain, .pairAgain, .howToFix]
        }
    }
}

extension ConnectionProblem {
    /// Why a paired Mac did not answer this phone's request. A Wi-Fi route off its network says nothing about the Mac:
    /// when the pairing also has a Tailscale route, no tunnel up means Tailscale off; with one up, the Tailscale route
    /// may be the one that failed, so no state is claimed (the machines list, which tries it, may say Mac asleep).
    static func diagnose(_ error: Error, pinRefused: Bool, pairing p: Pairing, interfaces: [LocalNetwork.Interface],
                         tunnelUp: Bool) -> ConnectionProblem {
        let route = PhoneRoute(host: p.host)
        let near = route == .wifi ? LocalNetwork.contains(p.host, in: interfaces) : nil
        let first = ConnectionProblem(cause: .of(error, pinRefused: pinRefused, route: route, host: p.host, onMacNetwork: near,
                                                 tunnelUp: route == .tailscale ? tunnelUp : nil), host: p.host, port: p.port)
        let tailscale = p.allRoutes.dropFirst().first { PhoneRoute(host: $0.host) == .tailscale && $0.kind != "ssh" }
        guard let tailscale else { return first }
        let cause: ConnectionCause = tunnelUp ? .other((error as NSError).localizedDescription) : .tailnetOff
        return choose(first, tailscale: ConnectionProblem(cause: cause, host: tailscale.host, port: tailscale.port))
    }

    /// The Wi-Fi's own problem, unless the phone is off that Wi-Fi: then the Tailscale route's (tried, or known off).
    static func choose(_ wifi: ConnectionProblem, tailscale: ConnectionProblem?) -> ConnectionProblem {
        guard wifi.cause == .wrongNetwork, let tailscale else { return wifi }
        return tailscale
    }
}

/// The words of `ConnectionProblem`, one place for the iPhone and the Mac app.
enum ProblemCopy {
    static let tryAgain = "Try again"
    static let pairAgain = "Pair again"
    static let howToFix = "How to fix"
    static let readGuide = "Read the guide"
    static let close = "Close"
    static let nameNotFoundTitle = "Can't find your Mac"
    static let timedOutTitle = "Your Mac did not answer"
    static let refusedTitle = "Pointe is not answering"
    static let offlineTitle = "This phone is offline"
    static let wrongNetworkTitle = "Not on your Mac's Wi-Fi"
    static let localNetworkOffTitle = "Pointe can't use your local network"
    static let tailnetOffTitle = "Tailscale is off on this phone"
    static let tailnetOff = "Your Mac is on Tailscale, and this phone's Tailscale is not connected."
    static let turnOnTailscale = "Open the Tailscale app on this phone and connect, then try again."
    /// A Mac that does not answer is most often asleep: a closed lid sleeps it (docs/lid-and-home.md).
    static func wake(_ hint: String) -> String { "Wake your Mac (open the lid, or press a key), then try again. Still nothing? \(hint)" }
    static let certificateTitle = "Your Mac's certificate changed"
    static let notPairedTitle = "Not paired"
    static let waitingTitle = "Waiting for Allow"
    static func waiting(_ words: String) -> String {
        "Your Mac has not allowed \(Surface.thisDevice) yet. Allow it there if it shows the words \(words)."
    }
    static let allowOnTheMac = "On your Mac: Allow on the page or in the Mac app, or run pointe link allow."
    static let macTooOldTitle = "Pointe on your Mac is too old"
    static let appTooOldTitle = "This app is too old"
    static let codeSpentTitle = "The code was used"
    static let tooManyTriesTitle = "Too many tries"
    static let otherTitle = "Your Mac is not answering"
    static let offline = "This phone has no network connection."
    static let localNetworkOff = "This phone is on your Mac's Wi-Fi, but iOS keeps Pointe off the local network."
    static let allowLocalNetwork = "On this iPhone: Settings → Privacy & Security → Local Network, turn Pointe on, then try again."
    static let notPaired = "This phone is no longer paired with your Mac."
    static let macTooOld = "Pointe on your Mac is older than this app."
    static let appTooOld = "This app is older than Pointe on your Mac."
    static let codeSpent = "This code has expired or was already used."
    static let tooManyTries = "Your Mac refused this phone after too many wrong codes."
    static let startPointe = "On the Mac, open the Pointe app and press Start Pointe, or run pointe open in a terminal. Then try again."
    static let goOnline = "Turn off Airplane Mode or join a network, then try again."
    static let pairAgainHow = "Pair again: on the Mac, Settings → Phone → Connect your phone, then scan the new code."
    static let updatePlugin = "Update Pointe on the Mac: pointe update in a terminal (it says how for the Claude Code plugin). Then try again."
    static let updateApp = "Update Pointe from the App Store, or TestFlight if you test it there."
    static let waitAMinute = "Wait a minute, then scan the code again."
    static func nameNotFound(_ host: String) -> String { "This phone can't look up \(host)." }
    static func timedOut(_ place: String) -> String { "Nothing answered at \(place)." }
    static func refused(_ host: String, _ port: Int) -> String { "\(host) answered, but nothing listens on port \(port)." }
    static func wrongNetwork(_ host: String) -> String { "Your Mac is at \(host) on its Wi-Fi, and this phone is not on that network." }
    static func certificate(_ host: String) -> String { "\(host) answered with a certificate this phone was not paired with." }
    static func other(_ place: String, _ why: String) -> String { "Nothing got through to \(place): \(why)" }
    static func tried(_ place: String, _ route: String) -> String { "Tried \(place) · \(route)" }
    static func stillPaired(_ host: String) -> String { "Still paired with \(host)." }
}

/// The phone's own IPv4 networks, for a Wi-Fi route: is the Mac's address on one of them?
enum LocalNetwork {
    struct Interface: Equatable { let address: IPv4; let netmask: IPv4 }

    /// Nil when `host` is not an IPv4 address. A loopback address is this device: on its network.
    static func contains(_ host: String, in interfaces: [Interface]) -> Bool? {
        guard let ip = IPv4(host) else { return nil }
        if ip.value >> 24 == 127 { return true }
        return interfaces.contains { ($0.address.value & $0.netmask.value) == (ip.value & $0.netmask.value) && $0.netmask.value != 0 }
    }

    struct Named: Equatable { let name: String; let address: IPv4 }

    /// A tunnel interface (utun) holds an address in 100.64.0.0/10: Tailscale's, or another VPN's in the same block (such
    /// as Twingate's). None means Tailscale is off. A carrier's CGNAT address in that block sits on the cellular
    /// interface, not a tunnel.
    static func tunnelUp(_ addresses: [Named]) -> Bool {
        addresses.contains { $0.name.hasPrefix("utun") && IPv4.tailscale.contains($0.address) }
    }

    static func tunnelUp() -> Bool {
        var out: [Named] = []
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return false }
        defer { freeifaddrs(first) }
        var each = first
        while let i = each?.pointee {
            defer { each = i.ifa_next }
            guard let addr = i.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET), (Int32(i.ifa_flags) & IFF_UP) != 0 else { continue }
            let a = addr.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
            out.append(Named(name: String(cString: i.ifa_name), address: IPv4(value: a)))
        }
        return tunnelUp(out)
    }

    /// The interfaces that are up, loopback and Tailscale's own excepted.
    static func current() -> [Interface] {
        var out: [Interface] = []
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return out }
        defer { freeifaddrs(first) }
        var each = first
        while let i = each?.pointee {
            defer { each = i.ifa_next }
            guard let addr = i.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET), let mask = i.ifa_netmask,
                  (Int32(i.ifa_flags) & IFF_UP) != 0, (Int32(i.ifa_flags) & IFF_LOOPBACK) == 0 else { continue }
            let a = addr.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
            let m = mask.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
            let ip = IPv4(value: a)
            if IPv4.tailscale.contains(ip) { continue }
            out.append(Interface(address: ip, netmask: IPv4(value: m)))
        }
        return out
    }
}

struct IPv4: Equatable, Sendable {
    let value: UInt32

    init(value: UInt32) { self.value = value }

    init?(_ text: String) {
        let parts = text.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4 else { return nil }
        var v: UInt32 = 0
        for p in parts {
            guard !p.isEmpty, p.count <= 3, p.allSatisfy(\.isASCII), let n = UInt8(p) else { return nil }
            v = v << 8 | UInt32(n)
        }
        value = v
    }

    struct Block { let base: UInt32; let bits: UInt32
        func contains(_ ip: IPv4) -> Bool { bits == 0 || ip.value >> (32 - bits) == base >> (32 - bits) }
    }
    /// Tailscale's addresses (CGNAT, 100.64.0.0/10).
    static let tailscale = Block(base: 0x6440_0000, bits: 10)
}
