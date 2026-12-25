# FluteBench-HealthVoice

Finds where a healthcare voice or document AI system lost a critical fact, and shows how often its own checks miss one.

**Prototype.** Workflow A: from a consultation recording and a scanned referral to a prior-authorization request packet. All patients, payers and policies are synthetic. No clinician has reviewed the severity rules, so nothing here is a clinical result.

## See the results

With [Docker](https://docs.docker.com/get-docker/):

```sh
docker compose up
```

Or with [uv](https://docs.astral.sh/uv/):

```sh
uv run flutebench demo
```

Then open http://localhost:8000. Neither needs a model, a key or a graphics card, because the model outputs are saved in the repository. Scoring takes about half a minute.

## What it does

- Follows 17 facts per case through the transcript, the scan, the extracted facts and the packet.
- Names the stage where each fact changed.
- Plants known errors to test its own evaluator, and lists the misses.
- Compares three speech and two document models on clean and degraded copies of the same input.
- Checks the evidence against the payer policy in force on the request date.
- Sends anything missing, unclear or in conflict to a person.
- Fails the build if a release check fails.

## First results

Clean recordings and scans, 10 cases, Tesseract for the scans:

| Speech model | Word errors | Critical facts wrong | Correct outcome | Sent to a person | Silent critical errors |
|---|---|---|---|---|---|
| Whisper small.en | 4.0% | 16 of 120 (13%) | 5 of 10 | 7 | 1 |
| Parakeet TDT 0.6B v2 | 4.4% | 18 of 120 (15%) | 2 of 10 | 10 | 1 |
| Whisper base.en | 5.8% | 19 of 120 (16%) | 5 of 10 | 7 | 1 |

A silent critical error is a critical fact that is wrong in the packet with no warning.

- **Average accuracy hides the problem.** About 4% of words were wrong, but 13% or more of the critical facts were.
- **Facts stated in one place have no safety net.** When the side of the pain, bladder control, an earlier MRI or the examination result was changed in the transcript, the packet never noticed. When a second source had the fact, it usually did.
- **The workflow is cautious, not yet useful.** No packet was wrongly marked ready, mainly because most requests go to a person.
- **The evaluator caught all 963 planted critical errors, with 2 false alarms in 217 harmless rewordings.** This is a regression score. Its first run caught 92%, and the misses were used to correct it.

These numbers come from computer-made American voices, which mispronounce some drug names. Use them to compare models, not to predict errors in real speech. The difference between the three models is too small to rank them on ten cases.

## Run the models yourself

You need Tesseract 5 installed and about 2.5 GB of disk space. On Windows, run the download script in Git Bash.

```sh
scripts/get-models.sh
uv sync --extra models
uv run flutebench transcribe          # about 40 minutes without a graphics card
uv run flutebench gate
```

To add Deepgram, set `DEEPGRAM_API_KEY` and run:

```sh
uv run flutebench transcribe --models deepgram-nova-3-medical --budget-usd 1
```

This adapter has been checked against the documented response only, not the live service.

`FLUTE_STOP=1` stops all model calls.

## Rules for this repository

- Synthetic or openly licensed material only. Never add real patient data.
- Do not use it for diagnosis, treatment, or real authorization decisions.

## Read more

The [specifications](docs) start with [product requirements](docs/01-product-requirements.md). The method and its limits are in [evaluation engine](docs/05-evaluation-engine.md).

## Third-party models and voices

Models are downloaded, not included. The recordings were made with the Piper `libritts_r` voice, which was trained on [LibriTTS-R](http://www.openslr.org/141/) (CC BY 4.0).
