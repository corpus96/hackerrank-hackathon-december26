"""Prewarm all media files in dataset/media/ into code/.cache/media/."""

import hashlib
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

REPO_ROOT = Path(__file__).resolve().parents[4]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from campaign_agent import config
from campaign_agent.media.gemini_inspector import inspect_media_cached
from campaign_agent.runtime.rate_limit import RateLimiter, is_daily_quota_error


def main() -> None:
    for env_path in (REPO_ROOT / "code" / ".env", REPO_ROOT / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)
    api_key = os.environ.get("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_MEDIA_MODEL", "")
    if not api_key or not model:
        raise RuntimeError("GEMINI_API_KEY and GEMINI_MEDIA_MODEL must be set in .env")

    max_workers = max(1, config.MAXIMUM_CONCURRENT_WORKERS)
    min_interval = config.MINIMUM_SECONDS_BETWEEN_REQUESTS
    limiter = RateLimiter(min_interval_sec=min_interval)

    client = genai.Client(api_key=api_key)
    media_root = REPO_ROOT / "dataset" / "media"
    cache_dir = REPO_ROOT / "code" / ".cache" / "media"
    cache_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(
        p for p in media_root.rglob("*") if p.is_file() and p.suffix.lower() in {".jpg", ".mp4"}
    )
    print(
        f"Found {len(files)} media files. Model={model} "
        f"(workers={max_workers}, min_interval={min_interval}s)"
    )

    cached_count = 0
    to_fetch: list[Path] = []
    for p in files:
        sha = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        if any(cache_dir.glob(f"{sha}_*_v1.json")):
            cached_count += 1
        else:
            to_fetch.append(p)

    print(f"Already cached: {cached_count}/{len(files)}. Remaining to fetch: {len(to_fetch)}.")
    if not to_fetch:
        return

    done = cached_count
    last_cached: str | None = None
    errors: list[str] = []
    for p in to_fetch:
        try:
            inspect_media_cached(client, p, cache_dir, limiter)
            done += 1
            last_cached = p.relative_to(media_root).as_posix()
            print(f"[{done}/{len(files)}] cached: {last_cached}", flush=True)
        except Exception as exc:  # noqa: BLE001
            rel = p.relative_to(media_root).as_posix()
            errors.append(f"{rel}: {exc}")
            print(f"ERROR {rel}: {exc}", flush=True)
            if is_daily_quota_error(exc):
                print(
                    f"STOPPED_DAILY_LIMIT: {done}/{len(files)} cached | "
                    f"last_cached={last_cached} | stopped_at={rel}",
                    flush=True,
                )
                break

    print(f"Prewarm finished: {done}/{len(files)} cached, {len(errors)} errors.")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
