import SwiftUI

/// The invite to teach Pointe the owner's voice (docs/features/voice-lock.md, "The invite"). The Mac decides when it
/// shows (status `voice_invite`); the app draws it, says it was seen, and sends the answer, as the page does.
extension API {
    struct VoiceInvite: Decodable, Equatable {
        let kind: String  // "first": after the first call's hello; "fallback": a voice feature went to a screen
    }
}

/// Word for word the page's copy (INVITE_COPY in ui_voice_invite.html; tests/test_copy_parity.py).
enum VoiceInviteCopy {
    static let title = "Teach Pointe your voice?"
    static let body = "Pointe can then quote you back and keep what you ask it to remember, by voice. A spoken yes then counts only in your voice."
    static let how = "You read a few short lines aloud: about a minute. Your voiceprint stays on this Mac."
    static let fallback = "That went to the screen: Pointe does not know your voice yet. Teach it? About a minute, and it stays on this Mac."
    static let teach = "Teach my voice"
    static let notNow = "Not now"
    static let skip = "Don’t ask again"
    static let later = "Teaching your voice stays in Settings, Voice lock."
}

/// What this screen did with the Mac's offer: an answered one is hidden at once, before the Mac's next status; each kind
/// is said seen once.
struct VoiceInviteFollow: Equatable {
    private(set) var answered: Set<String> = []
    private(set) var told: Set<String> = []

    func shown(_ invite: API.VoiceInvite?) -> API.VoiceInvite? {
        guard let invite, !answered.contains(invite.kind) else { return nil }
        return invite
    }

    /// True the first time `kind` is shown here: the Mac is told it was seen.
    mutating func see(_ kind: String) -> Bool { told.insert(kind).inserted }

    mutating func answer(_ kind: String) { answered.insert(kind) }
}

/// Above the controls, like the whisper card.
struct VoiceInviteCard: View {
    let invite: API.VoiceInvite
    var problem: String? = nil
    let teach: () -> Void
    let notNow: () -> Void
    let skip: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Group {
                if invite.kind == "first" {
                    Text(VoiceInviteCopy.title).font(.brand(.subheadline, .semibold))
                    Group {
                        Text(VoiceInviteCopy.body)
                        Text(VoiceInviteCopy.how)
                    }
                    .font(.brand(.footnote)).foregroundStyle(Brand.muted)
                } else {
                    Text(VoiceInviteCopy.fallback).font(.brand(.subheadline, .semibold))
                }
                if let problem {
                    Text(problem).font(.brand(.footnote)).foregroundStyle(Brand.accent).accessibilityIdentifier("voiceInviteProblem")
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { buttons }
                VStack(alignment: .leading, spacing: 8) { buttons }
            }
            .font(.brand(.subheadline))
            // Two buttons, and never being asked again a quiet link under them, as the page draws it: Not now and Skip
            // side by side read as one.
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Button(VoiceInviteCopy.skip, action: skip).buttonStyle(.plain)
                    .font(.brand(.caption)).foregroundStyle(Brand.text).underline(color: Brand.lineStrong)
                    .accessibilityIdentifier("voiceInviteSkip")
                if invite.kind == "first" {
                    Text(VoiceInviteCopy.later).font(.brand(.caption)).foregroundStyle(Brand.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Brand.raised, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Brand.orangeLine))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("voiceInviteCard")
    }

    @ViewBuilder private var buttons: some View {
        Button(VoiceInviteCopy.teach, action: teach).buttonStyle(.brandPrimary).accessibilityIdentifier("voiceInviteTeach")
        Button(VoiceInviteCopy.notNow, action: notNow).buttonStyle(.brandQuiet).accessibilityIdentifier("voiceInviteNotNow")
    }
}
