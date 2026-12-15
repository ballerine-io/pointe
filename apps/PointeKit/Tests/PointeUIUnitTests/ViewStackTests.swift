import Darwin
import SwiftUI
import XCTest
@testable import PointeKit
@testable import PointeUI

/// Every call screen renders in well under an iPhone's main-thread stack.
///
/// 0.12.0 died at launch on an iPhone (a stack overflow, 0.4 s in): building CallView's body took more than the 1 MB an
/// iPhone gives its main thread. A chain of modifiers keeps a copy of everything under it on the stack while the body
/// is built, and its chain of sixty ran over a call screen of 20 KB. The Mac and the simulator give their main thread
/// 8 MB, so nothing else saw it. This measures what a render takes: it fills the free stack under the test with a
/// pattern, renders, and reads how deep the pattern was overwritten.
@MainActor
final class ViewStackTests: XCTestCase {
    /// Half an iPhone's 1 MB in a Release build, which is what a phone runs; a Debug build's frames take about twice the
    /// room (0.12.0 measured 1.0 MB Release and 1.6 MB Debug on the Mac), so its budget is the whole 1 MB.
    #if DEBUG
    static let budget = 1024 * 1024
    #else
    static let budget = 512 * 1024
    #endif

    func testEveryCallScreenRendersInHalfAnIPhonesMainThread() throws {
        var screens: [(String, AnyView)] = Demo.Screen.allCases.compactMap { screen in
            Demo.make(screen).map { ("call \(screen)", AnyView(CallView(pairing: Demo.pairing, unpair: {}, demo: $0))) }
        }
        // A reply with links in it (Links.swift) is drawn as an AttributedString: each conversation again, with one.
        let linked = API.Turn(id: 9_999, who: "assistant", text: "Both are up: [the summary](https://docs.example.org/s) and "
                              + "https://pages.example.net/i/0123456789abcdef0123456789abcdef.", understood: nil, typed: nil, corrected: nil)
        screens += Demo.Screen.allCases.compactMap { screen in
            guard var demo = Demo.make(screen), let talk = demo.status.talk, !talk.isEmpty else { return nil }
            var status = demo.status
            status.talk = talk + [linked]
            demo = Demo(screen: demo.screen, status: status, notes: demo.notes)
            return ("call \(screen), a reply with links", AnyView(CallView(pairing: Demo.pairing, unpair: {}, demo: demo)))
        }
        let request = try XCTUnwrap(Demo.make(.request))
        screens.append(("call, a wide Mac window", AnyView(CallView(pairing: Demo.pairing, unpair: {}, demo: request).frame(width: 1100))))
        let settings = CallSettingsModel(status: request.status, prefs: nil, microphone: "ptt", talkStyle: .hold, live: true,
                                         dumping: false, driving: false, driveSuggest: false, demo: false)
        screens.append(("Settings", AnyView(CallSettingsSheet(model: settings, act: CallSettingsActions(open: { _ in })))))
        screens.append(("an agent's profile", AnyView(AgentProfileSheet(name: "mika", actions: Demo.agentProfileActions()))))
        let none = AgentBook(vault: MemoryAgentVault(), client: AgentClient(version: "1"), dial: GatewaySocket.dial, ownerCheck: { _ in false })
        let mika = PhoneAgent(name: "mika", url: "https://agent.example.com", agent: "", person: AgentConversationKey.newPerson())
        screens.append(("the first screen", AnyView(AgentsHome(book: none, computer: {}, tryDemo: {}))))
        screens.append(("connecting an agent", AnyView(ConnectAgentSheet(model: ConnectAgentModel(book: none), connected: { _ in }))))
        let lines = ConnectAgentModel(book: none)
        lines.paste("pointe://agent/openclaw?name=mika&url=https://agent.example.com\npointe://agent/openclaw?name=kite&url=https://other.example.com\nhello", outside: true)
        screens.append(("connecting several agents", AnyView(ConnectAgentSheet(model: lines, connected: { _ in }))))
        screens.append(("a conversation with an agent", AnyView(AgentTalkView(talk: AgentSample.talk()))))
        screens.append(("an agent's reply with a link", AnyView(AgentReplyCard(name: "mika", text: "Both are up:\nhttps://docs.example.org/s"))))
        screens.append(("waiting for an approval", AnyView(AgentWaitView(agent: mika, request: "req-1", device: "0011", check: {}))))
        XCTAssertGreaterThan(screens.count, 60)

        var worst = (name: "", bytes: 0)
        var worstLinked = (name: "", bytes: 0)
        for (name, view) in screens {
            let used = Self.stackUsed { _ = ImageRenderer(content: view.frame(width: 390, height: 844)).cgImage }
            XCTAssertLessThan(used, Self.budget, """
                \(name) takes \(used / 1024) KB of stack to render (budget \(Self.budget / 1024) KB). Hang sheets and \
                watchers off a view of their own and keep long chains off big views (CallView.body).
                """)
            if used > worst.bytes { worst = (name, used) }
            if name.hasSuffix("links"), used > worstLinked.bytes { worstLinked = (name, used) }
        }
        XCTAssertGreaterThan(worst.bytes, 64 * 1024, "the measure saw nothing: is the stack filled?")
        print("ViewStackTests: \(screens.count) screens, the deepest \(worst.name) at \(worst.bytes / 1024) KB")
        print("ViewStackTests: with a reply that has links, the deepest \(worstLinked.name) at \(worstLinked.bytes / 1024) KB")
    }

    /// The simulator runs a Debug build with an iPhone's main thread, so every UI test (CI's ui workflow) renders its
    /// screens in the room a phone has; without it, the simulator's 8 MB hides an overflow.
    func testTheSimulatorsDebugAppHasAnIPhonesMainThread() throws {
        let project = try Repo.text("apps/ios/Pointe.xcodeproj/project.pbxproj")
        // Xcode's debug dylib (for previews) would take the app's code, and ld refuses -stack_size for a dylib.
        let app = #"ENABLE_DEBUG_DYLIB = NO;[^}]*MARKETING_VERSION[^}]*OTHER_LDFLAGS = \(\s*"\$\(inherited\)",\s*"-Wl,-stack_size,0x100000",\s*\);[^}]*\};\s*name = "#
        XCTAssertNotNil(project.range(of: app + "Debug;", options: .regularExpression), "the app's Debug build links a 1 MB main thread")
        XCTAssertNil(project.range(of: app + "Release;", options: .regularExpression), "a phone's Release build keeps the system's own")
    }

    /// The deepest the stack goes while `work` runs on this thread, in bytes: the free stack under the caller is filled with
    /// a pattern first (to 2 MB down, the most this can report), and the lowest byte overwritten is how far it went.
    @inline(never)
    static func stackUsed(_ work: () -> Void) -> Int {
        let fill: UInt8 = 0xA5
        let top = UnsafeMutableRawPointer(pthread_get_stackaddr_np(pthread_self()))
        let bottom = top - pthread_get_stacksize_np(pthread_self())
        var marker = 0
        let here = withUnsafeMutablePointer(to: &marker) { UnsafeMutableRawPointer($0) }
        let high = here - 16 * 1024  // room for memset's own frame
        let low = max(bottom + 64 * 1024, here - 2 * 1024 * 1024)
        memset(low, Int32(fill), high - low)
        work()
        let bytes = low.assumingMemoryBound(to: UInt8.self)
        var untouched = 0
        while untouched < high - low, bytes[untouched] == fill { untouched += 1 }
        return here - (low + untouched)
    }
}
