import SwiftUI

/// What was said, oldest first, and what you are saying now as the last bubble. Your turns can be tapped to fix a word.
struct ConversationView: View {
    let turns: [API.Turn]
    let polish: Bool
    let hearing: String
    var draft: String? = nil  // push to talk: the hearing is a press's words, not sent yet (TalkDraft)
    var large = false  // whisper mode: the words heard so far, big enough to check before they are acted on
    var placeholder = true  // false while the Connect stage stands where the words will be (no call up yet)
    var outgoing: [Outbox.Line] = []  // typed lines on their way: shown at once, under the conversation
    var retry: (String) -> Void = { _ in }
    /// The lines to show instead of every turn: in focus, with the sessions' history merged in; with labels, each with
    /// its session's chip (ConversationRows).
    var rows: [ConversationRow]? = nil
    /// The rows are a focus's: empty, it says the sessions in focus have said nothing yet.
    var inFocus = false
    /// Earlier messages, while the Mac has older history for the focus.
    var earlier: (() async -> Void)? = nil
    /// Show all on a history entry the Mac cut.
    var showAll: (API.HistoryEntry) async -> Void = { _ in }
    let edit: (API.Turn) -> Void
    @Namespace private var speech
    @State private var loadingEarlier = false

    private var shown: [ConversationRow] { rows ?? turns.map { ConversationRow(kind: .turn($0)) } }

    var body: some View {
        let shown = shown
        if shown.isEmpty && hearing.isEmpty && outgoing.isEmpty && earlier == nil {
            if placeholder, inFocus {  // the sessions in focus have said nothing yet; the others may have
                EmptyNote(title: HistoryCopy.emptyTitle, symbol: "scope", text: HistoryCopy.emptyText).padding(.top, 40)
            } else if placeholder {
                EmptyNote(title: "Nothing said yet", symbol: "waveform",
                          text: Surface.isMac ? "Talk, or press Type to type. Click anything you said to fix it."
                                              : "Talk, or tap the keyboard to type. Tap anything you said to fix it.")
                    .padding(.top, 40)
            }
        } else {
            // Earlier messages sits over the lazy stack, not in it: a lazy stack builds only what is on screen, so the
            // button at its top was in no accessibility tree (VoiceOver, the Mac's own checks) until scrolled to.
            if let earlier {
                Button(HistoryCopy.earlier) {
                    loadingEarlier = true
                    Task { await earlier(); loadingEarlier = false }
                }
                .buttonStyle(.brandQuiet).controlSize(.small).disabled(loadingEarlier)
                .frame(maxWidth: .infinity)
                .padding(.bottom, 14)
                .accessibilityIdentifier("historyEarlier")
            }
            LazyVStack(spacing: 0) {
                ForEach(Array(shown.enumerated()), id: \.element.id) { index, row in
                    let next = index + 1 < shown.count ? shown[index + 1] : nil
                    let groupEnd = next?.speaker != row.speaker || next?.label != row.label
                    let first = index == 0 || shown[index - 1].speaker != row.speaker || shown[index - 1].label != row.label
                    VStack(alignment: row.mine ? .trailing : .leading, spacing: 3) {
                        if first, !row.chips.isEmpty {  // which sessions (LineLabel); VoiceOver reads them in the line
                            HStack(spacing: 4) {  // two, then how many more: a line about six sessions stays one line
                                ForEach(row.chips.prefix(2), id: \.self) { LineChip(label: $0) }
                                if row.chips.count > 2 { LineChip(label: "+\(row.chips.count - 2)") }
                            }
                        }
                        line(row, groupEnd: groupEnd, first: first)
                    }
                    .frame(maxWidth: .infinity, alignment: row.mine ? .trailing : .leading)
                    .padding(.bottom, groupEnd ? 14 : 4)
                    .transition(.opacity)
                }
                ForEach(outgoing) { line in
                    OutgoingBubble(line: line) { retry(line.id) }
                        .transition(.opacity)
                }
                if !hearing.isEmpty {
                    LiveBubble(text: hearing, large: large, draft: draft)
                        .matchedGeometryEffect(id: "speech", in: speech)
                        .padding(.bottom, 14)
                        .transition(.opacity)
                }
            }
            .motion(.smooth(duration: 0.35), value: shown.last?.id)
            .motion(.smooth(duration: 0.2), value: outgoing)
            .motion(.smooth(duration: 0.35), value: hearing.isEmpty)
            .environment(\.openURL, Links.openAction)
        }
    }

