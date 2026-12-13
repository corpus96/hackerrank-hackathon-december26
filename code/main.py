"""Main entry point: runs the Campaign Budget Agent using settings in config.py."""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
CODE_SRC = CODE_DIR / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent import config
from campaign_agent.data.evidence_catalog import CampaignDataStore
from campaign_agent.runtime.output_writer import write_output_csv
from campaign_agent.runtime.rate_limit import RateLimiter
from campaign_agent.runtime.runner import run_requests
from campaign_agent.runtime.telemetry import write_usage_report


def _load_env() -> None:
    """Load environment variables from code/.env and repo-root .env (if present)."""
    for env_path in (CODE_DIR / ".env", REPO_ROOT / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


def _resolve_dataset_dir() -> Path:
    """Find dataset/ whether code/ lives inside a repo checkout or unzipped flat."""
    for candidate in (REPO_ROOT / "dataset", CODE_DIR / "dataset"):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not find dataset/ in {REPO_ROOT / 'dataset'} or {CODE_DIR / 'dataset'}"
    )


def main() -> None:
    _load_env()

    api_key = os.environ.get("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_REASONING_MODEL", "")
    if not api_key or not model:
        raise RuntimeError("GEMINI_API_KEY and GEMINI_REASONING_MODEL must be set in .env")

    dataset_dir = _resolve_dataset_dir()
    output_root = dataset_dir.parent
    store = CampaignDataStore(dataset_dir)
    requests = store.load_requests(config.INPUT_REQUESTS_FILENAME)

    if config.MAXIMUM_SCORED_REQUESTS > 0:
        requests = requests[: config.MAXIMUM_SCORED_REQUESTS]

    print(
        f"Starting run={config.CHECKPOINT_RUN_NAME} | model={model} | "
        f"requests={len(requests)} (from {config.INPUT_REQUESTS_FILENAME})",
        flush=True,
    )

    run_dir = CODE_DIR / ".runs" / config.CHECKPOINT_RUN_NAME
    media_cache_dir = CODE_DIR / ".cache" / "media"
    limiter = RateLimiter(min_interval_sec=config.MINIMUM_SECONDS_BETWEEN_REQUESTS)
    client = genai.Client(api_key=api_key)

    # 1. Execute agent with atomic per-case checkpoints (skips finished cases on resume)
    results = run_requests(
        requests=requests,
        store=store,
        run_dir=run_dir,
        media_cache_dir=media_cache_dir,
        client=client,
        model=model,
        limiter=limiter,
    )

    # 2. Export per-case agent traces for code/evaluation/main.py & code.zip
    traces_dir = CODE_DIR / "evaluation" / config.EVALUATION_TRACES_FOLDER_NAME
    traces_dir.mkdir(parents=True, exist_ok=True)
    for res in results:
        trace_file = traces_dir / f"{res['case_id']}.json"
        trace_file.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

    # 3. Atomically write validated output.csv at repository root
    csv_rows = [r["csv_row"] for r in results]
    out_csv = write_output_csv(
        csv_rows,
        out_path=output_root / config.OUTPUT_PREDICTIONS_FILENAME,
        expected_case_ids=[r.case_id for r in requests],
    )

    # 4. Generate evaluation/usage_report.md
    usage_path = write_usage_report(
        case_results=results,
        out_path=CODE_DIR / "evaluation" / config.USAGE_REPORT_FILENAME,
        prewarm_usage_jsonl=media_cache_dir / "prewarm_usage.jsonl",
    )

    print(f"Done! Wrote {len(csv_rows)} rows -> {out_csv}")
    print(f"Traces exported -> {traces_dir}")
    print(f"Usage report -> {usage_path}")


if __name__ == "__main__":
    main()
