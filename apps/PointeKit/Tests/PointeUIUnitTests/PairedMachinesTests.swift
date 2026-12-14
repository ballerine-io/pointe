import XCTest
@testable import PointeUI
import PointeKit

/// A phone that holds several machines (docs/design/multi-machine-clients.md): one entry per machine whatever was
/// stored before, a choice of where calls go, adding beside the others behind Face ID, and one alert per thing across
/// machines.
@MainActor
final class PairedMachinesTests: XCTestCase {
    final class Vault: PairingVault, @unchecked Sendable {
        var stored: [String: Pairing] = [:]
        var failWrites = false
        func rows() -> [VaultRow] { stored.map { VaultRow(account: $0.key, pairing: $0.value, ref: nil) } }
        func put(_ pairing: Pairing, account: String) -> Bool {
            guard !failWrites else { return false }
            stored[account] = pairing
            return true
        }
        func delete(_ row: VaultRow) { stored[row.account] = nil }
    }

    final class Choice: MachineChoice, @unchecked Sendable {
        var current: String?
        var order: [String] = []
    }

    struct Keeper: PairingKeeping {
        let machines: PairedMachines
        func load() -> Pairing? { machines.current }
        func save(_ pairing: Pairing) { machines.only(pairing) }
        func forget() { machines.removeAll() }
        func all() -> [Pairing] { machines.ordered }
        func add(_ pairing: Pairing) { machines.add(pairing) }
        func remove(_ pairing: Pairing) { machines.remove(pairing) }
        func select(_ pairing: Pairing) { machines.select(pairing) }
    }

    private let key = String(repeating: "k", count: 43)
    private func fp(_ c: Character) -> String { String(repeating: c, count: 64) }
    private lazy var mac = Pairing(host: "studio.example.ts.net", port: 7443, fingerprint: fp("a"), key: key, id: "m1", name: "studio", via: "tailscale")
    private lazy var kite = Pairing(host: "kite.example.internal", port: 7443, fingerprint: fp("b"), key: key, id: "m2", name: "kite", via: "host")
    private lazy var avi = Pairing(host: "avi-box.example.internal", port: 7443, fingerprint: fp("c"), key: key, id: "m3", name: "avi-box", via: "host")

    private func list() -> (PairedMachines, Vault, Choice) {
        let vault = Vault(), choice = Choice()
        return (PairedMachines(vault: vault, choice: choice), vault, choice)
    }

    // MARK: the list

    func testTheItemSavedBeforeSeveralMachinesIsOneMachineAndIsReplacedOnlyOnceItsNewEntryIsWritten() {
        let (machines, vault, _) = list()
        let old = Pairing(host: mac.host, port: 7443, fingerprint: mac.fingerprint, key: key)  // no id: saved by an older app
        vault.stored[""] = old
        XCTAssertEqual(machines.ordered, [old])
        XCTAssertEqual(machines.current, old, "the one machine it had is where calls go")
        vault.failWrites = true
        machines.add(mac)
        XCTAssertEqual(vault.stored[""], old, "a write that fails leaves the old pairing in place")
        vault.failWrites = false
        machines.add(mac)
        XCTAssertNil(vault.stored[""])
        XCTAssertEqual(machines.ordered, [mac])
    }

    func testAddingKeepsTheOthersAndTheSameMachinePairedAgainReplacesItsOwnEntry() {
        let (machines, vault, choice) = list()
        machines.add(mac)
        machines.add(kite)
        machines.add(avi)
        XCTAssertEqual(machines.ordered.map(\.label), ["studio", "kite", "avi-box"])
        XCTAssertEqual(machines.current, avi, "the one just added is where calls go")
        let kiteAgain = Pairing(host: "100.64.0.9", port: 7443, fingerprint: kite.fingerprint, key: String(repeating: "n", count: 43), id: "m2", name: "kite", via: "tailscale")
        machines.select(mac)
        machines.add(kiteAgain, current: false)
        XCTAssertEqual(machines.ordered.map(\.host), ["studio.example.ts.net", "100.64.0.9", "avi-box.example.internal"], "in its place")
        XCTAssertEqual(vault.stored.count, 3)
        XCTAssertEqual(choice.current, mac.storeKey)
    }

