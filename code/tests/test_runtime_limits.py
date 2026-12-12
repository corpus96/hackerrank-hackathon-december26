import hashlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent.media.gemini_inspector import MediaObservation, inspect_media_cached
from campaign_agent.runtime.checkpoints import CheckpointStore
from campaign_agent.runtime.rate_limit import (
    RateLimiter,
    call_with_backoff,
    is_daily_quota_error,
)


def test_daily_quota_fails_fast() -> None:
    calls = 0

    def fake_call() -> str:
        nonlocal calls
        calls += 1
        raise RuntimeError(
            "429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier retry in 13h44m"
        )

    assert is_daily_quota_error(RuntimeError("PerDay limit exceeded")) is True
    with pytest.raises(RuntimeError, match="PerDay"):
        call_with_backoff(fake_call, limiter=RateLimiter(0.0), max_retries=4)
    assert calls == 1


def test_transient_429_retries_with_backoff() -> None:
    calls = 0

    def fake_call() -> str:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("429 RESOURCE_EXHAUSTED retry in 0.1s")
        return "ok"

    with patch("campaign_agent.runtime.rate_limit.time.sleep", return_value=None):
        result = call_with_backoff(fake_call, limiter=RateLimiter(0.0), max_retries=4)

    assert result == "ok"
    assert calls == 3


def test_checkpoint_store_atomic_roundtrip(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "run_01")
    assert store.is_done("case_01") is False
    assert store.completed_ids() == set()

    store.save("case_01", {"case_id": "case_01", "unallocated_budget_usd": 15})
    assert store.is_done("case_01") is True
    assert store.completed_ids() == {"case_01"}
    assert store.load("case_01")["unallocated_budget_usd"] == 15


def test_media_cache_hits_without_api_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MEDIA_MODEL", "gemini-3.8-flash")
    media_file = tmp_path / "sample.jpg"
    media_file.write_bytes(b"fake-jpg-bytes")
    sha = hashlib.sha256(media_file.read_bytes()).hexdigest()[:16]

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    obs = MediaObservation(
        media_type="image",
        summary="Test image",
        visible_objects_and_counts=["1 cup"],
        on_screen_copy_and_cta=["Order Now"],
        scenes=[],
    )
    (cache_dir / f"{sha}_gemini-3.8-flash_v1.json").write_text(
        obs.model_dump_json(), encoding="utf-8"
    )

    res = inspect_media_cached(
        client=None,  # type: ignore[arg-type]
        path=media_file,
        cache_dir=cache_dir,
    )
    assert res["visible_objects_and_counts"] == ["1 cup"]

