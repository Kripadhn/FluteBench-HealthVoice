# 3. Run local speech models through sherpa-onnx

**Decision:** Whisper and Parakeet run through sherpa-onnx instead of faster-whisper, which the plan named.

**Why:** one runtime covers both model families without a graphics card, and its model files can be downloaded without an account.

**Cost:** this Whisper export gives no word times or confidence. The flagged-words file is therefore available only for Parakeet. Version 1 is pinned, because version 2 dropped a step that the Piper voices need.