    func testRemovingOneKeepsTheRestAndMovesCallsToTheFirstLeft() {
        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(kite)
        machines.remove(kite)
        XCTAssertEqual(machines.ordered, [mac])
        XCTAssertEqual(machines.current, mac)
        machines.removeAll()
        XCTAssertNil(machines.current)
    }

    func testOneMachineReplacesEveryOtherAsBefore() {
        let (machines, vault, _) = list()
        machines.add(mac)
        machines.add(kite)
        machines.only(avi)
        XCTAssertEqual(machines.ordered, [avi])
        XCTAssertEqual(vault.stored.count, 1)
    }

    /// The call screen's poll read every pairing from the Keychain on the main thread every 400 ms.
    func testTheKeychainIsReadOnceUntilAWriteAndAnEmptyReadIsNotKept() {
        final class Counted: PairingVault, @unchecked Sendable {
            let base = Vault()
            var reads = 0
            func rows() -> [VaultRow] { reads += 1; return base.rows() }
            func put(_ pairing: Pairing, account: String) -> Bool { base.put(pairing, account: account) }
            func delete(_ row: VaultRow) { base.delete(row) }
        }
        let counted = Counted()
        let machines = PairedMachines(vault: CachedVault(counted), choice: Choice())
        XCTAssertNil(machines.current)
        XCTAssertNil(machines.current)
        XCTAssertEqual(counted.reads, 2, "before the first unlock the Keychain reads empty: asked again")
        machines.add(mac)
        let afterWrite = counted.reads
        for _ in 0..<5 { _ = machines.current; _ = machines.ordered }
        XCTAssertEqual(counted.reads, afterWrite + 1)
        machines.add(kite)
        XCTAssertEqual(machines.ordered.map(\.label), ["studio", "kite"], "a write is read again")
    }

    // MARK: the flow

    private struct Refused: Error {}

    private func flow(_ keeper: Keeper, several: Bool, owner: Bool = true, asked: @escaping () -> Void = {},
                      redeem: @escaping (PairingInvite) async throws -> (Pairing, String) = { _ in throw Refused() }) -> PairingFlow {
        PairingFlow(keeper: keeper, ownerCheck: { _ in asked(); return owner }, redeem: redeem, answers: { _ in nil }, several: { several })
    }

    func testWithSeveralMachinesAScanAddsBesideTheMacAfterFaceIDAndCallsGoToTheNewOne() async {
        let (machines, _, _) = list()
        machines.add(mac)
        var asked = 0
        let flow = flow(Keeper(machines: machines), several: true, asked: { asked += 1 }, redeem: { _ in (self.kite, "kite") })
        flow.scanned("pointe://pair?v=2&host=kite.example.internal&port=7443&fp=\(fp("b"))&code=ABCD-EFGH&via=host")
        XCTAssertEqual(flow.offer?.title, "Add kite.example.internal to this phone?")
        XCTAssertEqual(flow.offer?.action, "Add")
        XCTAssertTrue(flow.offer?.message.contains("The machines you have stay") == true)
        await flow.confirm()
        XCTAssertEqual(asked, 1, "a second machine needs Face ID")
        XCTAssertEqual(flow.pairings.map(\.label), ["studio", "kite"])
        XCTAssertEqual(flow.pairing, kite)
        XCTAssertEqual(flow.note?.text, "Added kite.")
    }

