import PointeKit
import SwiftUI

// The conversation with an agent, on the iPhone and the Mac (docs/features/direct-conversation.md; the rules and the
// words are Direct.swift's, the Mac's status decides what shows). Her name is the header, with what she is doing. Her
// words are listed as she wrote them, the sentence being said marked, and the part that is only shown under "On
// screen, not read aloud". Everything Pointe does is marked as Pointe's: a word it caught, with "Send to mika instead",
// and a request for a yes. The updates of other sessions wait in one quiet strip. Nothing here moves by itself.

/// What the conversation asks of the call.
struct DirectActions {
    /// "continue", "again", "stop" or "back": nil when the Mac did it, else its words for why not.
    let act: (String) async -> String?
    /// "Send to mika instead": the caught words, as they were said.
    let send: (String) async -> String?
    let tell: () -> Void
    let profile: () -> Void
    let settings: () -> Void
    let microphone: (String) -> Void
}

struct DirectScreen: View {
    let direct: API.Direct
    /// The agent's session, for the line under her name: her framework, and whether she answers.
    var session: API.Session? = nil
    var held: API.HeldStatus? = nil
    var hearing = ""
    var demoBadge: (() -> Void)? = nil
    let actions: DirectActions
    var headerHeight: (CGFloat) -> Void = { _ in }
    @State private var problem: String?
    @State private var busy: String?
    @AppStorage(DirectScreen.micNoticeKey) private var micDismissed = false

    static let micNoticeKey = "pointe.direct.micNotice"

    var body: some View {
        VStack(spacing: 0) {
            header
            ScrollViewReader { scroller in
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        let items = DirectRule.items(direct)
                        // With the conversation, not in the header: a header that tall left a request's card no room.
                        if direct.mic_notice == true, !micDismissed { micNotice }
                        if items.isEmpty && hearing.isEmpty {
                            Text(DirectCopy.empty).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .accessibilityIdentifier("directEmpty")
                        }
                        ForEach(items) { item in
                            switch item {
                            case .mine(let text): DirectMineBubble(text: text).accessibilityIdentifier("directMine")
                            case .reply(let reply):
                                DirectReplyCard(reply: reply, name: direct.name, refer: direct.refer,
                                                continueReading: DirectRule.isCut(reply) && DirectRule.showsContinue(direct) ? { run("continue", DirectCopy.continue) } : nil)
                            }
                        }
                        if !hearing.isEmpty {
                            DirectMineBubble(text: hearing, live: true).accessibilityIdentifier("directHearing")
                        }
                        if let caught = direct.caught { caughtLine(caught) }
                        if let problem {
                            Label(problem, systemImage: "exclamationmark.triangle.fill")
                                .font(.brand(.footnote)).foregroundStyle(Brand.accent)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier("directProblem")
                        }
                        Color.clear.frame(height: 17).id("end")  // the dock's fade reaches up over the last line
                    }
                    .padding(.horizontal, 16).padding(.top, 12)
                    .frame(maxWidth: Surface.isMac ? 760 : .infinity, alignment: .leading)
                    .frame(maxWidth: .infinity)
                }
                .defaultScrollAnchor(.bottom, for: .initialOffset)
                .onChange(of: direct.replies.last?.id) { withAnimation(.smooth(duration: 0.3)) { scroller.scrollTo("end", anchor: .bottom) } }
                .accessibilityIdentifier("directConversation")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("directScreen")
    }

