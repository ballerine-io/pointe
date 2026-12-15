import PointeKit
import SwiftUI

/// The conversation with one agent, in text: what each side wrote, the reply as it is written, and Stop.
struct AgentTalkView: View {
    let talk: AgentTalk

    var body: some View {
        VStack(spacing: 0) {
            ScrollViewReader { scroller in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if talk.loading {
                            ProgressView().frame(maxWidth: .infinity).padding(24)
                        } else if talk.transcript.lines.isEmpty, talk.state == .online {
                            Text(AgentCopy.empty(talk.name)).font(.brand(.subheadline)).foregroundStyle(Brand.muted)
                                .fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("agentEmpty")
                        }
                        ForEach(talk.transcript.lines) { line($0) }
                        if !talk.transcript.active.isEmpty { working }
                        if let problem = talk.problem { aside(problem, "agentTalkProblem") }
                        Color.clear.frame(height: 4).id("end")
                    }
                    .padding(.horizontal, 16).padding(.top, 12)
                }
                // It follows the reply while the end is in sight, and stays where the person scrolled to.
                .defaultScrollAnchor(.bottom, for: .initialOffset)
                .defaultScrollAnchor(.bottom, for: .sizeChanges)
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: talk.transcript.lines.last { $0.who == .me }?.id) { scroller.scrollTo("end", anchor: .bottom) }
                .accessibilityIdentifier("agentConversation")
            }
            if let trouble {
                aside(trouble, "agentOffline").padding(.horizontal, 16).padding(.vertical, 6)
            }
            if talk.state == .online || !talk.transcript.lines.isEmpty {
                HStack(alignment: .bottom, spacing: 10) {
                    TypeBar(prompt: AgentCopy.prompt(talk.name), send: { talk.send($0) }, close: {})
                    talkButton
                }
                .padding(.horizontal, 16).padding(.vertical, 10)
                .background(Brand.bg)
                .overlay(alignment: .top) { Rectangle().fill(Brand.line).frame(height: 1) }
            }
        }
    }

    /// The place of the button that talks to the agent by voice, beside Send. Empty while this conversation is text only.
    private var talkButton: some View { EmptyView() }

    private var trouble: String? {
        switch talk.state {
        case .online: nil
        case .offline(let why): talk.transcript.lines.isEmpty ? why : "\(why) \(AgentCopy.reconnecting)"
        default: AgentCopy.state(talk.state)
        }
    }

    private var working: some View {
        HStack(spacing: 10) {
            ProgressView().controlSize(.small)
            Text(AgentCopy.working(talk.name)).font(.brand(.footnote)).foregroundStyle(Brand.muted)
            Spacer(minLength: 8)
            Button(AgentCopy.stop) { talk.stop() }.buttonStyle(.brandQuiet).controlSize(.small)
                .disabled(talk.state != .online)
                .accessibilityIdentifier("agentStop")
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("agentWorking")
    }

    @ViewBuilder private func line(_ line: AgentTranscript.Line) -> some View {
        switch line.who {
        case .me:
            VStack(alignment: .trailing, spacing: 4) {
                DirectMineBubble(text: line.text, live: line.state != .sent).accessibilityIdentifier("agentMine")
                if case .failed(let why) = line.state {
                    HStack(spacing: 8) {
                        Text(why).foregroundStyle(Brand.accent).accessibilityIdentifier("agentNotSent")
                        Button(AgentCopy.again) { talk.again(line) }.buttonStyle(.plain).foregroundStyle(Brand.accent).underline()
                            .disabled(talk.state != .online)
                            .accessibilityIdentifier("agentAgain")
                    }
                    .font(.brand(.footnote))
                }
            }
        case .agent: AgentReplyCard(name: talk.name, text: line.text)
        case .note: aside(line.text, "agentNote")
        }
    }

    /// Pointe's words about the conversation: never drawn as the agent's.
    private func aside(_ words: String, _ id: String) -> some View {
        Text(words).font(.brand(.footnote)).foregroundStyle(Brand.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityIdentifier(id)
    }
}

/// What the agent wrote, as it wrote it, each line in its own direction. A link opens in the browser or nowhere (Links).
struct AgentReplyCard: View {
    let name: String
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                AgentInitial(name: name, size: 18)
                Text(name).font(.brand(.caption)).foregroundStyle(Brand.muted)
            }
            ForEach(Array(text.split(separator: "\n", omittingEmptySubsequences: false).enumerated()), id: \.offset) { _, line in
                Links.text(String(line)).font(.brand(.body)).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .readingDirection(of: String(line))
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .brandCard(14)
        .padding(.trailing, 28)
        .environment(\.openURL, Links.openAction)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("agentReply")
    }
}