    func testFaceIDRefusedAddsNothing() async {
        let (machines, _, _) = list()
        machines.add(mac)
        let flow = flow(Keeper(machines: machines), several: true, owner: false, redeem: { _ in XCTFail("not redeemed"); throw Refused() })
        flow.scanned("pointe://pair?v=2&host=kite.example.internal&port=7443&fp=\(fp("b"))&code=ABCD-EFGH")
        await flow.confirm()
        XCTAssertEqual(flow.pairings, [mac])
    }

    func testWithTheFlagOffAScanStillReplacesTheMac() async {
        let (machines, _, _) = list()
        machines.add(mac)
        let flow = flow(Keeper(machines: machines), several: false, redeem: { _ in (self.kite, "kite") })
        flow.scanned("pointe://pair?v=2&host=kite.example.internal&port=7443&fp=\(fp("b"))&code=ABCD-EFGH")
        XCTAssertEqual(flow.offer?.title, "Replace your Mac studio.example.ts.net with kite.example.internal?")
        await flow.confirm()
        XCTAssertEqual(flow.pairings, [kite])
    }

    func testATapSelectsAMachineAndItsStatusNamesItWithoutMovingTheCall() async {
        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(Pairing(host: kite.host, port: 7443, fingerprint: kite.fingerprint, key: key))
        let flow = flow(Keeper(machines: machines), several: true)
        flow.select(mac)
        XCTAssertEqual(flow.pairing, mac)
        flow.learned(flow.pairings[1], id: "m2", name: "kite")
        XCTAssertEqual(flow.pairings.map(\.label), ["studio", "kite"])
        XCTAssertEqual(flow.pairing, mac, "learning a name is not a switch")
        await flow.remove(mac)
        XCTAssertEqual(flow.pairing?.label, "kite")
    }

    /// Remove the machines one by one, then a first pairing (which asks no Face ID), was the way around Unpair's Face ID.
    /// One of several goes with no check; the last one asks the owner, as Unpair does.
    func testRemovingTheLastMachineNeedsTheOwnerAndOneOfSeveralDoesNot() async {
        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(kite)
        var reasons: [String] = []
        let refused = PairingFlow(keeper: Keeper(machines: machines), ownerCheck: { reasons.append($0); return false },
                                  redeem: { _ in throw Refused() }, answers: { _ in nil }, several: { true })
        await refused.remove(kite)
        XCTAssertEqual(refused.pairings, [mac], "one of several: no Face ID")
        XCTAssertTrue(reasons.isEmpty)
        await refused.remove(mac)
        XCTAssertEqual(refused.pairings, [mac], "the last one: no Face ID, no remove")
        XCTAssertEqual(refused.pairing, mac)
        XCTAssertTrue(reasons.first?.contains("studio") == true, reasons.first ?? "the owner was not asked")

        var asked = 0
        let passed = flow(Keeper(machines: machines), several: true, asked: { asked += 1 })
        await passed.remove(mac)
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(passed.pairings, [])
        XCTAssertNil(passed.pairing)
    }

    /// Removing a machine, or unpairing the current one, hands it on with whether it was the last: its notifications go,
    /// and the other machines' stay.
    func testAMachineRemovedOrUnpairedIsHandedOnForItsNotifications() async {
        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(kite)
        var left: [(String?, Bool)] = []
        let flow = PairingFlow(keeper: Keeper(machines: machines), ownerCheck: { _ in true }, redeem: { _ in throw Refused() },
                               answers: { _ in nil }, several: { true }, left: { p, last in left.append((p.name, last)) })
        await flow.remove(kite)
        XCTAssertEqual(left.map(\.0), ["kite"])
        XCTAssertEqual(left.map(\.1), [false], "another machine is still on the phone")
        await flow.unpair()
        XCTAssertEqual(left.map(\.0), ["kite", "studio"])
        XCTAssertEqual(left.map(\.1), [false, true])
    }

    // MARK: lines and answers