    // MARK: the header: who, what she is doing, how your words reach her

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 10) {
                Button { run("back", DirectCopy.back) } label: {
                    #if os(macOS)
                    HStack(spacing: 6) {
                        Image(systemName: "chevron.left")
                        Text(DirectCopy.backToPointe)
                        Text("⌘[").foregroundStyle(Brand.dim)
                    }
                    .font(.brand(.subheadline, .medium))
                    .padding(.horizontal, 12).frame(height: 32)
                    .background(Brand.raised, in: Capsule())
                    #else
                    Image(systemName: "chevron.left").font(.brand(.subheadline, .semibold))
                        .frame(width: 36, height: 36).background(Brand.raised, in: Circle())
                        .touchTarget(width: 36, height: 36)
                    #endif
                }
                .buttonStyle(.plain)
                .backKey()
                .disabled(busy != nil)
                .accessibilityLabel(DirectCopy.backToPointe)
                .accessibilityIdentifier("directBack")
                AgentInitial(name: direct.name, size: 40)
                VStack(alignment: .leading, spacing: 1) {
                    Text(direct.name).font(.display(24)).lineLimit(1).minimumScaleFactor(0.7)
                        .readingDirection(of: direct.name)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityIdentifier("directName")
                    if let facts {
                        Text(facts).font(.brand(.caption)).foregroundStyle(Brand.muted).lineLimit(1)
                            .accessibilityIdentifier("directFacts")
                    }
                }
                Spacer(minLength: 4)
                if let demoBadge { DemoBadge(tap: demoBadge) }
                round("slider.horizontal.3", DirectCopy.profile, "directProfile", actions.profile)
                round("ellipsis", "Settings", "settingsButton", actions.settings)
            }
            .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
            stateLine
            if let line = HeldCopy.badge(held) {
                HStack(spacing: 8) {
                    Image(systemName: "tray.full").foregroundStyle(Brand.muted)
                    Text(line).foregroundStyle(Brand.muted).lineLimit(2)
                    Spacer(minLength: 8)
                    Button(HeldCopy.tell, action: actions.tell).buttonStyle(.plain)
                        .font(.brand(.footnote, .semibold)).foregroundStyle(Brand.accent)
                        .padding(.horizontal, 10).padding(.vertical, 4).background(Brand.tint, in: Capsule())
                        .accessibilityIdentifier("directHeldTell")
                }
                .font(.brand(.footnote, .medium))
                .padding(.leading, 12).padding(.trailing, 6).padding(.vertical, 6)
                .background(Brand.raised, in: Capsule())
                .overlay(Capsule().stroke(Brand.line))
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("directHeld")
            }
        }
        .padding(.horizontal, 18).padding(.top, 8).padding(.bottom, 12)
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
        .background(Brand.bg)
        .overlay(alignment: .bottom) { Rectangle().fill(Brand.line).frame(height: 1) }
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { headerHeight($0) }
    }

    /// "OpenClaw · online": her framework, and whether she answers.
    private var facts: String? {
        guard let session else { return nil }
        let parts = [DirectCopy.framework(session.harness), session.isOffline ? "offline" : "online"]
        return parts.joined(separator: " · ")
    }

    private var stateLine: some View {
        let title = DirectCopy.title(direct), sub = DirectCopy.subtitle(direct)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                StateDot(kind: direct.state == "listening" ? .steady : StateDot.kind(title: "Speaking", speaking: true),
                         tint: direct.state == "listening" ? Brand.success : Brand.orange)
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] + 3 }
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.brand(.title3)).contentTransition(.opacity)
                        .readingDirection(of: title)
                    if !sub.isEmpty {
                        Label(sub, systemImage: "wrench.adjustable").font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                            .monospacedDigit().lineLimit(2)
                    }
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(sub.isEmpty ? title : "\(title), \(sub)")
            .accessibilityAddTraits(.updatesFrequently)
            .accessibilityIdentifier("directState")
            HStack(spacing: 6) {
                if let pipe = direct.pipe_label, !pipe.isEmpty { chip(pipe, "bolt", accent: true).accessibilityIdentifier("directPipe") }
                if let length = direct.length, !length.isEmpty { chip(length.capitalized, "text.alignleft").accessibilityIdentifier("directLength") }
            }
            .padding(.leading, 18)
        }
        .motion(.easeInOut(duration: 0.2), value: title)
    }

    private func chip(_ words: String, _ symbol: String, accent: Bool = false) -> some View {
        Label(words, systemImage: symbol).labelStyle(.titleAndIcon).font(.brand(.caption, .medium)).lineLimit(1)
            .foregroundStyle(accent ? Brand.accent : Brand.muted)
            .padding(.horizontal, 9).padding(.vertical, 3)
            .background(accent ? AnyShapeStyle(Brand.tint) : AnyShapeStyle(Brand.raised), in: Capsule())
            .overlay(Capsule().stroke(accent ? Brand.orangeLine : Brand.line))
    }

    private func round(_ symbol: String, _ label: String, _ id: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.brand(.body, .semibold))
                .frame(width: 36, height: 36).background(Brand.raised, in: Circle())
                .touchTarget(width: 36, height: 36)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityIdentifier(id)
    }

    /// An open microphone with no voice lock: room talk would reach an agent that can act. Said once, with both ways out.
    private var micNotice: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(DirectCopy.mic(direct.name)).font(.brand(.footnote)).fixedSize(horizontal: false, vertical: true)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { micButtons }
                VStack(alignment: .leading, spacing: 8) { micButtons }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Brand.orangeLine))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("directMic")
    }

    @ViewBuilder private var micButtons: some View {
        Button(DirectCopy.micPtt) { actions.microphone("ptt") }.buttonStyle(.brandQuiet).controlSize(.small)
            .accessibilityIdentifier("directMicPtt")
        Button(DirectCopy.micAddressed) { actions.microphone(AddressedCopy.mode) }.buttonStyle(.brandQuiet).controlSize(.small)
            .accessibilityIdentifier("directMicAddressed")
        Button(DirectCopy.dismiss) { micDismissed = true }.buttonStyle(.plain).font(.brand(.footnote, .medium)).foregroundStyle(Brand.muted)
            .accessibilityIdentifier("directMicDismiss")
    }

    /// A catch can be wrong: what Pointe did with the words, and the way to send them to her after all.
    private func caughtLine(_ caught: API.DirectCaught) -> some View {
        let send = direct.send_instead ?? DirectCopy.sendInstead(direct.name)
        return ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: 8) { caughtParts(caught, send) }
            VStack(alignment: .leading, spacing: 6) { caughtParts(caught, send) }
        }
        .font(.brand(.footnote))
        .padding(.horizontal, 12).padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Brand.raised, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.line))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("directCaught")
    }

    @ViewBuilder private func caughtParts(_ caught: API.DirectCaught, _ send: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: "checkmark").accessibilityHidden(true)  // decoration: VoiceOver read it as "Selected"
            Text(DirectCopy.caught(caught.said, caught.did ?? caught.kind ?? "")).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("directCaughtLine")
        }
        .foregroundStyle(Brand.muted)
        Button(send) {
            busy = "send"
            Task {
                let why = await actions.send(caught.said)
                problem = why.map { DirectCopy.notReached(send, direct.name, $0) }
                busy = nil
            }
        }
        .buttonStyle(.plain).font(.brand(.footnote, .semibold)).foregroundStyle(Brand.accent)
        .disabled(busy != nil)
        .accessibilityIdentifier("directSend")
    }

    private func run(_ action: String, _ what: String) {
        busy = action
        Task {
            let why = await actions.act(action)
            problem = why.map { DirectCopy.notReached(what, direct.name, $0) }
            busy = nil
        }
    }
}

