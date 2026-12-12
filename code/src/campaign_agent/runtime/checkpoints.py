"""Atomic per-case JSON checkpoint store for resumable 500-case runs (Option 2)."""

import json
import os
import tempfile
from pathlib import Path


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


class CheckpointStore:
    """Stores one finalized JSON file per case_id so interrupted runs resume cleanly."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.cases_dir = run_dir / "cases"
        self.cases_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, case_id: str) -> Path:
        return self.cases_dir / f"{case_id}.json"

    def is_done(self, case_id: str) -> bool:
        return self.path_for(case_id).is_file()

    def load(self, case_id: str) -> dict:
        return json.loads(self.path_for(case_id).read_text(encoding="utf-8"))

    def save(self, case_id: str, payload: dict) -> Path:
        target = self.path_for(case_id)
        _atomic_write_json(target, payload)
        return target

    def completed_ids(self) -> set[str]:
        return {p.stem for p in self.cases_dir.glob("*.json")}

