# Evidence & Ethics Engine (`engine/`)

Pure Python engine implementing `contracts.engine_protocol.EvidenceEngineProtocol`:
- Claim & review dispute extraction
- Academic retrieval (OpenReview / Semantic Scholar / arXiv with deterministic caching)
- Submission cutoff temporal verification & 4D experimental comparability matrix
- Six engineering ethics guardrails (`engine/ethics/`):
  - Bidirectional neutrality retrieval
  - Prestige-blind fairness reranker
  - Privacy & anonymity sanitizer
  - Document prompt-injection shield
  - Verbatim evidence anchor verifier
  - Confidence & human-verification accountability gate
