import SwiftUI

/// Under a conversation with an agent on the iPhone itself: the words to send, typed or spoken, and the button to hold.
/// The words show here first; only Send sends them (AgentVoice).
struct AgentVoiceBar: View {
    @Bindable var voice: AgentVoice
    let name: String
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scene

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let notice = voice.notice { line(notice) }
            if !voice.hearing.isEmpty {
                Text(voice.hearing).font(.brand(.body)).foregroundStyle(Brand.muted)
                    .readingDirection(of: voice.hearing)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("agentVoiceHearing")
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField("Message \(name)", text: $voice.draft, axis: .vertical)
                    .font(.brand(.body)).lineLimit(1...6)
                    .readingDirection(of: voice.draft)
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(Brand.raised, in: RoundedRectangle(cornerRadius: 18))
                    .disabled(voice.sending)
                    .accessibilityHint(AgentVoiceCopy.field)
                    .accessibilityIdentifier("agentVoiceDraft")
                Button { Task { await voice.send() } } label: {
                    Image(systemName: "arrow.up").font(.body.weight(.semibold)).foregroundStyle(Brand.onPrimary)
                        .frame(width: 44, height: 44).background(Brand.primary, in: Circle())
                }
                .buttonStyle(.plain)
                .disabled(!canSend).opacity(canSend ? 1 : 0.35)
                .accessibilityLabel(AgentVoiceCopy.send)
                .accessibilityIdentifier("agentVoiceSend")
            }
            HStack(spacing: 8) {
                Menu {
                    Picker(AgentVoiceCopy.language, selection: $voice.language) {
                        ForEach(AgentVoiceLanguage.allCases) { Text($0.name).tag($0) }
                    }
                } label: {
                    Text(voice.language.rawValue.uppercased()).font(.brand(.footnote)).foregroundStyle(Brand.muted).frame(width: 44, height: 44)
                }
                .disabled(voice.phase != .idle)
                .accessibilityLabel(AgentVoiceCopy.language).accessibilityValue(voice.language.name)
                .accessibilityIdentifier("agentVoiceLanguage")
                talk
                Button { voice.readsAloud.toggle() } label: {
                    Image(systemName: voice.readsAloud ? "speaker.wave.2.fill" : "speaker.slash").foregroundStyle(Brand.muted).frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(voice.readsAloud ? AgentVoiceCopy.readsOn : AgentVoiceCopy.readsOff)
                .accessibilityIdentifier("agentVoiceReads")
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
        .onChange(of: scene) { _, now in if now == .background { voice.release() } }  // VoiceOver's toggle has no finger to lift
        .onDisappear { voice.leave() }
    }

    private var canSend: Bool { voice.phase == .idle && !voice.sending && !PythonText.strip(voice.draft).isEmpty }

    private var talk: some View {
        let open = voice.phase == .listening
        return Label(open ? AgentVoiceCopy.listening : voice.phase == .finishing ? AgentVoiceCopy.finishing : AgentVoiceCopy.hold,
                     systemImage: open ? "waveform" : "mic.fill")
            .font(.brand(.headline)).foregroundStyle(open ? Brand.onOrange : Brand.text)
            .frame(maxWidth: .infinity, minHeight: 52)
            .background(open ? Brand.orange : Brand.raised, in: Capsule())
            .contentShape(Capsule())
            .accessibilityElement(children: .ignore)
            .accessibilityAddTraits(.isButton)
            .ringTalk(RingTalk(talking: open, style: .hold, press: { _ in voice.press() }, release: voice.release, toggle: { _ in voice.toggle() }))
            .accessibilityHint(AgentVoiceCopy.hint)
            .accessibilityIdentifier("agentVoiceHold")
    }

    private func line(_ notice: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(notice).font(.brand(.footnote)).foregroundStyle(Brand.text).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("agentVoiceNotice")
            switch voice.issue {
            case .goesToApple:
                HStack(spacing: 20) {
                    Button(AgentVoiceCopy.agree) { voice.agree() }.accessibilityIdentifier("agentVoiceAgree")
                    Button(AgentVoiceCopy.typeInstead) { voice.dismiss() }.accessibilityIdentifier("agentVoiceType")
                }
                .font(.brand(.footnote)).tint(Brand.accent)
            #if os(iOS)
            case .micRefused, .speechRefused:
                Button(AgentVoiceCopy.openSettings) { URL(string: UIApplication.openSettingsURLString).map { openURL($0) } }
                    .font(.brand(.footnote)).tint(Brand.accent).accessibilityIdentifier("agentVoiceSettings")
            #endif
            default: EmptyView()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