    func testALineNamesItsRouteAndTheAnswerTheMachine() {
        let invite = PairingInvite(link: "pointe://pair?v=2&host=kite.example.internal&port=7443&fp=\(fp("b"))&code=ABCD-EFGH&via=host")
        XCTAssertEqual(invite?.via, "host")
        XCTAssertNil(PairingInvite(link: "pointe://pair?v=2&host=k.example&port=7443&fp=\(fp("b"))&code=ABCD-EFGH&via=carrier-pigeon")?.via)
        let p = invite?.pairing(from: ["key": key, "id": "a3f9c2d1", "name": "kite", "mac": "kite"])
        XCTAssertEqual(p?.id, "a3f9c2d1")
        XCTAssertEqual(p?.label, "kite")
        XCTAssertEqual(p?.via, "host")
        XCTAssertNil(invite?.pairing(from: ["key": key, "id": "../../etc"])?.id, "an id is a plain word or nothing")
        XCTAssertEqual(MachineCopy.route("host"), "Twingate or VPN")
    }

    func testAPairingSavedByAnOlderAppStillDecodes() throws {
        let old = try JSONEncoder().encode(["host": "studio.example.ts.net", "port": "7443", "fingerprint": fp("a"), "key": key])
        let fixed = String(data: old, encoding: .utf8)!.replacingOccurrences(of: "\"7443\"", with: "7443")
        let p = try JSONDecoder().decode(Pairing.self, from: Data(fixed.utf8))
        XCTAssertNil(p.id)
        XCTAssertEqual(p.storeKey, "fp:\(fp("a"))")
    }

