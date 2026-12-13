# December 2026 Challenge — Data Anatomy, Hidden Traps & Output Contract

> **Challenge:** HackerRank Orchestrate December 2026 — *Are the Campaigns Working?*  
> **Scope:** 30 marketing agency client campaigns · 500 scored requests (`dataset/marketing_requests.csv`) · 37 worked samples (`dataset/sample_marketing_requests.csv` + `dataset/sample_output.csv`)  
> **Status:** Verified directly against the local `dataset/` SQLite databases, CSVs, campaign briefs, and media files on 2026-12-12.

---

## Mandatory Agent Continuity & Memory Rule (READ FIRST)

**Every coding agent working on this project MUST follow these rules automatically:**
1. **Spawn Subagents Proactively:** Whenever a task benefits from isolated context (deep data audits, tool module builds, multimodal extraction, evaluator sweeps, bug triage), spawn or delegate to dedicated subagents instead of bloating one conversation window.
2. **Persist Memory in `docs/*.md` Automatically:** After major discoveries, schema insights, design choices, or bug fixes, update this file or `docs/BUILD_ROADMAP.md` (or add a focused `docs/<topic>.md`) so future agents—or the same agent after `/compact`—never lose context.
3. **Always Record Decisions AND *Why*:** Never log just *what* changed. Always record:
   - **Decision made**
   - **Why** (evidence, trade-offs, alternatives rejected)
   - **Impact on requirements / guardrails / interview defense**
4. **Keep `docs/` Clean & Excluded:** `docs/` is listed in `.gitignore` and MUST NOT be packaged inside `code.zip`. Keep `dataset/` completely untouched.
5. **Bilingual HTML Sync:** Before finishing any meaningful workflow/config/architecture change, decide whether `docs/guide_en.html` and `docs/guide_es.html` need an update—if yes, **ALWAYS update both** in the same turn (see `docs/BUILD_ROADMAP.md`).
6. **Maintain `log.txt`:** Append every development turn to `log.txt` beside `AGENTS.md` using the exact format in `AGENTS.md`.

---

## 1. Complete Dataset Inventory (`dataset/`)

| File / Folder | Count / Size | Key Purpose & Join Path |
| --- | --- | --- |
| `marketing_requests.csv` | **500** scored rows | Target requests (`case_id`, `campaign_id`, `question`, `as_of`, `decision_deadline`, `budget_usd`, `objective`, `success_event`, `outcome_value_usd`, `incentive_cost_usd`, `secondary_metric`, `secondary_operator`, `secondary_limit_pct`). |
| `sample_marketing_requests.csv` | **37** sample rows | Local dev/eval inputs (MUST stay strictly isolated from scored prediction logic—no hardcoded answers). |
| `sample_output.csv` | **37** worked rows | Reference worked plans matched by `case_id`. Goldmine for verifying schema, JSON keys, and edge-case reasoning. |
| `output.csv` | 1 header line | Exact 8-column submission header template. |
| `output_json.md` | Field spec | Canonical examples for all 6 `_json` columns. |
| `campaign_briefs/*.md` | **30** Markdown files | Shared brief per campaign (goal, audience, qualifying outcome attribution windows, total budget, testing allowance, deadline). |
| `ads.sqlite` | **221** rows | 207 `campaign` ads + **14 `peer`** ads. `media_path` is empty (`''`) for 8 text-only ads. |
| `media/` | **88** files (23.41 MB) | **60 `.jpg`** + **28 `.mp4`** (max file size: 3.78 MB). Magic bytes verified clean (`0` misnamed extensions in kickoff pack, still check bytes defensively!). |
| `case_scopes.sqlite` | **1,239** rows | `726` eligible (`eligible=1`), `468` ineligible (`eligible=0`), `45` peer scopes (`case_id IS NULL`, `eligible IS NULL`, `max_spend_usd IS NULL`). |
| `ad_limits.sqlite` | **792** rows | Ad+scope spend caps, remaining capacity, effective/reported dates, AND critical policy/pricing/artwork text in `reason`. |
| `delivery_report.sqlite` | **2,155** rows | Historical ad deliveries (`delivery_id`, `scope_id`, `ad_id`, `delivery_date`, `impressions`, `clicks`, `interactions`, `video_starts`, `spend_usd`). **10 `(scope_id, ad_id)` pairs have multiple deliveries.** |
| `outcome_reports.sqlite` | **4,571** rows | `2,289` `funnel` rows + `2,282` `outcome` rows; `62` pending rows (`count IS NULL`, `settles_on` populated); `522` rows with `measurement_definition`. **167 `(delivery_id, event)` pairs have multiple snapshots.** |
| `secondary_reports.sqlite` | **2,193** rows | Guardrail metric numerator/denominator/window_days; `77` pending rows (`numerator IS NULL`, `settles_on` populated); `0` zero-denominator rows currently (still handle zero-denom -> `unavailable`!). **76 `(delivery_id, metric)` pairs have multiple snapshots.** |
| `ab_tests.sqlite` | **210** rows | **98** distinct `comparison_id`s mapping `arm_id` -> `delivery_id`, `assignment_method`, `changed_element`, `held_fixed`, `reported_on`. **14 arms span multiple deliveries** (pool when supported!). |
| `video_segment_metrics.sqlite` | **594** rows | Timestamped playback retention & `cta_clicks` (`segment_start_ms`, `segment_end_ms`, `playbacks_at_start`, `playbacks_at_end`, `cta_clicks`, `reported_on`). |

