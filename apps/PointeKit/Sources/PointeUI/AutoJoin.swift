/// Join every Claude Code session (auto_join.py): the Mac's setting "sessions.auto_join", on by default. On, the
/// plugin's SessionStart hook joins each Claude Code session as it starts, and keeps it the same session after a resume,
/// a /clear or a compaction. Decided on the Mac; this only shows and sets it.
/// The page's words (ui.html AUTO_JOIN_COPY) and auto_join.COPY, word for word (tests/test_auto_join_ui.py).
enum AutoJoinCopy {
    static let setting = "Join every Claude Code session"
    static let hint = "On: each Claude Code session joins Pointe as it starts, and stays the same session after a resume, a /clear or a compaction. Off: a session joins only when you run /pointe:voice in it or add it."
}
