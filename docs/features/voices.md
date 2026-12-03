# Voices

Pointe is a voice, so you choose how it sounds. Pointe has a voice for each language you speak, and each agent has a
voice of its own. Pointe's voice says everything Pointe writes: an approval's read-out, a status line, an error, a
summary. An agent's voice says only that agent's own words. So you know who is talking, and no agent's text can sound
like an approval request.

One vendor speaks in a call, and each vendor is good at different things. A feature your current voice does badly, or
not at all, is shown greyed, with the reason and the key that does it best. Nothing is hidden and nothing is blocked.

## Use it

| Surface | Where |
|---|---|
| The page | Settings → Voices: choose, star and hear every voice; All voices; change where voices come from |
| iPhone | Settings → Voices: choose, star and hear every voice; All voices; what is greyed and why; who sounds alike. Where voices come from is shown, and changed at the Mac |
| Mac | The same sheet, and Use beside a vendor whose key is saved: the next call speaks with it |
| Terminal | `pointe doctor` prints what your voice can do under "Voice"; `pointe key <vendor>` adds a vendor's key |

- **Who it is for.** Pointe in English, Pointe in Hebrew, and each agent. A voice is kept for the vendor it belongs
  to, so changing the vendor does not lose the choices made for another.
- **The cast.** About twelve voices a vendor, chosen to be far apart, then "All voices": the vendor's own list, with
  your own voices first where the vendor has them (ElevenLabs). Pointe clones no voice.
- **How a voice is described.** The vendor's own word for its character, then its pitch (lower, mid, higher) and pace,
  measured from one line each (`bench/voice_cast.py`). Never by gender. The measure tells voices apart; it does not say
  how a voice sounds to you.
- **Hear it first.** Each voice says a sample line in the language you chose, with the agent's name in it, at your
  speed, on the device in your hand and never into the call. You can edit the line. A preview is made by the Mac with
  your own key and the voice a call would use, and it is kept on the Mac, so hearing it again asks nobody and costs
  nothing. One costs less than a cent; a preview that costs a cent or more says so. Without that vendor's key nothing
  is sent.
- **Favourites.** A star; favourites come first.
- **A new agent** gets the voice of the cast farthest from every voice already in use.
- **Sound alike.** When two agents, or an agent and Pointe, have the same voice, or two whose measured pitch is within
  two semitones and whose pace is within a tenth, the screen says so: "personal assistant and research sound alike. In one call you may
  not tell them apart." Pick for me moves one of them far from everybody. Choosing a voice in use is never blocked.
- **A new voice is heard from the next sentence.** Nothing restarts.
- **A voice that does not speak the language.** An agent whose voice has no Hebrew (a Deepgram voice, the voice on
  this Mac) is said in Pointe's voice for that language, and the screen says why.

## What each vendor can do

One table in the code (`pointe/voice_matrix.py`) is the source for the page, both apps and `pointe doctor`.

