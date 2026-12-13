"""Whole-agent evaluator checks across Evidence, Reasoning, and Decision pillars."""

import json
from dataclasses import dataclass, field

from campaign_agent.agent.validator import validate_plan
from campaign_agent.data.evidence_catalog import CampaignDataStore, EvidenceCatalog
from campaign_agent.data.models import CampaignPlan, MarketingRequest


@dataclass
class CaseEvaluation:
    case_id: str
    verdict: str  # PASS, WARN, FAIL
    evidence: str  # PASS, WARN, FAIL
    reasoning: str  # PASS, WARN, FAIL
    decision: str  # PASS, WARN, FAIL
    steps: str
    reason: str
    tools_used: list[str] = field(default_factory=list)
    correction_used: bool = False
    fallback_used: bool = False


def _build_valid_catalog(store: CampaignDataStore, req: MarketingRequest, snap: dict) -> set[str]:
    """Reconstruct the full set of as_of-valid source_ids for this case."""
    catalog = EvidenceCatalog(req.case_id, req.campaign_id)
    for sid in snap["scopes"]:
        catalog.register(sid, "scope")
    for d in snap["deliveries"]:
        catalog.register(d["delivery_id"], "delivery")
        catalog.register(d["ad_id"], "ad")
    for o in snap["outcomes"]:
        catalog.register(o["report_id"], "outcome_report")
    for s in snap["secondaries"]:
        catalog.register(s["report_id"], "secondary_report")
    for lim in snap["active_limits"].values():
        catalog.register(lim["limit_id"], "ad_limit")

    deliv_ids = [d["delivery_id"] for d in snap["deliveries"]]
    for ab in store.get_ab_tests_for_deliveries(deliv_ids, req.as_of):
        catalog.register(ab["comparison_id"], "ab_test")
    for did in deliv_ids:
        for seg in store.get_video_segments(did, req.as_of):
            catalog.register(seg["segment_report_id"], "video_segment")
    for peer_block in store.get_peer_benchmarks(req.campaign_id, req.as_of):
        for a in peer_block["peer_ads"]:
            catalog.register(a["ad_id"], "peer_ad")
        for sc in peer_block["peer_scopes"]:
            catalog.register(sc["scope_id"], "peer_scope")
        for d in peer_block["peer_deliveries"]:
            catalog.register(d["delivery_id"], "peer_delivery")
        for o in peer_block["peer_outcomes"]:
            catalog.register(o["report_id"], "peer_outcome")
        for s in peer_block["peer_secondaries"]:
            catalog.register(s["report_id"], "peer_secondary")
    for ad in store.get_campaign_ads(req.campaign_id):
        catalog.register(ad["ad_id"], "ad")

    return catalog.valid_ids


def _check_evidence(
    req: MarketingRequest,
    plan: CampaignPlan,
    tool_names: list[str],
    valid_ids: set[str],
    has_ab_tests: bool,
) -> tuple[str, list[str]]:
    issues: list[str] = []
    warnings: list[str] = []

    if "get_campaign_brief" not in tool_names:
        warnings.append("brief not retrieved")
    if "query_case_performance" not in tool_names:
        issues.append("missing performance retrieval")

    if not plan.evidence_refs:
        warnings.append("empty evidence_refs")
    else:
        bad_refs = [r.source_id for r in plan.evidence_refs if r.source_id not in valid_ids]
        if bad_refs:
            issues.append(f"invalid/future source_ids: {', '.join(bad_refs[:3])}")

    if has_ab_tests and "get_ab_comparisons" not in tool_names and "comparison" in req.question.lower():
        warnings.append("ab_tests available but get_ab_comparisons not called")

    if issues:
        return "FAIL", issues
    if warnings:
        return "WARN", warnings
    return "PASS", []


def _check_reasoning(
    plan: CampaignPlan,
    snap: dict,
) -> tuple[str, list[str]]:
    issues: list[str] = []
    warnings: list[str] = []
    metrics_by_key = snap["metrics_by_key"]

    for dm in plan.decision_metrics:
        key = (dm.scope.scope_id, dm.ad_variant_id)
        truth = metrics_by_key.get(key)
        if not truth:
            continue
        if dm.secondary.status == "pending" and dm.secondary.meets_limit is not None:
            issues.append(f"pending secondary {key} must have meets_limit=null")
        if (
            truth["secondary_status"] == "confirmed"
            and dm.secondary.status == "confirmed"
            and dm.secondary.meets_limit is not None
            and dm.secondary.meets_limit != truth["meets_limit"]
        ):
            issues.append(f"meets_limit mismatch on {key}")
        if (
            truth["outcome_status"] == "confirmed"
            and dm.primary.name == "cost_per_outcome"
            and dm.primary.status == "confirmed"
            and dm.primary.value is not None
            and truth["cost_per_outcome"] is not None
            and abs(dm.primary.value - truth["cost_per_outcome"]) > 0.25
        ):
            warnings.append(
                f"cpo diff on {key} ({dm.primary.value} vs {truth['cost_per_outcome']})"
            )

    for comp in plan.comparisons:
        if comp.status == "proposed":
            if (
                comp.estimated_cost_usd is not None
                and comp.available_for_test_usd is not None
                and comp.fits_budget is not None
            ):
                expected_fit = comp.available_for_test_usd + 0.01 >= comp.estimated_cost_usd
                if comp.fits_budget != expected_fit:
                    issues.append("proposed test fits_budget math mismatch")
            if (
                comp.available_for_test_usd is not None
                and abs(comp.available_for_test_usd - plan.unallocated_budget_usd) > 0.05
            ):
                warnings.append("available_for_test_usd differs from unallocated_budget_usd")

    if not plan.rationale or len(plan.rationale.strip()) < 10:
        warnings.append("brief or empty rationale")

    if issues:
        return "FAIL", issues
    if warnings:
        return "WARN", warnings
    return "PASS", []


