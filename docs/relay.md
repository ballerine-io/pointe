# Reach your computer from any network: the Pointe relay

**Experimental:** not yet tested on real networks; [feedback welcome](https://github.com/ballerine-io/pointe/issues).

The relay is one small process you run on a server with a public address. Your computer with Pointe (the hub) dials
out to it and keeps a connection open, so the hub needs no open port and no public address. Your phone, your Mac app
and your other machines dial the relay, and the relay joins each of them to the hub. What passes is the same TLS
session they use on Wi-Fi: it starts on the device and ends on the hub, and the device checks the hub's certificate by
its fingerprint. The relay passes the bytes and cannot read or change them.

Use it when your phone or another machine must reach the hub from networks you do not control (cellular, a hotel's
Wi-Fi, a cloud VM), and you do not want an account with a network provider on every device. On the same Wi-Fi, or with Tailscale or Twingate on both ends, you do not need it
([Connect your phone](phone.md)).

## Run the relay

You need a Linux server with a public IPv4 address and TCP port 443 open to the internet (a small VM is enough), with
Docker. No domain name and no certificate authority are needed. In a clone of this repository:

```bash
docker build -f deploy/relay/Dockerfile -t pointe-relay .
docker run -d --name pointe-relay --restart=always -p 443:8443 -v pointe-relay:/state pointe-relay
docker exec pointe-relay pointe-relay line --host 203.0.113.7
```

Put your server's public address in place of `203.0.113.7`. The last command prints one line,
`pointe://relay?v=1&host=...&port=443&fp=...&admit=...`. It holds the relay's admission secret: anyone with the line
can put their own hub on your relay. Copy it to your hub only, and do not paste it into a chat or a ticket.

The relay's limits are per client address, so it must see each client's own address. Docker on Linux with its default
bridge network passes it through; Docker Desktop and rootless Docker can show every client as one address. There, run
the container with `--network host` (and `-e POINTE_RELAY_PORT=443`, as root) instead of `-p 443:8443`.

The relay keeps its certificate and its admission secret in the `pointe-relay` volume, and nothing else. A new volume
makes a new certificate and a new secret, so the hub needs the new line, and every device needs a new code.

Without Docker, on a machine with Pointe installed: `pointe relay serve --port 443` (port 443 needs root or the
`CAP_NET_BIND_SERVICE` capability; any port works if you open it), and `pointe relay line --host <address>`.
`pointe relay health` exits 0 while it answers.

## Use it from your hub

```bash
pointe link on --relay '<the line>'
```

Pointe dials the relay, checks its certificate against the line, proves the admission secret and registers once
before it saves anything. Then the running Pointe keeps a link to the relay, and dials it again after a drop (1 second,
doubling to 30). `pointe link status` says whether the link is up, and since when. `pointe link off` stops it; your
Wi-Fi and private routes stay as they were.

The hub answers the relay on a second listener, on its own loopback address only (port 7442). That listener has its own
certificate, named `pointe` and nothing else, and before a key is proven it does not say this computer's name or
Pointe's version. It speaks TLS 1.3 only, and answers only the phone's routes (to the phone's own key, never a browser's
pairing cookie), the machine link, the two pairing requests, and an agent fleet's enrolment and connector link (the
line `pointe add fleet` writes carries the relay's route too): everything else, the page included, is "not found".

## Pair a phone or a machine through the relay

With the relay on, the codes Pointe makes carry the relay's route beside the direct ones: the phone's code (Settings,
Phone on the page, or `pointe add phone` in a terminal) and the line for a computer (`pointe add computer`, or
`pointe hub invite`). Each code carries every route to the hub, so one code works on the Wi-Fi, on a private network
and through the relay. A device tries the direct route first and the relay's when
nothing answers there. On the relay's route it checks the certificate of the hub's relay listener, which the code
names, so a device paired before the relay was on needs a new code to use it.

A device that pairs through the relay waits for you:

1. It gets its key at once, but the key opens nothing yet. The phone shows four words; `pointe node join` prints them.
2. The hub shows the same four words, with the device's name: one line on the page, an alert in the Mac app, and
   `pointe link status`.
3. If the words match, allow it: Allow on the page or in the Mac app, or `pointe link allow` (it shows the words and
   asks first). If not, Deny (or `pointe link deny`): its key is deleted.

A device not allowed within ten minutes is removed. Allow and Deny work only on the hub itself, never from a phone or
over the relay. A device paired on the Wi-Fi or a private network does not wait, as before.

## What the relay sees

The relay is on the path of every call, so this is what it can and cannot do.

It sees:

- the address of the hub and of each device that connects, when each connection starts and ends, and how many bytes
  pass each way, when. From these it can tell that a call is on and how busy it is, not what is said;
- each device's first TLS message, in clear as in any TLS connection: the TLS versions and ciphers it offers, and the
  server name it asks for (none when it dials an address);
- your hub's channel id: a hash of the hub's own relay key, the same at every connection.

It tells your hub each device's address, so the hub's limits and its lines are per device.

It does not see, and cannot change:

- anything inside a device's TLS session with the hub: audio, transcripts, session names, keys, pairing codes, words
  and approvals. TLS 1.3 also encrypts the hub's certificate, so the relay does not see that either;
- the relay's own connection to the hub carries those bytes inside a second TLS session, which the hub opens to the
  relay and checks by the relay's fingerprint.

It can drop or delay connections, or refuse them: a relay that misbehaves can stop your devices reaching the hub
through it, never reach the hub itself. A relay that tried to end the devices' TLS itself would show its own
certificate, and every device refuses that before it sends a byte, and says so. For the same reason the relay does not
work behind a company network that opens and re-signs TLS: those devices keep the direct routes.

Who may do what on the relay:

- Only a hub with the admission secret can register.
- A hub's channel belongs to the hub's key: no other hub can take it or answer its devices.
- A stranger who reaches your hub through the relay meets the hub's relay listener and its rules: a pairing request
  needs a live one-time code (single use, five minutes for a phone and ten for a machine, at most 20 wrong guesses per
  code), and a device paired that way still waits for your Allow.
- The relay tells the hub each device's address on the hub's own authenticated link (never taken from what the device
  sends), so the hub counts wrong codes and unanswered connections per device, as on its other routes, and its lines
  name that address. Devices through the relay together hold at most half of the hub's room for unanswered machine
  connections, and share one allowance of wrong codes on top of their own; past 10 wrong codes through the relay,
  theirs no longer count. A stranger's connection that sends no whole TLS record of application data (where TLS 1.3
  carries the end of the handshake) is closed within 10 seconds, and one address (an IPv6 address counts as its /64)
  holds at most 8 such connections at once. One that sends such a record, real or forged, is held until your hub's TLS
  ends it: at once for a forged record, or after the hub's own handshake time (about a minute) for a client that
  offered early data. So a stranger can still take up the relay's 64 places for your hub from three or more
  addresses, by opening connections again as they end; while that lasts your devices cannot reach the hub through
  the relay (their other routes still work). No flood can use up a code's 20 wrong guesses and cancel it.

