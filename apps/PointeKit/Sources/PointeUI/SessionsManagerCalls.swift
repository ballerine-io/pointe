import SwiftUI

/// What the Sessions manager and a session chip's focus items do on the Mac, or to the demo's own status. Each answers
/// nil when it was done, else the words to show.
@MainActor
struct ManagerCalls {
    let api: API
    let demo: Bool
    let status: Binding<API.Status?>
    let refresh: () async -> Void

    func actions(history: @escaping (API.Session) -> Void, rename: @escaping (String, String) -> Void,
                 sideChat: SideChatActions?) -> ManagerActions {
        #if os(macOS)
        let watch: ((API.Session, Bool) async -> String?)? = { await self.watch($0, $1) }
        #else
        let watch: ((API.Session, Bool) async -> String?)? = nil
        #endif
        return ManagerActions(focus: { await self.focus($0, $1) }, quiet: { await self.quiet($0, $1) }, watch: watch,
                              departed: { await self.departed() }, reopen: { await self.reopen($0) },
                              forget: { await self.forget($0) }, history: history, rename: rename, sideChat: sideChat)
    }

    func focus(_ action: String, _ sessions: [API.Session]) async -> String? {
        if demo { status.wrappedValue = Demo.focusing(action, sessions, in: status.wrappedValue); return nil }
        return await call { try await api.focus(action, sessions) }
    }

    func quiet(_ s: API.Session, _ on: Bool) async -> String? {
        if demo { demoSet(s) { $0.quiet = on }; return nil }
        return await call { try await api.quiet(s, on: on) }
    }

    #if os(macOS)
    func watch(_ s: API.Session, _ on: Bool) async -> String? {
        if demo { demoSet(s) { $0.watching = on }; return nil }
        return await call { if on { try await api.tell(s) } else { try await api.stopTelling(s) } }
    }
    #endif

    func departed() async -> [API.Departed]? {
        if demo { return Demo.departed }
        return try? await api.sessionsPage().departed
    }

    func reopen(_ row: API.Departed) async -> String? {
        guard let key = row.reopenKey else { return nil }
        if demo { return nil }
        return await call { try await api.addSessions(["reopen": key]) }
    }

    func forget(_ row: API.Departed) async -> String? {
        if demo { return nil }
        return await call { try await api.forget(row.id) }
    }

    private func demoSet(_ s: API.Session, _ change: (inout API.Session) -> Void) {
        guard let i = status.wrappedValue?.sessions.firstIndex(where: { $0.name == s.name }) else { return }
        change(&status.wrappedValue!.sessions[i])
    }

    private func call(_ work: () async throws -> Void) async -> String? {
        do {
            try await work()
        } catch API.Failure.status(404, let detail) where detail.hasPrefix("HTTP") {
            return SessionsManagerCopy.older
        } catch API.Failure.status(_, let detail) {
            return detail.hasPrefix("HTTP") ? SessionsManagerCopy.notReached : CallView.sentence(detail)
        } catch {
            return SessionsManagerCopy.notReached
        }
        await refresh()
        return nil
    }
}

extension SessionsManagerCopy {
    static let older = "Pointe on the Mac does not know this yet: update it."
}

// MARK: the demo (`-demo sessionsManager`, `someSessions`, `focusHistory`, `sessionLabels`): every name is made up

