# FluteBench-HealthVoice

Finds where a healthcare voice or document AI system lost a critical fact, and shows how often its own checks miss one.

**Prototype.** One evaluation core and three workflows:

| Workflow | From | To |
|---|---|---|
| A. Prior-authorization readiness | A consultation and a scanned referral | A request packet, checked against the payer's policy |
| B. Medication and discharge instructions | A nurse's explanation and a medication order | An instruction sheet |
| C. Ambient clinical notes | A consultation | A note where every line points to its audio |

All patients, payers and policies are synthetic. The safety rules are **AI-reviewed, not clinically reviewed**, so nothing here is a clinical result.

## See it

With [Docker](https://docs.docker.com/get-docker/):

```sh
docker compose up
```

Then open http://localhost:8000 for the results. The address of the review screen, with its access token, is printed by the `review` service.

Or with [uv](https://docs.astral.sh/uv/):

```sh
uv run flutebench demo                  # results
uv run --extra app flutebench review    # review screen
```

Neither needs a model, a key, a cloud account or a graphics card, because the model outputs are saved in the repository.

## What it does

- **Follows each critical fact** through the transcript, the scan, the extracted facts and the finished document, and names the stage where it changed.
- **Tests its own evaluator** by planting known errors, and reports sensitivity and specificity apart.
- **Keeps two decisions apart.** The release gate judges a version of the software. The case gate judges one document with [safety rules](cases/safety-rules.yaml) and stops it, sends it to a person or lets it pass.
- **Shows the evidence.** The review screen plays the recording at the right moment and outlines the line on the scan. Every decision is kept in a history that cannot be edited unnoticed.
- **Blocks a worse model.** `flutebench compare` fails when a new speech model gets a critical fact wrong that the old one had right.
- **Uses AI with limits.** A local model reads the facts and must quote its source. A different local model reviews each document and can add a concern, never clear one.

## Results

These are for computer-made voices on clean recordings, and the main speech model is `whisper-small.en`.

| | 30 open cases | 40 locked cases |
|---|---|---|
| Planted critical errors caught | 2,859 of 2,859 | 3,537 of 3,548 |
| Cases where every planted error was caught | 30 of 30 (at least 90% at 95% confidence) | 34 of 40 (at least 73%) |
| Harmless rewordings wrongly flagged | 2 of 601 | 0 of 725 |
| Documents wrongly marked ready | 0 | 0 |
| Words wrong in the transcript | 6.7% | 8.0% |
| **Critical facts wrong in the transcript** | **20%** | **24%** |
| Documents with the right outcome | 12 of 30 | 17 of 40 |
| Names, birth dates and other identifiers removed by the redactor | 335 of 335 | 410 of 455, then 441 after a fix |
| Wrong facts noticed by the AI reviewer | 30 of 30 | 37 of 40 |
| Correct documents questioned by the AI reviewer | 8 of 30 | 13 of 40 |

- Errors found in the open cases were used to correct the evaluator, so only the locked column says anything about new wording. It was scored once. [An earlier locked set](docs/05-evaluation-engine.md) of 20 cases gave 13 of 20.
- The local model that reads the facts cut the extraction errors on the locked cases from 195 to 10. The rules alone read few new wordings.
- Most documents go to a person or are stopped, because the transcript lost a critical fact. That is the safe result, and it also means that the local speech models are not good enough for unattended use.
- In the 40 locked documents, 5 critical facts were wrong with no warning on that line. None of those documents was marked ready.
- A larger general speech model hardly helps. `whisper-turbo` got 18% of the critical facts wrong on the open cases, against 20%. All the local models misspell most medicine names.
- A medical speech model helps a lot. Deepgram Nova-3 Medical got 4% wrong, as shown below.
- The redactor first missed its target of 95% on the locked cases. After a fix it reached 97%, in a second look at the same cases. On 59 harder identifiers written after the fix, its patterns removed 30, and 58 together with a local language model. That second pass takes about 2 seconds for a sentence and 20 for a long conversation. Do not use it on real patient data yet.
- Critical facts were wrong more often with Indian English voices (27%) than with American ones (17%) on the open cases. Background voices made it worse, at 59% and 27%.
- With 100 simulated users on one computer, 95% of document screens loaded within 0.004 seconds. Two workers did 1.99 times the work of one, with a fixed wait in place of a model. When a worker was killed, all 20 jobs finished, with none lost or repeated.

### A medical speech model against general ones

Critical facts wrong in the transcript, on the 30 open cases. Lower is better.

| Recording | Deepgram Nova-3 Medical | `whisper-small.en` | `whisper-turbo` | Parakeet |
|---|---|---|---|---|
| **Clean** | **4%** (13 of 355) | 20% (71) | 18% (63) | 19% (67) |
| Clean, American voices | 1% | 17% | 14% | 14% |
| Clean, Indian English voices | 11% | 27% | 26% | 31% |
| Background voices | 20% | 36% | not run | 35% |
| Phone line | 4% | 19% | not run | 21% |
| Low volume | 8% | 26% | not run | 24% |
| Medicine prescribed or tried, wrong on clean recordings | 2 of 30 | 21 of 30 | 20 of 30 | 23 of 30 |

- The voices are computer-made, and the cases are open ones. Deepgram has not been scored on the locked cases or on human voices, so expect a different number there.
- On clean recordings, 95% intervals are 1% to 6% for Deepgram and 14% to 22% for `whisper-turbo`.
- Indian English voices are still its weak point. They hold 11 of its 13 errors, including both wrong medicine names and a dose of 400 mg written as 100 mg. With background voices, 47% of their critical facts were wrong.
- 7 of the 13 errors are patient names.
- With the rules alone reading the facts, 16 of 30 documents had the right outcome, against 13 with `whisper-small.en`. None was wrongly marked ready.
- Deepgram is a cloud service, so the audio leaves your computer. The other three run locally and are free. All 91 minutes of audio cost about $0.39 at the list price, and a recording took about 0.3 seconds.

## Run the models yourself

You need Tesseract 5. The speech models need about 2.6 GB of disk space and the two language models 4.4 GB. On Windows, run the download script in Git Bash.

```sh
scripts/get-models.sh --language-models
uv sync --extra models --extra app --extra local-llm
uv run flutebench transcribe
uv run flutebench read
uv run flutebench ai-review
uv run flutebench gate
```

Deepgram, Azure Speech, Azure Document Intelligence and Gemini can be added to the comparison with your own key. See [providers](docs/04-provider-interface.md). The Deepgram adapter has been run against the live service. The others have been checked against the documented responses only.

`FLUTE_STOP=1` stops all model calls and all new review work.

## Rules for this repository

- Synthetic or openly licensed material only. Never add real patient data.
- Do not use it for diagnosis, treatment, or real authorization decisions.

## Read more

The [specifications](docs) start with [product requirements](docs/01-product-requirements.md). The method and its limits are in [evaluation engine](docs/05-evaluation-engine.md).

## License

[Apache 2.0](LICENSE). The voices behind the recordings are credited in [NOTICE](NOTICE).