---

## 2. Exact SQLite Join Graph

```text
marketing_requests.csv (case_id, campaign_id, as_of)
 ├── campaign_id ──> dataset/campaign_briefs/<brand>.md (match via campaign_id header in brief)
 ├── campaign_id ──> ads.sqlite (ad_id, ad_source IN ('campaign','peer'), ad_copy, cta, media_path)
 └── case_id ──────> case_scopes.sqlite (scope_id, eligible, max_spend_usd, market/audience/channel)
                        ├── scope_id ──> ad_limits.sqlite (scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason)
                        └── scope_id ──> delivery_report.sqlite (delivery_id, scope_id, ad_id, spend_usd, ...)
                                            ├── delivery_id ──> outcome_reports.sqlite (stage='funnel'|'outcome', count, reported_on, settles_on)
                                            ├── delivery_id ──> secondary_reports.sqlite (metric, numerator, denominator, window_days, reported_on, settles_on)
                                            ├── delivery_id ──> ab_tests.sqlite (comparison_id, arm_id, changed_element, held_fixed, reported_on)
                                            └── delivery_id ──> video_segment_metrics.sqlite (segment_start_ms, segment_end_ms, cta_clicks, reported_on)

Peer Benchmark Path:
ads.sqlite (ad_source='peer', campaign_id) ──> delivery_report.sqlite (ad_id) ──> case_scopes.sqlite (case_id IS NULL)
```

---

## 3. The 10 Deadly Traps Discovered in the Real Data

Every single one of these traps WILL silently wreck your score if your deterministic data layer doesn't enforce them:

### Trap 1: Temporal Leakage (`reported_on > as_of`) — **181 Future Rows in Scored Cases!**
- Verified counts of rows in scored cases where `reported_on > request.as_of`:
  - `outcome_reports`: **54** future rows
  - `secondary_reports`: **11** future rows
  - `ad_limits`: **116** future rows
  - `ab_tests`: `0` (still filter `reported_on <= as_of` everywhere!)
- **Rule:** Every SQL query MUST filter `reported_on <= as_of` (and `delivery_date <= as_of`). Never let future rows enter the LLM prompt.

### Trap 2: Multiple Snapshots & Revisions (Do NOT `SUM` Snapshots!)
- `outcome_reports` has **167 `(delivery_id, event)` pairs** with multiple `reported_on` dates!
  - Example (`delivery_1000`): `count=140` on `2026-08-20`, revised down to `count=70` on `2026-08-28`.
  - Example (`delivery_1003`): `count=NULL, settles_on=2026-12-15` on `2026-12-13`, settled to `count=22` on `2026-12-16`.
- `secondary_reports` has **76 `(delivery_id, metric)` pairs** with multiple snapshots.
- **Rule:** After filtering `reported_on <= as_of`, select ONLY the **latest** row by `reported_on` per `(delivery_id, event)` or `(delivery_id, metric)`.