private extension View {
    /// ⌘[ is Back to Pointe on the Mac, as it is Back in any Mac app. A phone has the button.
    @ViewBuilder func backKey() -> some View {
        #if os(macOS)
        keyboardShortcut("[", modifiers: .command)
        #else
        self
        #endif
    }
}

/// The agent's initial in a circle of its own colour: with the name and the tone, a sign of who speaks that is not
/// the voice (docs/features/voices.md, "Accessibility").
struct AgentInitial: View {
    let name: String
    var size: CGFloat = 40

    static let colours: [Color] = [Color(light: 0xB56A0B, dark: 0xD9912F), Color(light: 0x2F6FD6, dark: 0x6C9BEA),
                                   Color(light: 0x12877B, dark: 0x2FAE9F), Color(light: 0x7A4BD6, dark: 0x9B76E8),
                                   Color(light: 0xB8456E, dark: 0xDB7399)]

    /// The same colour for the same name on every screen and every launch: from its first letter and its length, so
    /// names that start alike (mika, milo) or are as long (mika, luke) still tend to differ.
    static func index(_ name: String) -> Int {
        let first = Int(name.lowercased().unicodeScalars.first?.value ?? 0)
        return (first + name.count) % colours.count
    }

    var body: some View {
        Text(String(name.prefix(1)).uppercased())
            .font(.brand(size: size * 0.42, .semibold)).foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(Self.colours[Self.index(name)], in: Circle())
            .accessibilityHidden(true)
    }
}

/// The owner's words, as they were said: at the trailing side, as in the call.
struct DirectMineBubble: View {
    let text: String
    var live = false

    var body: some View {
        HStack {
            Spacer(minLength: 40)
            Text(text).font(.brand(.body)).foregroundStyle(live ? Brand.muted : Brand.text)
                .textSelection(.enabled)
                .readingDirection(of: text)
                .padding(.horizontal, 14).padding(.vertical, 10)
                .background(Brand.raised, in: RoundedRectangle(cornerRadius: 18))
                .overlay(RoundedRectangle(cornerRadius: 18).stroke(Brand.line))
                .accessibilityLabel("\(DirectCopy.yours): \(text)")
        }
    }
}

/// One reply: whose words, the said part sentence by sentence (the one being said marked, the ones not heard dimmed),
/// then what is only shown. A line of Pointe's own (she is offline, she refused) is drawn as Pointe's, never as hers.
struct DirectReplyCard: View {
    let reply: API.DirectReply
    let name: String
    let refer: String?
    var continueReading: (() -> Void)? = nil

