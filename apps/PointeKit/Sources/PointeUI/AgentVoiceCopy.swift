import Foundation

/// The words of talking to an agent from the iPhone: what happened, and what still works.
enum AgentVoiceCopy {
    static let hold = "Hold to talk"
    static let listening = "Listening"
    static let finishing = "Writing your words"
    static let send = "Send"
    static let field = "Your words, to change before you send them"
    static let hint = "Hold, speak, let go. Your words show here first, and go when you tap Send. With VoiceOver, activate to start and again to stop."
    static let agree = "Use it"
    static let typeInstead = "Type instead"
    static let openSettings = "Open Settings"
    static let readsOn = "Replies are read aloud"
    static let readsOff = "Replies are not read aloud"
    static let language = "Language you speak"

    static func line(_ issue: AgentVoiceIssue) -> String {
        switch issue {
        case .micRefused: "Pointe may not use the microphone. Allow it in Settings, or type."
        case .speechRefused: "Speech Recognition is off for Pointe. Allow it in Settings, or type."
        case .speechBlocked: "Speech recognition is blocked on this iPhone by Screen Time or its manager. You can still type."
        case .noMicrophone: "The microphone did not open. Try again, or type."
        case .missing(let l): "This iPhone cannot turn \(l.name) speech into text. You can still type."
        case .offline: "Apple’s speech recognition cannot be reached. Check the connection, or type."
        case .dictationOff: "Turn on Enable Dictation in Settings, General, Keyboard, or type."
        case .noSpeech: "No words were heard. Hold and speak again, or type."
        case .tooShort: "Keep holding while you speak."
        case .tooLong: "One press takes a minute at most. Hold again to add more."
        case .interrupted(reading: false): "A call or Siri took the microphone. Hold again, or type."
        case .interrupted(reading: true): "A call or Siri stopped the reading. Tap Continue to go on."
        case .headphones(reading: false): "The headphones went away while you spoke. Check your words, or hold again."
        case .headphones(reading: true): "The headphones went away, so the reading stopped. Tap Continue to go on."
        case .onCall: "You are on a call with Pointe. Hang up to talk here."
        case .ready: "Ready. Hold to talk."
        case .failed: "The speech recognition stopped. Hold and speak again, or type."
        case .goesToApple(let l): "This iPhone cannot turn \(l.name) speech into text by itself, so what you say in \(l.name) is sent to Apple to be written down."
        case .voiceMissing(let l): "This iPhone has no \(l.name) voice, so the reply is only on the screen."
        case .notTaken(let why): why
        }
    }
}