    @ViewBuilder
    private func line(_ row: ConversationRow, groupEnd: Bool, first: Bool) -> some View {
        switch row.kind {
        case .turn(let turn):
            let newestMine = turn.mine && row.id == shown.last?.id && hearing.isEmpty
            Bubble(turn: turn, polish: polish, pending: polish && turn.id == turns.last(where: \.mine)?.id,
                   tail: groupEnd, session: first ? row.label : nil)  // said with the run's first line, as the chip shows
                // the live bubble becomes this one: same place, same shape, so it flows instead of jumping
                .matchedGeometryEffect(id: newestMine ? "speech" : "turn-\(turn.id)", in: speech)
                // with the text's own: on the Mac a line's words select by a drag, and a click still opens the fix
                .simultaneousGesture(TapGesture().onEnded { if turn.mine { edit(turn) } })
        case .entry(let entry):
            HistoryBubble(entry: entry, tail: groupEnd, session: first ? row.label : nil, showAll: showAll)
        }
    }
}

struct Bubble: View {
    let turn: API.Turn
    let polish: Bool
    var pending = false
    var tail = true
    /// Some sessions: the session it is about, said first by VoiceOver.
    var session: String? = nil
    @Environment(\.layoutDirection) private var direction

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            if turn.mine { Spacer(minLength: 56) }
            VStack(alignment: turn.mine ? Bubble.textStart(turn.text, in: direction) : .leading, spacing: 4) {
                Group {
                    if turn.mine, polish, let understood = turn.understood, understood != turn.text {
                        Text(turn.text).readingDirection(of: turn.text).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                        Text(understood).readingDirection(of: understood)
                    } else {
                        (turn.mine ? Text(turn.text) : Links.text(turn.text)).readingDirection(of: turn.text)
                    }
                }
                .selectableOnMac()
                if turn.mine && (turn.typed == true || turn.corrected == true || (pending && turn.understood == nil)) {
                    badges
                }
            }
            .font(.brand(.body))
            .lineSpacing(2)
            .multilineTextAlignment(.leading)  // your bubble sits at the right; its lines start where the text reads from
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .background(turn.mine ? Brand.raised : Brand.card, in: shape)
            .overlay(shape.stroke(Brand.line))
            .frame(maxWidth: 520, alignment: turn.mine ? .trailing : .leading)
            if !turn.mine { Spacer(minLength: 56) }
        }
        .contentShape(Rectangle())
        .contextMenu {  // right-click on the Mac, a long press on the phone
            Button(CopyCopy.copy, systemImage: "doc.on.doc") { Clipboard.copy(Self.copyText(turn, polish: polish)) }
                .accessibilityIdentifier("copyTurn")
        }
        .netProbe(turn.text)
        .accessibilityElement(children: .combine)
        .accessibilityLabel((session.map(LineLabel.spoken) ?? "") + (turn.mine ? "You: " : "Pointe: ") + (turn.understood ?? turn.text))
        .accessibilityAddTraits(.isStaticText)  // selectable text is no static text to the system: the bubble still is one
        .accessibilityHint(turn.mine ? "Double-tap to fix what was heard" : "")
        .accessibilityAction(named: CopyCopy.copy) { Clipboard.copy(Self.copyText(turn, polish: polish)) }
    }

    /// What Copy puts on the clipboard: the words the bubble reads as. With "Clean up my words" on that is the cleaned
    /// line of your own turn, not the raw one above it; the marks under a line (typed, edited) are never part of it.
    static func copyText(_ turn: API.Turn, polish: Bool) -> String {
        if turn.mine, polish, let understood = turn.understood, !understood.isEmpty { return understood }
        return turn.text
    }

    /// Where a text's lines start inside a bubble, on a screen laid out in `direction`: English on the left, Hebrew on the
    /// right, whichever side the bubble is on.
    static func textStart(_ text: String, in direction: LayoutDirection) -> HorizontalAlignment {
        TextDirection.of(text) == direction ? .leading : .trailing
    }

    private var shape: UnevenRoundedRectangle {
        let small: CGFloat = tail ? 3 : 16  // the brand's radius scale: 16 for a bubble, 3 where it points at its speaker
        return UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: turn.mine ? 16 : small,
                                      bottomTrailingRadius: turn.mine ? small : 16, topTrailingRadius: 16)
    }

    private var badges: some View {
        HStack(spacing: 6) {
            if turn.typed == true { Label("typed", systemImage: "keyboard") }
            if turn.corrected == true { Label("edited", systemImage: "pencil") }
            if pending && turn.understood == nil && turn.corrected != true { Label("cleaning up", systemImage: "wand.and.sparkles") }
        }
        .labelStyle(.titleAndIcon)
        .font(.brand(.caption2))
        .foregroundStyle(Brand.muted)
    }
}