    var body: some View {
        if reply.error == true {
            VStack(alignment: .leading, spacing: 4) {
                Text(DirectCopy.pointe).brandKicker()
                lines(reply.screen?.isEmpty == false ? reply.screen! : reply.text ?? "").foregroundStyle(Brand.muted)
            }
            .padding(.horizontal, 14).padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.lineStrong, style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("directPointe.\(reply.id)")
        } else {
            VStack(alignment: .leading, spacing: 8) {
                let said = DirectRule.said(reply)
                if !said.isEmpty || reply.silenced == true {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 6) {
                            AgentInitial(name: name, size: 18)
                            Text(DirectCopy.words(name, refer: refer)).font(.brand(.caption)).foregroundStyle(Brand.muted)
                        }
                        if !said.isEmpty {
                            let whole = said.map(\.text).joined(separator: " ")
                            Text(Self.marked(said)).font(.brand(.body)).textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                                .readingDirection(of: whole)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .accessibilityLabel(Self.spoken(said))
                                .accessibilityIdentifier("directSaid.\(reply.id)")
                        }
                        if reply.silenced == true {
                            Text(DirectCopy.silenced).font(.brand(.caption)).foregroundStyle(Brand.accent)
                                .accessibilityIdentifier("directSilenced.\(reply.id)")
                        }
                        if let continueReading {
                            Button(DirectCopy.continue, action: continueReading).buttonStyle(.brandPrimary).controlSize(.small)
                                .accessibilityIdentifier("directContinue")
                        }
                    }
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .brandCard(14)
                    .padding(.trailing, 28)
                }
                if let screen = reply.screen, !screen.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Label(DirectCopy.screen, systemImage: "display").brandKicker()
                        lines(screen)
                    }
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Brand.surface, in: RoundedRectangle(cornerRadius: 14))
                    .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.line))
                    .padding(.trailing, 28)
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("directOnScreen.\(reply.id)")
                    .environment(\.openURL, Links.openAction)
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("directReply.\(reply.id)")
            .accessibilityValue(reply.state ?? "")
        }
    }

    /// Each line in its own direction: a Hebrew line among English ones reads from the right.
    private func lines(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(text.split(separator: "\n", omittingEmptySubsequences: false).enumerated()), id: \.offset) { _, line in
                Links.text(String(line)).font(.brand(.callout)).monospacedDigit().textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .readingDirection(of: String(line))
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The said part as one text: the sentence being said in semibold with the brand's underline, the ones not heard
    /// (waiting, cut, shown only) dimmed. Never by colour alone: VoiceOver gets "Being said now" (`spoken`).
    static func marked(_ sentences: [API.DirectSentence]) -> AttributedString {
        var out = AttributedString()
        for (i, s) in sentences.enumerated() {
            var part = AttributedString(s.text + (i < sentences.count - 1 ? " " : ""))
            switch s.state {
            case "speaking":
                part.font = .brand(.body, .semibold)
                part.underlineStyle = Text.LineStyle(pattern: .solid, color: Brand.orange)
            case "heard": break
            default: part.foregroundColor = Brand.dim
            }
            out.append(part)
        }
        return out
    }

    static func spoken(_ sentences: [API.DirectSentence]) -> String {
        sentences.map { $0.state == "speaking" ? DirectCopy.now + $0.text : $0.text }.joined(separator: " ")
    }
}

/// What a voice-only control just did, and why (voice_lines.py): "keep tide quiet", "send it anyway", a request a busy
/// session did not take, a relay's read-back. The Mac's own words, as they came. A record: nothing here is a control.
struct VoiceLinesStrip: View {
    let lines: [API.VoiceLine]

    static func symbol(_ kind: String) -> String {
        switch kind {
        case "quiet": "speaker.slash"
        case "busy": "hourglass"
        case "anyway": "paperplane"
        case "relay": "arrow.left.arrow.right"
        default: "waveform"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(lines) { line in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if let label = line.session_label, !label.isEmpty { LineChip(label: label) }
                    Label(line.line, systemImage: Self.symbol(line.kind))
                        .font(.brand(.footnote)).foregroundStyle(line.kind == "busy" || line.kind == "relay" ? Brand.accent : Brand.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityLabel((line.session_label.flatMap { $0.isEmpty ? nil : LineLabel.spoken($0) } ?? "") + line.line)
                .accessibilityIdentifier("voiceLine.\(line.kind)")
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
        .background(Brand.raised, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Brand.line))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("voiceLines")
    }
}

/// "Talk to mika?": a link asked for the conversation (pointe://talk/mika). Any app or page can open a link, so it
/// only asks: a tap here enters, and nothing is sent to her until the owner speaks.
struct DirectAskSheet: View {
    let name: String
    let talk: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 16) {
            AgentInitial(name: name, size: 56)
            Text(DirectTalkCopy.ask(name)).font(.display(24)).multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("directAskTitle")
            Text(DirectTalkCopy.askWhy(name)).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            Button { dismiss(); talk() } label: {
                Label(DirectTalkCopy.talkTo(name), systemImage: "mic.fill").frame(maxWidth: .infinity)
            }
            .buttonStyle(.brandPrimary).controlSize(.large)
            .accessibilityIdentifier("directAskTalk")
            Button(DirectTalkCopy.notNow) { dismiss() }.buttonStyle(.brandQuiet).controlSize(.large)
                .accessibilityIdentifier("directAskNotNow")
        }
        .padding(24)
        .frame(maxWidth: 420)
    }
}
