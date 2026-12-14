import CryptoKit
import Foundation
import os
import Security

/// What `pointe pair` puts in its QR code: where the Mac listens, the certificate to trust, and the phone's key.
struct Pairing: Codable, Hashable {
    let host: String
    let port: Int
    let fingerprint: String  // SHA-256 of the listener's certificate, lowercase hex
    let key: String
    /// The machine's own lasting id, from its pairing answer; nil from a line with a lasting key, or an older machine.
    var id: String? = nil
    /// The machine's name, as it calls itself.
    var name: String? = nil
    /// How this phone reaches it: `tailscale`, `wifi`, `host` (a name the user routes, such as Twingate's), `public`
    /// or `ssh` (the Mac app's own tunnel).
    var via: String? = nil
    /// The machine's other routes, learnt from its status. Every one ends at the same pinned certificate.
    var routes: [Route]? = nil
    /// An SSH route's target (`user@host`): the Mac app runs its own ssh to it, and `host` is the tunnel's local end.
    var ssh: String? = nil
    /// What the machine runs on ("macos", "linux"), from its status: the connection lines name it before the next
    /// status answers. Nil from a pairing saved before, which keeps the Mac's words.
    var os: String? = nil
    /// Paired through a relay, the four words the Mac shows while it waits for Allow there. Never stored.
    var waiting: String? = nil

    /// One way to reach a machine (docs/design/multi-machine-clients.md, 1.2). For `ssh`, `host` is the SSH target.
    struct Route: Codable, Hashable, Sendable {
        let kind: String
        let host: String
        let port: Int
        /// The certificate this route pins, when it is not the pairing's own: a relay's route ends at the Mac's door,
        /// whose certificate names nothing (door.py). Nil: the pairing's `fingerprint`.
        var fp: String? = nil
    }

    /// The route in use first, then the others it learnt, each once.
    var allRoutes: [Route] {
        var out = [ssh.map { Route(kind: "ssh", host: $0, port: port) } ?? Route(kind: via ?? "host", host: host, port: port)]
        for r in routes ?? [] where !out.contains(where: { $0.host == r.host && $0.port == r.port }) { out.append(r) }
        return out
    }