<!-- matrix -->
| Mouth | Hebrew | Languages | Speed | Streaming | First audio p50 / p95 | Voice list | Style | Cost | Runs | In Pointe |
|---|---|---|---|---|---|---|---|---|---|---|
| ElevenLabs v4 Turbo `elevenlabs:eleven_v4_turbo` | yes, word error 0.02 | 90+ | 0.8 to 1.5, by Pointe (its own: 0.7 to 1.2) | HTTP stream | 213 / 309 ms | an API, with your own voices | audio tags in square brackets on v3 and v4; no SSML breaks there | $0.04 per 1,000 characters | cloud | yes |
| ElevenLabs v3 Conversational `elevenlabs:eleven_v3_conversational` | yes, word error 0.05 | 70+ | 0.8 to 1.5, by Pointe (its own: 0.7 to 1.2) | HTTP stream | 181 / 205 ms | an API, with your own voices | audio tags in square brackets on v3 and v4; no SSML breaks there | $0.04 per 1,000 characters | cloud | yes |
| ElevenLabs Flash v2.5 `elevenlabs:eleven_flash_v2_5` | **no**, word error 1.11 | 32 | 0.8 to 1.5, by Pointe (its own: 0.7 to 1.2) | HTTP stream | 174 / 182 ms | an API, with your own voices | SSML break tags | $0.04 per 1,000 characters | cloud | yes |
| Soniox `soniox:tts-rt-v2` | yes, word error 0.02 | 60+ | 0.8 to 1.5, by Pointe (its own: 0.7 to 1.3) | WebSocket | 301 / 326 ms | an API | tags in square brackets, in English | by tokens: about $0.70 an hour of speech; about $0.05 per 1,000 letters in Pointe's benchmark | cloud | yes |
| Gemini Flash-Lite `gemini:gemini-3.8-flash-lite-tts` | yes, word error 0.02 | 100+ | 0.8 to 1.5, by Pointe (its own: none) | one stream per reply | 441 / 534 ms | a fixed list | a style prompt and tags in angle brackets | by tokens: about $0.012 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01 | cloud | yes |
| Gemini Flash `gemini:gemini-3.8-flash-tts` | yes, word error 0.02 | 130+ | 0.8 to 1.5, by Pointe (its own: none) | one stream per reply | 733 / 961 ms | a fixed list | a style prompt and tags in angle brackets | by tokens: about $0.018 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01 | cloud | yes |
| OpenAI `openai:gpt-4o-mini-tts` | yes, word error 0.03 | Whisper's list | 0.8 to 1.5, by Pointe (its own: 0.25 to 4) | HTTP chunks | 799 / 1815 ms | a fixed list | an instructions prompt | by tokens: about $0.035 per 1,000 letters in Pointe's benchmark | cloud | yes |
| Cartesia Sonic `cartesia:sonic-3.6` | yes, by its language list | 44 | 0.8 to 1.5, by Pointe (its own: 0.6 to 1.5) | HTTP stream | not measured (first audio in under 90ms) | an API, with your own voices | SSML tags for speed, volume, emotion and breaks | one credit a character: $0.05 per 1,000 on the Pro plan, $0.038 to $0.065 past a plan's credits | cloud | yes, never run with a key |
| Deepgram Aura-2 `deepgram:aura-2` | **no**, by its language list | 7 | 0.8 to 1.5, by Pointe (its own: 0.7 to 1.5) | HTTP chunks | not measured | a fixed list | no SSML and no emotion control | $0.030 per 1,000 characters | cloud | yes, never run with a key |
| This Mac (Kokoro) `local:kokoro-mlx` | **no**, by its language list | 9 | 0.8 to 1.5, by Pointe (its own: 0.5 to 2) | a sentence at a time | 185 ms | the model's own file | none | free: it runs on this Mac | this Mac | yes |
| Azure AI Speech `azure:neural` | yes, by its language list | 100+ | 0.8 to 1.5, by Pointe (its own: 0.5 to 2) | HTTP stream | not measured | an API | SSML, with speaking styles on some voices | $15 per 1 million characters; 0.5 million free a month | cloud | no: it needs a key and a region, and two Hebrew voices are all it has; Pipecat's service for it needs Microsoft's SDK, a new dependency |
| Google Cloud Text-to-Speech `google-cloud:chirp3-hd` | yes, by its language list | he-IL: 38 voices | 0.8 to 1.5, by Pointe (its own: 0.25 to 2) | gRPC only | not measured | an API | SSML, not while streaming | $30 per 1 million characters; 1 million free a month | cloud | no: its documentation shows a service account and no plain API key, so one key is not enough; a Gemini key speaks with the same 30 voices |

First audio and word error are Pointe's own measurements (docs/benchmarks.md, "Mouth (text to speech), 2026-11-05/06"). Everything else is from each vendor's documentation, read on 2026-11-29:

- ElevenLabs v4 Turbo: https://elevenlabs.io/docs/overview/models, https://elevenlabs.io/docs/api-reference/voices/search, https://elevenlabs.io/pricing/api
- ElevenLabs v3 Conversational: https://elevenlabs.io/docs/overview/models, https://elevenlabs.io/docs/api-reference/voices/search, https://elevenlabs.io/pricing/api
- ElevenLabs Flash v2.5: https://elevenlabs.io/docs/overview/models, https://elevenlabs.io/docs/api-reference/voices/search, https://elevenlabs.io/pricing/api
- Soniox: https://docs.soniox.com/tts/models, https://docs.soniox.com/tts/concepts/supported-languages, https://docs.soniox.com/tts/concepts/speech-speed, https://soniox.com/pricing
- Gemini Flash-Lite: https://aistudio.google.com/docs/speech-generation, https://aistudio.google.com/docs/pricing
- Gemini Flash: https://aistudio.google.com/docs/speech-generation, https://aistudio.google.com/docs/pricing
- OpenAI: https://developers.openai.com/api/docs/guides/text-to-speech, https://developers.openai.com/api/docs/deprecations, https://developers.openai.com/api/docs/pricing
- Cartesia Sonic: https://docs.cartesia.ai/build-with-cartesia/tts-models/latest, https://docs.cartesia.ai/api-reference/voices/list, https://docs.cartesia.ai/build-with-cartesia/capability-guides/volume-speed-emotion, https://cartesia.ai/pricing
- Deepgram Aura-2: https://developers.deepgram.com/docs/tts-models-languages-overview, https://developers.deepgram.com/docs/tts-voice-controls, https://deepgram.com/pricing
- This Mac (Kokoro): https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md
- Azure AI Speech: https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=tts, https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech, https://prices.azure.com/api/retail/prices
- Google Cloud Text-to-Speech: https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd, https://cloud.google.com/text-to-speech/pricing, https://docs.cloud.google.com/text-to-speech/docs/create-audio-text-command-line
<!-- /matrix -->

How a voice sounds to a person is not measured for any vendor: listen and choose.

Cartesia and Deepgram speak through Pipecat's own services, with a key each (`pointe key cartesia`,
`pointe key deepgram`). Neither is chosen on its own: you choose one under Settings → Voices → Where voices come from,
and the next call speaks with it. Pointe has not run either against the vendor, so neither has a measured row, and the
screen says "not run by Pointe" beside it. Azure and Google Cloud are in the table and not built, for the reasons in
their rows.

## Greyed, with a reason and a way out

Each greyed feature says one line of reason, names the vendor that does it best, and gives the one step that is
missing:

> Hebrew voices: add an ElevenLabs key, pointe key elevenlabs

| Feature | Greyed when the voice in use |
|---|---|
| Hebrew voices | does not speak Hebrew: ElevenLabs Flash v2.5, Deepgram, the voice on this Mac |
| Speaking speed | never: Pointe makes the speed itself after the voice, 0.8× to 1.5× with the pitch kept, so every voice takes every step ([Quick settings](quick-settings.md)) |
| Read as written | starts speaking later than half a second at the median: OpenAI |
| A voice for each agent | never: every vendor takes a voice for each sentence |
| Hear a voice before you choose | has no saved key: a preview is made with your own key |
| Your own voices | has no list of voices of your own: every vendor but ElevenLabs and Cartesia |
| A voice that stays on this Mac | is a cloud voice |

The vendor suggested is the one that does the feature and starts speaking soonest in Pointe's own benchmark. A vendor
Pointe has never run with a key is suggested only after every measured one. When the key is already saved, the line
says to choose that vendor instead of asking for the key again. With "Voice stays on your Mac" on, it says to turn
that off first.

## Limits

- One vendor speaks in a call. Voices from two vendors in one call are not built: an agent's voice of another vendor
  than the one in use is said in the mouth's own voice.
- No Hebrew voice runs on this Mac: Kokoro has none.
- "All voices" on ElevenLabs is your account's own, saved and default voices, not a search of its whole shared library.
- Changing the voice by voice ("give my personal assistant another voice") is not built.
- The pitch and pace of a voice come from one English line. They are rough, and good for telling voices apart only.

## API

| | |
|---|---|
| `GET /voice/voices` | the vendor in use, `features` (each `ok` or `greyed` with `reason` and `suggest`), `vendors`, `pointe: {en, he}`, `agents`, `voices`, `favourites`, `alike`, `sample` |
| `GET /voice/voices/all` | the same, after reading the vendor's own list with your key |
| `POST /voice/voices` | one of `{"who": "pointe", "language": "he", "voice": id}`, `{"who": agent, "voice": id}`, `{"favourite": id, "on": true}`, `{"pick_for": agent}`, `{"sample": {"en": line}}`, `{"mouth": "vendor:model"}` (at the Mac only) |
| `POST /voice/voices/preview` | `{"voice": id, "language": "en", "who": agent, "speed": 1.0}`: a WAV file |

Only the owner's screens reach these: the page on the Mac, the Mac app and the owner's phone. Changing the vendor
(`mouth`) is refused off the Mac. A refusal is `{"detail": words}`.
The choices are settings (`voices.pointe`, `voices.agents`, `voices.favourites`, `voices.sample`); previews are files
in the state folder, `voice-previews/`, at most 300.
