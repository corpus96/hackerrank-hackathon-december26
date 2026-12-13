"""Whole-agent evaluator entry point: audits all scored cases and writes evaluation/evaluation.md."""

import csv
import json
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
CODE_DIR = EVAL_DIR.parent
REPO_ROOT = CODE_DIR.parent
CODE_SRC = CODE_DIR / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent import config
from campaign_agent.data.evidence_catalog import CampaignDataStore
from campaign_agent.evaluator.checks import evaluate_case
from campaign_agent.evaluator.reporter import write_evaluation_report


def _resolve_dataset_dir() -> Path:
    for candidate in (REPO_ROOT / "dataset", CODE_DIR / "dataset"):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not find dataset/ in {REPO_ROOT / 'dataset'} or {CODE_DIR / 'dataset'}"
    )


def _load_output_csv(output_path: Path) -> dict[str, dict]:
    if not output_path.is_file():
        return {}
    with open(output_path, encoding="utf-8") as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def _load_trace(case_id: str, traces_dir: Path, checkpoint_cases_dir: Path) -> dict | None:
    for folder in (traces_dir, checkpoint_cases_dir):
        p = folder / f"{case_id}.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def main() -> None:
    dataset_dir = _resolve_dataset_dir()
    output_root = dataset_dir.parent
    store = CampaignDataStore(dataset_dir)
    requests = store.load_requests(config.INPUT_REQUESTS_FILENAME)

    if config.MAXIMUM_SCORED_REQUESTS > 0:
        requests = requests[: config.MAXIMUM_SCORED_REQUESTS]

    traces_dir = EVAL_DIR / config.EVALUATION_TRACES_FOLDER_NAME
    checkpoint_cases_dir = CODE_DIR / ".runs" / config.CHECKPOINT_RUN_NAME / "cases"
    csv_rows = _load_output_csv(output_root / config.OUTPUT_PREDICTIONS_FILENAME)

    evaluations = []
    for req in requests:
        trace_payload = _load_trace(req.case_id, traces_dir, checkpoint_cases_dir)
        csv_row = csv_rows.get(req.case_id)
        evaluations.append(evaluate_case(req, trace_payload, csv_row, store))

    out_path = write_evaluation_report(evaluations, EVAL_DIR / "evaluation.md")
    pass_n = sum(1 for e in evaluations if e.verdict == "PASS")
    warn_n = sum(1 for e in evaluations if e.verdict == "WARN")
    fail_n = sum(1 for e in evaluations if e.verdict == "FAIL")
    print(
        f"Evaluated {len(evaluations)} scored cases -> {out_path} "
        f"(PASS={pass_n}, WARN={warn_n}, FAIL={fail_n})"
    )


if __name__ == "__main__":
    main()
