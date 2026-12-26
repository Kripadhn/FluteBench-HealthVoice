# Provider interface

A speech adapter has `name`, `provider`, `model`, `local` and `transcribe(samples) -> list[Token]`. Samples are 16 kHz mono. A document adapter has the same names and `read(page) -> (tokens, line starts)`.

A `Token` has `text`, a `place`, a `certainty` and a `voice`. The place is a time span in a recording or a box on a page, and says whether it is exact. A value the provider does not give stays empty. It is never estimated.

| Adapter | Runs | Place | Certainty | Tested here |
|---|---|---|---|---|
| Parakeet TDT 0.6B v2 | Local | Each word | Each word | Yes |
| Whisper turbo, small.en, base.en | Local | Segment | None | Yes |
| Deepgram Nova-3 Medical | Deepgram | Each word | Each word | Mapping only |
| Azure Speech | Azure | Segment | Segment | Mapping only |
| Tesseract 5 | Local | Each word | Each word | Yes |
| RapidOCR | Local | Line | Line | Yes |
| Azure Document Intelligence | Azure | Each word | Each word | Mapping only |
| Gemini Flash | Google | None | None | Mapping only |

"Mapping only" means that the adapter was checked against the documented response and has not called the live service. That needs a key:

| Service | Set these |
|---|---|
| Deepgram | `DEEPGRAM_API_KEY` |
| Azure Speech | `AZURE_SPEECH_ENDPOINT`, `AZURE_SPEECH_KEY` |
| Azure Document Intelligence | `AZURE_DOCUMENT_ENDPOINT`, `AZURE_DOCUMENT_KEY` |
| Gemini | `GEMINI_API_KEY` |

These services receive the recording or the page, so use them with synthetic cases only. On Gemini's free tier, Google may use the content to improve its products.

## Adding a provider

1. Write the class in `speech.py` or `documents.py` and add it to the table at the end of the file.
2. Add its price to [`cases/prices.yaml`](../cases/prices.yaml).
3. Run `flutebench transcribe --models <name>`. A paid provider also needs `--budget-usd`.

MedASR is not included yet, because its owner must accept the licence terms first.