/// Which session the lines under it are about: a small chip with the session's label, over the first line of a run.
struct LineChip: View {
    let label: String

    var body: some View {
        Text(label).font(.brand(.caption2, .semibold)).foregroundStyle(Brand.muted)
            .lineLimit(1).truncationMode(.tail)
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(Brand.raised, in: Capsule())
            .frame(maxWidth: 260, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityHidden(true)  // the line itself begins "About <label>."
    }
}

/// The conversation's Copy, on both apps.
enum CopyCopy {
    static let copy = "Copy"
}

extension View {
    /// The conversation's text selects by a drag on the Mac, as on the page. On the phone a long press is the bubble's
    /// Copy menu: iOS gives selectable text a long press of its own, and the two would fight for it.
    @ViewBuilder func selectableOnMac() -> some View {
        #if os(macOS)
        textSelection(.enabled)
        #else
        self
        #endif
    }
}

/// What you are saying right now: the last bubble in the conversation, live, until the sentence is done.
struct LiveBubble: View {
    let text: String
    var large = false
    var draft: String? = nil
    @Environment(\.layoutDirection) private var direction

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            Spacer(minLength: 56)
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "waveform").font(.brand(.callout)).foregroundStyle(Brand.accent)
                    .listeningWave()
                VStack(alignment: Bubble.textStart(text, in: direction), spacing: 2) {
                    if let draft {
                        Text(draft).font(.brand(.caption, .semibold)).foregroundStyle(Brand.accent)
                            .accessibilityIdentifier("talkDraft")
                    }
                    Text(text)
                        .readingDirection(of: text)
                        .font(large ? .brand(.title2) : .brand(.body, .medium))  // the brand has no italic: a draft is muted
                        .foregroundStyle(draft != nil ? AnyShapeStyle(Brand.muted) : AnyShapeStyle(.primary))
                        .multilineTextAlignment(.leading)
                        .contentTransition(.interpolate)
                        .motion(.easeOut(duration: 0.12), value: text)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .background(Brand.tint, in: RoundedRectangle(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).stroke(Brand.orangeLine, style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            .frame(maxWidth: 520, alignment: .trailing)
        }
        .accessibilityLabel(draft.map { "\($0): \(text)" } ?? "Hearing: \(text)")
    }
}

/// Fix what the voice heard. It is told what it heard and what you meant, and fixes anything it did on the wrong words.
struct EditTurnSheet: View {
    let turn: API.Turn
    let send: (String) async -> Bool
    @Environment(\.dismiss) private var dismiss
    @State private var text: String
    @State private var sending = false
    @State private var sent = 0
    @FocusState private var focused: Bool

    init(turn: API.Turn, send: @escaping (String) async -> Bool) {
        self.turn = turn
        self.send = send
        _text = State(initialValue: turn.text)
    }

    var body: some View {
        NavigationStack {
            ScrollView {  // at large text every word of what was heard shows: it is what the person is here to check
            VStack(alignment: .leading, spacing: 8) {  // a label sits on what it names; the two groups stand apart
                Text("Heard").brandKicker()
                Text(turn.text).readingDirection(of: turn.text).font(.brand(.callout)).foregroundStyle(Brand.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("fixHeard")
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.bottom, 12)
                Text("You meant").brandKicker()
                TextField("What you said", text: $text, axis: .vertical)
                    .lineLimit(2...6)
                    .accessibilityIdentifier("fixField")
                    .padding(12)
                    .background(Brand.card, in: RoundedRectangle(cornerRadius: 12))
                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(Brand.line))
                    .focused($focused)
                Text("If it already acted on the misheard words, it says what it did and fixes it.")
                    .font(.brand(.footnote)).foregroundStyle(Brand.muted).fixedSize(horizontal: false, vertical: true)
            }
            .padding(20)
            }
            .scrollBounceBehavior(.basedOnSize)
            .sheetTitle("Fix it")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Send") {
                        sending = true
                        Task {
                            if await send(text.trimmingCharacters(in: .whitespacesAndNewlines)) { sent += 1; dismiss() }
                            sending = false
                        }
                    }
                    .bold()
                    .disabled(sending || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || text == turn.text)
                }
            }
            .onAppear { focused = true }
            .sensoryFeedback(.success, trigger: sent)
        }
    }
}
