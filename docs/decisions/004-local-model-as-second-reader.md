# 4. Add a local language model beside the rules

**Decision:** Qwen3 4B Instruct reads each transcript and form as well as the rules extractor. The two results are joined: agreement stands, a fact that only one of them found is kept, and a disagreement goes to a person. Granite 4.0 Micro, from a different maker, is the AI reviewer. Both run on the computer, and both are under Apache 2.0.

**Why:** on wording it had never seen, the rules extractor found under half of the facts. It failed safely, but it sent nearly everything to a person. The project needs no account and no key, and no text leaves the computer.

**Limits on the model:** it must copy words from the source, or its answer is dropped. A medicine that it only half recognizes is marked as unsure. It has no tools and can change nothing.

**Cost:** about 20 seconds for each transcript or form without a graphics card. Its answers are saved, so scoring still needs no model.
