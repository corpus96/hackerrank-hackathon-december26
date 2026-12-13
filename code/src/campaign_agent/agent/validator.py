"""Deterministic non-negotiable math, cap, eligibility, guardrail, and citation checks."""

from campaign_agent.data.models import CampaignPlan, MarketingRequest


def validate_plan(
    plan: CampaignPlan,
    req: MarketingRequest,
    scopes: dict[str, dict],
    active_limits: dict[tuple[str, str], dict],
    metrics_by_key: dict[tuple[str, str], dict],
    valid_source_ids: set[str],
) -> list[str]:
    """Return a list of violation codes/messages; empty list means the plan is valid."""
    errors: list[str] = []

    if plan.case_id != req.case_id:
        errors.append(f"CASE_ID_MISMATCH: plan({plan.case_id}) != req({req.case_id})")

    if plan.unallocated_budget_usd < -0.01:
        errors.append(f"NEGATIVE_UNALLOCATED: {plan.unallocated_budget_usd}")

    spent = 0.0
    scope_totals: dict[str, float] = {}
    for alloc in plan.allocations:
        sid, aid, amt = alloc.scope.scope_id, alloc.ad_variant_id, alloc.allocation_usd
        if amt <= 0:
            errors.append(f"NON_POSITIVE_ALLOCATION: ({sid}, {aid}) = {amt}")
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

    if abs((spent + plan.unallocated_budget_usd) - req.budget_usd) > 0.01:
        errors.append(
            f"BUDGET_MISMATCH: spent({spent}) + unalloc({plan.unallocated_budget_usd}) != {req.budget_usd}"
        )

    for comp in plan.comparisons:
        if comp.status == "analyzed":
            if not comp.comparison_id:
                errors.append("ANALYZED_COMPARISON_MISSING_ID")
            elif comp.comparison_id not in valid_source_ids:
                errors.append(f"HALLUCINATED_COMPARISON_ID: {comp.comparison_id}")
            if not comp.finding:
                errors.append(f"ANALYZED_COMPARISON_MISSING_FINDING: {comp.comparison_id}")
        elif comp.status == "proposed":
            if comp.comparison_id is not None:
                errors.append(f"PROPOSED_COMPARISON_MUST_HAVE_NULL_ID: {comp.comparison_id}")
            if not comp.decision_rule:
                errors.append("PROPOSED_COMPARISON_MISSING_DECISION_RULE")
            if (
                comp.estimated_cost_usd is not None
                and comp.available_for_test_usd is not None
                and comp.fits_budget is not None
            ):
                expected_fit = comp.available_for_test_usd + 0.01 >= comp.estimated_cost_usd
                if comp.fits_budget != expected_fit:
                    errors.append(
                        f"PROPOSED_FITS_BUDGET_MISMATCH: available({comp.available_for_test_usd}) "
                        f"vs cost({comp.estimated_cost_usd}) implies fits_budget={expected_fit}"
                    )

    for ref in plan.evidence_refs:
        if ref.source_id not in valid_source_ids:
            errors.append(f"HALLUCINATED_SOURCE_ID: {ref.source_id}")

    for rec in plan.creative_recommendations:
        if rec.source_id and rec.source_id not in valid_source_ids:
            errors.append(f"HALLUCINATED_CREATIVE_SOURCE_ID: {rec.source_id}")

    return errors
