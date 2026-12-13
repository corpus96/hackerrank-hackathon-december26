import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent.agent.loop import run_agent_for_case
from campaign_agent.agent.tools import CaseToolkit
from campaign_agent.agent.validator import validate_plan
from campaign_agent.data.evidence_catalog import CampaignDataStore, EvidenceCatalog
from campaign_agent.data.models import (
    AllocationItem,
    CampaignPlan,
    EvidenceRef,
    ScopeRef,
)
from campaign_agent.runtime.output_writer import OUTPUT_COLUMNS, write_output_csv
from campaign_agent.runtime.runner import run_requests, score_against_samples

DATASET_DIR = REPO_ROOT / "dataset"


def test_seven_tools_and_evidence_catalog_on_case_01() -> None:
    store = CampaignDataStore(DATASET_DIR)
    req = next(r for r in store.load_requests("sample_marketing_requests.csv") if r.case_id == "case_01")
    catalog = EvidenceCatalog(req.case_id, req.campaign_id)
    toolkit = CaseToolkit(
        req=req,
        store=store,
        catalog=catalog,
        media_cache_dir=REPO_ROOT / "code" / ".cache" / "media",
    )

    assert len(toolkit.as_functions()) == 7

    brief = toolkit.get_campaign_brief()
    assert "Starbucks" in brief["content"]

    perf = toolkit.query_case_performance()
    assert perf["budget_usd"] == 180.0
    assert "scope_110" in catalog.valid_ids
    assert "ad-limit_01" in catalog.valid_ids

    ab = toolkit.get_ab_comparisons()
    assert any(c["comparison_id"] == "ab-test_01" for c in ab["comparisons"])
    assert "ab-test_01" in catalog.valid_ids

    creative = toolkit.inspect_creative_media("ad_13")
    assert creative["ad_id"] == "ad_13"

    segs = toolkit.get_video_segments("delivery_03")
    assert any(s["timestamp_range"] == "00:03–00:04" for s in segs["segments"])
    assert "video-segment_02" in catalog.valid_ids

    peers = toolkit.get_peer_benchmarks()
    assert "peers" in peers
    # Extra unexpected kwargs from model tool calls must be ignored safely, never crash.
    peers_extra = toolkit.dispatch("get_peer_benchmarks", {"case_id": "case_01", "extra": 123})
    assert "peers" in peers_extra

    math_ok = toolkit.verify_plan_math(
        json.dumps(
            [
                {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55},
                {"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_29"}, "allocation_usd": 110},
            ]
        )
    )
    assert math_ok["ok"] is True
    assert math_ok["unallocated_budget_usd"] == 15.0


def test_validator_catches_bad_budget_guardrail_and_hallucinated_source() -> None:
    store = CampaignDataStore(DATASET_DIR)
    req = next(r for r in store.load_requests("sample_marketing_requests.csv") if r.case_id == "case_01")
    snap = store.get_case_snapshot(req)

    # ad_13 in scope_110 FAILED the 10% uninstall limit (12%), plus wrong budget sum & fake source_id.
    bad_plan = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_110"), allocation_usd=100)
        ],
        unallocated_budget_usd=50,
        evidence_refs=[EvidenceRef(source_id="fake-report_999", detail="invented")],
        rationale="Bad plan.",
    )
    errors = validate_plan(
        bad_plan,
        req,
        snap["scopes"],
        snap["active_limits"],
        snap["metrics_by_key"],
        {"case_01", "scope_110"},
    )
    joined = " ".join(errors)
    assert "BUDGET_MISMATCH" in joined
    assert "UNVERIFIED_OR_FAILED_GUARDRAIL" in joined
    assert "HALLUCINATED_SOURCE_ID" in joined