    /// What the hub runs on is kept with its pairing once a status says it, so the next launch names it before any
    /// status; a pairing saved by an older app has none (the Mac's words).
    func testAMachineKeepsWhatItRunsOnAndAnOlderPairingHasNone() throws {
        var box = kite
        box.os = "linux"
        let again = try JSONDecoder().decode(Pairing.self, from: JSONEncoder().encode(box))
        XCTAssertEqual(again.os, "linux")
        XCTAssertEqual(box.using(.init(kind: "wifi", host: "192.168.1.20", port: 7443)).os, "linux", "another route is the same machine")
        let old = try JSONDecoder().decode(Pairing.self, from: Data(#"{"host": "kite.example.internal", "port": 7443, "fingerprint": "\#(fp("b"))", "key": "\#(key)"}"#.utf8))
        XCTAssertNil(old.os)

        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(kite)
        let flow = flow(Keeper(machines: machines), several: true)
        flow.select(mac)
        flow.learned(flow.pairings[1], id: "m2", name: "kite", os: "linux")
        XCTAssertEqual(flow.pairings.map(\.os), [nil, "linux"])
        XCTAssertEqual(machines.ordered.map(\.os), [nil, "linux"], "kept in the store, for the next launch")
        XCTAssertEqual(flow.pairing, mac, "learning what it runs on is not a switch")
        flow.learned(flow.pairings[1], id: "m2", name: "kite")
        XCTAssertEqual(flow.pairings[1].os, "linux", "a status that names no OS keeps the one learned")
    }

    /// With one machine (not several), the call's own poll keeps what the hub runs on (PhoneTalk.learnedOS): the
    /// current pairing stays current with its key, is not written twice, and the row an older app saved under no
    /// account is moved to the machine's own, as `add` does.
    func testOneMachineLearnsItsOSFromTheCallAndStaysTheOneCurrentEntry() {
        let (machines, vault, _) = list()
        let old = Pairing(host: mac.host, port: 7443, fingerprint: mac.fingerprint, key: key)  // saved by an older app
        vault.stored[""] = old
        let flow = flow(Keeper(machines: machines), several: false)
        XCTAssertEqual(flow.pairing, old)
        flow.learned(flow.pairing!, id: nil, name: nil, os: "linux")
        XCTAssertEqual(Array(vault.stored.keys), [old.storeKey], "one row, under the machine's own account")
        XCTAssertEqual(vault.stored[old.storeKey]?.key, key)
        XCTAssertEqual(vault.stored[old.storeKey]?.os, "linux")
        XCTAssertEqual(flow.pairings.count, 1)
        XCTAssertEqual(flow.pairing?.connection, old.connection, "the same machine, the same key: the call is not redialled")
        XCTAssertEqual(flow.pairing?.os, "linux")
        XCTAssertEqual(machines.current?.os, "linux", "the next launch names it before any status")
        flow.learned(flow.pairing!, id: nil, name: nil, os: "linux")
        XCTAssertEqual(vault.stored.count, 1)
    }

    // MARK: alerts across machines

    private func attention(_ id: String, origin: String?, session: String = "shop", title: String = "shop needs approval") -> API.Attention {
        API.Attention(id: id, kind: "permission", text: nil, session: session, request_id: "r1", title: title, body: "run: npm test",
                      approvable: true, quiet: false, origin: origin, action_digest: "d1")
    }

    /// A cold background wake checks the current machine alone, then the others: an id that changed between the two
    /// posted the same request twice, with sound.
    func testAnItemKeepsItsIdWhenTheOtherMachinesAnswer() {
        let studio = AlertMerge.Source(key: "id:m1", name: "studio", machineId: "m1", items: [attention("perm:s1:r1", origin: "m1/s1")])
        let kite = AlertMerge.Source(key: "id:m2", name: "kite", machineId: "m2", items: [attention("perm:s9:r9", origin: "m2/s9")])
        let alone = AlertMerge.merge([studio], named: true)
        XCTAssertEqual(alone.map(\.id), AlertMerge.merge([studio, kite]).prefix(1).map(\.id))
        XCTAssertEqual(alone.first?.via, "id:m1", "an action on it goes to studio")
        XCTAssertEqual(AlertMerge.merge([studio], named: false).first?.title, "shop needs approval", "one machine on the phone: not named")
    }

    /// An action is sent to the machine its notification names, found again after its key moved from the certificate
    /// to the id; a machine no longer here is not replaced by the current one.
    func testANotificationFindsItsMachineByEitherKeyAndNeverAnother() {
        XCTAssertEqual(PairedMachines.entry("fp:\(fp("b"))", in: [mac, kite]), kite)
        XCTAssertEqual(PairedMachines.entry("id:m2", in: [mac, kite]), kite)
        XCTAssertNil(PairedMachines.entry("id:m3", in: [mac, kite]))
    }

    func testAPromptTwoMachinesListIsOneAlertAnsweredThroughTheMachineItRunsOn() {
        let viaMac = attention("perm:n2-s1:r1", origin: "m2/s1", session: "shop kite")
        let onKite = attention("perm:s1:r1", origin: "m2/s1")
        let merged = AlertMerge.merge([.init(key: "id:m1", name: "studio", machineId: "m1", items: [viaMac]),
                                      .init(key: "id:m2", name: "kite", machineId: "m2", items: [onKite])])
        XCTAssertEqual(merged.count, 1)
        XCTAssertEqual(merged[0].via, "id:m2", "kite runs it: the answer goes there")
        XCTAssertEqual(merged[0].session, "shop", "with kite's name for it")
        XCTAssertEqual(merged[0].title, "shop needs approval · kite")
    }

    func testTwoMachinesWithTheSameSessionNameAreTwoAlerts() {
        let merged = AlertMerge.merge([.init(key: "id:m1", name: "studio", machineId: "m1", items: [attention("perm:s1:r1", origin: "m1/s1")]),
                                      .init(key: "id:m2", name: "kite", machineId: "m2", items: [attention("perm:s1:r1", origin: "m2/s1")])])
        XCTAssertEqual(merged.count, 2)
        XCTAssertEqual(Set(merged.map(\.via)), ["id:m1", "id:m2"])
    }

    func testAnOlderMachineWithNoOriginIsKeptApartByItsPairing() {
        let merged = AlertMerge.merge([.init(key: "id:m1", name: "studio", machineId: nil, items: [attention("perm:s1:r1", origin: nil)]),
                                      .init(key: "id:m2", name: "kite", machineId: nil, items: [attention("perm:s1:r1", origin: nil)])])
        XCTAssertEqual(merged.map(\.id), ["id:m1|perm:s1:r1", "id:m2|perm:s1:r1"])
    }

    func testAnAlertFromAnotherMachineGoesBackToItAndIsApprovableOnlyAsThatMachineSays() {
        var a = attention("perm:s1:r1", origin: "m2/s1")
        a.via = "id:m2"
        let off = AlertPlan.plan([a], posted: [], delivered: [], appActive: false, enabled: true, watchApprove: true, current: "id:m1")
        XCTAssertEqual(off.post.first?.category, AlertPlan.denyCategory, "the current machine's setting is not kite's")
        XCTAssertEqual(off.post.first?.machine, "id:m2")
        let on = AlertPlan.plan([a], posted: [], delivered: [], appActive: false, enabled: true, watchApprove: false, current: "id:m1",
                                watchApproveBy: ["id:m2": true])
        XCTAssertEqual(on.post.first?.category, AlertPlan.approveCategory)
        XCTAssertEqual(AlertAnswer.decision(action: AlertAnswer.approve, userInfo: ["session": "shop", "request_id": "r1", "machine": "id:m2"])?.machine, "id:m2")
    }

    // MARK: "call kite"

    func testTheHelloListsTheMachinesAndAHandoffNamesWhereToDial() throws {
        let hello = Wire.hello(device: "iPhone", machines: [["id": "m2", "name": "kite"]])
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(hello.utf8)) as? [String: Any])
        XCTAssertEqual(body["machines"] as? [[String: String]], [["id": "m2", "name": "kite"]])
        XCTAssertNil((try JSONSerialization.jsonObject(with: Data(Wire.hello(device: "iPhone").utf8)) as? [String: Any])?["machines"],
                     "one machine: the hello is as before")
        XCTAssertEqual(Call.handoff(["type": "handoff", "machine": ["id": "m2", "name": "kite"]]), "m2")
        XCTAssertEqual(Call.handoff(["type": "handoff", "machine": ["id": "", "name": "kite"]]), "kite")
        XCTAssertNil(Call.handoff(["type": "reading", "on": true]))
    }

