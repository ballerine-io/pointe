#if os(iOS)
import AVFAudio
import XCTest
@testable import PointeUI

/// What Apple tells, as the plain trouble the person reads. No microphone is opened and nothing is said.
@MainActor
final class AgentVoiceAppleTests: XCTestCase {
    func testACallOrSiriAndHeadphonesThatGoAreTold() {
        func note(_ name: Notification.Name, _ key: String, _ value: UInt) -> Notification { Notification(name: name, userInfo: [key: value]) }
        let call = AVAudioSession.interruptionNotification, route = AVAudioSession.routeChangeNotification
        let type = AVAudioSessionInterruptionTypeKey, reason = AVAudioSessionRouteChangeReasonKey
        let began = note(call, type, AVAudioSession.InterruptionType.began.rawValue)
        XCTAssertEqual(AgentVoiceSession.lost(began, reading: true), .interrupted(reading: true))
        XCTAssertEqual(AgentVoiceSession.lost(began, reading: false), .interrupted(reading: false))
        XCTAssertNil(AgentVoiceSession.lost(note(call, type, AVAudioSession.InterruptionType.ended.rawValue), reading: true))
        let gone = note(route, reason, AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue)
        XCTAssertEqual(AgentVoiceSession.lost(gone, reading: true), .headphones(reading: true))
        for other in [AVAudioSession.RouteChangeReason.newDeviceAvailable, .categoryChange, .override] {
            XCTAssertNil(AgentVoiceSession.lost(note(route, reason, other.rawValue), reading: true), "\(other)")
        }
    }

    func testAnObserverHearsThemWhileItIsKept() {
        var told: [AgentVoiceIssue] = []
        let watching = AgentVoiceSession.watch(reading: true) { told.append($0) }
        let began: [String: UInt] = [AVAudioSessionInterruptionTypeKey: AVAudioSession.InterruptionType.began.rawValue]
        NotificationCenter.default.post(name: AVAudioSession.interruptionNotification, object: nil, userInfo: began)
        XCTAssertEqual(told, [.interrupted(reading: true)])
        for w in watching { NotificationCenter.default.removeObserver(w) }
        NotificationCenter.default.post(name: AVAudioSession.interruptionNotification, object: nil, userInfo: began)
        XCTAssertEqual(told.count, 1)
    }

    func testTheRecognizersErrors() {
        func issue(_ domain: String, _ code: Int) -> AgentVoiceIssue { AgentVoiceAppleEars.issue(NSError(domain: domain, code: code)) }
        XCTAssertEqual(issue("kAFAssistantErrorDomain", 1110), .noSpeech)
        XCTAssertEqual(issue("kLSRErrorDomain", 201), .dictationOff)
        XCTAssertEqual(issue(NSURLErrorDomain, NSURLErrorNotConnectedToInternet), .offline)
        XCTAssertEqual(issue("kAFAssistantErrorDomain", 203), .failed)
    }
}
#endif
