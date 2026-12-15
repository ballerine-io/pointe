# Privacy

Pointe is open-source software you run yourself: a voice daemon on your own computer (a Mac or a Linux machine), and an
iPhone app that talks to that computer. It was built and open-sourced by Ballerine Engineering. The iPhone app is
published on the App Store from the personal Apple developer account of a Ballerine engineer. Neither Ballerine nor the
developer who publishes the iPhone app runs a server for it, and nothing in Pointe sends anything to either.

## The iPhone app

**The app collects nothing.** It has no analytics, no crash reporting, no advertising, no tracking, no third-party SDKs
and no accounts. It contacts only the computers you paired it with (a Mac or a Linux machine), at the address in each
pairing code, over TLS pinned to that computer's certificate. If you set up your own relay, the app reaches your
computer through it; the relay passes the encrypted bytes and cannot read them. It contacts no server of Ballerine or of
the app's publisher. Speech to an agent can go to Apple, as the paragraph on it below says.

What the app sends to your computer, and why:

| What | When | Why |
|---|---|---|
| Your voice (microphone audio) | only while a call is up and not muted | your computer turns it into commands for your coding sessions |
| What you type, corrections, and your answers to requests (Approve, Deny) | when you send them | the same |
| This iPhone's name and a per-app device identifier | when you pair | so your computer can list, name and unpair each phone |

What stays on the iPhone: the pairing (your computer's address, its certificate fingerprint and this phone's key, in
the Keychain), and your settings. Face ID is checked by iOS; the app learns only whether it passed. Motion activity (for
the Drive mode suggestion) is read on the phone, is never sent anywhere, and only if you turn the suggestion on. The
camera reads the pairing QR code and nothing else. Notifications are posted by the app itself; there is no push server.
If you turn on the voice lock, your computer learns your voiceprint from the call's audio and keeps it there.

**Speaking to an agent from the iPhone itself**, with no computer in between, uses Apple's speech recognition to write
down your words while you hold to talk. You read them, and nothing goes to the agent until you tap Send. Where the iPhone
can do this by itself in the language you speak, the sound stays on the iPhone. Where it cannot (Hebrew, for example, on
iPhones whose recognition does not include it), the sound of what you say is sent to Apple: the app says so before the
first use, and records nothing until you agree. The app keeps no recording. Replies are read aloud by the iPhone's own
voice.

"Try a demo" uses made-up sample data built into the app and contacts no server.

Unpair this phone (in the app's menu) deletes the pairing from the phone. To revoke that phone's key on your computer as
well, unpair it from your computer's page (Settings → Phone).

## The Mac app

**The Mac app collects nothing** either: no analytics, no crash reporting, no accounts, no update check. It connects to
Pointe on the same Mac (`127.0.0.1`), and to any other computer you add in its Settings → Machines, over TLS pinned to
that computer's certificate or through an SSH tunnel to it. When it installs or updates Pointe, it downloads the release
from github.com, and uv and the Python packages from the hosts in
[docs/security/egress-allowlist.txt](docs/security/egress-allowlist.txt). It connects to nothing else. Your voice goes
from its microphone to the Pointe it calls only while a call is up, and from there as the next section says. On the Mac it keeps your settings
(appearance, shortcut, talk style); the page's key is read from the daemon's own file when it connects and is not stored
by the app. Touch ID is checked by macOS; the app learns only whether it passed.

## The daemon on your computer

Your computer is where your voice and your sessions are processed. It reaches the speech and language services you chose
(for example Anthropic, Google Gemini, OpenAI, Soniox or ElevenLabs) with **your own API keys**, kept in the macOS
Keychain or, on Linux, the login keyring or a key file only you can read, under your own agreements with those vendors.
On a Mac it can also run local models instead, in which case the voice does not leave the Mac. The full list of hosts
the daemon may contact, and why, is in [docs/security/egress-allowlist.txt](docs/security/egress-allowlist.txt).
`pointe doctor` asks github.com which release is the newest, one request to the address `pointe update` reads, with no
key or account in it; `POINTE_SKIP_RELEASE_CHECK=1` turns that off, and the fully local setup never asks. Neither
Ballerine nor the app publisher receives any of this traffic or has access to your computer, your keys, your audio or
your transcripts.

Transcripts, meeting notes and settings are stored on your computer, under your user account, and stay there until you
delete them.

## Children

Pointe is a developer tool and is not directed at children.

## Changes and contact

Changes to this policy are made in this file, and its history is the [commit log](https://github.com/ballerine-io/pointe/commits/main/PRIVACY.md).
Questions: open an issue at [github.com/ballerine-io/pointe](https://github.com/ballerine-io/pointe/issues), or see
[SECURITY.md](SECURITY.md) to report a security problem privately.
