import SwiftUI

/// The scoped yes (docs/features/approvals-record.md, "Yes for this session"): "yes for this session" approves the
/// request read out, and the Mac approves the exact same request again in that session, saying so each time. Each one
/// is a line on the call with one tap to stop it. Decided on the Mac (scoped_yes.py); this only shows and stops it.
extension API {
    /// One request a scoped yes approves again (the session's `approving_again` in the status).
    struct ApprovingAgain: Decodable, Equatable, Identifiable, Sendable {
        let id: String
        let request: String  // the exact request, as the card showed it
        let uses: Int        // how often it was approved again
    }
}

/// The page's words (ui.html SCOPED_COPY) and scoped_yes.COPY, word for word (tests/test_scoped_yes_ui.py).
enum ScopedYesCopy {
    static let setting = "Never approve for the whole session"
    static let hint = "Off: answer a request with “yes for this session”, and Pointe approves the exact same request again in that session, saying so each time, until the session ends, the call ends, or you say “stop approving that”. On: every request is asked."
    static let section = "Permissions"
    static let card = "Approved again for this session"
    static func uses(_ n: Int) -> String { "Approved again \(n) times" }
    static let unused = "Not needed again yet"
    static let stop = "Stop approving"
    static let failed = "Not stopped: try again."

    static func line(_ scope: API.ApprovingAgain) -> String {
        "\(card) · \(scope.uses > 0 ? uses(scope.uses) : unused)"
    }
}

/// One request a scoped yes approves again: who, how often, the exact request, and Stop.
struct ScopedYesLine: View {
    let who: String
    let scope: API.ApprovingAgain
    let stop: () async -> Bool
    @State private var busy = false
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(who, systemImage: "arrow.triangle.2.circlepath").font(.brand(.subheadline, .semibold))
            Text(ScopedYesCopy.line(scope)).font(.brand(.caption)).foregroundStyle(Brand.muted)
            Text(scope.request).font(.system(.footnote, design: .monospaced)).foregroundStyle(Brand.text)
                .lineLimit(4).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                .padding(8).background(Brand.raised, in: RoundedRectangle(cornerRadius: 8))
            Button {
                Task {
                    busy = true
                    failed = !(await stop())
                    busy = false
                }
            } label: { Text(ScopedYesCopy.stop).frame(maxWidth: .infinity) }
                .buttonStyle(.brandQuiet).disabled(busy)
                .accessibilityIdentifier("scopedYesStop")
            if failed {
                Text(ScopedYesCopy.failed).font(.brand(.caption)).foregroundStyle(Brand.accent)
                    .accessibilityIdentifier("scopedYesFailed")
            }
        }
        .padding(14)
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.line))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("scopedYes.\(scope.id)")
    }
}

extension Demo {
    /// Two requests billing/main said "yes for this session" to: one approved again three times, one not needed again yet.
    static let scopedYesJSON = """
    {"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "",
     "sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null, "harness": "claude-code",
                   "approving_again": [{"id": "5c0ffee1", "request": "Bash: Run the pricing tests\\n{\\"command\\": \\"uv run pytest -q tests/test_pricing.py\\"}", "uses": 3},
                                       {"id": "5c0ffee2", "request": "Edit\\nbilling/pricing.py", "uses": 0}]},
                  {"name": "docs", "working": false, "waiting": false, "needs": null, "harness": "opencode"}],
     "talk": \(talk)}
    """
}
