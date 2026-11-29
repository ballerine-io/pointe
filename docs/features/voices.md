# Voices

Pointe speaks with the voice of one vendor at a time, and each vendor is good at different things. This page says
what each can do, and how Pointe shows you what your current voice cannot.

## What each vendor can do

One table in the code (`pointe/voice_matrix.py`) is the source for the page, both apps and `pointe doctor`.

<!-- matrix -->
| Mouth | Hebrew | Languages | Speed | Streaming | First audio p50 / p95 | Voice list | Style | Cost | Runs | In Pointe |
|---|---|---|---|---|---|---|---|---|---|---|
| ElevenLabs v4 Turbo `elevenlabs:eleven_v4_turbo` | yes, word error 0.02 | 90+ | 0.7 to 1.2 | HTTP stream | 213 / 309 ms | an API, with your own voices | audio tags in square brackets on v3 and v4; no SSML breaks there | $0.04 per 1,000 characters | cloud | yes |
| ElevenLabs v3 Conversational `elevenlabs:eleven_v3_conversational` | yes, word error 0.05 | 70+ | 0.7 to 1.2 | HTTP stream | 181 / 205 ms | an API, with your own voices | audio tags in square brackets on v3 and v4; no SSML breaks there | $0.04 per 1,000 characters | cloud | yes |
| ElevenLabs Flash v2.5 `elevenlabs:eleven_flash_v2_5` | **no**, word error 1.11 | 32 | 0.7 to 1.2 | HTTP stream | 174 / 182 ms | an API, with your own voices | SSML break tags | $0.04 per 1,000 characters | cloud | yes |
| Soniox `soniox:tts-rt-v2` | yes, word error 0.02 | 60+ | 0.7 to 1.3 | WebSocket | 301 / 326 ms | an API | tags in square brackets, in English | by tokens: about $0.70 an hour of speech; about $0.05 per 1,000 letters in Pointe's benchmark | cloud | yes |
| Gemini Flash-Lite `gemini:gemini-3.8-flash-lite-tts` | yes, word error 0.02 | 100+ | style prompt only | one stream per reply | 441 / 534 ms | a fixed list | a style prompt and tags in angle brackets | by tokens: about $0.012 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01 | cloud | yes |
| Gemini Flash `gemini:gemini-3.8-flash-tts` | yes, word error 0.02 | 130+ | style prompt only | one stream per reply | 733 / 961 ms | a fixed list | a style prompt and tags in angle brackets | by tokens: about $0.018 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01 | cloud | yes |
| OpenAI `openai:gpt-4o-mini-tts` | yes, word error 0.03 | Whisper's list | 0.25 to 4 | HTTP chunks | 799 / 1815 ms | a fixed list | an instructions prompt | by tokens: about $0.035 per 1,000 letters in Pointe's benchmark | cloud | yes |
| Cartesia Sonic `cartesia:sonic-3.6` | yes, by its language list | 44 | 0.6 to 1.5 | HTTP stream | not measured (first audio in under 90ms) | an API, with your own voices | SSML tags for speed, volume, emotion and breaks | one credit a character: $0.05 per 1,000 on the Pro plan, $0.038 to $0.065 past a plan's credits | cloud | yes, never run with a key |
| Deepgram Aura-2 `deepgram:aura-2` | **no**, by its language list | 7 | 0.7 to 1.5 | HTTP chunks | not measured | a fixed list | no SSML and no emotion control | $0.030 per 1,000 characters | cloud | yes, never run with a key |
| This Mac (Kokoro) `local:kokoro-mlx` | **no**, by its language list | 9 | 0.5 to 2 | a sentence at a time | 185 ms | the model's own file | none | free: it runs on this Mac | this Mac | yes |
| Azure AI Speech `azure:neural` | yes, by its language list | 100+ | 0.5 to 2 | HTTP stream | not measured | an API | SSML, with speaking styles on some voices | $15 per 1 million characters; 0.5 million free a month | cloud | no: it needs a key and a region, and two Hebrew voices are all it has; Pipecat's service for it needs Microsoft's SDK, a new dependency |
| Google Cloud Text-to-Speech `google-cloud:chirp3-hd` | yes, by its language list | he-IL: 38 voices | 0.25 to 2 | gRPC only | not measured | an API | SSML, not while streaming | $30 per 1 million characters; 1 million free a month | cloud | no: its documentation shows a service account and no plain API key, so one key is not enough; a Gemini key speaks with the same 30 voices |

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

## Greyed, with a reason and a way out

A voice feature your current voice does badly, or not at all, is shown greyed. It is never hidden and nothing is
blocked. Each greyed feature says one line of reason, names the vendor that does it best, and gives the one step that
is missing:

> Hebrew voices: add an ElevenLabs key, pointe key elevenlabs

| Feature | Greyed when the voice in use |
|---|---|
| Hebrew voices | does not speak Hebrew: ElevenLabs Flash v2.5, Deepgram, the voice on this Mac |
| Speaking speed | has no speed number: Gemini |
| Read as written | starts speaking later than half a second at the median: OpenAI |
| A voice for each agent | never: every vendor takes a voice for each utterance |
| Hear a voice before you choose | has no saved key: a preview is made with your own key |
| Your own voices | has no list of voices of your own: every vendor but ElevenLabs and Cartesia |
| A voice that stays on this Mac | is a cloud voice |

The vendor suggested is the one that does the feature and starts speaking soonest in Pointe's own benchmark. A vendor
Pointe has never run with a key (Cartesia, Deepgram) is suggested only after every measured one, and its row says so.

`pointe doctor` prints the same lines under "Voice".
