# 2. Save model outputs and score them separately

**Decision:** raw outputs are stored in the repository, and scoring never runs a model.

**Why:** a scoring change can be checked in seconds and without cost, and continuous integration can prove that the published numbers match the data.

**Cost:** outputs must be made again when a case or an adapter changes.