### Trap 3: `ad_limits` Provisional vs Updated vs Future `effective_on` (194 Multi-Row Pairs!)
- Real example in `ad_limits.sqlite` (`scope_1017`, `ad_50`):
  1. `reported_on=2026-12-11, effective_on=2026-12-11` -> `max_spend_usd = 125.0` ("Provisional allocation...")
  2. `reported_on=2026-12-16, effective_on=2026-12-16` -> `max_spend_usd = 0.0` ("Updated operations approval..." — **HARD STOP!**)
  3. `reported_on=2026-12-17, effective_on=2026-12-21` -> `max_spend_usd = 125.0` ("Next release..." — **FUTURE!**)
- **Rule:** Filter `reported_on <= as_of`, inspect BOTH `effective_on` and the latest superseding row. Never blindly take `MIN` or `MAX` across historical provisional rows — take the active effective approval as of `as_of`, AND pass the timeline to the agent when `effective_on` matters for deadlines/test slots!

### Trap 4: Critical Hidden Specs Inside `ad_limits.reason`
- Don't treat `ad_limits.reason` as throwaway prose! It contains **machine-critical rules**:
  - **288 rows** with `"signed"` terms (e.g., New York test slot date, `$22` per-arm media floor, `$6` one-time setup fee, `15` required recipients, `18/day` assignment cap, `2` review days, `"start date is day zero"`).
  - **20 rows** with indivisible `"block"` quotes (`"Signed indivisible booking: $131 total... No partial placement"`).
  - **22 rows** with `"artwork"` clearance requirements (`"Artwork must show a team, project or key-level ownership breakdown. Keep the low-commitment Learn More action"`).
- **Rule:** ALWAYS surface active `ad_limits.reason` text verbatim to the Reasoning Brain, AND verify `ad_limits.max_spend_usd` and `case_scopes.max_spend_usd` deterministically!

### Trap 5: Three Different Primary Objectives + Special Question Rules
Across the 500 scored requests:
1. `cost_per_outcome` (**418** cases): Minimize `spend_usd / qualifying_outcomes`. Watch for `0` outcomes -> `unavailable` (`null`), never divide by zero!
2. `net_value` (**52** cases): Maximize net economic contribution. Check BOTH CSV columns (`outcome_value_usd` populated in 36 cases, `incentive_cost_usd` in 10 cases) AND question-text overrides (e.g., *"signed contribution terms: $22 for ad_09 and $25 for ad_11"* or *"project whole outcomes by multiplying reservation price by historical outcomes per dollar and rounding down"*). Leave unallocated if net value <= 0!
3. `max_confirmed_outcomes` (**30** cases): Maximize confirmed (or projected whole-block) qualifying outcomes within budget and secondary limit.

### Trap 6: Both `<=` AND `>=` Secondary Limit Operators!
- In `marketing_requests.csv`:
  - `<=` (**490** cases): e.g., return rate `<= 8%`, uninstall rate `<= 10%`, cancellation rate `<= 9%`.
  - `>=` (**10** cases): e.g., delivery success rate `>= 92%`, verification rate `>= 94%`, two-channel publish success `>= 89%`!
- **Exact Boundary Check (`case_25` trap):** `>= 94%` means `94.0%` PASSES! Don't accidentally write strict `>` or `<`.
- **Pending Secondary Metric (`status = "pending"`):** If the secondary report is pending at `as_of`, `meets_limit` MUST be `null`, and you **CANNOT** fund that unverified placement today!

### Trap 7: Funnel Metrics vs Qualifying Outcomes (Vanity Trap)
- `outcome_reports` has `stage='funnel'` (2,289 rows: clicks, installs, form submissions, scheduled announcements, order starts) AND `stage='outcome'` (2,282 rows: fulfilled orders, verified downloads, retained purchases).
- Many questions explicitly test whether the agent falls for vanity funnel leaders (`case_06` form submissions, `case_14` scheduled announcements, `case_22` installs, `case_31` Copilot installs).
- **Rule:** Always optimize on `stage='outcome'` matching `request.success_event`!

