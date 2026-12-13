# Campaign Budget Allocation Agent — HackerRank Orchestrate December 2026

Hybrid **Deterministic Python + Multimodal Google Gemini (`google-genai`)** agent that recommends campaign budget allocations, creative edits, and A/B test plans across 30 client campaigns (500 scored requests in `dataset/marketing_requests.csv`).

---

## Architecture Overview

- **Deterministic Data Trust Boundary (`src/data/repository.py`, `src/campaign_agent/data/evidence_catalog.py`):**
  - Enforces strict SQL temporal isolation (`reported_on <= as_of`, `delivery_date <= as_of`, and `effective_on <= as_of` for `ad_limits`) with `ROW_NUMBER()` latest-snapshot deduplication so future rows and provisional revisions never leak.
  - Registers every exposed record into a closed `EvidenceCatalog` so the agent cannot fabricate `source_id` citations.
- **Multimodal Media Cache (`src/campaign_agent/media/gemini_inspector.py`):**
  - Inspects `.jpg` stills and `.mp4` videos natively via Gemini (`client.files.upload` + strict Pydantic `MediaObservation` schema) and caches results by SHA-256 to avoid redundant media calls.
- **Bounded Tool-Calling Agent (`src/campaign_agent/agent/`):**
  - Pre-loads the 2 reports every case needs (`get_campaign_brief` + `query_case_performance`) up front in Python ($0, ~2 ms) so Gemini skips wasted turns, while keeping all 7 read-only tools (`get_campaign_brief`, `query_case_performance`, `get_ab_comparisons`, `inspect_creative_media`, `get_video_segments`, `get_peer_benchmarks`, `verify_plan_math`) ready for A/B tests, videos, peers, and math checks (~50% fewer API calls) with duplicate-call caching and hard ceilings configured in `src/campaign_agent/config.py`.
  - Forces a final tools-disabled structured JSON response (`CampaignPlan`), validates it deterministically via `validate_plan()` (budget reconciliation, scope eligibility, scope/ad caps, confirmed `<=` / `>=` guardrails, comparison schemas, and citation membership), and allows at most **1 self-correction turn** before falling back conservatively.
- **How Comparisons Are Used:**
  - Completed `ab_tests` available by `as_of` are aggregated by arm (pooling multi-delivery arms when present). When an experiment varied multiple creative variables simultaneously, the agent compares the full ads without crediting a single element and proposes an isolated follow-up test.
  - Proposed future tests compute `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` (when prices/deadlines are specified) while keeping `unallocated_budget_usd` strictly equal to remaining budget after rollout allocations alone.
- **How the Evaluator Reviews Decisions (`evaluation/main.py`):**
  - Audits every scored `case_id` across **Evidence** (brief/scope/cutoff retrieval), **Reasoning** (metric math, creative/video backing, A/B confounding & test feasibility), and **Decision** (objective alignment, eligibility, caps, and secondary limits), writing one verdict per scored case to `evaluation/evaluation.md` and full-run token/cost telemetry to `evaluation/usage_report.md`.

---

## Setup Instructions

Requires **Python 3.12+**.

```bash
# Option A: Using uv (recommended)
cd code
uv venv ../.venv
uv pip install --python ../.venv/bin/python -e .

# Option B: Using standard pip
python3 -m venv .venv
source .venv/bin/activate
pip install -e code/
```

Copy the environment template and set your Google Gemini API key:

```bash
cp code/.env.example code/.env
# Edit code/.env and set GEMINI_API_KEY
```

All non-secret pipeline parameters (such as `MAXIMUM_SCORED_REQUESTS`, `CHECKPOINT_RUN_NAME`, pacing, and tool budgets) are centralized in `code/src/campaign_agent/config.py`. Keep `MAXIMUM_SCORED_REQUESTS = 0` for all 500 scored requests.

---

## Reproduce `output.csv` & Evaluation Reports

Run from the repository root (with the `dataset/` folder present):

```bash
# 1. Generate root output.csv, scored traces (code/evaluation/traces/), and usage_report.md
python3 code/main.py

# 2. Run the whole-agent evaluator -> writes code/evaluation/evaluation.md (500 verdicts)
python3 code/evaluation/main.py

# 3. Run offline unit and integration tests
pytest code/tests/ -v
```

*(If running from an extracted `code.zip` directory placed directly alongside `dataset/`, run `python3 main.py`.)*

---

## Model Costs & Nondeterminism Notes

- **Models:** Uses `GEMINI_REASONING_MODEL` (default `gemini-4-hydrogen`), `GEMINI_MEDIA_MODEL` (default `gemini-3.8-flash`), and `GEMINI_EVAL_MODEL` (default `gemini-3.8-flash`) via the official `google-genai` SDK. Exact call counts, token counts (including thinking tokens), and estimated USD costs for the submitted run are recorded in `evaluation/usage_report.md`.
- **Reproducibility & Nondeterminism:** LLM calls are inherently nondeterministic across re-runs. Variance is minimized via low temperature (`0.1`), deterministic SQL aggregation, strict Pydantic JSON schemas, deterministic post-validation (`validate_plan`), SHA-256 media caching, and atomic per-case checkpoints (`code/.runs/<CHECKPOINT_RUN_NAME>/cases/`).
