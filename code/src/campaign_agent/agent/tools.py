"""7 bounded read-only case tools + duplicate-call caching + trace recording."""

import hashlib
import inspect
import json
from collections.abc import Callable
from pathlib import Path

from campaign_agent.config import MAXIMUM_TOOL_CALLS_PER_CASE
from campaign_agent.data.evidence_catalog import CampaignDataStore, EvidenceCatalog
from campaign_agent.data.models import MarketingRequest
from campaign_agent.media.gemini_inspector import inspect_media_cached
from campaign_agent.runtime.rate_limit import RateLimiter
from google import genai


class CaseToolkit:
    """Binds 7 read-only tools to a single MarketingRequest with strict call budgets & tracing."""

    def __init__(
        self,
        req: MarketingRequest,
        store: CampaignDataStore,
        catalog: EvidenceCatalog,
        media_cache_dir: Path,
        client: genai.Client | None = None,
        limiter: RateLimiter | None = None,
        max_tool_calls: int = MAXIMUM_TOOL_CALLS_PER_CASE,
    ) -> None:
        self.req = req
        self.store = store
        self.catalog = catalog
        self.media_cache_dir = media_cache_dir
        self.client = client
        self.limiter = limiter
        self.max_tool_calls = max_tool_calls

        self.snapshot = store.get_case_snapshot(req)
        self._register_snapshot_ids()

        self.tool_call_count = 0
        self._cache: dict[str, dict] = {}
        self.trace: list[dict] = []

    def _register_snapshot_ids(self) -> None:
        for sid in self.snapshot["scopes"]:
            self.catalog.register(sid, "scope")
        for d in self.snapshot["deliveries"]:
            self.catalog.register(d["delivery_id"], "delivery")
            self.catalog.register(d["ad_id"], "ad")
        for o in self.snapshot["outcomes"]:
            self.catalog.register(o["report_id"], "outcome_report")
        for s in self.snapshot["secondaries"]:
            self.catalog.register(s["report_id"], "secondary_report")
        for lim in self.snapshot["active_limits"].values():
            self.catalog.register(lim["limit_id"], "ad_limit")

    def _execute(self, name: str, args: dict, fn: Callable[[], dict]) -> dict:
        key = hashlib.sha256(
            json.dumps({"name": name, "args": args}, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        if key in self._cache:
            self.trace.append({"tool": name, "args": args, "cached": True})
            return self._cache[key]

        if self.tool_call_count >= self.max_tool_calls:
            err = {
                "error": f"TOOL_BUDGET_EXCEEDED: max {self.max_tool_calls} tool calls reached; finalize now."
            }
            self.trace.append({"tool": name, "args": args, "error": err["error"]})
            return err

        self.tool_call_count += 1
        result = fn()
        self._cache[key] = result
        self.trace.append(
            {
                "tool": name,
                "args": args,
                "cached": False,
                "call_index": self.tool_call_count,
                "result_keys": list(result.keys()),
            }
        )
        return result

    # --- Tool 1 ---
    def get_campaign_brief(self) -> dict:
        """Retrieve the shared campaign brief (goal, audience, qualifying outcome rules, budget, deadline)."""

        def _run() -> dict:
            brief = self.store.get_brief(self.req.campaign_id)
            self.catalog.register(self.req.campaign_id, "campaign_brief")
            return brief

        return self._execute("get_campaign_brief", {}, _run)

    # --- Tool 2 ---
    def query_case_performance(self) -> dict:
        """Return as_of-filtered scopes, eligibility, active ad_limits (with reason), and latest metrics."""

        def _run() -> dict:
            ad_ids = sorted({d["ad_id"] for d in self.snapshot["deliveries"]})
            ads = self.store.get_ads(ad_ids)
            for aid in ads:
                self.catalog.register(aid, "ad")
            return {
                "case_id": self.req.case_id,
                "as_of": self.req.as_of,
                "budget_usd": self.req.budget_usd,
                "objective": self.req.objective,
                "success_event": self.req.success_event,
                "secondary_rule": {
                    "metric": self.req.secondary_metric,
                    "operator": self.req.secondary_operator,
                    "limit_pct": self.req.secondary_limit_pct,
                },
                "scopes": list(self.snapshot["scopes"].values()),
                "active_ad_limits": list(self.snapshot["active_limits"].values()),
                "metrics_by_placement": list(self.snapshot["metrics_by_key"].values()),
                "ads_summary": [
                    {
                        "ad_id": a["ad_id"],
                        "brand": a["brand"],
                        "ad_source": a["ad_source"],
                        "cta": a["cta"],
                        "ad_copy": a["ad_copy"],
                        "has_media": bool(a["media_path"]),
                        "media_path": a["media_path"],
                    }
                    for a in ads.values()
                ],
            }

        return self._execute("query_case_performance", {}, _run)

    # --- Tool 3 ---
    def get_ab_comparisons(self) -> dict:
        """Return completed A/B comparisons available by as_of with arm-level deliveries and metrics."""

        def _run() -> dict:
            deliv_ids = [d["delivery_id"] for d in self.snapshot["deliveries"]]
            rows = self.store.get_ab_tests_for_deliveries(deliv_ids, self.req.as_of)
            by_comp: dict[str, list[dict]] = {}
            for r in rows:
                self.catalog.register(r["comparison_id"], "ab_test")
                by_comp.setdefault(r["comparison_id"], []).append(r)

            deliv_lookup = {d["delivery_id"]: d for d in self.snapshot["deliveries"]}
            out_lookup: dict[str, list[dict]] = {}
            for o in self.snapshot["outcomes"]:
                out_lookup.setdefault(o["delivery_id"], []).append(o)
            sec_lookup: dict[str, list[dict]] = {}
            for s in self.snapshot["secondaries"]:
                sec_lookup.setdefault(s["delivery_id"], []).append(s)

            comparisons = []
            for comp_id, comp_rows in by_comp.items():
                arms_map: dict[str, list[dict]] = {}
                for r in comp_rows:
                    arms_map.setdefault(r["arm_id"], []).append(r)
                arms_summary = []
                for arm_id, arm_rows in arms_map.items():
                    d_ids = [r["delivery_id"] for r in arm_rows]
                    spend = sum(deliv_lookup[did]["spend_usd"] for did in d_ids if did in deliv_lookup)
                    arms_summary.append(
                        {
                            "arm_id": arm_id,
                            "delivery_ids": d_ids,
                            "ad_ids": sorted({deliv_lookup[did]["ad_id"] for did in d_ids if did in deliv_lookup}),
                            "total_spend_usd": round(spend, 2),
                            "assignment_method": arm_rows[0]["assignment_method"],
                            "changed_element": arm_rows[0]["changed_element"],
                            "held_fixed": arm_rows[0]["held_fixed"],
                            "outcomes": [o for did in d_ids for o in out_lookup.get(did, [])],
                            "secondaries": [s for did in d_ids for s in sec_lookup.get(did, [])],
                        }
                    )
                comparisons.append({"comparison_id": comp_id, "arms": arms_summary})
            return {"comparisons": comparisons}

        return self._execute("get_ab_comparisons", {}, _run)

    # --- Tool 4 ---
    def inspect_creative_media(self, ad_id: str) -> dict:
        """Inspect an ad's copy, CTA, and cached Gemini visual/video observations (timestamps & object counts)."""

        def _run() -> dict:
            ads = self.store.get_ads([ad_id])
            if ad_id not in ads:
                return {"error": f"Unknown ad_id: {ad_id}"}
            ad = ads[ad_id]
            self.catalog.register(ad_id, "ad")
            result: dict = {
                "ad_id": ad["ad_id"],
                "brand": ad["brand"],
                "ad_source": ad["ad_source"],
                "ad_copy": ad["ad_copy"],
                "cta": ad["cta"],
                "media_path": ad["media_path"],
                "media_observation": None,
            }
            if ad["media_path"]:
                full_path = self.store.dataset_dir / ad["media_path"]
                if full_path.is_file():
                    sha = hashlib.sha256(full_path.read_bytes()).hexdigest()[:16]
                    existing = sorted(self.media_cache_dir.glob(f"{sha}_*_v1.json"))
                    if existing:
                        result["media_observation"] = json.loads(
                            existing[0].read_text(encoding="utf-8")
                        )
                    elif self.client is not None:
                        result["media_observation"] = inspect_media_cached(
                            self.client, full_path, self.media_cache_dir, limiter=self.limiter
                        )
                    else:
                        result["media_observation"] = {"status": "uncached_no_client"}
            return result

        return self._execute("inspect_creative_media", {"ad_id": ad_id}, _run)

    # --- Tool 5 ---
    def get_video_segments(self, delivery_id: str) -> dict:
        """Return video playback retention and CTA clicks per 100 starts with MM:SS–MM:SS timestamps."""

        def _run() -> dict:
            segs = self.store.get_video_segments(delivery_id, self.req.as_of)
            for s in segs:
                self.catalog.register(s["segment_report_id"], "video_segment")
            return {"delivery_id": delivery_id, "segments": segs}

        return self._execute("get_video_segments", {"delivery_id": delivery_id}, _run)

    # --- Tool 6 ---
    def get_peer_benchmarks(self) -> dict:
        """Return competitor (peer) ads, peer scopes, and performance records to check benchmark comparability."""

        def _run() -> dict:
            peers = self.store.get_peer_benchmarks(self.req.campaign_id, self.req.as_of)
            for block in peers:
                for a in block["peer_ads"]:
                    self.catalog.register(a["ad_id"], "peer_ad")
                for sc in block["peer_scopes"]:
                    self.catalog.register(sc["scope_id"], "peer_scope")
                for d in block["peer_deliveries"]:
                    self.catalog.register(d["delivery_id"], "peer_delivery")
                for o in block["peer_outcomes"]:
                    self.catalog.register(o["report_id"], "peer_outcome")
                for s in block["peer_secondaries"]:
                    self.catalog.register(s["report_id"], "peer_secondary")
            return {"peers": peers}

        return self._execute("get_peer_benchmarks", {}, _run)

    # --- Tool 7 ---
    def verify_plan_math(
        self, allocations_json: str, proposed_test_cost_usd: float = 0.0
    ) -> dict:
        """Deterministically check draft allocations against budget, scope caps, ad_limits, eligibility, guardrails, and test cost."""

        def _run() -> dict:
            try:
                allocs = json.loads(allocations_json)
            except json.JSONDecodeError as exc:
                return {"ok": False, "errors": [f"INVALID_JSON: {exc}"]}

            if not isinstance(allocs, list):
                return {"ok": False, "errors": ["allocations_json must be a JSON list"]}

            errors: list[str] = []
            spent = 0.0
            scope_totals: dict[str, float] = {}
            scopes = self.snapshot["scopes"]
            active_limits = self.snapshot["active_limits"]
            metrics_by_key = self.snapshot["metrics_by_key"]

            for item in allocs:
                aid = item.get("ad_variant_id") or item.get("ad_id")
                scope_obj = item.get("scope")
                sid = scope_obj.get("scope_id") if isinstance(scope_obj, dict) else item.get("scope_id")
                amt = float(item.get("allocation_usd", 0.0))
                if amt < 0:
                    errors.append(f"NEGATIVE_ALLOCATION: ({sid}, {aid}) = {amt}")
                spent += amt
                sc = scopes.get(sid)
                if not sc or sc["eligible"] != 1:
                    errors.append(f"INELIGIBLE_SCOPE: {sid}")
                scope_totals[sid] = scope_totals.get(sid, 0.0) + amt
                if sc and sc["max_spend_usd"] is not None and scope_totals[sid] > sc["max_spend_usd"] + 0.01:
                    errors.append(f"SCOPE_CAP_EXCEEDED: {sid} ({scope_totals[sid]} > {sc['max_spend_usd']})")
                lim = active_limits.get((sid, aid))
                if lim and lim["max_spend_usd"] is not None and amt > lim["max_spend_usd"] + 0.01:
                    errors.append(f"AD_LIMIT_EXCEEDED: ({sid}, {aid}) ({amt} > {lim['max_spend_usd']})")
                m = metrics_by_key.get((sid, aid))
                if not m or m["secondary_status"] != "confirmed" or m["meets_limit"] is not True:
                    errors.append(f"UNVERIFIED_OR_FAILED_GUARDRAIL: ({sid}, {aid})")

            unalloc = round(self.req.budget_usd - spent, 2)
            if unalloc < -0.01:
                errors.append(f"OVER_BUDGET: spent={spent} > budget={self.req.budget_usd}")

            fits_test = (
                unalloc + 1e-9 >= proposed_test_cost_usd if proposed_test_cost_usd > 0 else None
            )
            return {
                "ok": len(errors) == 0,
                "total_allocated_usd": round(spent, 2),
                "unallocated_budget_usd": max(0.0, unalloc),
                "available_for_test_usd": max(0.0, unalloc),
                "proposed_test_cost_usd": proposed_test_cost_usd,
                "fits_budget": fits_test,
                "errors": errors,
            }

        return self._execute(
            "verify_plan_math",
            {
                "allocations_json": allocations_json,
                "proposed_test_cost_usd": proposed_test_cost_usd,
            },
            _run,
        )

    def as_functions(self) -> list[Callable]:
        return [
            self.get_campaign_brief,
            self.query_case_performance,
            self.get_ab_comparisons,
            self.inspect_creative_media,
            self.get_video_segments,
            self.get_peer_benchmarks,
            self.verify_plan_math,
        ]

    def dispatch(self, name: str, args: dict) -> dict:
        fn_map: dict[str, Callable] = {fn.__name__: fn for fn in self.as_functions()}
        if name not in fn_map:
            return {"error": f"Unknown tool: {name}"}
        fn = fn_map[name]
        accepted = set(inspect.signature(fn).parameters.keys())
        filtered_args = {k: v for k, v in (args or {}).items() if k in accepted}
        try:
            return fn(**filtered_args)
        except TypeError as exc:
            return {"error": f"Invalid arguments for {name}: {exc}"}
