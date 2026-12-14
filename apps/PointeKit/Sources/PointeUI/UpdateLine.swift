import PointeKit
import SwiftUI

// "Pointe was updated to 0.13.0: <subject>", once after Pointe on the Mac changes version, as the page says it: the
// version's line from CHANGELOG.md (/voice/status `changelog`), What's new on its section of the changelog on GitHub (the
// repository the app already links to, AboutCopy), and Dismiss. Each app keeps the version it last said it for; a first
// look only keeps it. On the iPhone, a line too when this app is older than Pointe on the Mac.

extension API {
    /// The running version's line from CHANGELOG.md (pointe/changelog.py).
    struct ChangelogLine: Decodable, Equatable, Sendable {
        let version: String
        let subject: String
        var anchor: String? = nil
    }
}

/// Links the app shells use, from the repository the app already links to (AboutCopy): no other host.
public enum AppLinks {
    /// The newest release on GitHub: the Mac app's download.
    public static var releases: URL { URL(string: "\(AboutCopy.repoURL)/releases/latest")! }
    public static let openReleases = "Open the release page"
}

enum UpdateCopy {
    static let whatsNew = "What's new"
    static let dismiss = "Dismiss"
    static func updated(_ version: String, _ subject: String) -> String { "Pointe was updated to \(version): \(subject)" }
    static func dismissLabel(_ version: String) -> String { "Dismiss: Pointe was updated to \(version)" }
    static func appOlder(mac: String, app: String) -> String {
        "Update the Pointe app: Pointe on your Mac is \(mac); this app is \(app). \(ProblemCopy.updateApp)"
    }
}

enum UpdateNotice {
    static let key = "pointe.updated.seen"

    struct Decision: Equatable {
        /// The line to show; nil for none.
        var line: String?
        /// The version to keep as seen now (a first look, or a version with no line); nil to keep what is kept.
        var remember: String?
    }

    static func decide(_ status: API.Status?, seen: String?) -> Decision {
        guard let version = status?.version, !version.isEmpty, version != "dev" else { return Decision() }
        let line = status?.changelog.flatMap { $0.version == version ? $0 : nil }
        guard let seen, !seen.isEmpty else { return Decision(remember: version) }  // a first look: never said
        guard seen != version else { return Decision() }
        guard let line else { return Decision(remember: version) }
        return Decision(line: UpdateCopy.updated(version, line.subject))
    }

    /// The version's section of CHANGELOG.md on GitHub.
    static func whatsNew(_ status: API.Status?) -> URL? {
        guard let anchor = status?.changelog?.anchor, !anchor.isEmpty,
              let escaped = anchor.addingPercentEncoding(withAllowedCharacters: .urlFragmentAllowed) else { return nil }
        return URL(string: "\(AboutCopy.repoURL)/blob/main/CHANGELOG.md#\(escaped)")
    }

    /// The iPhone's line when this app is older than Pointe on the Mac; nil otherwise, or for a checkout.
    static func appOlder(app: String, status: API.Status?) -> String? {
        guard let mac = status?.version, VersionCheck.compare(app: app, daemon: mac) == .appOlder else { return nil }
        return UpdateCopy.appOlder(mac: mac, app: app)
    }
}

/// The line under the call's state, with What's new and Dismiss.
struct UpdateLine: View {
    let status: API.Status?
    @AppStorage(UpdateNotice.key) private var seen = ""

    var body: some View {
        let decision = UpdateNotice.decide(status, seen: seen.isEmpty ? nil : seen)
        Group {
            if let line = decision.line, let version = status?.version {
                // One layout, the line then its two actions: a ViewThatFits here, in the call's header whose height the
                // screen measures, never settled on the iPhone and hung the app (the UI tests timed out on a query).
                VStack(alignment: .leading, spacing: 4) { content(line, version) }
                .font(.brand(.caption)).foregroundStyle(Brand.muted)
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("updateLine")
            }
        }
        .onChange(of: decision.remember, initial: true) { _, remember in if let remember { seen = remember } }
    }

    @ViewBuilder private func content(_ line: String, _ version: String) -> some View {
        Text(line).fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("updateLineText")
        HStack(spacing: 12) {
            if let url = UpdateNotice.whatsNew(status) {
                Link(UpdateCopy.whatsNew, destination: url).foregroundStyle(Brand.accent).accessibilityIdentifier("updateWhatsNew")
            }
            Button(UpdateCopy.dismiss) { seen = version }
                .buttonStyle(.plain).foregroundStyle(Brand.text)
                .accessibilityLabel(UpdateCopy.dismissLabel(version))
                .accessibilityIdentifier("updateDismiss")
        }
    }
}
