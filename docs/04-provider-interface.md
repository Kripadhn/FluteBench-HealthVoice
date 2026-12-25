# Provider interface

A speech adapter has `name`, `provider`, `model`, `local` and `transcribe(samples) -> list[Word]`. Samples are 16 kHz mono. A document adapter has the same names and `read(page) -> (words, line starts)`.

`Word` has `word`, `start`, `end`, `confidence` and `speaker`. A value the provider does not give stays empty. It is never estimated.

| Adapter | Runs | Word times | Confidence | Tested here |
|---|---|---|---|---|
| Parakeet TDT 0.6B v2 | Local | Yes | Yes | Yes |
| Whisper small.en | Local | Segment only | No | Yes |
| Whisper base.en | Local | Segment only | No | Yes |
| Deepgram Nova-3 Medical | Cloud | Yes | Yes | Mapping only. It needs a key |
| Tesseract 5 | Local | Not applicable | Per word | Yes |
| RapidOCR | Local | Not applicable | Per line | Yes |

## Adding a provider

1. Write the class in `speech.py` or `documents.py` and add it to the table at the end of the file.
2. Add its price to [`cases/prices.yaml`](../cases/prices.yaml).
3. Run `flutebench transcribe --models <name>`. A paid provider also needs `--budget-usd`.

A cloud provider receives the audio, so use it with synthetic cases only.

MedASR is not included yet, because its owner must accept the licence terms first.