extension Demo {
    /// The sessions of the manager's pictures: two in focus, one kept quiet, one on another machine that needs you, each
    /// with the short label of its work; `sessionLabels` is the same call in All sessions.
    static func focusJSON(_ screen: Screen) -> String {
        let now = Date().timeIntervalSince1970
        let labels = ["d-bill": "retry on failed charges", "d-shop": "idempotency key header", "d-docs": "changelog for 0.13",
                      "d-quarry": "unified api hardening", "d-herm": "nightly data export"]
        let focus = screen == .focusHistory ? #"[{"id": "d-bill", "name": "billing"}]"#
            : screen == .sessionLabels ? "[]" : #"[{"id": "d-bill", "name": "billing"}, {"id": "d-shop", "name": "shop"}]"#
        let mode = screen == .focusHistory ? "session" : "orchestrator"
        let inFocus = { (id: String) in screen == .focusHistory ? id == "d-bill" : screen == .sessionLabels ? false : ["d-bill", "d-shop"].contains(id) }
        let about = { (id: String) in #""about": ["\#(id)"], "session_id": "\#(id)", "session_label": "\#(labels[id] ?? "")""# }
        return """
        {"active": "billing", "connected": true, "mode": "\(mode)", "polish": false, "hearing": "", "watching": 1,
         "show_on_phone": \(screen == .focusHistory),
         "focus": \(focus), "mode_shown": "\(screen == .focusHistory ? "One session" : screen == .sessionLabels ? "All sessions" : "Some sessions")",
         "machines": [{"id": "hub", "name": "studio", "here": true, "os": "macos", "online": true, "sessions": 3, "need": 1},
                      {"id": "n1", "name": "devbox", "os": "linux", "online": true, "sessions": 2, "need": 1, "rtt_ms": 38}],
         "sessions": [
          {"id": "d-bill", "name": "billing", "harness": "claude-code", "working": false, "waiting": true,
           "request": "Bash: Push the branch\\n{\\"command\\": \\"git push origin main\\"}", "request_id": "dm1",
           "voice_can_approve": true, "machine": "", "online": true, "in_focus": \(inFocus("d-bill")),
           "last_active_at": \(now - 20), "quiet": false, "on_hold": false, "watching": true, "label": "\(labels["d-bill"]!)"},
          {"id": "d-shop", "name": "shop", "harness": "codex", "working": true, "waiting": false, "machine": "", "online": true,
           "in_focus": \(inFocus("d-shop")), "last_active_at": \(now - 130), "quiet": false, "on_hold": false, "watching": false,
           "label": "\(labels["d-shop"]!)"},
          {"id": "d-docs", "name": "docs", "harness": "claude-code", "working": false, "waiting": false, "machine": "", "online": true,
           "in_focus": false, "last_active_at": \(now - 2460), "quiet": true, "on_hold": false, "watching": false,
           "label": "\(labels["d-docs"]!)"},
          {"id": "d-quarry", "name": "quarry", "harness": "opencode", "working": false, "waiting": false,
           "needs": "Asked which branch to use.", "machine": "devbox", "online": true, "in_focus": false,
           "last_active_at": \(now - 380), "quiet": false, "on_hold": false, "label": "\(labels["d-quarry"]!)"},
          {"id": "d-herm", "name": "hermes", "harness": "hermes", "working": false, "waiting": false, "machine": "devbox",
           "online": true, "in_focus": false, "last_active_at": \(now - 86400 - 1800), "quiet": false, "on_hold": false,
           "label": "\(labels["d-herm"]!)"}],
         "talk": [
          {"id": 30, "who": "user", "text": "how are the tests in shop", "at": \(now - 600), \(about("d-shop"))},
          {"id": 31, "who": "bot", "text": "shop is running them now: 212 passed so far.", "at": \(now - 598), \(about("d-shop"))},
          {"id": 32, "who": "bot", "text": "quarry asks which branch to use.", "at": \(now - 380), \(about("d-quarry"))},
          {"id": 33, "who": "user", "text": "billing, push the retry fix when the tests pass", "at": \(now - 200), \(about("d-bill"))},
          {"id": 34, "who": "bot", "text": "Sent to billing.", "at": \(now - 199), \(about("d-bill"))},
          {"id": 35, "who": "bot", "text": "billing wants to push to main.", "at": \(now - 20), \(about("d-bill"))}]}
        """
    }

    /// What /voice/history would answer for the demo's focus: billing's own reply with Pointe's report folded under it, a
    /// prompt typed in its terminal, and shop's reply; earlier pages end after one more.
    static func historyPage(_ ids: [String], before: String?) -> API.HistoryPage {
        let now = Date().timeIntervalSince1970
        let older = [API.HistoryEntry(key: "d:c:1", at: now - 7200, who: "you", session: "billing", session_id: "d-bill", session_label: "retry on failed charges", via: "voice",
                                      text: "billing, add a retry to the charge call")]
        guard before == nil else { return API.HistoryPage(entries: ids.contains("d-bill") ? older : [], before: nil) }
        let entries = [
            API.HistoryEntry(key: "d:r:bill:1", at: now - 3600, who: "agent", session: "billing", session_id: "d-bill", session_label: "retry on failed charges", via: "report",
                             text: "Added three retries with backoff to the charge call. The tests pass.",
                             folded: [API.Folded(who: "pointe", text: "billing added the retries; the tests pass.")]),
            API.HistoryEntry(key: "d:t:bill:2", at: now - 3000, who: "terminal", session: "billing", session_id: "d-bill", session_label: "retry on failed charges", via: "terminal",
                             text: "also log each retry with its attempt number"),
            API.HistoryEntry(key: "d:r:shop:1", at: now - 900, who: "agent", session: "shop", session_id: "d-shop", session_label: "idempotency key header", via: "report",
                             text: "The idempotency key now goes in the Idempotency-Key header."),
        ].filter { $0.session_id.map(ids.contains) ?? false }
        return API.HistoryPage(entries: entries, before: ids.contains("d-bill") ? "d:older" : nil)
    }

    static let departed = [
        API.Departed(id: "d-lant", name: "lantern", harness: "claude-code", machine: "", left_at: Date().timeIntervalSince1970 - 5400,
                     can_reopen: true, reopen: "demo-lantern"),
    ]

    /// /voice/focus on the demo's own status: the set, its flags, and the wire's mode as the Mac derives it.
    static func focusing(_ action: String, _ picked: [API.Session], in status: API.Status?) -> API.Status? {
        guard var status else { return nil }
        var entries = status.focus ?? []
        let named = picked.map { API.FocusEntry(id: $0.ref, name: $0.name) }
        switch action {
        case "set": entries = named
        case "add": entries += named.filter { !entries.contains($0) }
        case "remove": entries.removeAll { e in named.contains { $0.id == e.id } }
        default: entries = []
        }
        entries = Array(entries.prefix(Focus.most))
        status.focus = entries
        status.mode = entries.count == 1 ? "session" : "orchestrator"
        if entries.count == 1 { status.active = entries[0].name }
        for i in status.sessions.indices { status.sessions[i].in_focus = entries.contains { $0.id == status.sessions[i].ref } }
        return status
    }
}