    // MARK: routes

    func testAMachineLearnsItsOtherRoutesAndTriesThemInOrderNeverSSHOnThePhone() {
        var p = kite
        p = p.learning([.init(kind: "host", host: "kite.example.internal", port: 7443), .init(kind: "wifi", host: "192.168.1.20", port: 7443),
                        .init(kind: "ssh", host: "sam@kite.example.com", port: 7443), .init(kind: "carrier", host: "x", port: 1)])
        XCTAssertEqual(p.allRoutes.map(\.kind), ["host", "wifi", "ssh"], "its own route first, once; an unknown kind is dropped")
        XCTAssertEqual(RouteOrder.alternatives(p, ssh: false).map(\.host), ["192.168.1.20"])
        XCTAssertEqual(RouteOrder.alternatives(p, ssh: true).map(\.kind), ["wifi", "ssh"])
        let moved = p.using(.init(kind: "wifi", host: "192.168.1.20", port: 7443))
        XCTAssertEqual(moved.host, "192.168.1.20")
        XCTAssertEqual(moved.via, "wifi")
        XCTAssertEqual(moved.fingerprint, p.fingerprint, "every route ends at the same pinned certificate")
        XCTAssertEqual(moved.key, p.key)
        XCTAssertEqual(moved.allRoutes.count, 3, "the route it left stays known")
        XCTAssertEqual(MachineCopy.route("public"), "Public address")
        XCTAssertEqual(MachineCopy.route("ssh"), "SSH tunnel")
    }

