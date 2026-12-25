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

RESULTS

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

Deepgram, Azure Speech, Azure Document Intelligence and Gemini can be added to the comparison with your own key. See [providers](docs/04-provider-interface.md). Their adapters have been checked against the documented responses only, not the live services.

`FLUTE_STOP=1` stops all model calls and all new review work.

## Rules for this repository

- Synthetic or openly licensed material only. Never add real patient data.
- Do not use it for diagnosis, treatment, or real authorization decisions.

## Read more

The [specifications](docs) start with [product requirements](docs/01-product-requirements.md). The method and its limits are in [evaluation engine](docs/05-evaluation-engine.md).

## License

[Apache 2.0](LICENSE). The voices behind the recordings are credited in [NOTICE](NOTICE).