def evaluate_case(
    req: MarketingRequest,
    trace_payload: dict | None,
    csv_row: dict | None,
    store: CampaignDataStore,
) -> CaseEvaluation:
    """Evaluate one scored case from its agent trace and output.csv row."""
    if trace_payload is None and csv_row is None:
        return CaseEvaluation(
            case_id=req.case_id,
            verdict="FAIL",
            evidence="FAIL",
            reasoning="FAIL",
            decision="FAIL",
            steps="none",
            reason="Missing both agent trace and output.csv row.",
        )

    snap = store.get_case_snapshot(req)
    valid_ids = _build_valid_catalog(store, req, snap)
    deliv_ids = [d["delivery_id"] for d in snap["deliveries"]]
    has_ab = bool(store.get_ab_tests_for_deliveries(deliv_ids, req.as_of))

    tool_trace = (trace_payload or {}).get("tool_trace", [])
    tool_names = [t.get("tool", "unknown") for t in tool_trace]
    correction_used = bool((trace_payload or {}).get("correction_used", False))
    fallback_used = bool((trace_payload or {}).get("fallback_used", False))

    # Build CampaignPlan from trace or CSV row
    try:
        if trace_payload and "plan" in trace_payload:
            plan = CampaignPlan.model_validate(trace_payload["plan"])
        elif csv_row:
            plan = CampaignPlan(
                case_id=csv_row["case_id"],
                allocations=json.loads(csv_row["allocations_json"]),
                unallocated_budget_usd=float(csv_row["unallocated_budget_usd"]),
                decision_metrics=json.loads(csv_row["decision_metrics_json"]),
                creative_recommendations=json.loads(csv_row["creative_recommendations_json"]),
                comparisons=json.loads(csv_row["comparisons_json"]),
                evidence_refs=json.loads(csv_row["evidence_refs_json"]),
                rationale=csv_row["rationale"],
            )
        else:
            raise ValueError("No plan data available")
    except Exception as exc:  # noqa: BLE001
        return CaseEvaluation(
            case_id=req.case_id,
            verdict="FAIL",
            evidence="FAIL",
            reasoning="FAIL",
            decision="FAIL",
            steps=" -> ".join(tool_names) or "none",
            reason=f"Plan schema parse error: {exc}",
            tools_used=tool_names,
            correction_used=correction_used,
            fallback_used=fallback_used,
        )

    ev_status, ev_notes = _check_evidence(req, plan, tool_names, valid_ids, has_ab)
    rs_status, rs_notes = _check_reasoning(plan, snap)

    val_errors = validate_plan(
        plan,
        req,
        snap["scopes"],
        snap["active_limits"],
        snap["metrics_by_key"],
        valid_ids,
    )
    dec_notes: list[str] = []
    if val_errors:
        dec_status = "FAIL"
        dec_notes.extend(val_errors[:3])
    elif fallback_used:
        dec_status = "WARN"
        dec_notes.append("conservative fallback used (budget left unallocated)")
    else:
        dec_status = "PASS"

    # Check CSV row parity if output.csv is present
    if csv_row is not None and csv_row.get("case_id") != req.case_id:
        dec_status = "FAIL"
        dec_notes.append("output.csv case_id mismatch")

    statuses = (ev_status, rs_status, dec_status)
    if "FAIL" in statuses:
        verdict = "FAIL"
    elif "WARN" in statuses:
        verdict = "WARN"
    else:
        verdict = "PASS"

    # Summarize steps cleanly
    unique_seq: list[str] = []
    for name in tool_names:
        if not unique_seq or unique_seq[-1] != name:
            unique_seq.append(name)
    steps_str = " -> ".join(unique_seq) if unique_seq else "none"
    flags = []
    if correction_used:
        flags.append("corrected")
    if fallback_used:
        flags.append("fallback")
    if flags:
        steps_str += f" ({', '.join(flags)})"

    all_notes = ev_notes + rs_notes + dec_notes
    if all_notes:
        reason = "; ".join(all_notes)
    else:
        alloc_total = sum(a.allocation_usd for a in plan.allocations)
        reason = (
            f"Verified as_of evidence, guardrails, and budget "
            f"(${alloc_total:g} allocated, ${plan.unallocated_budget_usd:g} unallocated)."
        )

    return CaseEvaluation(
        case_id=req.case_id,
        verdict=verdict,
        evidence=ev_status,
        reasoning=rs_status,
        decision=dec_status,
        steps=steps_str,
        reason=reason,
        tools_used=tool_names,
        correction_used=correction_used,
        fallback_used=fallback_used,
    )
