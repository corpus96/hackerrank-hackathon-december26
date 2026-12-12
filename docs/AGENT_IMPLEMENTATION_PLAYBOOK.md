# Multimodal Notification Router — Agent Implementation Playbook & Interview Reference

- **Target Audience:** Autonomous AI coding agents executing or adapting this architecture, and human engineers preparing to present and defend the solution in a technical interview.
- **Challenge Reference:** HackerRank Orchestrate (August 26) — [Message Notification Router](https://www.hackerrank.com/contests/hackerrank-orchestrate-august26/challenges/message-notification-router)
- **Video Walkthrough Reference:** [HackerRank Orchestrate, August — Notification Router Project (Top 4% Placement)](https://www.youtube.com/watch?v=Tou6m2G8lWE)
- **Reference Codebase:** `multimodal-notification-router-hackathon` (Python 3.12, `uv`, Pydantic v2, `httpx`, OpenRouter)

---

## 1. Project Summary / Introduction

- **Problem Statement:**
  - Modern messaging streams (e.g., WhatsApp) mix direct messages, family/neighborhood group chats, work pings, business/transactional alerts, promotional blasts, images/posters, voice notes, spam, and scams.
  - Treating every message identically causes either missed critical updates or severe notification fatigue.
  - Surface urgency keywords alone are unreliable signals because school emergencies, marketing promotions, and phishing scams can all contain phrases like *"act now"* or *"urgent"*.
  - Routing correctness depends on combining **who sent it**, **recipient interaction history**, **multimodal content meaning**, **current user constraints (DND, group mute, notification load)**, and **the cost of waiting**.
- **Core Objective:**
  - For every incoming message in `messages.csv`, classify and emit exactly one routing decision into `output.csv` with 6 required columns:
    1. `message_id`: Unique incoming message identifier (preserving input order).
    2. `action`: Exactly one of `notify`, `digest`, or `mute`.
    3. `message_type`: Exactly one of 11 closed categories (`personal`, `urgent`, `event`, `payment`, `business_update`, `promotion`, `greeting`, `forward`, `spam`, `scam`, `unknown`).
    4. `reason`: Concise single-sentence justification (target <= 120 chars from model; <= 240 chars hard schema limit).
    5. `confidence`: Calibrated deterministic numeric score in `[0.00, 1.00]` formatted to 2 decimal places.
    6. `evidence_message_ids`: Semicolon-delimited historical message IDs supporting the decision, or literal `none`.
- **Routing Actions Semantics:**
  1. `notify`: High priority; safe and time-sensitive enough to interrupt the recipient immediately.
  2. `digest`: Safe and potentially useful/informative, but can be batched and surfaced later without material harm.
  3. `mute`: Low-value, repetitive with negative preference, explicitly opted-out, promotional noise, unwanted spam, or deceptive/unsafe scam content.
- **Core Architectural Thesis (Video Walkthrough Key Lesson):**
  - **Hybrid Deterministic + Model-Driven Split:**
    - **LLM / Multimodal Models own semantic judgment:** Interpreting natural language, OCR/visual posters, audio transcripts/tone, personal context, and weighing subtle tradeoffs.
    - **Deterministic Python Code owns boundaries and reliability:** Strict input parsing, temporal isolation, evidence ID catalogs, tool budgets, cross-field consistency validation, monotonic safety guardrails, confidence rubrics, resumable checkpointing, media caching, and atomic CSV output.
  - **Lasting Takeaway:** *"Models need room to judge, while deterministic safety and code should own evidence handling, output validation, and run reliability."*
- **Benchmarks & Competition Outcome:**
  - **Competition Placement:** 79th out of 1,983 global submissions (top 4% worldwide; 10th in the US) in the 24-hour HackerRank Orchestrate hackathon.
  - **Labeled Development Set (30 organizer-provided examples, isolated from prediction state):**
    - Routing action accuracy: **96.7%** (29/30)
    - Message-type accuracy: **83.3%** (25/30)
    - Joint action + type accuracy: **80.0%** (rose from 43.3% in v2 and 63.3% in v5 to 80.0% in v6–v8)
    - Historical citation overlap: **53.3%**
    - Confidence Mean Absolute Error (MAE): **0.0337**
    - Terminal fallbacks: **0**
    - Review flags: **0**
- **Competition Deliverables:**
  1. Runnable, clean source code archive (excluding secrets, `.venv`, caches, organizer datasets, and private run traces).
  2. Validated prediction artifact (`output.csv`, covering all 110 competition target messages with zero missing/duplicate IDs).
  3. Complete AI-assisted development transcript documenting design iterations, debugging, and verification.

---

## 2. Project Structure

- **Root Configuration & Documentation:**
  - `pyproject.toml`: Package metadata (`hatchling`), Python `>=3.12,<3.13`, CLI entry point (`message-router = "router.cli:main"`), runtime dependencies (`httpx`, `mutagen`, `pillow`, `pydantic`, `python-dotenv`), dev tools (`pytest`, `ruff`).
  - `uv.lock` / `requirements.txt` / `.python-version`: Deterministic dependency and Python 3.12 pinning.
  - `.env.example`: Environment variables template (`OPENROUTER_API_KEY`, reasoning/image/audio/reinspection model IDs, timeouts, retries, max completion tokens).
  - `.github/workflows/ci.yml`: GitHub Actions CI pipeline installing `uv`, Python 3.12, and `ffmpeg`, then running `ruff check`, `ruff format --check`, `pytest`, and `message-router validate-data`.
  - `README.md`: High-level overview, quick start, synthetic dataset schema, and design limitations.
  - `docs/architecture.md`: Detailed contract boundaries, pipeline stages, tool semantics, and safety authority.
  - `docs/evaluation.md`: Development process, iteration table (v2–v8), operational probes, and evaluation limitations.

- **Source Code (`src/router/`):**
  - `src/router/__init__.py` & `src/router/__main__.py`: Package initialization and `python -m router` entry point.
  - `src/router/cli.py`: Argparse CLI and job lifecycle orchestration (`validate-data`, `probe-openrouter`, `prewarm-media`, `route-one`, `run`, `evaluate`).
  - `src/router/pipeline.py`: `RouterPipeline` orchestrating per-message context building, checkpoint verification, agent loop execution, safety aggregation, finalization, and fallback handling.
  - `src/router/checkpoint_store.py`: `CheckpointStore`, `RunManifest`, `CaseCheckpoint`, `CheckpointEvent`, canonical `fingerprint_json()`, and atomic JSON writes.
  - `src/router/safety_policy.py`: Typed `SafetyFinding`, `SafetyPolicyFacts`, `SafetyPolicyResult`, `SafetyAggregationResult`, deterministic routing constraint matrix, and `aggregate_safety_findings()`.
  - `src/router/output_writer.py`: Whole-file coverage validation (`OUTPUT_COLUMNS`), exact input ordering, `fsync` + `os.replace` atomic CSV writing.
  - `src/router/evaluation.py`: Isolated labeled-sample scoring (`score_evaluation`), confusion matrices, operational metrics extraction (`operations_from_checkpoint`), and JSON report writing.
  - **`src/router/data/` (Typed Input Trust Boundary):**
    - `input_models.py`: Immutable `FrozenModel` (`extra="forbid"`, `frozen=True`, `strict=True`), domain enums (`Action`, `MessageType`, `ConversationType`, `MediaType`, `GroupRole`), `FatalCode`, `DiagnosticCode`, `DndWindow`, and all CSV row models.
    - `input_parsing.py`: Explicit string-to-primitive conversion (strict `0`/`1` booleans, timezone-naive local timestamps, contained media path resolution).
    - `dataset_loader.py`: Strict CSV header validation, referential integrity checks, 1:1 historical message-to-event cardinality validation, non-fatal contradiction diagnostics, and isolated `load_evaluation_examples()`.
    - `dataset_index.py`: Immutable lookup tables (`DatasetIndex`) keyed by user, group, business, and typed relationship keys with temporal `as-of` filtering (`created_at < current_message.created_at`).
  - **`src/router/media/` (Multimodal Normalization & Caching):**
    - `media_models.py`: Strict native schemas (`ImageExtractionResult`, `AudioExtractionResult`), unified `ContentObservation`, `ContentProjection`, `CompletenessState`, and deterministic projection adapters.
    - `image_input.py`: Magic-byte image format detection (handles misnamed extensions like AVIF/PNG saved as `.jpg`) and base64 data-URI encoding.
    - `media_normalizer.py`: `BaselineMediaNormalizer`, magic-byte audio inspection (`wav`, `mp3`, `m4a`, `ogg`, `flac`), FFmpeg `m4a -> 16kHz mono wav` adaptation, structured extraction calls, and dataset media closure prewarming.
    - `media_cache.py`: Content-addressed `MediaCacheStore` keyed by SHA-256 + modality + model + config/prompt/schema versions; tracks retry eligibility for incomplete attempts.
    - `text_normalizer.py`: Deterministic text normalization and rule-based content/safety observation extraction (URLs, domains, credential/payment prompts, embedded router instructions).
    - `content_normalization.py`: `NormalizedContent` builder performing NFKC Unicode folding, template normalization (`[mention]`, `[date]`, `[id]`), 4-char n-grams, and semantic feature aggregation.
  - **`src/router/context/` (Personalized DecisionContext Assembly):**
    - `retrieval.py`: Scope-separated candidate ranking across 5 `RetrievalScope` lanes, `PermittedInference` tagging, multi-signal matching (`media_hash`, `exact_text`, `exact_template`, `structured`, `semantic`, `lexical`), and deduplicated `EvidenceCluster` grouping.
    - `evidence_selection.py`: Bounded budget selection (`same_relationship_limit=4`, `broader_limit=2`) prioritizing strong matches plus positive/negative outcome diversity and emitting `LaneDiagnostics`.
    - `relationship_profile.py`: Exact scope `RelationshipProfile` builder computing observed familiarity, behavioral outcome aggregates, group/business metadata, domain alignment checks, and evidence-quality contradictions.
    - `decision_context.py`: `DecisionContextBuilder` assembling one immutable `DecisionContext` snapshot per message (`message`, `current_content`, `recipient_context`, `relationship_profile`, `historical_evidence`, `context_checks`, `safety_findings`).
    - `evidence_catalog.py`: Closed `ReasoningEvidenceCatalog` issuing deterministic SHA-256 `evidence_id` entries (`evidence_<24hex>`) and preventing hallucinated or out-of-scope citations.
  - **`src/router/providers/` (Provider-Neutral LLM Transport):**
    - `provider_models.py`: Provider-neutral `CompletionProvider` protocol, `CompletionRequest`, `ProviderCompletion`, `TranscriptMessage`, `ToolDefinition`, `ToolCall`, `ProviderCallError`.
    - `openrouter_client.py`: Stateless, non-streaming `OpenRouterClient` via `httpx`, handling transport retries, reasoning-detail preservation across turns, parameter fallback, and token/latency telemetry.
    - `provider_probe.py`: Live `run_openrouter_probe()` verifying strict structured output, native single tool call, tool-result replay, and forced tools-disabled finalization.
  - **`src/router/agent/` (Bounded Reasoning & Tool Loop):**
    - `reasoning_prompt.py`: Versioned `SYSTEM_INSTRUCTIONS` (`personalized-reasoner-v6`), `strict_model_schema()` (recursively enforces `additionalProperties: false`, all fields `required`, strips `default`), compact `DecisionContext` projection, and direct image attachment.
    - `agent_loop.py`: `AgentLoop` enforcing hard bounds (`max_tool_calls=2`, `max_tool_rounds=2`, `max_reasoning_calls=3`, plus at most 1 correction turn), duplicate tool-call caching, argument validation, and event emission.
    - `agent_tools.py`: Two bounded read-only case tools: `RetrieveAdditionalHistoryTool` (`retrieve-additional-history-v2`) and `AnalyzeAudioEvidenceTool` (`targeted-audio-evidence-v2`).
  - **`src/router/decision/` (Validation, Safety Bridging & Finalization):**
    - `decision_models.py`: Strict `ModelDecision` contract containing 4 nested assessments (`RelationshipAssessment`, `RelevanceAssessment`, `DelayAssessment`, `InterruptionAssessment`), `ConfidenceBasis`, `DecisionSupport`, and `ProposedSafetyFinding`.
    - `decision_validation.py`: 12 deterministic semantic consistency rules (`DECISION_CONSISTENCY_VERSION = "decision-consistency-v3"`), `ValidationDisposition` tiers, and `build_correction_request()`.
    - `decision_safety.py`: Materializes model-proposed safety findings into typed `SafetyFinding` records anchored to validated catalog evidence IDs.
    - `decision_finalizer.py`: `finalize_decision()`, monotonic action constraints, `derive_final_confidence()` rubric (`confidence-rubric-v1`), historical citation resolution, and conservative `finalize_terminal_fallback()`.

- **Synthetic Example Dataset (`example_dataset/`):**
  - 11 relational CSV tables (`messages.csv`, `users.csv`, `groups.csv`, `group_members.csv`, `business_accounts.csv`, `user_business_history.csv`, `message_history.csv`, `message_events.csv`, `images.csv`, `voice_notes.csv`, `daily_notification_summary.csv`), plus isolated `sample_messages.csv`, `output.csv` header template, and 2 synthetic media assets (`water-shutoff-notice.png`, `pharmacy-reminder.mp3`).

- **Test Suite (`tests/`):**
  - 20 test modules totaling **104 automated tests**, plus `decision_test_factory.py` and 4 adversarial/misnamed media fixtures (`notice-avif-as-jpg.jpg`, `notice-png-as-jpg.jpg`, `reminder-m4a-as-mp3.mp3`, `reminder-wav-as-mp3.mp3`).

---

## 3. Steps Followed (Chronological Build & Iteration Workflow)

1. **Step 1 — Inspect Competition Data & Define Explicit Contracts First:**
   - Audited all 11 input relational CSV files, foreign-key structures, media asset references, and `sample_messages.csv` evaluation targets.
   - Established strict architectural boundaries before writing routing logic:
     - Separate semantic reasoning (models) from trust boundaries, validation, safety, and persistence (deterministic Python).
     - Isolate `sample_messages.csv` completely so ground-truth labels never leak into prediction indexes or prompts.
     - Define the 4 explicit reasoning assessments (`Relationship`, `Relevance`, `Delay sensitivity`, `Interruption value`) to eliminate mental shortcuts (e.g., conflating sender familiarity with trust, or muted groups with irrelevant content).

2. **Step 2 — Implement the Typed Data Trust Boundary (`src/router/data/`):**
   - Built explicit CSV parsing (`input_parsing.py`) with strict `0`/`1` boolean parsing, exact header matching, and dataset-local timezone-naive timestamp parsing.
   - Enforced referential integrity, contained media path resolution (preventing directory traversal), and 1:1 historical message-to-event cardinality.
   - Separated fatal integrity violations (`FatalCode`) from non-fatal dataset contradictions (`DiagnosticCode`), recording contradictions explicitly instead of silently reconciling them.
   - Built `DatasetIndex` enforcing strict `as-of` temporal filtering so no future messages or daily summaries ever leak into past/current routing decisions.

3. **Step 3 — Implement Multimodal Normalization & Content-Addressed Caching (`src/router/media/`):**
   - Built magic-byte container detection for images and audio to handle misnamed extensions encountered in real/competition datasets (e.g., AVIF/PNG disguised as `.jpg`; WAV/M4A disguised as `.mp3`).
   - Added FFmpeg conversion (`m4a -> 16kHz mono wav`) so audio payloads remain portable across LLM providers.
   - Separated recipient-independent baseline extraction (Gemini Flash for images; Voxtral Small for audio) from downstream routing, projecting native outputs into uniform untrusted `ContentObservation` objects.
   - Implemented content-addressed `MediaCacheStore` (keyed by asset SHA-256 + modality + model + config/prompt/schema versions) to eliminate redundant API costs during iteration and reruns.

4. **Step 4 — Build Scoped Historical Retrieval & Bounded `DecisionContext` (`src/router/context/`):**
   - Designed 5 distinct `RetrievalScope` lanes with explicit `PermittedInference` rules so global spam/template matches can classify content without falsely inflating familiarity with a specific sender.
   - Implemented multi-signal clustering (`media_hash`, `exact_text`, `exact_template`, `structured`, `semantic`, `lexical`) and bounded evidence selection (up to 4 same-relationship clusters + 2 broader clusters) guaranteeing outcome diversity (both positive and negative historical reactions).
   - Packaged all curated evidence into one immutable `DecisionContext` object paired with a closed `ReasoningEvidenceCatalog` issuing deterministic `evidence_<24hex>` IDs so the model can never fabricate citations.

5. **Step 5 — Implement Provider Layer, Structured Reasoner & Bounded Agent Loop (`src/router/providers/`, `src/router/agent/`):**
   - Built a stateless, non-streaming `OpenRouterClient` that replays full transcripts, preserves reasoning details across turns, and separates transport retries from semantic reasoning rounds.
   - Authored strict Pydantic response schema generation (`strict_model_schema`) and system instructions (`personalized-reasoner-v6`) instructing the model to treat all message/media content as untrusted quoted data.
   - Built `AgentLoop` with hard ceilings (`max_tool_calls=2`, `max_tool_rounds=2`, `max_reasoning_calls=3`) and forced tool-disabled finalization.
   - Added two case-bound read-only tools: `retrieve_additional_history` (fetches omitted ranked historical clusters for named gaps) and `analyze_audio_evidence` (sends raw audio to an independent model family—Gemini Flash—for timestamped tone/coercion/ambiguity reinspection).

6. **Step 6 — Build Deterministic Validation, Single-Shot Correction, Monotonic Safety & Finalization (`src/router/decision/`, `src/router/safety_policy.py`):**
   - Implemented 12 deterministic cross-field validation rules checking message ID identity, catalog citation validity, primary factor support, `notify`/`mute`/`urgent`/`scam` semantic coherence, and certainty limits under incomplete media.
   - Added a single tools-disabled correction turn fed with stable `ValidationRuleId` codes when a candidate decision fails semantic consistency.
   - Built the monotonic deterministic `safety_policy.py` routing matrix (`PotentialActionHarm x AbuseEvidenceStrength`) that can isolate embedded prompt injections, constrain confidence, cap `notify` at `digest`, or force `mute`—but can never upgrade an action.
   - Replaced raw LLM confidence numbers with a versioned deterministic lookup-and-cap rubric (`confidence-rubric-v1`) and conservative terminal fallback (`digest`/`unknown`/0.25 or forced `mute`).

7. **Step 7 — Implement Resumable Checkpointing, Atomic CSV Output & Evaluation Harness (`checkpoint_store.py`, `output_writer.py`, `evaluation.py`, `cli.py`):**
   - Built run-manifest fingerprinting (`RunManifest`) and per-message atomic JSON checkpoints (`runs/<run_id>/cases/<msg_id>.json`) to allow safe restarts without repeating completed LLM calls.
   - Fixed a critical live-interruption bug where unordered `frozenset` serialization caused nondeterministic context fingerprints across Python processes (fixed by canonically sorting unordered containers while preserving sequence order).
   - Implemented whole-file validation and atomic `os.replace` writes for `output.csv`.

8. **Step 8 — Run Iterative Evaluation & Debugging Cycles (v2 -> v8 on 30 Labeled Examples):**
   - **v2 (Action 80.0% | Type 43.3% | Joint 43.3% | Tools 0):** Discovered correction and fallback behavior dominated errors; schemas/contracts were too misaligned.
   - **v3 (Action 90.0% | Type 73.3% | Joint 70.0% | Tools 0):** Locked explicit cross-field consistency contracts, eliminating terminal fallbacks.
   - **v5 (Action 86.7% | Type 73.3% | Joint 63.3% | Tools 0):** Per-case observability traces revealed case-bound tools were not being registered/used.
   - **v6 (Action 90.0% | Type 83.3% | Joint 80.0% | Tools 13):** Registered real history/audio tools and updated prompts; tool calls appeared and joint accuracy jumped from 63.3% to 80.0%.
   - **v7 (Action 93.3% | Type 83.3% | Joint 80.0% | Tools 16):** Added `focus_terms` scoring in `retrieve_additional_history`, improving action accuracy and historical citation overlap.
   - **v8 (Action 96.7% | Type 83.3% | Joint 80.0% | Tools 14):** Fixed Gemini targeted audio compatibility (moved JSON schema into prompt, omitted wire-level `response_format` and `require_parameters=False`, validated JSON locally via Pydantic); both audio reinspections returned complete timestamped evidence and exact expected labels.

9. **Step 9 — Production Execution & Clean Packaging:**
   - Ran live provider capability probes, checkpoint resumption smoke tests, and full media prewarming.
   - Executed `message-router run` across all 110 competition target messages with resumable checkpoints and atomic validated `output.csv` generation.
   - Stripped secrets, caches, virtual environments, and organizer data to produce the clean submission archive and public portfolio edition with synthetic `example_dataset/`.

---

## 4. Implementation Logic (Detailed Component & Dataflow Specification)

### End-to-End Pipeline Sequence
1. **Load & Validate Data (`dataset_loader.py` + `dataset_index.py`):**
   - Parse all 11 CSVs with exact column header checks and strict primitive converters (`"0"`/`"1"` -> `bool`; naive local `YYYY-MM-DD HH:MM[:SS]`).
   - Validate branch invariants:
     - `personal` -> requires `sender_user_id`; forbids `group_id` and `business_id`.
     - `group` -> requires `group_id` and `sender_user_id`; forbids `business_id`.
     - `business` -> requires `business_id`; forbids `group_id` and `sender_user_id`.
     - `media_type` present iff `media_id` present; every message must have `message_text` or media.
   - Build immutable `DatasetIndex` keyed by:
     - Personal: `(user_id, sender_user_id)`
     - Group: `(user_id, group_id, sender_user_id)`
     - Business: `(user_id, business_id)`
   - Enforce temporal barrier: all historical messages, events, and daily notification summaries queried for message `M` must satisfy `timestamp < M.created_at`.

2. **Normalize Text & Prewarm Multimodal Media Cache (`media_normalizer.py` + `media_cache.py`):**
   - Compute deterministic SHA-256 of raw media files and inspect magic bytes (ignoring file extensions):
     - Images: inspect true format/dimensions (`image_input.py`), extract OCR, visual semantics, and QR detection via `OPENROUTER_IMAGE_MODEL` (`google/gemini-3.5-flash`).
     - Audio: detect container (`wav`, `mp3`, `m4a`, `ogg`, `flac`), read duration via `mutagen`, transcode `m4a -> 16kHz mono wav` via `ffmpeg` if needed, extract transcript, semantic analysis, audio-only cues, and non-speech context via `OPENROUTER_AUDIO_MODEL` (`mistralai/voxtral-small-24b-2507`).
   - Cache key tuple: `(asset_sha256, modality, model, extractor_config_version, prompt_version, native_schema_version)`.
   - Project native extraction results into uniform untrusted `ContentObservation` items (`observation_id`, `modality`, `kind`, `content`, `location`, `confidence`, `provenance`, `completeness`).
   - Flag incomplete extractions explicitly (`media_analysis_incomplete = True`); never equate missing media analysis with safety.
   - Run deterministic text/content normalization (`text_normalizer.py`, `content_normalization.py`) to extract URLs, domains, brands, entities, requested actions, credential/payment requests, time claims, template-normalized text, and 4-char n-grams.

3. **Assemble Recipient-Scoped `DecisionContext` & Closed `ReasoningEvidenceCatalog` (`decision_context.py`, `retrieval.py`, `relationship_profile.py`, `evidence_catalog.py`):**
   - Compute `RecipientContext`: `arrival_inside_dnd` (supports overnight half-open DND windows like 22:00–07:00), 30-day open/reply/dismiss/report counts, and 30-day `NotificationLoadBaseline` (`average_notifications_per_recorded_day`, `dismissal_rate`).
   - Rank temporally valid historical messages across 5 scope lanes:
     1. `exact_relationship` (permits `current_relationship_behavior`)
     2. `same_recipient_group_other_sender` (permits `conversation_pattern`)
     3. `same_recipient_other_source` (permits `recipient_content_preference`)
     4. `same_source_other_recipient` (permits `source_prior`)
     5. `global_template` (permits `global_content_pattern`, `safety_template`)
   - Cluster near-identical/repeated history by `media_hash`, `exact_text`, or singleton; select bounded clusters (`same_relationship_limit=4`, `broader_limit=2`) ensuring representation of strongest matches plus positive and negative outcome diversity.
   - Run deterministic `ContextCheck` validations:
     - `TRUSTED_SENDER_DOMAIN_ALIGNMENT`: compares business `official_domain` vs `sender_domain_used` (`MATCH`, `MISMATCH`, or `UNVERIFIED`).
     - `EXTRACTED_BRAND_ALIGNMENT` and `GROUP_SNAPSHOT_CONSISTENCY`.
   - Emit deterministic `SafetyFinding` objects from text/media scanners, context checks, and reported unsafe historical templates.
   - Construct closed `ReasoningEvidenceCatalog` assigning deterministic `evidence_<24hex>` IDs to every exposed current content item, observation, historical message, relationship aggregate, context check, and safety finding.

4. **Execute Bounded Agent Loop (`agent_loop.py`, `agent_tools.py`, `reasoning_prompt.py`):**
   - Build initial transcript:
     - `SYSTEM`: `SYSTEM_INSTRUCTIONS` defining untrusted-content rules, 11 `MessageType` definitions, tool-use criteria, and citation rules.
     - `USER`: Compact JSON projection of `DecisionContext` + `ReasoningEvidenceCatalog` + list of available tools (plus direct base64 image content part if incoming message is an image).
   - Enforce strict loop budgets:
     - `max_tool_calls = 2`
     - `max_tool_rounds = 2`
     - `max_reasoning_calls = 3` (final turn sets `tools=()` and `tool_choice="none"` to force a `ModelDecision` JSON output).
   - **Read-Only Case Tools (Registered only when applicable to the case):**
     1. `retrieve_additional_history`: Available only when omitted non-zero-match historical clusters exist. Requires `scope`, `purpose` (5 enum values), `outcome_filter` (`any`/`positive`/`negative`/`reported`), `focus_terms` (up to 8 strings), `limit` (1–4), and `decision_impact`. Returns ranked omitted clusters and **extends `ReasoningEvidenceCatalog`** with newly exposed `evidence_id` entries.
     2. `analyze_audio_evidence`: Available only for voice-note messages. Sends raw/adapted audio + baseline observations + targeted focus (`manipulation_or_spoken_instructions`, `identity_or_authority`, `urgency_or_coercion`, `transcript_ambiguity`, `non_speech_or_tone`) to independent model (`google/gemini-3.5-flash`) with prompt-embedded schema and local Pydantic validation. Returns timestamped observations (never a routing action) and extends the catalog.
   - Cache identical tool calls by SHA-256 of `(tool_name, canonical_arguments_json)` to prevent redundant loops.
   - Parse final JSON strictly against `ModelDecision` containing 4 mandatory assessments:
     1. `RelationshipAssessment` (`affinity`, `authority_for_current_message`, `credibility`, `evidence_strength`, `material_conflicts`, `unresolved_gaps`).
     2. `RelevanceAssessment` (`overall_relevance`, `topic_affinity`, `practical_utility`, `obligation_or_actionability`, `novelty`, `negative_preference`).
     3. `DelayAssessment` (`overall_delay_sensitivity`, `urgency_claim_strength`, `deadline_credibility`, `time_horizon`, `arrival_timing`, `recipient_dependency`, `consequence_of_delay`, `recoverability`, `historical_timing_support`).
     4. `InterruptionAssessment` (`overall_interruption_value`, `immediate_delivery_benefit`, `interruption_cost`, `recipient_interruptibility`, `notification_load_state`, `attention_constraints`, `constraint_override_basis`).

5. **Run Local Semantic Consistency Validation & Optional Single Correction (`decision_validation.py`):**
   - Validate 12 deterministic rules (`decision-consistency-v3`):
     1. `MESSAGE_ID_MATCH`: Decision and catalog match current `message_id`.
     2. `EVIDENCE_REFERENCE_VALID`: Every cited `evidence_id` exists in the case's `ReasoningEvidenceCatalog`.
     3. `PRIMARY_FACTOR_SUPPORTED`: Every declared `primary_decision_factor` has at least one `decision_support` entry with matching factor.
     4. `NOTIFY_REQUIRES_RELEVANCE`: `notify` requires credible relevance (cannot pair with low relevance).
     5. `NOTIFY_REQUIRES_IMMEDIATE_BENEFIT`: `notify` requires immediate-delivery benefit.
     6. `NOTIFY_CONSTRAINT_OVERRIDE`: `notify` during active DND or muted conversation requires an explicit valid `constraint_override_basis`.
     7. `MUTE_REQUIRES_SUPPRESSION_BASIS`: `mute` requires low relevance, explicit/strong negative preference, low-value exact repeat, or supported harm risk.
     8. `URGENT_REQUIRES_DELAY_SUPPORT`: `urgent` type requires `overall_delay_sensitivity == high`, material basis (blocking/required response, severe/material consequence, narrow window, or poor recoverability), non-contradicted deadline, and a `delay.*` primary factor.
     9. `SCAM_REQUIRES_RISK_SUPPORT`: `scam` type requires supported harm findings anchored to observations/evidence.
     10. `SCAM_CANNOT_NOTIFY`: `scam` can never propose `notify`.
     11. `HIGH_CERTAINTY_REQUIRES_EVIDENCE`: Flags `ACCEPT_WITH_CONSTRAINT` if `action_certainty == high` despite `insufficient` evidence strength.
     12. `INCOMPLETE_MEDIA_LIMITS_CERTAINTY`: Flags `ACCEPT_WITH_CONSTRAINT` if `media_analysis_incomplete` is true while claiming high certainty.
   - If any issue has disposition `REJECT_AND_CORRECT`, execute **at most one** tools-disabled correction completion containing the original proposal, violation codes, and allowed `evidence_id` list, then re-validate.

6. **Enforce Monotonic Deterministic Safety Policy & Confidence Finalization (`safety_policy.py`, `decision_finalizer.py`):**
   - Materialize `proposed_safety_findings` from the model (with `origin = MODEL_SEMANTIC`, anchored to catalog entries) and aggregate with deterministic/trusted-context/historical findings.
   - **Authority invariant:** Model-only findings are suggestive and can never clear or weaken deterministic or trusted-context findings.
   - **Locked Monotonic Routing Constraint Matrix (`PotentialActionHarm x AbuseEvidenceStrength`):**
     - `NONE` or `LIMITED` harm (any strength) -> `NONE` constraint.
     - `MATERIAL` harm + `INSUFFICIENT`/`SUGGESTIVE` -> `NONE`; + `CORROBORATED` -> `CAP_AT_DIGEST`; + `HIGH_PRECISION` -> `FORCE_MUTE`.
     - `CRITICAL` harm + `INSUFFICIENT`/`SUGGESTIVE` -> `NONE`; + `CORROBORATED`/`HIGH_PRECISION` -> `FORCE_MUTE`.
   - **Embedded Instruction Isolation:** Prompt-injection attempts (`ROUTER_INSTRUCTION_ATTEMPT`) set `embedded_instruction_handling = IGNORE_AS_CONTROL` without blindly forcing `mute` unless corroborated by actual harm findings.
   - **Monotonic Action Enforcement:**
     - `FORCE_MUTE` -> overrides any action to `mute`.
     - `CAP_AT_DIGEST` -> downgrades `notify` to `digest`; preserves `digest` and `mute`.
     - Policy can never upgrade `mute -> digest` or `digest -> notify`.
   - **Deterministic Confidence Rubric (`confidence-rubric-v1`):**
     - Base certainty mapping: `high -> 0.90`, `medium -> 0.84`, `low -> 0.72` (takes `min(action_certainty, message_type_certainty)` unless overridden by high-precision safety at `0.94` or corroborated safety at `0.88`/`0.90`).
     - Deterministic caps applied via `min(...)`:
       - `evidence_completeness == partial`: cap `0.84`
       - `correction_used == True`: cap `0.80`
       - `material_conflicts` present or `HIGH_CERTAINTY_REQUIRES_EVIDENCE`: cap `0.76`
       - `evidence_completeness == materially_incomplete` or `INCOMPLETE_MEDIA_LIMITS_CERTAINTY`: cap `0.64`
   - **Terminal Fallback (`finalize_terminal_fallback`):**
     - If retries/corrections exhaust without a valid accepted decision:
       - If safety policy says `FORCE_MUTE` -> emit `mute` (with safety `type_override` or `unknown`).
       - Otherwise -> emit conservative `digest`, type `unknown`, confidence `0.25`, `evidence_message_ids = none`, `needs_review = True`.

7. **Checkpoint & Atomically Write Output (`checkpoint_store.py`, `output_writer.py`):**
   - Initialize `runs/<run_id>/manifest.json` with SHA-256 `run_fingerprint` covering dataset fingerprint, model IDs, prompt/schema/context/tool/policy versions, and provider config. Reject incompatible resume attempts immediately.
   - Persist per-message `runs/<run_id>/cases/<message_id>.json` atomically (`mkstemp` -> `flush` -> `fsync` -> `os.replace`) recording `context_fingerprint`, `events`, and `finalized_decision`.
   - On resume, skip cases with an existing `finalized_decision` matching `context_fingerprint` without touching their files.
   - Once all expected targets are finalized, verify exact 1:1 coverage, uniqueness, and target input order, then atomically write `output.csv`.

---

## 5. How to Test and Verification

### Offline Verification (No API Key Required — Matches `.github/workflows/ci.yml`)
1. **Install Locked Environment (Requires Python 3.12, `uv`, and `ffmpeg` on `PATH`):**
   - `uv sync --locked --all-groups`
2. **Validate Synthetic Dataset Contracts & Evaluation Isolation:**
   - `uv run message-router validate-data --dataset-dir example_dataset --include-evaluation`
   - Verifies exact CSV headers, strict types, referential integrity, contained media paths, 1:1 historical events, and isolated `sample_messages.csv` fingerprint.
3. **Run Static Lint & Format Verification:**
   - `uv run ruff check src tests`
   - `uv run ruff format --check src tests`
4. **Run Automated Unit & Integration Test Suite (104 Tests across 20 Modules):**
   - `uv run pytest`
   - **Coverage Map by Module:**
     - `test_input_parsing.py` (12 tests): Strict booleans, local timestamps, DND midnight wraparound, path containment.
     - `test_dataset_loader.py` (8 tests): Header mismatch, foreign keys, 1:1 event cardinality, diagnostics, evaluation isolation.
     - `test_decision_validation.py` (8 tests): All 12 semantic consistency rules, rejection vs constraint dispositions.
     - `test_safety_policy.py` (8 tests): Authority boundaries, corroboration rules, prompt-injection isolation, monotonic matrix.
     - `test_content_normalization.py` (7 tests): NFKC folding, template placeholders, URL/domain/credential/payment extraction.
     - `test_media_normalizer.py` (6 tests): Magic-byte detection on misnamed fixtures (`avif`/`png` as `.jpg`; `m4a`/`wav` as `.mp3`), FFmpeg M4A adaptation, incomplete handling.
     - `test_openrouter_client.py` (6 tests): Transport retries, reasoning-detail replay, parameter fallbacks, usage/latency metrics.
     - `test_retrieval.py` (6 tests): 5 scope lanes, permitted inferences, temporal `as-of` exclusion, clustering.
     - `test_media_cache.py` (5 tests): Content-addressed key invalidation, retry eligibility on incomplete attempts.
     - `test_agent_loop.py` (4 tests): Tool call/round budgets, duplicate call caching, forced finalization, single correction turn.
     - `test_checkpoint_store.py` (4 tests): Canonical `frozenset` fingerprinting, manifest compatibility guard, atomic per-case resume.
     - `test_decision_context.py` (4 tests): DND detection, 30-day load baseline, domain alignment checks.
     - `test_decision_finalizer.py` (4 tests): Monotonic overrides, confidence caps, historical citation ordering, terminal fallback.
     - `test_decision_models.py` (4 tests): Strict enum/schema enforcement on `ModelDecision`.
     - `test_media_models.py` (4 tests): Native-to-`ContentObservation` projection invariants.
     - `test_relationship_profile.py` (4 tests): Personal/Group/Business scoping, contradictions, familiarity metrics.
     - `test_output_writer.py` (3 tests): Coverage mismatch rejection, duplicate ID rejection, atomic CSV output format.
     - `test_pipeline.py` (3 tests): End-to-end orchestration with mocked provider, checkpoint skip on resume, fallback path.
     - `test_evaluation.py` (2 tests): Accuracy/overlap/MAE scoring and checkpoint operational trace aggregation.
     - `test_reasoning_prompt.py` (2 tests): Strict JSON schema transformation and transcript construction.

### Live Provider & Operational Verification (Requires `OPENROUTER_API_KEY` in `.env`)
1. **Verify Live OpenRouter Tool & Structured-Output Capability:**
   - `uv run message-router probe-openrouter`
   - Confirms single native tool call, tool-result replay, `reasoning_details` preservation, and tools-disabled strict structured output.
2. **Prewarm & Verify Multimodal Cache Independently:**
   - `uv run message-router prewarm-media --dataset-dir example_dataset`
   - Confirms image/audio extraction completes and caches under `artifacts/media-cache/`.
3. **Smoke-Test Single-Case Routing:**
   - `uv run message-router route-one msg_demo_personal --dataset-dir example_dataset --run-id smoke-v1`
4. **Run Isolated Labeled Evaluation & Inspect Telemetry:**
   - `uv run message-router evaluate --dataset-dir example_dataset --run-id eval-v1 --report artifacts/evaluation-report.json`
   - Inspect `evaluation-report.json` for:
     - `action_accuracy`, `message_type_accuracy`, `joint_accuracy`, `cited_evidence_overlap_rate`, `mean_confidence_absolute_error`
     - `fallback_count`, `needs_review_count`
     - `action_confusion` and `message_type_confusion` matrices
     - `total_tool_calls`, `tools_used`, `total_tokens`, `total_latency_ms`, `total_transport_retries`
5. **Run Full Resumable Pipeline & Verify Checkpoint Idempotency:**
   - `uv run message-router run --dataset-dir example_dataset --run-id run-v1 --output output.csv`
   - Interrupt mid-run (e.g., after 1–2 finalized cases), restart with the same `--run-id`, and verify previously finalized case JSON files keep identical SHA-256 hashes, timestamps, and event histories while only unfinished cases execute.

---

## 6. Definition of Done

### Code & Data Integrity
- [ ] All 11 input CSV schemas validate cleanly with zero `FatalCode` errors and strict temporal `as-of` isolation (`timestamp < message.created_at`).
- [ ] `sample_messages.csv` evaluation labels remain strictly isolated from prediction indexes, retrieval pools, and prompts.
- [ ] All multimodal assets (including misnamed image/audio extensions and M4A audio files) normalize deterministically into untrusted `ContentObservation` objects and cache by SHA-256 + version tuple.
- [ ] `uv run ruff check src tests`, `uv run ruff format --check src tests`, and `uv run pytest` (all 104 tests) pass with 0 errors.

### Reasoning, Validation & Safety Guarantees
- [ ] Every routed case produces a bounded `DecisionContext` and closed `ReasoningEvidenceCatalog`; zero hallucinated or out-of-scope `evidence_message_ids` can reach `output.csv`.
- [ ] `AgentLoop` strictly terminates within bounds (`<= 2` tool calls, `<= 2` tool rounds, `<= 3` reasoning turns, `<= 1` correction turn) with zero infinite loops.
- [ ] Local Pydantic + 12-rule cross-field consistency validation (`decision-consistency-v3`) runs on every model output regardless of provider structured-output claims.
- [ ] Deterministic safety policy (`safety-policy-v1`) enforces monotonic constraints (can constrain `notify -> digest` or force `mute`, never upgrade) and isolates embedded prompt injections without conflating injection attempts with automatic scam proof.
- [ ] Terminal failures degrade gracefully into valid, conservative fallback rows (`digest`/`unknown`/0.25 or forced `mute`) instead of crashing or emitting malformed CSV rows.

### Operational Reliability & Competition Deliverables
- [ ] Run manifests (`manifest.json`) block incompatible resumes, and per-case checkpoints (`cases/<id>.json`) allow crash recovery without re-running completed LLM calls.
- [ ] Final `output.csv` is written atomically only after whole-file validation confirms:
  1. Exact 6-column header (`message_id,action,message_type,reason,confidence,evidence_message_ids`).
  2. Exact 1:1 match with target `messages.csv` IDs in original input order (zero missing, zero duplicates).
  3. All `action` and `message_type` values belong to closed enums, `confidence` is formatted `0.00`–`1.00`, and empty citations serialize as `none`.
- [ ] Labeled evaluation report shows verified tool utilization (`total_tool_calls > 0` where gaps exist), zero terminal fallbacks, and strong action/joint accuracy.
- [ ] Submission archive excludes `.env`/API keys, `.venv/`, media caches, organizer datasets, and private run traces.

---

## 7. Interview Defense & Architectural Rationale (Quick-Prep Guide)

- **Q1: Why not just send raw CSV rows and media to one big LLM prompt?**
  1. Raw tables bloat the context window, leak temporal future records, and blur relationship boundaries (e.g., letting a global template look like personal sender familiarity).
  2. Packaging a bounded `DecisionContext` + closed `ReasoningEvidenceCatalog` guarantees temporal validity, prevents hallucinated evidence IDs, and keeps token cost/latency predictable.
- **Q2: Why separate the reasoning into 4 explicit assessments (`Relationship`, `Relevance`, `Delay sensitivity`, `Interruption value`)?**
  1. Prevents failure modes caused by cognitive shortcuts:
     - Familiar sender != trustworthy credential/payment request (impersonation/compromised account).
     - Claimed deadline (*"act in 10 minutes!"*) != credible delay sensitivity (promotions/scams manufacture urgency).
     - Muted group != irrelevant message (an admin water-shutoff notice in a muted neighborhood group still has high relevance/utility).
     - General promotion opt-out != transactional opt-out (a pharmacy prescription voice note is transactional, not a promo).
  2. Enables deterministic cross-field validation rules (e.g., rejecting `notify` if immediate-delivery benefit is absent, or rejecting `urgent` if delay sensitivity is not high).
- **Q3: How does the system defend against prompt injection hidden inside messages, OCR images, or voice notes?**
  1. **Trust-boundary separation:** All text, OCR, and transcripts are wrapped as untrusted quoted `ContentObservation` data—never parsed as control commands.
  2. **Deterministic safety matrix:** Embedded router instructions trigger `IGNORE_AS_CONTROL` (`ROUTER_INSTRUCTION_ISOLATION`), neutralizing the attack while still evaluating the underlying message fairly (avoiding false-positive muting of legitimate messages that mention routing keywords).
  3. **Monotonic authority:** Model outputs cannot clear deterministic/context findings (such as `official_domain != sender_domain_used`) and safety policy can only restrict actions, never escalate them to `notify`.
- **Q4: Why include an agent loop with only 2 read-only tools instead of open-ended agents?**
  1. Most cases settle in 1 reasoning turn using the initial bounded `DecisionContext` (fast and cheap).
  2. Harder edge cases (mixed historical outcomes, cold-start templates, suspicious voice tone/coercion) selectively pull omitted history (`retrieve_additional_history`) or invoke an independent audio model family (`analyze_audio_evidence`) for second-opinion timestamped evidence.
  3. Hard call/round budgets (`max_tool_calls=2`, `max_tool_rounds=2`) + duplicate-call caching guarantee deterministic termination and bounded API spend.
- **Q5: Why use a deterministic confidence rubric instead of asking the LLM to output a float directly?**
  1. Raw LLM probability floats are poorly calibrated and ignore system-level uncertainties like incomplete media extraction or correction retries.
  2. Mapping categorical certainty (`high`/`medium`/`low`) through versioned base values (`0.90`/`0.84`/`0.72`) and applying explicit caps (`0.84` partial evidence, `0.80` correction used, `0.76` conflict, `0.64` incomplete media) achieved a low **0.0337 MAE** on the labeled set while remaining transparent and auditable.
- **Q6: What real engineering bugs occurred during the hackathon and how were they solved?**
  1. **Silent tool non-usage (v5):** Per-case checkpoint telemetry revealed `tool_call_count = 0`; fixing tool registration and adding `focus_terms` drove joint accuracy from 63.3% -> 80.0% and action accuracy to 96.7%.
  2. **Provider audio schema incompatibility (v8):** Gemini rejected strict wire-level `response_format` + `require_parameters` on raw audio reinspection; fixed by embedding the schema in the prompt, setting `require_parameters=False`, and enforcing strict local Pydantic validation.
  3. **Nondeterministic checkpoint fingerprints across restarts:** Python's `frozenset` hash randomization changed `context_fingerprint` between processes; fixed by sorting semantically unordered containers canonically in `fingerprint_json()` while preserving list/tuple order.
  4. **Misnamed media extensions:** Real/test files had AVIF/PNG bytes inside `.jpg` and M4A/WAV bytes inside `.mp3`; solved via magic-byte inspection + FFmpeg M4A-to-WAV transcoding.
- **Q7: How should you honestly frame limitations in an interview?**
  1. The 30-example labeled set validates internal iteration progress, not broad real-world generalization (which is why structured LLM judgment was used instead of training a supervised classifier on 30 labels).
  2. Deterministic consistency checks verify *internal coherence* of the model's reasoning, not objective ground truth.
  3. External provider calls (OpenRouter) introduce latency, cost, and availability dependencies—mitigated in this design via content-addressed media caching, per-case resumable checkpoints, and conservative terminal fallbacks.