The relay's log has the hub's address and the first characters of its channel id when a hub registers, and nothing a
device sends. It never logs the admission secret. `GET /health` on its port answers that it is up, and adds counts
(hubs and joined connections) only for a check from the relay's own machine, such as `pointe relay health`. Behind a
proxy on that same machine (one that passes port 443 on to the relay), every check comes from the relay's machine and
gets the counts.

## Limits

| What | Default |
|---|---|
| A connection's first TLS message | 10 seconds |
| The hub dials back for a device | 10 seconds |
| A joined connection with no bytes either way | closed after 5 minutes (a call sends something every 2 seconds) |
| A device's next bytes after its first message, once joined | 10 seconds (TLS sends them within a round trip) |
| Each direction of each connection | 2 Mbit/s (a call needs about 160 kbit/s) |
| Devices per hub | 64 |
| Connections from one address at once | 24 (the hub's own address: 72, for its dials back) |
| Connections from one address still being set up | 8 (a browser opens up to 6 at once) |
| New connections from one address | 240 a minute |
| Hubs on one relay | 1 |
| The hub's link | a ping every 20 seconds; dropped after 60 seconds without an answer |

An IPv6 address counts as its /64 network, since one home or server is given a whole /64.

One relay serves one hub: every device that reaches it goes to that hub. A second hub that tries to register is refused,
and its `pointe link` status says another hub already uses the relay; the first hub and its devices keep working. Run
one relay per hub.

## Not covered yet

- Pairing through Tailscale Funnel in its raw TCP mode, with no server of your own, is planned on the same hub
  listener.
- A machine tries the direct route first at every reconnect, but does not leave the relay's route while that link
  holds. The iPhone and Mac apps keep the route that answered last, as they do between Wi-Fi and Tailscale, and go back
  to the direct one when the relay's stops answering.