    /// With the routes a machine's status lists, the ones this app knows how to use (any host it accepts).
    func learning(_ found: [Route]) -> Pairing {
        var p = self
        let known = found.filter { Pairing.route($0.kind) != nil && (1...65535).contains($0.port)
            && ($0.kind == "ssh" ? $0.host.range(of: #"^[A-Za-z0-9_.-]+@?[A-Za-z0-9.-]+$"#, options: .regularExpression) != nil : Pairing.isHost($0.host))
            // A relay's route pins the door's own certificate: one without it would be refused as a stranger's.
            && ($0.kind == "relay" ? Pairing.isFingerprint($0.fp) : $0.fp == nil || Pairing.isFingerprint($0.fp)) }
        p.routes = Array(Pairing(host: host, port: port, fingerprint: fingerprint, key: key, via: via, routes: (routes ?? []) + known).allRoutes.dropFirst())
        return p
    }

    /// The same machine over another of its routes: the same key, and that route's certificate (the pairing's own, or a
    /// relay's door). The others keep the certificate each had.
    func using(_ route: Route) -> Pairing {
        let pin = route.fp ?? fingerprint
        let others = allRoutes.filter { $0 != route }.map { r in
            pin == fingerprint || r.fp != nil ? r : Route(kind: r.kind, host: r.host, port: r.port, fp: fingerprint)
        }
        if route.kind == "ssh" {
            return Pairing(host: "127.0.0.1", port: route.port, fingerprint: pin, key: key, id: id, name: name, via: "ssh",
                           routes: others, ssh: route.host, os: os)
        }
        return Pairing(host: route.host, port: route.port, fingerprint: pin, key: key, id: id, name: name, via: route.kind, routes: others,
                       os: os)
    }

    /// Dialled through a tunnel's local end: the same pinned certificate, another port on this Mac.
    func through(port local: Int) -> Pairing {
        Pairing(host: "127.0.0.1", port: local, fingerprint: fingerprint, key: key, id: id, name: name, via: via, routes: routes, ssh: ssh,
                os: os)
    }

    static let supportedVersion = 1

    /// `pointe://pair?v=1&host=...&port=7443&fp=...&key=...`; nil for anything else.
    init?(link: String) {
        guard let (q, host, port, fp) = Pairing.place(link, version: Pairing.supportedVersion),
              let key = q["key"], key.count >= 32 else { return nil }
        self.init(host: host, port: port, fingerprint: fp, key: key, via: Pairing.route(q["via"]))
    }

    /// A route kind a line may name; anything else is not shown.
    static func route(_ raw: String?) -> String? { raw.flatMap { ["tailscale", "wifi", "host", "public", "ssh", "relay"].contains($0) ? $0 : nil } }

    static func isFingerprint(_ fp: String?) -> Bool { fp?.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil }

    /// A code's `r` (the Mac's relay, door.py) or `d` (its other direct routes, kinds wifi, tailscale, host): base64url
    /// JSON, each route with the certificate it pins. Nil when one of them is not a route Pointe makes: refused whole.
    static func doorRoutes(_ r: String, kinds: Set<String> = ["relay", "public"]) -> [Route]? {
        var text = r.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        text += String(repeating: "=", count: (4 - text.count % 4) % 4)
        guard let data = Data(base64Encoded: text), let routes = try? JSONDecoder().decode([Route].self, from: data),
              (1...6).contains(routes.count),
              routes.allSatisfy({ kinds.contains($0.kind) && Pairing.isHost($0.host) && (1...65535).contains($0.port)
                  && isFingerprint($0.fp) }) else { return nil }
        return routes
    }

    /// Where this machine is kept among several (docs/design/multi-machine-clients.md, 1.1): its own id, else its
    /// certificate. The same machine paired again lands on the same entry.
    var storeKey: String { id.map { "id:\($0)" } ?? "fp:\(fingerprint)" }

    /// What the list calls it until its status names it.
    var label: String { name ?? host }

    /// What a call is made with. Learning the machine's id or name changes the pairing, never the call.
    var connection: String { "\(host):\(port)|\(fingerprint)|\(key)" }

    /// A `pointe://pair` link of this version: its fields, and the Mac's host, port and certificate fingerprint.
    static func place(_ link: String, version: Int) -> ([String: String], String, Int, String)? {
        guard let url = URLComponents(string: link.trimmingCharacters(in: .whitespacesAndNewlines)),
              url.scheme == "pointe", url.host == "pair" else { return nil }
        var q: [String: String] = [:]
        for item in url.queryItems ?? [] { q[item.name] = item.value }
        guard q["v"].flatMap(Int.init) == version,
              let host = q["host"], Pairing.isHost(host),
              let port = q["port"].flatMap(Int.init), (1...65535).contains(port),
              let fp = q["fp"]?.lowercased(), fp.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil
        else { return nil }
        return (q, host, port, fp)
    }

    /// A name or an IPv4 address, nothing else: a colon makes no URL, and a pairing that makes none would crash the app
    /// at every launch from the Keychain, which outlives a reinstall.
    static func isHost(_ host: String) -> Bool {
        host.range(of: #"^[A-Za-z0-9.\-]{1,253}$"#, options: .regularExpression) != nil
            && URL(string: "https://\(host):1") != nil
    }

    init(host: String, port: Int, fingerprint: String, key: String, id: String? = nil, name: String? = nil, via: String? = nil,
         routes: [Route]? = nil, ssh: String? = nil, os: String? = nil) {
        self.host = host; self.port = port; self.fingerprint = fingerprint; self.key = key
        self.id = id; self.name = name; self.via = via; self.routes = routes; self.ssh = ssh; self.os = os
    }

    private enum CodingKeys: String, CodingKey { case host, port, fingerprint, key, id, name, via, routes, ssh, os }

    /// From the Keychain: a pairing an older version saved with a host that makes no URL is not used. One saved before
    /// several machines has no id, name or route.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let host = try c.decode(String.self, forKey: .host)
        guard Pairing.isHost(host) else { throw DecodingError.dataCorruptedError(forKey: .host, in: c, debugDescription: "not a host") }
        self.init(host: host, port: try c.decode(Int.self, forKey: .port), fingerprint: try c.decode(String.self, forKey: .fingerprint),
                  key: try c.decode(String.self, forKey: .key), id: try c.decodeIfPresent(String.self, forKey: .id),
                  name: try c.decodeIfPresent(String.self, forKey: .name), via: try c.decodeIfPresent(String.self, forKey: .via),
                  routes: try? c.decodeIfPresent([Route].self, forKey: .routes),
                  ssh: (try? c.decodeIfPresent(String.self, forKey: .ssh)).flatMap { $0.flatMap { SSHRoute.valid($0) ? $0 : nil } },
                  os: (try? c.decodeIfPresent(String.self, forKey: .os)) ?? nil)
    }

    // Never forced: a URL that cannot be made goes nowhere instead of crashing the app.
    var base: URL { URL(string: "https://\(host):\(port)") ?? URL(fileURLWithPath: "/") }
    var callURL: URL { URL(string: "wss://\(host):\(port)/voice/phone") ?? URL(fileURLWithPath: "/") }
}

/// What the page's QR holds (Settings → Phone): where the Mac listens, its certificate, and a one-time code. No lasting
/// secret: `redeem` trades the code for the phone key over a connection pinned to that certificate.
struct PairingInvite: Hashable {
    let host: String
    let port: Int
    let fingerprint: String
    let code: String
    var via: String? = nil
    var ssh: String? = nil
    /// The routes through the Mac's relay (`r`), tried after this one, each pinned by its own certificate.
    var routes: [Pairing.Route] = []

    static let version = 2

    /// `pointe://pair?v=2&host=...&port=7443&fp=...&code=ABCD-EFGH[&r=...]`; nil for anything else.
    init?(link: String) {
        guard let (q, host, port, fp) = Pairing.place(link, version: PairingInvite.version),
              let code = q["code"], code.range(of: "^[0-9A-Za-z]{4}-?[0-9A-Za-z]{4}$", options: .regularExpression) != nil
        else { return nil }
        var routes: [Pairing.Route] = []  // the direct ones first, then the relay's
        if let d = q["d"] {
            guard let found = Pairing.doorRoutes(d, kinds: ["wifi", "tailscale", "host", "public"]) else { return nil }
            routes = found
        }
        if let r = q["r"] {
            guard let found = Pairing.doorRoutes(r) else { return nil }
            routes += found
        }
        self.init(host: host, port: port, fingerprint: fp, code: code, via: Pairing.route(q["via"]),
                  ssh: q["via"] == "ssh" ? q["ssh"].flatMap { SSHRoute.valid($0) ? $0 : nil } : nil, routes: routes)
    }

    init(host: String, port: Int, fingerprint: String, code: String, via: String? = nil, ssh: String? = nil,
         routes: [Pairing.Route] = []) {
        self.host = host; self.port = port; self.fingerprint = fingerprint; self.code = code; self.via = via; self.ssh = ssh
        self.routes = routes
    }

    /// The pairing from the machine's answer: its key, and its id and name when it sends them. Its first route is the
    /// code's own, whichever route the code was traded on, so the phone tries the direct one first; the relay's follow.
    func pairing(from body: [String: Any]) -> Pairing? {
        guard let key = body["key"] as? String, key.count >= 32 else { return nil }
        let id = (body["id"] as? String).flatMap { $0.range(of: "^[\\w-]{1,64}$", options: .regularExpression) != nil ? $0 : nil }
        let name = (body["name"] as? String ?? body["mac"] as? String).map { String($0.prefix(60)) }
        var p = Pairing(host: host, port: port, fingerprint: fingerprint, key: key, id: id, name: name, via: via,
                        routes: routes.isEmpty ? nil : routes, ssh: ssh)
        if body["waiting"] as? Bool == true, let words = body["words"] as? String { p.waiting = String(words.prefix(80)) }
        return p
    }

    var pairURL: URL { URL(string: "https://\(host):\(port)/voice/phone/pair") ?? URL(fileURLWithPath: "/") }

    func request(device: String, id: String) -> URLRequest {
        var r = URLRequest(url: pairURL)
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try? JSONSerialization.data(withJSONObject: ["code": code, "device": device, "id": id])
        r.timeoutInterval = 15
        return r
    }

    /// The pairing, and the Mac's name. Throws a `ConnectionProblem`: why it failed, read from what the phone saw.
    /// The code's own route first; when nothing answers there, each route through the Mac's relay. A refusal (another
    /// certificate, a spent code) is never "try the next route".
    func redeem(device: String, id: String) async throws -> (Pairing, String) {
        var tried: [PairingInvite] = [self]
        tried += routes.map { PairingInvite(host: $0.host, port: $0.port, fingerprint: $0.fp ?? fingerprint, code: code, via: $0.kind) }
        var first: ConnectionProblem?
        for invite in tried {
            do {
                let body = try await invite.trade(device: device, id: id)
                guard let pairing = pairing(from: body) else { throw ConnectionProblem(cause: .other("HTTP 200"), host: host, port: port) }
                return (pairing, (body["mac"] as? String) ?? "your Mac")
            } catch let why as ConnectionProblem where why.unanswered {
                first = first ?? why
            }
        }
        throw first ?? ConnectionProblem(cause: .other("no route"), host: host, port: port)
    }

    /// The code traded on this invite's own route: the Mac's answer.
    private func trade(device: String, id: String) async throws -> [String: Any] {
        let pin = PinnedDelegate(fingerprint: fingerprint)
        let session = URLSession(configuration: .ephemeral, delegate: pin, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let data: Data, response: URLResponse
        do { (data, response) = try await session.data(for: request(device: device, id: id)) }
        catch {
            let route = PhoneRoute(host: host)
            let near = route == .wifi ? LocalNetwork.contains(host, in: LocalNetwork.current()) : nil
            let tunnel = route == .tailscale ? LocalNetwork.tunnelUp() : nil
            throw ConnectionProblem(cause: .of(error, pinRefused: pin.refused, route: route, host: host, onMacNetwork: near,
                                               tunnelUp: tunnel), host: host, port: port)
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200, let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw ConnectionProblem(cause: ConnectionCause.of(status: status, pairing: true) ?? .other("HTTP \(status)"), host: host, port: port)
        }
        return body
    }
}

/// A scanned or pasted `pointe://pair` link: a pairing ready to use (`pointe pair` in a terminal), or a code to trade.
enum PairingLink: Equatable {
    case ready(Pairing)
    case invite(PairingInvite)

    init?(_ link: String) {
        if let p = Pairing(link: link) { self = .ready(p) }
        else if let i = PairingInvite(link: link) { self = .invite(i) }
        else { return nil }
    }
}

/// The pairings live in the Keychain, this device only: each opens a microphone into somebody's sessions. One item per
/// machine, its account the machine's `storeKey` (PairedMachines.swift); the item a version before several machines
/// saved has no account, and is replaced the first time its machine is saved again.
enum PairingStore {
    static let service = "io.ballerine.pointe.pairing"

    /// The current machine: the one a call goes to.
    static func load() -> Pairing? { KeychainPairing().load() }
    /// This machine, in place of every other: what pairing did before a phone held several.
    static func save(_ pairing: Pairing) { KeychainPairing().save(pairing) }
    /// Every pairing.
    static func forget() { KeychainPairing().forget() }
    /// Every machine, in the list's order.
    static func all() -> [Pairing] { KeychainPairing().all() }

    /// The Keychain. A Debug build's UI tests in CI run unsigned, where the Simulator's Keychain keeps nothing:
    /// POINTE_MEMORY_VAULT=1 keeps the pairings in memory for that run instead.
    static let vault: PairingVault = {
        #if DEBUG
        if ProcessInfo.processInfo.environment["POINTE_MEMORY_VAULT"] == "1" { return CachedVault(MemoryVault()) }
        #endif
        return CachedVault(KeychainVault())
    }()
}

/// The vault's rows, read once and again only after a write through it: the call screen's poll asks for the machines
/// every 400 ms on the main thread, and each read was a Keychain query per machine. Nothing is kept from a read that
/// found none: before the phone's first unlock the Keychain answers empty, and a pairing must not look gone until
/// the app restarts.
final class CachedVault: PairingVault, @unchecked Sendable {
    private let base: PairingVault
    private let lock = NSLock()
    private var kept: [VaultRow]?

    init(_ base: PairingVault) { self.base = base }

    func rows() -> [VaultRow] {
        lock.withLock {
            if let kept { return kept }
            let read = base.rows()
            kept = read.isEmpty ? nil : read
            return read
        }
    }

    func put(_ pairing: Pairing, account: String) -> Bool {
        lock.withLock {
            kept = nil
            return base.put(pairing, account: account)
        }
    }

    func delete(_ row: VaultRow) {
        lock.withLock {
            kept = nil
            base.delete(row)
        }
    }
}

#if DEBUG
/// The pairings of one run, for UI tests (PairingStore.vault).
final class MemoryVault: PairingVault, @unchecked Sendable {
    private let lock = NSLock()
    private var stored: [String: Pairing] = [:]
    func rows() -> [VaultRow] { lock.withLock { stored.map { VaultRow(account: $0.key, pairing: $0.value, ref: nil) } } }
    func put(_ pairing: Pairing, account: String) -> Bool { lock.withLock { stored[account] = pairing }; return true }
    func delete(_ row: VaultRow) { lock.withLock { stored[row.account] = nil } }
}
#endif

/// The Keychain under `PairedMachines`: generic passwords of one service, found again by their persistent reference.
struct KeychainVault: PairingVault {
    /// Each item by its attributes and persistent reference, then its data one by one: the Keychain refuses data for
    /// several items in one query (errSecParam), which read as no pairing at all. If listing fails, the one item an
    /// older version kept is read the old way, so a phone never loses its pairing to this.
    func rows() -> [VaultRow] {
        var out: AnyObject?
        let all: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: PairingStore.service,
                                  kSecMatchLimit as String: kSecMatchLimitAll, kSecReturnAttributes as String: true,
                                  kSecReturnPersistentRef as String: true]
        if SecItemCopyMatching(all as CFDictionary, &out) == errSecSuccess, let found = out as? [[String: Any]] {
            let rows = found.compactMap { row -> VaultRow? in
                guard let ref = row[kSecValuePersistentRef as String] as? Data, let p = Self.pairing(ref: ref) else { return nil }
                return VaultRow(account: row[kSecAttrAccount as String] as? String ?? "", pairing: p, ref: ref)
            }
            if !rows.isEmpty { return rows }
        }
        var one: AnyObject?
        let first: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: PairingStore.service,
                                    kSecReturnAttributes as String: true, kSecReturnData as String: true,
                                    kSecReturnPersistentRef as String: true]
        guard SecItemCopyMatching(first as CFDictionary, &one) == errSecSuccess, let row = one as? [String: Any],
              let data = row[kSecValueData as String] as? Data, let p = try? JSONDecoder().decode(Pairing.self, from: data) else { return [] }
        return [VaultRow(account: row[kSecAttrAccount as String] as? String ?? "", pairing: p, ref: row[kSecValuePersistentRef as String] as? Data)]
    }

    private static func pairing(ref: Data) -> Pairing? {
        var out: AnyObject?
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecValuePersistentRef as String: ref,
                                    kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return try? JSONDecoder().decode(Pairing.self, from: data)
    }

    /// Written over the item of that account, never deleted first: a write that fails leaves the old pairing in place.
    func put(_ pairing: Pairing, account: String) -> Bool {
        guard let data = try? JSONEncoder().encode(pairing) else { return false }
        let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: PairingStore.service,
                                   kSecAttrAccount as String: account]
        let value: [String: Any] = [kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
                                    kSecValueData as String: data]
        var status = SecItemUpdate(item as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound { status = SecItemAdd(item.merging(value) { $1 } as CFDictionary, nil) }
        return status == errSecSuccess
    }

    func delete(_ row: VaultRow) {
        if let ref = row.ref {
            SecItemDelete([kSecClass as String: kSecClassGenericPassword, kSecValuePersistentRef as String: ref] as CFDictionary)
        } else {
            SecItemDelete([kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: PairingStore.service,
                           kSecAttrAccount as String: row.account] as CFDictionary)
        }
    }
}

/// Trusts exactly the certificate the QR code named, and nothing else: no CA is installed or consulted.
final class PinnedDelegate: NSObject, URLSessionWebSocketDelegate, @unchecked Sendable {
    let fingerprint: String
    var onOpen: (@Sendable (_ socket: Int) -> Void)?
    private let lock = NSLock()
    private var offeredOther = false
    /// A certificate other than the paired one was offered and refused: the system reports only "cancelled".
    var refused: Bool { lock.withLock { offeredOther } }
    init(fingerprint: String) { self.fingerprint = fingerprint }

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask, didOpenWithProtocol protocol: String?) {
        onOpen?(webSocketTask.taskIdentifier)
    }

