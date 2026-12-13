"""Aggregates Gemini token usage and writes code/evaluation/usage_report.md."""

import json
from pathlib import Path

# USD per 1M tokens (input, output). Output includes thinking tokens on Gemini 4 models.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.5-flash": (0.75, 3.75),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.7-flash": (0.75, 3.75),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
}


def _estimate_cost(model: str, prompt_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (1.50, 7.50))
    return (prompt_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate


def write_usage_report(
    case_results: list[dict],
    out_path: Path,
    prewarm_usage_jsonl: Path | None = None,
) -> Path:
    """Generate evaluation/usage_report.md with per-model breakdown, totals, and per-request averages."""
    by_model: dict[str, dict[str, int]] = {}

    def _add(model: str, calls: int, prompt: int, cand: int, thoughts: int, cached: int, total: int) -> None:
        m = by_model.setdefault(
            model,
            {"calls": 0, "prompt": 0, "output": 0, "cached": 0, "total": 0},
        )
        m["calls"] += calls
        m["prompt"] += prompt
        m["output"] += cand + thoughts
        m["cached"] += cached
        m["total"] += total or (prompt + cand + thoughts)

    for res in case_results:
        u = res.get("usage") or {}
        if not u:
            continue
        _add(
            model=str(u.get("model", "unknown")),
            calls=int(u.get("calls", 0)),
            prompt=int(u.get("prompt_tokens", 0)),
            cand=int(u.get("candidates_tokens", 0)),
            thoughts=int(u.get("thoughts_tokens", 0)),
            cached=int(u.get("cached_tokens", 0)),
            total=int(u.get("total_tokens", 0)),
        )

    if prewarm_usage_jsonl and prewarm_usage_jsonl.is_file():
        for line in prewarm_usage_jsonl.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            _add(
                model=str(row.get("model", "unknown")),
                calls=1,
                prompt=int(row.get("prompt_tokens", 0)),
                cand=int(row.get("candidates_tokens", 0)),
                thoughts=int(row.get("thoughts_tokens", 0)),
                cached=int(row.get("cached_tokens", 0)),
                total=int(row.get("total_tokens", 0)),
            )

    n_requests = max(1, len(case_results))
    tot_calls = 0
    tot_prompt = 0
    tot_output = 0
    tot_cached = 0
    tot_tokens = 0
    tot_cost = 0.0

    lines = [
        "# Token Usage and Cost Report",
        "",
        "- **Provider:** Google Gemini API (`google-genai`)",
        f"- **Requests in Run:** {len(case_results)}",
        "",
        "## Per-Model Breakdown",
        "",
        "| Model | Calls | Input Tokens | Output (+Thinking) Tokens | Cached Tokens | Total Tokens | Est. Cost (USD) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for model, stats in sorted(by_model.items()):
        cost = _estimate_cost(model, stats["prompt"], stats["output"])
        tot_calls += stats["calls"]
        tot_prompt += stats["prompt"]
        tot_output += stats["output"]
        tot_cached += stats["cached"]
        tot_tokens += stats["total"]
        tot_cost += cost
        lines.append(
            f"| `{model}` | {stats['calls']} | {stats['prompt']:,} | {stats['output']:,} | "
            f"{stats['cached']:,} | {stats['total']:,} | ${cost:.4f} |"
        )

    avg_tokens = tot_tokens / n_requests
    avg_cost = tot_cost / n_requests

    lines.extend(
        [
            "",
            "## Overall Totals & Per-Request Averages",
            "",
            f"- **Total Model Calls:** {tot_calls:,}",
            f"- **Total Input Tokens:** {tot_prompt:,}",
            f"- **Total Output (+Thinking) Tokens:** {tot_output:,}",
            f"- **Total Cached Tokens:** {tot_cached:,}",
            f"- **Total Tokens:** {tot_tokens:,}",
            f"- **Average Tokens per Request:** {avg_tokens:,.1f}",
            f"- **Estimated Total Cost (USD):** ${tot_cost:.4f}",
            f"- **Estimated Cost per Request (USD):** ${avg_cost:.5f}",
            "",
        ]
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return out_path
