"""Atomic, contract-validated CSV writer for output.csv."""

import csv
import json
import os
import tempfile
from pathlib import Path

OUTPUT_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

JSON_COLUMNS: tuple[str, ...] = tuple(c for c in OUTPUT_COLUMNS if c.endswith("_json"))


def write_output_csv(
    rows: list[dict],
    out_path: str | Path = "output.csv",
    expected_case_ids: list[str] | None = None,
) -> Path:
    """Validate coverage + compact JSON cells, then atomically write UTF-8 LF CSV."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    seen_ids: list[str] = []
    normalized_rows: list[dict[str, object]] = []
    for raw in rows:
        cid = str(raw["case_id"])
        seen_ids.append(cid)
        row: dict[str, object] = {}
        for col in OUTPUT_COLUMNS:
            val = raw[col]
            if col in JSON_COLUMNS:
                if isinstance(val, str):
                    parsed = json.loads(val)
                else:
                    parsed = val
                if not isinstance(parsed, list):
                    raise ValueError(f"{cid}: {col} must be a JSON list of objects")
                row[col] = json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)
            elif col == "rationale":
                row[col] = " ".join(str(val).split())
            else:
                row[col] = val
        normalized_rows.append(row)

    if len(set(seen_ids)) != len(seen_ids):
        raise ValueError("Duplicate case_id detected in output rows")
    if expected_case_ids is not None and seen_ids != expected_case_ids:
        raise ValueError(
            f"case_id coverage/order mismatch: got {len(seen_ids)}, expected {len(expected_case_ids)}"
        )

    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(OUTPUT_COLUMNS), lineterminator="\n")
            writer.writeheader()
            writer.writerows(normalized_rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return target