    func testTheFlowKeepsLearntRoutesAndMovesAMachineToOneThatAnswersWithoutMovingTheCall() {
        let (machines, _, _) = list()
        machines.add(mac)
        machines.add(kite)
        let flow = flow(Keeper(machines: machines), several: true)
        flow.select(mac)
        flow.learned(kite, routes: [.init(kind: "wifi", host: "192.168.1.20", port: 7443)])
        XCTAssertEqual(flow.pairings[1].allRoutes.count, 2)
        flow.reroute(flow.pairings[1], to: .init(kind: "wifi", host: "192.168.1.20", port: 7443))
        XCTAssertEqual(flow.pairings[1].host, "192.168.1.20")
        XCTAssertEqual(flow.pairing, mac)
    }

    /// A Twingate blink on the machine a call is on rerouted it, and a machine added mid-call became current: either
    /// changed the call's connection, which ended the call.
    func testDuringACallTheMachineItIsOnStaysPutAndAnAddedOneGoesBeside() async {
        let (machines, _, _) = list()
        machines.add(mac)
        var live = true
        let flow = PairingFlow(keeper: Keeper(machines: machines), ownerCheck: { _ in true }, redeem: { _ in (self.kite, "kite") },
                               answers: { _ in nil }, several: { true }, live: { live })
        flow.scanned("pointe://pair?v=2&host=kite.example.internal&port=7443&fp=\(fp("b"))&code=ABCD-EFGH")
        await flow.confirm()
        XCTAssertEqual(flow.pairings.map(\.label), ["studio", "kite"])
        XCTAssertEqual(flow.pairing, mac, "the call stays on studio")
        let wifi = Pairing.Route(kind: "wifi", host: "192.168.1.10", port: 7443)
        XCTAssertFalse(flow.reroute(mac, to: wifi))
        XCTAssertTrue(flow.reroute(kite, to: wifi), "another machine still moves")
        live = false
        XCTAssertTrue(flow.reroute(mac, to: wifi))
        XCTAssertEqual(flow.pairing?.host, "192.168.1.10")
    }

    // MARK: SSH (the Mac app's)

    func testAnSSHLineKeepsItsTargetAndTheTunnelsArgumentsCarryNoOptionFromIt() {
        let invite = PairingInvite(link: "pointe://pair?v=2&host=127.0.0.1&port=7443&fp=\(fp("b"))&code=ABCD-EFGH&via=ssh&ssh=sam@kite.example.com")
        XCTAssertEqual(invite?.ssh, "sam@kite.example.com")
        XCTAssertNil(PairingInvite(link: "pointe://pair?v=2&host=127.0.0.1&port=7443&fp=\(fp("b"))&code=ABCD-EFGH&via=ssh&ssh=-oProxyCommand=evil")?.ssh,
                     "a target that starts like an option is no target")
        let p = invite?.pairing(from: ["key": key, "id": "m2", "name": "kite"])
        XCTAssertEqual(p?.ssh, "sam@kite.example.com")
        XCTAssertEqual(p?.allRoutes.first, .init(kind: "ssh", host: "sam@kite.example.com", port: 7443))
        let ssh = kite.using(.init(kind: "ssh", host: "sam@kite.example.com", port: 7443))
        XCTAssertEqual(ssh.host, "127.0.0.1")
        XCTAssertEqual(ssh.ssh, "sam@kite.example.com")
        XCTAssertEqual(ssh.through(port: 50123).base.absoluteString, "https://127.0.0.1:50123")
        XCTAssertEqual(SSHRoute.arguments(target: "sam@kite.example.com", local: 50123, remote: 7443),
                       ["-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
                        "-o", "LogLevel=ERROR", "-L", "127.0.0.1:50123:127.0.0.1:7443", "--", "sam@kite.example.com"])
        XCTAssertFalse(SSHRoute.valid("-oProxyCommand=x"))
        XCTAssertFalse(SSHRoute.valid("sam@kite;rm"))
        XCTAssertTrue(SSHRoute.valid("kite.example.com"))
    }
}
