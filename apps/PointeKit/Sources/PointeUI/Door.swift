import Foundation
import SwiftUI

/// A phone or machine that paired through the Mac's relay waits until the owner allows it on the Mac (door.py). The Mac
/// app asks with the words the device's own screen shows; the Mac answers this only from its own app and page.
extension API {
    struct LinkWaiting: Decodable, Equatable, Hashable, Sendable {
        let kind: String  // "phone", "node", or "connector" (an agent fleet's, agent_fleet.py)
        let id: String
        let name: String
        let what: String  // "phone" or "machine", as said
        let words: String
    }

    func decideLink(allow: Bool, _ w: LinkWaiting) async throws {
        let (data, response) = try await send(request(allow ? "voice/link/allow" : "voice/link/deny", method: "POST",
                                                      body: ["kind": w.kind, "id": w.id]))
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            throw Failure.status(code, String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines))
        }
    }
}

enum DoorCopy {
    static func asks(_ w: API.LinkWaiting) -> String {
        "A \(w.what) named \(w.name) asks to join \(w.kind == "connector" ? "with its fleet's token" : "through the relay")"
    }
    static func check(_ w: API.LinkWaiting) -> String { "Allow it only if it shows the words \(w.words)." }
    static let allow = "Allow"
    static let deny = "Deny"
    /// On the phone, after pairing through the relay: what to check on the Mac.
    static func paired(_ mac: String, words: String) -> String {
        "Paired with \(mac) through its relay. Allow this phone on \(mac) if it shows the words \(words)."
    }
}

/// The Mac app's ask: one alert per device that waits, Allow or Deny.
struct LinkAllowAlert: ViewModifier {
    let asking: API.LinkWaiting?
    let decide: (Bool, API.LinkWaiting) -> Void

    func body(content: Content) -> some View {
        content.alert(asking.map(DoorCopy.asks) ?? "", isPresented: .constant(asking != nil), presenting: asking) { w in
            Button(DoorCopy.allow) { decide(true, w) }.accessibilityIdentifier("linkAllow")
            Button(DoorCopy.deny, role: .destructive) { decide(false, w) }.accessibilityIdentifier("linkDeny")
        } message: { w in Text(DoorCopy.check(w)) }
    }
}