    static func fingerprint(of certificate: SecCertificate) -> String {
        SHA256.hash(data: SecCertificateCopyData(certificate) as Data).map { String(format: "%02x", $0) }.joined()
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first,
              PinnedDelegate.fingerprint(of: leaf) == fingerprint else {
            if challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust { lock.withLock { offeredOther = true } }
            DaemonLink.log.error("certificate does not match the pairing")
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        guard PinnedDelegate.trusts(trust, pinned: leaf) else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }

    /// The certificate is the paired one (the caller compared fingerprints): the pin is its identity, so the name the
    /// phone dialled need not be in it, and every route the machine adds beside the paired one works. The chain is still
    /// evaluated, anchored to this one certificate, for its dates and its form.
    static func trusts(_ trust: SecTrust, pinned leaf: SecCertificate) -> Bool {
        SecTrustSetPolicies(trust, SecPolicyCreateBasicX509())
        SecTrustSetAnchorCertificates(trust, [leaf] as CFArray)
        SecTrustSetAnchorCertificatesOnly(trust, true)
        var error: CFError?
        guard SecTrustEvaluateWithError(trust, &error) else {
            DaemonLink.log.error("pinned certificate still refused: \(String(describing: error))")
            return false
        }
        return true
    }
}

/// A route through the Mac app's own SSH tunnel (docs/design/multi-machine-clients.md, 1.2): the user's ssh, their
/// ~/.ssh/config and agent, a local port forwarded to the machine's 127.0.0.1:7443. Nothing secret is on its command
/// line, and the target can never be read as an option.
enum SSHRoute {
    static func valid(_ target: String) -> Bool {
        target.range(of: #"^(?:[A-Za-z_][A-Za-z0-9_.-]{0,31}@)?[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$"#, options: .regularExpression) != nil
    }

    /// LogLevel=ERROR: at its default level ssh writes a line for each forward the machine refuses (its daemon down).
    static func arguments(target: String, local: Int, remote: Int) -> [String] {
        ["-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
         "-o", "LogLevel=ERROR", "-L", "127.0.0.1:\(local):127.0.0.1:\(remote)", "--", target]
    }
}

