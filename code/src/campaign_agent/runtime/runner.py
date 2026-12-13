"""Resumable pipeline runner (with CheckpointStore) and 37-sample iteration scorer."""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

REPO_ROOT = Path(__file__).resolve().parents[4]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent.agent.loop import run_agent_for_case
from campaign_agent.agent.tools import CaseToolkit
from campaign_agent.data.evidence_catalog import CampaignDataStore, EvidenceCatalog
from campaign_agent.data.models import MarketingRequest
from campaign_agent.runtime.checkpoints import CheckpointStore
from campaign_agent.runtime.output_writer import write_output_csv
from campaign_agent.runtime.rate_limit import RateLimiter


def run_requests(
    requests: list[MarketingRequest],
    store: CampaignDataStore,
    run_dir: Path,
    media_cache_dir: Path,
    client: genai.Client,
    model: str,
    limiter: RateLimiter | None = None,
) -> list[dict]:
    """Run agent across requests with atomic per-case JSON checkpoints (skips completed cases)."""
    checkpoints = CheckpointStore(run_dir)
    results: list[dict] = []

    for idx, req in enumerate(requests, 1):
        if checkpoints.is_done(req.case_id):
            saved = checkpoints.load(req.case_id)
            results.append(saved)
            print(f"[{idx}/{len(requests)}] checkpoint skip: {req.case_id}", flush=True)
            continue

        catalog = EvidenceCatalog(req.case_id, req.campaign_id)
        toolkit = CaseToolkit(
            req=req,
            store=store,
            catalog=catalog,
            media_cache_dir=media_cache_dir,
            client=client,
            limiter=limiter,
        )
        res = run_agent_for_case(
            client=client,
            req=req,
            toolkit=toolkit,
            model=model,
            limiter=limiter,
        )
        payload = res.to_checkpoint_dict()
        checkpoints.save(req.case_id, payload)
        results.append(payload)
        print(
            f"[{idx}/{len(requests)}] done: {req.case_id} "
            f"(tools={len(res.tool_trace)}, corrected={res.correction_used}, fallback={res.fallback_used})",
            flush=True,
        )

    return results


def _alloc_key_map(allocs: list[dict]) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = {}
    for a in allocs:
        sid = a["scope"]["scope_id"] if isinstance(a.get("scope"), dict) else a.get("scope_id", "")
        aid = a["ad_variant_id"]
        out[(sid, aid)] = round(float(a["allocation_usd"]), 2)
    return out


def score_against_samples(predicted_rows: list[dict], sample_output_path: Path) -> dict:
    """Compare predicted CSV rows against isolated dataset/sample_output.csv."""
    with open(sample_output_path, encoding="utf-8") as f:
        gold_by_id = {r["case_id"]: r for r in csv.DictReader(f)}

    evaluated = 0
    alloc_matches = 0
    unalloc_matches = 0
    creative_presence_matches = 0
    comp_presence_matches = 0
    mismatches: list[dict] = []

    for pred in predicted_rows:
        cid = pred["case_id"]
        gold = gold_by_id.get(cid)
        if not gold:
            continue
        evaluated += 1

        p_alloc = _alloc_key_map(json.loads(pred["allocations_json"]))
        g_alloc = _alloc_key_map(json.loads(gold["allocations_json"]))
        alloc_ok = p_alloc == g_alloc
        if alloc_ok:
            alloc_matches += 1

        p_unalloc = round(float(pred["unallocated_budget_usd"]), 2)
        g_unalloc = round(float(gold["unallocated_budget_usd"]), 2)
        unalloc_ok = abs(p_unalloc - g_unalloc) <= 0.01
        if unalloc_ok:
            unalloc_matches += 1

        p_cr = bool(json.loads(pred["creative_recommendations_json"]))
        g_cr = bool(json.loads(gold["creative_recommendations_json"]))
        if p_cr == g_cr:
            creative_presence_matches += 1

        p_cp = bool(json.loads(pred["comparisons_json"]))
        g_cp = bool(json.loads(gold["comparisons_json"]))
        if p_cp == g_cp:
            comp_presence_matches += 1

        if not (alloc_ok and unalloc_ok):
            mismatches.append(
                {
                    "case_id": cid,
                    "pred_alloc": p_alloc,
                    "gold_alloc": g_alloc,
                    "pred_unalloc": p_unalloc,
                    "gold_unalloc": g_unalloc,
                }
            )

    denom = max(1, evaluated)
    return {
        "evaluated_cases": evaluated,
        "allocation_exact_match": alloc_matches,
        "allocation_exact_rate": round(alloc_matches / denom, 4),
        "unallocated_exact_match": unalloc_matches,
        "unallocated_exact_rate": round(unalloc_matches / denom, 4),
        "creative_presence_rate": round(creative_presence_matches / denom, 4),
        "comparison_presence_rate": round(comp_presence_matches / denom, 4),
        "mismatches": mismatches,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Campaign Agent on samples or scored requests.")
    parser.add_argument("--mode", choices=("samples", "scored"), default="samples")
    parser.add_argument("--run-id", default="v1")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on number of cases.")
    parser.add_argument("--output", default="", help="Optional CSV output path.")
    args = parser.parse_args()

    for env_path in (REPO_ROOT / "code" / ".env", REPO_ROOT / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)
    api_key = os.environ.get("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_REASONING_MODEL", "")
    if not api_key or not model:
        raise RuntimeError("GEMINI_API_KEY and GEMINI_REASONING_MODEL must be set in code/.env")

    dataset_dir = REPO_ROOT / "dataset"
    store = CampaignDataStore(dataset_dir)
    csv_name = "sample_marketing_requests.csv" if args.mode == "samples" else "marketing_requests.csv"
    requests = store.load_requests(csv_name)
    if args.limit > 0:
        requests = requests[: args.limit]

    run_dir = REPO_ROOT / "code" / ".runs" / f"{args.mode}_{args.run_id}"
    media_cache_dir = REPO_ROOT / "code" / ".cache" / "media"
    min_interval = float(os.environ.get("GEMINI_MIN_INTERVAL_SEC", "2.0"))
    limiter = RateLimiter(min_interval_sec=min_interval)
    client = genai.Client(api_key=api_key)

    results = run_requests(
        requests=requests,
        store=store,
        run_dir=run_dir,
        media_cache_dir=media_cache_dir,
        client=client,
        model=model,
        limiter=limiter,
    )

    csv_rows = [r["csv_row"] for r in results]
    out_path = Path(args.output) if args.output else (run_dir / "output.csv")
    write_output_csv(csv_rows, out_path=out_path, expected_case_ids=[r.case_id for r in requests])
    print(f"Wrote {len(csv_rows)} rows to {out_path}")

    if args.mode == "samples":
        report = score_against_samples(csv_rows, dataset_dir / "sample_output.csv")
        report["run_id"] = args.run_id
        report["model"] = model
        report["corrections_used"] = sum(1 for r in results if r["correction_used"])
        report["fallbacks_used"] = sum(1 for r in results if r["fallback_used"])
        report["total_tokens"] = sum(r["usage"].get("total_tokens", 0) for r in results)
        report_path = run_dir / "sample_score.json"
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(
            f"Sample score ({args.run_id}): "
            f"alloc={report['allocation_exact_match']}/{report['evaluated_cases']} "
            f"({report['allocation_exact_rate'] * 100:.1f}%), "
            f"unalloc={report['unallocated_exact_match']}/{report['evaluated_cases']}, "
            f"fallbacks={report['fallbacks_used']} -> {report_path}"
        )


if __name__ == "__main__":
    main()