### Trap 8: Scope Eligibility & Spending Caps Stacking
- `case_scopes.eligible == 0` -> **NEVER FUND** (even if it has the highest outcomes in the city, like `case_02` Chicago's 30-request ineligible audience!).
- `case_scopes.max_spend_usd == 0` -> Market is closed (`case_03` Twin Cities, `case_04` Boston).
- Effective max spend for `(ad_id, scope_id)` is bounded by:
  - `request.budget_usd` (sum of all allocations <= `budget_usd`)
  - `case_scopes.max_spend_usd` (sum of allocations in that scope <= scope cap)
  - Active `ad_limits.max_spend_usd` (allocation for that ad in that scope <= ad cap)
  - Indivisible block rules (either `0` or exact block quote when specified!)
- **Crucial Accounting Rule:** `unallocated_budget_usd = budget_usd - sum(allocation_usd)` from **rollout allocations alone**. Do NOT subtract proposed future test costs from `unallocated_budget_usd`! Instead, compare `estimated_cost_usd` against `available_for_test_usd` inside `comparisons_json`.

### Trap 9: Confounded A/B Tests & Non-Comparable Peer Ads
- If `ab_tests.changed_element` changed **multiple variables** (e.g., `case_32` CHAGEE changed BOTH flavor *and* cup count), you can compare the full ads, but you **MUST NOT** give one single creative element credit—propose an isolated follow-up test!
- If a **peer ad** (`ad_source='peer'`, `case_scopes.case_id IS NULL`) bundled extra offers/discounts or had a different goal/audience/window (`case_33` Meesho vs Flipkart), explain why its numbers cannot serve as a benchmark, while safely borrowing creative ideas for a controlled client test.

### Trap 10: Video Timestamps & Exact Media Inspection
- `video_segment_metrics` stores milliseconds (`segment_start_ms`, `segment_end_ms`) measured from the start of the linked original `.mp4`. Convert cleanly to `MM:SS–MM:SS` (or `00:04–00:07.8` when sub-second!).
- Never guess what happens inside a `.jpg` or `.mp4` from filenames or copy alone! Use **Gemini native multimodal inspection** (cached by SHA-256!) to inspect exact scenes, on-screen text, timestamps, cup counts, artwork compliance, and peer bundled offers.

---

## 4. Exact `output.csv` Contract (Disqualification Guardrails)

- **Location:** Repository root `output.csv` (generated by running the solution API — **NEVER edit by hand or patch individual rows!**).
- **Encoding & Format:** UTF-8, LF (`\n`) line endings, **exactly 500 data rows** (501 lines including header), 1:1 `case_id` match with `dataset/marketing_requests.csv`.
- **Exact Header Order:**
  ```text
  case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
  ```
- **JSON Cell Rules:**
  - Every `_json` cell MUST be a **compact, single-line JSON array of objects** (`[]` if empty).
  - Pending / undefined values -> JSON `null`. Measured zero -> numeric `0`.
  - Valid `status` values in `decision_metrics_json`: `confirmed`, `pending`, `unavailable`, `partial_window`, `projected`.
  - `meets_limit` in `secondary`: `true`, `false`, or `null`.
  - `comparisons_json` `status`: `analyzed` (requires recorded `comparison_id`, `arms`, `varied`, `held_fixed`, `finding`) or `proposed` (`comparison_id: null`, `arms`, `varied`, `held_fixed`, `decision_rule`, plus `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` when prices/deadlines are provided).
  - `evidence_refs_json`: Only cite REAL `source_id` values present in the case's verified evidence catalog (`case_*`, `scope_*`, `delivery_*`, `outcome-report_*`, `secondary-report_*`, `ad-limit_*`, `ab-test_*`, `video-segment_*`, `ad_*`, `campaign_*`). Zero hallucinated IDs!

---

## 5. Decisions Log (Append New Entries Below)

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-12 | Target **Python 3.12 + `uv` + Pydantic v2 + Direct Google Gemini API (`google-genai`)** | Direct Gemini API natively reads `.mp4` videos (with timestamp precision!) and `.jpg` stills without brittle frame-slicing hacks, provides native `response_schema` structured JSON + `usage_metadata` for `evaluation/usage_report.md`, and fits the 88-file (23.41 MB) media corpus cleanly. |
| 2026-12-12 | Keep **two focused handoff docs** (`DATA_AND_TRAPS.md` + `BUILD_ROADMAP.md`) + **two linked early-2000s HTML guides** (`guide_en.html` & `guide_es.html`) | Separates factual data/traps reference from build roadmap for fast agent retrieval and prevents compaction amnesia; bilingual HTML guides give the human full understanding and control (zero vibe-coding). |
