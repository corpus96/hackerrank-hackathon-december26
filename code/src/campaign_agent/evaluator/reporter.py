"""Writes code/evaluation/evaluation.md with 1 verdict per scored case_id."""

from collections import Counter
from pathlib import Path

from campaign_agent.evaluator.checks import CaseEvaluation


def write_evaluation_report(evaluations: list[CaseEvaluation], out_path: Path) -> Path:
    total = len(evaluations)
    denom = max(1, total)
    counts = Counter(e.verdict for e in evaluations)
    corrected = sum(1 for e in evaluations if e.correction_used)
    fallbacks = sum(1 for e in evaluations if e.fallback_used)
    tool_counts = Counter(t for e in evaluations for t in e.tools_used)

    lines = [
        "# Whole-Agent Evaluation Report",
        "",
        (
            "Automated end-to-end audit across **Evidence** (brief, scope, `as_of` cutoff & citation validity), "
            "**Reasoning** (independent metric recomputation, comparison & test-budget logic), and "
            "**Decision** (objective, eligibility, scope/ad caps, and secondary guardrails)."
        ),
        "",
        "## Summary",
        "",
        f"- **Scored Cases Evaluated:** {total}",
        f"- **PASS:** {counts['PASS']} ({counts['PASS'] / denom * 100:.1f}%)",
        f"- **WARN:** {counts['WARN']} ({counts['WARN'] / denom * 100:.1f}%)",
        f"- **FAIL:** {counts['FAIL']} ({counts['FAIL'] / denom * 100:.1f}%)",
        f"- **Self-Corrections Used:** {corrected}",
        f"- **Conservative Fallbacks Used:** {fallbacks}",
        "",
        "## Tool Utilization Across Run",
        "",
        "| Tool | Total Calls |",
        "| --- | ---: |",
    ]
    for tool_name, cnt in sorted(tool_counts.items()):
        lines.append(f"| `{tool_name}` | {cnt:,} |")

    lines.extend(
        [
            "",
            "## Per-Case Verdicts",
            "",
            "| case_id | Verdict | Evidence | Reasoning | Decision | Relevant Steps | Reason |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )

    for ev in evaluations:
        safe_steps = ev.steps.replace("|", "/")
        safe_reason = ev.reason.replace("|", "/").replace("\n", " ")
        lines.append(
            f"| `{ev.case_id}` | **{ev.verdict}** | {ev.evidence} | {ev.reasoning} | "
            f"{ev.decision} | {safe_steps} | {safe_reason} |"
        )

    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return out_path
