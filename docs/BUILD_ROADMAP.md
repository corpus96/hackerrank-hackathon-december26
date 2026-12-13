# December 2026 Challenge — Step-by-Step Agent & Evaluator Build Roadmap

> **Challenge:** HackerRank Orchestrate December 2026 — *Are the Campaigns Working?*  
> **Stack:** Python 3.12 · `uv` · Pydantic v2 · SQLite (`sqlite3`) · Direct Google Gemini API (`google-genai`) · `pytest` · `ruff`  
> **Architectural Lineage:** Adapted from the Top-4% (79/1,983) August 2026 Playbook (`docs/AGENT_IMPLEMENTATION_PLAYBOOK.md`) — *Hybrid Deterministic Python Boundaries + Multimodal LLM Semantic Judgment*.

---

## Mandatory Agent Continuity & Memory Rule (READ FIRST)

**Every coding agent working on this project MUST follow these rules automatically:**
1. **Spawn Subagents Proactively:** Any agent working on this project can and should spawn specialized subagents as needed (data verification, media prewarming, tool implementation, prompt tuning, eval sweeps, bug investigation) to protect context quality.
2. **Maintain `docs/*.md` Memory Automatically:** Whenever you make an architectural choice, discover an edge case in the 37 samples or 500 scored requests, change a prompt/model, or fix a bug, update `docs/DATA_AND_TRAPS.md`, this file (`docs/BUILD_ROADMAP.md`), or add a dedicated `docs/<decision>.md` immediately.
3. **Document BOTH Decision AND *Why*:** Every entry must record what was decided, why it was chosen over alternatives, and what metric/check validated it — so handoffs and `/compact` restarts stay effortless.
4. **Bilingual HTML Guide Sync Rule (`docs/guide_en.html` & `docs/guide_es.html`):**
   - After any meaningful architecture, configuration, workflow, or run-command change, proactively decide whether the human guides (`docs/guide_en.html` and `docs/guide_es.html`) should be updated so they stay accurate.
   - Whenever you decide to update the HTML guide, **ALWAYS update BOTH `docs/guide_en.html` AND `docs/guide_es.html` in the same turn** (matching steps, simple plain language, updated snippets, and synced `localStorage` checkbox keys).
5. **Stay Compliant:** Never modify `dataset/`, never hardcode answers or `sample_output.csv` labels, never hand-edit `output.csv`, and keep `log.txt` updated on every user turn per `AGENTS.md`.

---

## 1. Core Design Philosophy (Avoiding Vibe Coding + Meeting HuggingFace's 3 Pillars)

To avoid a brittle deterministic regex script (which loses points!) AND avoid a hallucinating free-form LLM (which violates budgets and cutoffs!), split authority cleanly:

1. **Deterministic Python Owns Trust, Math & Safety Boundaries:**
   - Strict temporal filtering (`reported_on <= as_of`, `delivery_date <= as_of`) and latest-snapshot resolution.
   - Exact scope eligibility (`eligible == 1`), cap math (`budget_usd`, `case_scopes.max_spend_usd`, active `ad_limits.max_spend_usd`), and arithmetic verification.
   - Closed `EvidenceCatalog` (every valid `source_id` for a case is registered before reasoning — zero fabricated citations!).
   - Content-addressed multimodal cache (SHA-256 of each `.jpg`/`.mp4` + model + prompt version).
   - Resumable per-case JSON checkpoints, full agent trace capture, token/cost telemetry logging, and atomic validated `output.csv` writing.

