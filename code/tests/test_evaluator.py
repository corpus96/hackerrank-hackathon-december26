import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent.data.evidence_catalog import CampaignDataStore
from campaign_agent.data.models import (
    AllocationItem,
    CampaignPlan,
    EvidenceRef,
    ScopeRef,
)
from campaign_agent.evaluator.checks import evaluate_case
from campaign_agent.evaluator.reporter import write_evaluation_report

DATASET_DIR = REPO_ROOT / "dataset"


def test_evaluate_case_pass_warn_and_fail(tmp_path: Path) -> None:
    store = CampaignDataStore(DATASET_DIR)
    req = next(r for r in store.load_requests("sample_marketing_requests.csv") if r.case_id == "case_01")

    good_plan = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_12", scope=ScopeRef(scope_id="scope_110"), allocation_usd=55),
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_29"), allocation_usd=110),
        ],
        unallocated_budget_usd=15,
        evidence_refs=[EvidenceRef(source_id="case_01", detail="Budget $180")],
        rationale="Fund Boston text ($55) and Seattle video ($110), leaving $15 unallocated.",
    )
    good_trace = {
        "case_id": "case_01",
        "correction_used": False,
        "fallback_used": False,
        "tool_trace": [
            {"tool": "get_campaign_brief"},
            {"tool": "query_case_performance"},
            {"tool": "get_ab_comparisons"},
            {"tool": "verify_plan_math"},
        ],
        "plan": good_plan.model_dump(),
    }
    ev_pass = evaluate_case(req, good_trace, good_plan.to_csv_row(), store)
    assert ev_pass.verdict == "PASS"
    assert ev_pass.evidence == "PASS"
    assert ev_pass.reasoning == "PASS"
    assert ev_pass.decision == "PASS"

    # Conservative fallback -> WARN
    fb_plan = CampaignPlan(
        case_id="case_01",
        allocations=[],
        unallocated_budget_usd=180,
        evidence_refs=[EvidenceRef(source_id="case_01", detail="Fallback")],
        rationale="Left unallocated pending review.",
    )
    fb_trace = {**good_trace, "fallback_used": True, "plan": fb_plan.model_dump()}
    ev_warn = evaluate_case(req, fb_trace, fb_plan.to_csv_row(), store)
    assert ev_warn.verdict == "WARN"

    # Bad budget + hallucinated source -> FAIL
    bad_plan = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_110"), allocation_usd=180)
        ],
        unallocated_budget_usd=50,
        evidence_refs=[EvidenceRef(source_id="fake_999", detail="Hallucinated")],
        rationale="Invalid plan.",
    )
    bad_trace = {**good_trace, "plan": bad_plan.model_dump()}
    ev_fail = evaluate_case(req, bad_trace, bad_plan.to_csv_row(), store)
    assert ev_fail.verdict == "FAIL"
    assert ev_fail.evidence == "FAIL"
    assert ev_fail.decision == "FAIL"

    # Markdown report formatting
    md_path = write_evaluation_report([ev_pass, ev_warn, ev_fail], tmp_path / "evaluation.md")
    text = md_path.read_text(encoding="utf-8")
    assert "**Scored Cases Evaluated:** 3" in text
    assert "| `case_01` | **PASS**" in text
    assert "| `case_01` | **WARN**" in text
    assert "| `case_01` | **FAIL**" in text
