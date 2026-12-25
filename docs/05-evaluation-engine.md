# Evaluation engine

## How a fact is checked in a transcript

1. The script and the transcript are normalized in the same way: number words, units, contractions and fillers.
2. The two are aligned word by word. Words that look alike are paired, so "proxen" lines up with "naproxen".
3. The words that line up with a marked fact are read as a value of that type, and compared with the fact sheet.
4. A drug name or dose that lines up with nothing is reported as invented.

The scan is checked in the same way against the form.

## Later stages

- **Extraction:** each source is checked separately. An error counts as introduced here only if the transcript or scan was right.
- **Packet:** values are checked again. Every quote must exist in its source. The status is worked out again from the packet's own fields and the policy in force. A doubt found in extraction must appear as a reason for review.

## Component measures

Word error rate raw and normalized, character error rate, critical facts wrong, and invented content. The 95% range resamples whole recordings, because facts in one recording are not independent.

## Planted errors

Known errors are put into transcripts, scans, extracted facts and packets, both on perfect text and on real model output. The edits work on raw words and share no code with the evaluator's reading. An error counts as caught only if a new problem appears at the right stage for the right fact. Facts that a model already got wrong are skipped.

Harmless rewordings count false alarms.

The first run on perfect text caught 463 of 501 critical errors (92%). It exposed two evaluator mistakes: a fact dropped from one source was hidden when the other source had it, and an invented drug next to a real dose was missed. A later run on model output showed that a second error in the same fact was hidden behind the first. All three are fixed. The current score is therefore a regression score, not an estimate for unseen errors.

## Release gate

Limits are in [`cases/gate.yaml`](../cases/gate.yaml). Every check must pass, and there is no weighted total. The gate judges the evaluator and the safety of the workflow. It does not require a speech model to be accurate, because the prototype compares models and does not release one.

## Known limits

- Ten cases, all American English computer voices, one procedure and one writer.
- The rules extractor was written with these cases in view, so its results here are better than on new wording.
- Yes/no facts are read from negative words in one sentence. Double negatives and answers such as "no" on their own are not understood.
- RapidOCR read "MRI" as "MRl" on every clean form, which accounts for all ten of its clean errors. The evaluator counts the service as not found, although a person could read it.
- A correct word said by the wrong speaker is not detected.