2. **Gemini Multimodal Agent Owns Semantic Reasoning (HuggingFace's 3 Pillars):**
   - **Pillar 1 — Reasoning Brain (`google-genai` Gemini model):** Interprets nuanced client questions (e.g., stress-tests, indivisible block quotes, artwork clearances, confounded A/B tests, peer benchmark comparability, creative briefs), weighs trade-offs, and emits strict Pydantic-validated campaign plans.
   - **Pillar 2 — Actions (Bounded Read-Only Case Tools):**
     - `get_campaign_brief(campaign_id)` — Loads the client's brief markdown & attribution window definitions.
     - `query_case_performance(case_id)` — Returns temporally-clean (`<= as_of`) scopes, deliveries, latest outcomes (funnel + qualifying), latest secondary metrics (with `meets_limit` and `pending`/`unavailable` flags), and active `ad_limits` (including full `reason` text!).
     - `get_ab_comparisons(case_id)` — Returns completed `ab_tests` (with pooled multi-delivery arms where applicable, `changed_element`, `held_fixed`, and confounding flags).
     - `inspect_creative_media(ad_id, question_focus)` — Returns cached structured Gemini visual/video inspection (OCR, scene timestamps, objects/cup counts, CTA, on-screen text) OR triggers targeted on-demand Gemini native video/image reinspection!
     - `get_video_segments(delivery_id)` — Returns `video_segment_metrics` converted cleanly to `MM:SS–MM:SS` with CTA clicks per 100 playbacks.
     - `get_peer_benchmarks(campaign_id)` — Returns `ad_source='peer'` creatives, peer scopes, and peer delivery/outcome/secondary metadata so the agent can judge comparability.
     - `verify_plan_math(draft_plan)` — Deterministic calculator/checker tool so the agent can self-check budget sums, caps, unit math, test cost feasibility, and deadlines before finalizing!
   - **Pillar 3 — Observability (Check, Iterate, Know When Done):**
     - Hard loop ceilings (`max_tool_calls=8`, `max_tool_rounds=4`, `max_correction_turns=1`) + duplicate tool-call caching.
     - Post-generation deterministic verifier (`decision_validator.py`) checks 12+ invariants (budget reconciliation, `unallocated_budget_usd` math, eligible scopes only, secondary limit adherence, zero hallucinated `source_id`s, valid JSON schemas, required creative/comparison fields).
     - On any invariant violation, feed exact violation codes back for **1 bounded self-correction turn**; log every tool call, thought summary, validation issue, and `usage_metadata` to per-case trace files!

---

## 2. Target Repository Layout Inside `code/`

Keep everything runnable inside `code/` so packaging `code.zip` is one clean command:

```text
code/
├── main.py                      # CLI entry point: `python3 code/main.py` (generates ../output.csv)
├── pyproject.toml               # Python >=3.12, google-genai, pydantic, python-dotenv, pytest, ruff
├── uv.lock                      # Locked deterministic dependencies
├── .env.example                 # GEMINI_API_KEY, GEMINI_REASONING_MODEL, GEMINI_MEDIA_MODEL, GEMINI_EVAL_MODEL
├── README.md                    # Setup, 1-command repro, comparison logic, eval methodology, nondeterminism & costs
├── src/campaign_agent/
│   ├── config.py                # Env loading, active model selection, rate-limit/retry knobs
│   ├── data/
│   │   ├── models.py            # Strict Pydantic v2 input/DB models + output contract schemas
│   │   ├── repository.py        # Read-only SQLite + CSV + brief loader with strict `as_of` SQL barriers
│   │   └── evidence_catalog.py  # Closed set of valid `source_id`s per case (blocks citation hallucination)
│   ├── media/
│   │   ├── cache.py             # SHA-256 content-addressed JSON cache for all 88 media files
│   │   └── gemini_inspector.py  # Native Gemini image & `.mp4` video inspection (`client.files.upload` + structured schema)
│   ├── agent/
│   │   ├── tools.py             # The 7 bounded read-only tools + deterministic math verifier
│   │   ├── prompts.py           # Versioned system instructions (domain rules, A/B confounding, peer comparability)
│   │   ├── loop.py              # Bounded Gemini tool-calling loop + single correction turn + trace recording
│   │   └── validator.py         # Deterministic post-check rules (budget, caps, eligibility, guardrails, citations)
│   ├── runtime/
│   │   ├── checkpoints.py       # Atomic per-case JSON checkpoints + run manifest fingerprint for safe resume
│   │   ├── telemetry.py         # Aggregates `usage_metadata` (calls, input/output/cached tokens, est. USD)
│   │   └── output_writer.py     # Whole-file schema & 500-row coverage validation + atomic `os.replace` CSV write
│   └── evaluator/
│       ├── checks.py            # Deterministic + LLM-judge checks (Evidence, Reasoning, Decision)
│       └── reporter.py          # Generates `evaluation/evaluation.md` (500 verdicts) & `evaluation/usage_report.md`
├── evaluation/
│   ├── main.py                  # Standalone evaluator entry point
│   ├── evaluation.md            # GENERATED: 1 verdict per scored `case_id` (500 cases)
│   ├── usage_report.md          # GENERATED: exact full-run model calls, tokens, and USD cost breakdown
│   └── traces/                  # GENERATED: scored agent traces (included in `code.zip`, NO secrets!)
└── tests/                       # Automated unit & integration tests (offline mocked Gemini + temporal/cap/math tests)
```

---

## 3. Chronological Build Phases (Human-in-the-Loop Control)

### Phase 0 — Environment & API Probe (30 mins)
- [ ] Initialize `code/pyproject.toml` with `uv` (Python 3.12, `google-genai`, `pydantic>=2`, `python-dotenv`, `pytest`, `ruff`).
- [ ] Create `code/.env` (excluded from git & `code.zip`!) with `GEMINI_API_KEY` and model env vars; commit only `code/.env.example`.
- [ ] Run a 10-line live probe script (`client.models.list()`, 1 structured JSON call, 1 native tool-calling turn, 1 `.mp4` upload check) to confirm your active Gemini model IDs and rate limits before writing pipeline code.

### Phase 1 — Typed Data Trust Boundary & `as_of` Temporal Shield
- [ ] Implement `repository.py` reading all 8 SQLite DBs + `campaign_briefs/*.md` + CSVs.
- [ ] Enforce `reported_on <= as_of` and `delivery_date <= as_of` in SQL.
- [ ] Implement latest-snapshot deduplication on `outcome_reports`, `secondary_reports`, and `ad_limits` (retaining active `effective_on` context and full `reason` text).
- [ ] Write unit tests proving the 181 future rows in scored cases are NEVER returned, and `ad_limits` `$0` updates override provisional caps.

### Phase 2 — Content-Addressed Multimodal Media Prewarming (88 Assets = 23.4 MB)
- [ ] Build `media/cache.py` keyed by `(sha256, model_id, prompt_version, schema_version)`.
- [ ] Prewarm all 60 `.jpg` images and 28 `.mp4` videos once via Gemini (`client.files.upload` for `.mp4`, inline bytes for `.jpg`) into structured JSON observations:
  - **Images:** exact visible text/OCR, visual objects & counts (e.g., 1 cup vs 2 cups!), layout/ownership charts, CTA button text, bundled offers.
  - **Videos:** timestamped scene timeline (`MM:SS–MM:SS`), on-screen text/captions, exact demo/selector/phone-shot appearance timestamps, spoken/audio summary, CTA placement.
- [ ] Track prewarm token usage separately AND include it in `usage_report.md` transparency!

### Phase 3 — Bounded Gemini Tool-Calling Agent + Deterministic Verifier
- [ ] Implement the 7 read-only tools in `agent/tools.py` backed by the closed `EvidenceCatalog`.
- [ ] Implement `agent/loop.py` using `google-genai` function declarations + final Pydantic `response_schema` structured output.
- [ ] Implement `agent/validator.py` checking:
  1. `sum(allocation_usd) + unallocated_budget_usd == budget_usd` (within float tolerance, exact formatting).
  2. Every funded `scope_id` has `eligible == 1` and `sum_in_scope <= scope.max_spend_usd`.
  3. Every funded `(ad_id, scope_id)` respects active `ad_limits.max_spend_usd` (including `$0` hard stops and indivisible block rules).
  4. Every funded placement has `meets_limit == True` on a **confirmed** secondary metric as of `as_of` (never fund `false` or `pending`!).
  5. Every `source_id` in `evidence_refs_json` exists in the case's `EvidenceCatalog`.
  6. Compact single-line valid JSON arrays in all 6 `_json` columns; `null` for pending, `0` for measured zero.
- [ ] Add 1 bounded correction turn when `validator.py` flags any violation.

### Phase 4 — Iterative Dev Evaluation on the 37 Samples (`sample_marketing_requests.csv`)
- [ ] Build an isolated sample scorer comparing your agent's predictions against `sample_output.csv` (allocations match, unallocated budget match, `meets_limit` accuracy, creative timestamp/element match, analyzed vs proposed comparison accuracy, citation validity, rationale quality).
- [ ] Run versioned iterations (`v1` -> `v2` -> `v3`...) just like the August Top-4% workflow:
  - Inspect failures by category (`cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, `>=` operator, confounded A/B tests, peer benchmarks, video timestamps, signed test quotes).
  - Fix root causes in tools, prompt instructions, or validator rules — **NEVER** hardcode sample IDs or answers!
- [ ] Verify resumable checkpointing (interrupt mid-run, restart, confirm zero duplicate API calls).

### Phase 5 — Whole-Agent Evaluator (`evaluation/evaluation.md`) & Usage Report (`evaluation/usage_report.md`)
- [ ] Build `code/evaluation/main.py` evaluating the **entire agent trace + final plan** for every scored `case_id` across the 3 required pillars from `problem_statement.md`:
  1. **Evidence:** Did the agent retrieve the brief, eligible scopes, active `ad_limits`, and `as_of`-compliant records? Any future leakage or missed creative inspection?
  2. **Reasoning:** Are primary/secondary metrics mathematically accurate? Are creative claims backed by exact timestamps/copy/visual evidence? Do A/B comparisons respect confounding, pooling, test cost (`estimated_cost_usd` vs `available_for_test_usd`), and deadlines (`fits_deadline`)?
  3. **Decision:** Does the plan maximize the right objective (`cost_per_outcome` / `net_value` / `max_confirmed_outcomes`), obey `eligible`, budget/scope/ad caps, and secondary guardrails (`<=` / `>=`), leaving unsupported funds unallocated?
- [ ] Combine deterministic check assertions (exact math, cutoff compliance, cap checks, citation verification) WITH an LLM-as-a-Judge pass (independent Gemini rubric prompt) to produce a clear PASS / WARN / FAIL verdict + concise reason + trace steps for **all 500 scored `case_id`s** in `code/evaluation/evaluation.md`.
- [ ] Generate `code/evaluation/usage_report.md` strictly from the final full 500-request run's recorded `usage_metadata` (provider, model names, call counts, input/output/cached tokens, per-model breakdown, overall totals, average tokens per request `/ 500`, estimated total USD, estimated USD per request `/ 500`).

### Phase 6 — Full 500-Case Production Run, Verification & Submission Packaging
- [ ] Run `python3 code/main.py` across all 500 rows in `dataset/marketing_requests.csv` -> generates root `output.csv` + traces + `usage_report.md`.
- [ ] Run `python3 code/evaluation/main.py` -> generates `code/evaluation/evaluation.md` (500 verdicts).
- [ ] Run automated submission validator checking:
  - `output.csv`: exact 8-column header, UTF-8, LF endings, 500 unique `case_id`s matching `marketing_requests.csv`, every `_json` cell parses as a JSON list of dicts on a single line.
  - `code.zip`: staged cleanly (NO `.env`, NO `.venv`, NO `__pycache__`, NO `dataset/`, NO `docs/`, NO nested ZIPs), contains `evaluation/evaluation.md`, `evaluation/usage_report.md`, scored traces, `README.md`, `pyproject.toml`/`uv.lock`. Test unzipping into a fresh temp folder!
  - `chat_transcript.zip`: contains `log.txt` and `agent-trace.zip` directly at archive root (verify with `python3 -m zipfile -l chat_transcript.zip`).
- [ ] Upload via HackerRank December challenge page (manual browser upload OR Orchestrate MCP upload) and complete the **30-minute AI voice interview**.

---

## 4. Architecture & Iteration Decisions Log (Update Automatically)

| Date | Phase | Decision | Why |
| --- | --- | --- | --- |
| 2026-12-12 | Planning | Hybrid Deterministic Python + Direct Google Gemini API (`google-genai`) | Prevents both deterministic-only score penalty AND LLM arithmetic/temporal-leakage errors; native Gemini video/image handling solves the 28 `.mp4` + 60 `.jpg` creative inspections cleanly. |
| 2026-12-12 | Planning | Content-addressed SHA-256 media prewarm cache for all 88 assets | Media corpus is only 88 files (23.41 MB) shared across 500 requests; prewarming once avoids 500x redundant video/image uploads and slashes token costs & latency. |
| 2026-12-12 | Planning | 7 read-only tools + closed `EvidenceCatalog` + 1 bounded correction turn | Directly satisfies HuggingFace's 3 Agent Pillars (Reasoning Brain / Actions / Observability) while guaranteeing bounded spend, zero fabricated `source_id`s, and reproducible traces for `evaluation.md`. |
| 2026-12-12 | Phase 2 | Sequential 5-RPM pacing + SHA-256 skip-if-cached in `prewarm.py` + `prewarm_usage.jsonl` | Initial 4-worker run hit Gemini Free Tier limits (5 RPM & 20 RPD on `gemini-3.8-flash`), caching 11/88 files; Free Tier 20 RPD blocks full 88-file prewarm and 500-case runs unless billing/Tier 1 is enabled. |
| 2026-12-12 | Phase 3 | Manual tool dispatch (`automatic_function_calling=disable`) + forced tools-disabled `response_schema=CampaignPlan` + max 1 correction turn | Disabling automatic function calling lets Python enforce `max_tool_calls=8`, duplicate-call caching, `EvidenceCatalog` registration, and exact trace logging; smoke test on `case_01` achieved 100% exact allocation/unallocated match on the first pass (`corrected=False`, `fallback=False`). |
| 2026-12-12 | Phase 4 | Centralized `code/src/campaign_agent/config.py` with `COMPLETE_UPPERCASE_WORDS` globals & zero CLI args in `code/main.py` | Keeps `.env` strictly for secrets/models while organizing all tunable pipeline knobs (`MAXIMUM_SCORED_REQUESTS`, pacing, tool budgets, filenames) by pipeline stage in one readable Python file; `python3 code/main.py` runs cleanly with zero flags. |
| 2026-12-12 | Docs | Added Bilingual HTML Guide Sync Rule into `docs/BUILD_ROADMAP.md` (instead of a new `.md` file) | Consolidates mandatory agent rules in the existing first-read handoff doc so every future agent considers updating the human guides and never lets EN/ES drift out of sync. |
| 2026-12-12 | Phase 4 | Pre-load `get_campaign_brief()` + `query_case_performance()` up front in Python inside `loop.py` | Pre-loads the 2 reports every case needs in Python ($0, ~2 ms) so Gemini skips wasted turns while keeping all 7 tools ready for A/B tests, videos, peers, and math checks (~50% fewer API calls across 500 cases). |
| 2026-12-12 | Phase 4 | Set `AGENT_THINKING_LEVEL = "minimal"` in `config.py` + concise output rules (`campaign-planner-v2`) | Live probe confirmed `thinking_level="minimal"` yields 0 thinking tokens on `gemini-3.5-flash-lite` (while `thinking_budget=0` throws 400); combined with concise JSON output, keeps remaining 441 cases under ~$3.60 (~70 MXN). |
| 2026-12-12 | Phase 5 | Implemented deterministic whole-agent evaluator (`code/evaluation/main.py`, `evaluator/{checks,reporter}.py`) | Audits all 500 scored traces + `output.csv` against `as_of`-filtered SQLite truth across Evidence, Reasoning, and Decision at $0 extra API cost, emitting 1 verdict + tool steps + reason per `case_id` in `code/evaluation/evaluation.md`. |
