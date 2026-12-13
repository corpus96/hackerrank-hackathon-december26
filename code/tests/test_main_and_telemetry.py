import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent import config
from campaign_agent.runtime.telemetry import write_usage_report


def test_centralized_config_globals_naming_and_defaults() -> None:
    expected_globals = [
        "MAXIMUM_SCORED_REQUESTS",
        "INPUT_REQUESTS_FILENAME",
        "CHECKPOINT_RUN_NAME",
        "OUTPUT_PREDICTIONS_FILENAME",
        "EVALUATION_TRACES_FOLDER_NAME",
        "USAGE_REPORT_FILENAME",
        "MINIMUM_SECONDS_BETWEEN_REQUESTS",
        "MAXIMUM_CONCURRENT_WORKERS",
        "MAXIMUM_TRANSIENT_RETRY_ATTEMPTS",
        "MAXIMUM_TOOL_CALLS_PER_CASE",
        "MAXIMUM_TOOL_ROUNDS_PER_CASE",
        "AGENT_GENERATION_TEMPERATURE",
        "MAXIMUM_OUTPUT_TOKENS_PER_CALL",
        "AGENT_THINKING_LEVEL",
        "MEDIA_INSPECTION_TEMPERATURE",
    ]
    for name in expected_globals:
        assert name == name.upper()
        assert hasattr(config, name)

    assert config.MAXIMUM_SCORED_REQUESTS == 0
    assert config.INPUT_REQUESTS_FILENAME == "marketing_requests.csv"
    assert config.OUTPUT_PREDICTIONS_FILENAME == "output.csv"


def test_write_usage_report(tmp_path: Path) -> None:
    prewarm_log = tmp_path / "prewarm_usage.jsonl"
    prewarm_log.write_text(
        json.dumps(
            {
                "model": "gemini-3.8-flash",
                "prompt_tokens": 1000,
                "candidates_tokens": 200,
                "thoughts_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 1200,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    case_results = [
        {
            "case_id": "case_36",
            "usage": {
                "model": "gemini-4-hydrogen",
                "calls": 3,
                "prompt_tokens": 2000,
                "candidates_tokens": 400,
                "thoughts_tokens": 100,
                "cached_tokens": 0,
                "total_tokens": 2500,
            },
        },
        {
            "case_id": "case_37",
            "usage": {
                "model": "gemini-4-hydrogen",
                "calls": 2,
                "prompt_tokens": 1500,
                "candidates_tokens": 300,
                "thoughts_tokens": 50,
                "cached_tokens": 0,
                "total_tokens": 1850,
            },
        },
    ]

    report_path = write_usage_report(
        case_results=case_results,
        out_path=tmp_path / "usage_report.md",
        prewarm_usage_jsonl=prewarm_log,
    )
    txt = report_path.read_text(encoding="utf-8")
    assert "gemini-3.8-flash" in txt
    assert "gemini-4-hydrogen" in txt
    assert "**Requests in Run:** 2" in txt
    assert "**Total Model Calls:** 6" in txt
    assert "**Average Tokens per Request:**" in txt
    assert "**Estimated Cost per Request (USD):**" in txt
