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

## Sensitivity and specificity

They are reported apart. The unit is a whole case, because errors in one recording are not independent. Ten cases with no miss support a rate of only about 74% at 95% confidence, twenty support 86%, and thirty support 90%.

## Locked cases

There have been two locked sets. Nothing is tuned on their details, and only totals are published.

**First set, 20 cases.** It was first scored with perfect text. The evaluator read every fact correctly, but the rules extractor found only 142 of 310 facts (46%). That total led to the local-model extractor, which was then adjusted on the development cases only. The recordings were scored once: [`reports/locked-1.json`](../reports/locked-1.json). The 14 misses were all in the planted allergy and bladder errors. An open case later showed that the allergy error was planted wrongly in some wordings, so the first score includes those plants.

**Second set, 40 cases.** It was written after those changes, with other wordings, to measure them on something new: [`reports/locked.json`](../reports/locked.json). While writing it, one wording was misread by the evaluator ("Nobody has done an MRI" as a yes). The word was fixed and the wording was replaced, so this set does not test it. The rules, the AI reviewer and the release limits were fixed before the set was scored.

The 11 critical misses were ten planted allergy errors and one birth date. Every planted error was caught in 34 of the 40 cases, against 13 of 20 in the first set. The redactor removed 410 of 455 identifiers (90%), below its limit of 95%. `whisper-turbo` and Deepgram Nova-3 Medical were compared on the open cases only.

## Redaction

- **Patterns** remove names, dates, numbers, addresses and contact details. They found 410 of 455 identifiers in the second locked set. The open cases showed that day-first dates such as "2 April 1977" were missed. After a fix the patterns found 441 (97%), and removed no clinical fact. That is a second look at the same cases, so `reports/locked.json` keeps the first score.
- **A local language model** can run as a second pass. It only names pieces of text to remove, and a piece is ignored if it looks like a dose or a duration. It removed none of the 613 clinical facts in the open cases.
- **Harder examples:** [`cases/privacy.yaml`](../cases/privacy.yaml) holds the open ones. Another 59 identifiers were written after the patterns were fixed, and stay outside the repository. The patterns removed 30 of them, the model 57, and both together 58. The patterns wrongly removed 3 of 39 clinical facts there, and the model none. One writer made both sets.
- **Saved outputs:** no patient name or member ID is left in any saved transcript or scan of the open cases, including those of fax quality. The patterns were adjusted on those scans.

The totals for the harder examples are in [`reports/privacy.json`](../reports/privacy.json). `flutebench redact-test` makes them again. The review service does not use the redactor yet, because it only loads synthetic cases.

## AI review

- **Of the rules:** a different AI model read the severity and safety rules, and its concerns were fixed. The record is in [`cases/review.yaml`](../cases/review.yaml). It does not replace a clinician.
- **Of each document:** a local model compares each drafted line with the sources. It must say what the source says instead. An objection is dropped only when its own words and an unambiguous sentence in a source both state the drafted value. Its misses are measured by making one critical fact wrong in each case.

## Release gate

Limits are in [`cases/gate.yaml`](../cases/gate.yaml). Every check must pass, and there is no weighted total. The gate judges the evaluator and the safety of the workflow. It does not require a speech model to be accurate, because the prototype compares models and does not release one.

## Known limits

- The voices are computer-made. In a check on ten drug names, two general speech models wrote 6 or 7 of 30 correctly with the American voice used here, and 9 or 10 with a newer one (Kokoro). So the voice explains part of the errors in drug names, and spelling by the models the larger part. Human voices have not been tested yet: see `flutebench human-voices`.
- One writer made both the development and the locked cases, so the locked wording is new but not independent.
- One procedure in workflow A, and one current and one stopped medicine in each document. Interactions between several medicines are not checked.
- Red flags such as numbness, weakness, cancer history and injury are not among the facts.
- An invented medicine is reported only if its name is in `cases/drugs.yaml`.
- Yes/no facts are read from negative words. An answer of "no" on its own is not understood.
- RapidOCR read "MRI" as "MRl" on the forms. The evaluator counts the service as not found, although a person could read it.
- A correct word said by the wrong speaker is not detected.
