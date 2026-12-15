# Privacy

Pointe is open-source software you run yourself: a voice daemon on your own computer (a Mac or a Linux machine), and an
iPhone app that talks to that computer, or to an agent you add to it. It was built and open-sourced by Ballerine Engineering. The iPhone app is
published on the App Store from the personal Apple developer account of a Ballerine engineer. Neither Ballerine nor the
developer who publishes the iPhone app runs a server for it, and nothing in Pointe sends anything to either.

## The iPhone app

**The app collects nothing.** It has no analytics, no crash reporting, no advertising, no tracking, no third-party SDKs
and no accounts. It contacts only the computers you paired it with (a Mac or a Linux machine), at the address in each
pairing code, over TLS pinned to that computer's certificate, and the agents you added to it, at the address you typed
([below](#an-agent-you-add-to-the-iphone)). If you set up your own relay, the app reaches your
computer through it; the relay passes the encrypted bytes and cannot read them. It contacts no server of Ballerine or of
the app's publisher.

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

"Try a demo" and the sample agent use made-up data built into the app and contact no server.

Unpair this phone (in the app's menu) deletes the pairing from the phone. To revoke that phone's key on your computer as
well, unpair it from your computer's page (Settings → Phone).

### An agent you add to the iPhone

With **Connect an agent** the app talks to an OpenClaw agent itself, with no computer between. It sends what you write
to the gateway at the address you typed. **Whoever runs that agent can read what you send it**, and keeps it under
their own rules; so can the model providers they use. Your conversation is separate from other people's by default, not
private: anyone with access to the agent can open it. Ask whoever gave you the address and the token how they treat it.

| What | When | Why |
|---|---|---|
| What you write to the agent | when you send it | the agent answers it |
| The token you were given | until this iPhone is approved, and again only if its own token stops working | the gateway lets you in |
| This iPhone's public key for that agent, then the token the gateway issued to it | at each connection | the gateway knows this iPhone |
| The app's version, and that it is Pointe on an iPhone | at each connection | the gateway's list of devices |

The address, both tokens, this iPhone's private key for that agent and the list of your agents are in the Keychain, on
this iPhone only: not in iCloud, and not in a backup put on another device. The app keeps no copy of the conversation; it
reads it from the agent. The connection is encrypted and checked against the certificates iOS trusts; plain http is
accepted only for an address on your own network. Removing the last agent at an address deletes its tokens and key from
the iPhone; the conversation stays with the agent.

<!-- Talking to an agent by voice: what Apple's speech recognition hears, and where, goes here when the app has it. -->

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