def test_agent_loop_tool_call_and_single_self_correction(tmp_path: Path) -> None:
    store = CampaignDataStore(DATASET_DIR)
    req = next(r for r in store.load_requests("sample_marketing_requests.csv") if r.case_id == "case_01")

    bad_candidate = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_12", scope=ScopeRef(scope_id="scope_110"), allocation_usd=55)
        ],
        unallocated_budget_usd=999,  # triggers BUDGET_MISMATCH -> self-correction
        evidence_refs=[EvidenceRef(source_id="case_01", detail="budget")],
        rationale="Initial wrong math.",
    )
    fixed_candidate = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_12", scope=ScopeRef(scope_id="scope_110"), allocation_usd=55),
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_29"), allocation_usd=110),
        ],
        unallocated_budget_usd=15,
        evidence_refs=[EvidenceRef(source_id="case_01", detail="$180 budget")],
        rationale="Corrected valid allocation.",
    )

    # Mocked Gemini client: Turn 1 calls query_case_performance, Turn 2 finishes tool loop,
    # Turn 3 emits bad JSON, Turn 4 (correction) emits fixed JSON.
    responses = [
        SimpleNamespace(
            function_calls=[SimpleNamespace(name="query_case_performance", args={})],
            candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))],
            usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=20, total_token_count=120),
        ),
        SimpleNamespace(
            function_calls=[],
            candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))],
            usage_metadata=SimpleNamespace(prompt_token_count=150, candidates_token_count=30, total_token_count=180),
        ),
        SimpleNamespace(
            text=bad_candidate.model_dump_json(),
            usage_metadata=SimpleNamespace(prompt_token_count=200, candidates_token_count=80, total_token_count=280),
        ),
        SimpleNamespace(
            text=fixed_candidate.model_dump_json(),
            usage_metadata=SimpleNamespace(prompt_token_count=250, candidates_token_count=90, total_token_count=340),
        ),
    ]
    call_idx = {"n": 0}

    def fake_generate_content(**_kwargs):
        r = responses[call_idx["n"]]
        call_idx["n"] += 1
        return r

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))

    catalog = EvidenceCatalog(req.case_id, req.campaign_id)
    toolkit = CaseToolkit(req=req, store=store, catalog=catalog, media_cache_dir=tmp_path)

    res = run_agent_for_case(
        client=fake_client,  # type: ignore[arg-type]
        req=req,
        toolkit=toolkit,
        model="gemini-4-hydrogen",
    )
    assert res.correction_used is True
    assert res.fallback_used is False
    assert res.validation_errors == []
    assert res.plan.unallocated_budget_usd == 15
    assert res.usage["calls"] == 4
    assert res.usage["total_tokens"] == 920
    # Pre-loaded brief + performance are recorded up front before any model tool call.
    assert [t["tool"] for t in res.tool_trace[:2]] == [
        "get_campaign_brief",
        "query_case_performance",
    ]

    # Save checkpoint and prove run_requests skips API completely on resume.
    run_dir = tmp_path / "run_resume"
    from campaign_agent.runtime.checkpoints import CheckpointStore

    CheckpointStore(run_dir).save(req.case_id, res.to_checkpoint_dict())

    def boom(**_kwargs):
        raise AssertionError("API must not be called for checkpointed case!")

    resumed = run_requests(
        requests=[req],
        store=store,
        run_dir=run_dir,
        media_cache_dir=tmp_path,
        client=SimpleNamespace(models=SimpleNamespace(generate_content=boom)),  # type: ignore[arg-type]
        model="gemini-4-hydrogen",
    )
    assert len(resumed) == 1
    assert resumed[0]["case_id"] == "case_01"


def test_output_writer_and_sample_scorer(tmp_path: Path) -> None:
    row = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_12", scope=ScopeRef(scope_id="scope_110"), allocation_usd=55),
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_29"), allocation_usd=110),
        ],
        unallocated_budget_usd=15,
        evidence_refs=[EvidenceRef(source_id="case_01", detail="budget")],
        rationale="Use Boston text and Seattle video.",
    ).to_csv_row()

    out_csv = write_output_csv([row], out_path=tmp_path / "output.csv", expected_case_ids=["case_01"])
    with open(out_csv, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert tuple(reader.fieldnames or ()) == OUTPUT_COLUMNS
        parsed = list(reader)
    assert len(parsed) == 1
    assert json.loads(parsed[0]["allocations_json"])[0]["ad_variant_id"] == "ad_12"

    score = score_against_samples(parsed, DATASET_DIR / "sample_output.csv")
    assert score["allocation_exact_match"] == 1
    assert score["unallocated_exact_match"] == 1

    with pytest.raises(ValueError, match="Duplicate case_id"):
        write_output_csv([row, row], out_path=tmp_path / "dup.csv")


def test_truncated_json_triggers_self_correction_instead_of_crashing(tmp_path: Path) -> None:
    store = CampaignDataStore(DATASET_DIR)
    req = next(r for r in store.load_requests("sample_marketing_requests.csv") if r.case_id == "case_01")
    fixed = CampaignPlan(
        case_id="case_01",
        allocations=[
            AllocationItem(ad_variant_id="ad_12", scope=ScopeRef(scope_id="scope_110"), allocation_usd=55),
            AllocationItem(ad_variant_id="ad_13", scope=ScopeRef(scope_id="scope_29"), allocation_usd=110),
        ],
        unallocated_budget_usd=15,
        evidence_refs=[EvidenceRef(source_id="case_01", detail="budget")],
        rationale="Valid concise JSON after truncated attempt.",
    )
    responses = [
        SimpleNamespace(
            function_calls=[],
            candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))],
            usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=10, total_token_count=110),
        ),
        SimpleNamespace(
            text='{"case_id": "case_01", "rationale": "runaway truncated...',
            usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=500, total_token_count=620),
        ),
        SimpleNamespace(
            text=fixed.model_dump_json(),
            usage_metadata=SimpleNamespace(prompt_token_count=150, candidates_token_count=80, total_token_count=230),
        ),
    ]
    idx = {"n": 0}

    def fake_gen(**_kwargs):
        r = responses[idx["n"]]
        idx["n"] += 1
        return r

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_gen))
    catalog = EvidenceCatalog(req.case_id, req.campaign_id)
    toolkit = CaseToolkit(req=req, store=store, catalog=catalog, media_cache_dir=tmp_path)
    res = run_agent_for_case(
        client=fake_client,  # type: ignore[arg-type]
        req=req,
        toolkit=toolkit,
        model="gemini-3.5-flash-lite",
    )
    assert res.correction_used is True
    assert res.fallback_used is False
    assert res.validation_errors == []
    assert res.plan.unallocated_budget_usd == 15
