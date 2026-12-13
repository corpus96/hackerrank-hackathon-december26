"""Content-addressed Gemini media inspector for all 88 campaign assets (60 JPGs + 28 MP4s)."""

import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from campaign_agent.config import MEDIA_INSPECTION_TEMPERATURE
from campaign_agent.runtime.rate_limit import RateLimiter, call_with_backoff
from google import genai
from google.genai import types
from pydantic import BaseModel


class SceneMoment(BaseModel):
    start_ts: str  # e.g. "00:03"
    end_ts: str  # e.g. "00:04"
    visual_detail: str  # e.g. "Phone screen showing Order ahead in the app"
    on_screen_text: str


class MediaObservation(BaseModel):
    media_type: str  # "image" or "video"
    summary: str
    visible_objects_and_counts: list[str]  # catches 1 cup vs 2 cups!
    on_screen_copy_and_cta: list[str]  # catches bundled peer offers!
    scenes: list[SceneMoment]  # empty for still images


def _log_usage(cache_dir: Path, path: Path, model: str, resp: object) -> None:
    usage = getattr(resp, "usage_metadata", None)
    if not usage:
        return
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "stage": "media_prewarm",
        "file": path.name,
        "model": model,
        "prompt_tokens": getattr(usage, "prompt_token_count", 0) or 0,
        "candidates_tokens": getattr(usage, "candidates_token_count", 0) or 0,
        "thoughts_tokens": getattr(usage, "thoughts_token_count", 0) or 0,
        "cached_tokens": getattr(usage, "cached_content_token_count", 0) or 0,
        "total_tokens": getattr(usage, "total_token_count", 0) or 0,
    }
    log_path = cache_dir / "prewarm_usage.jsonl"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def inspect_media_cached(
    client: genai.Client,
    path: Path,
    cache_dir: Path,
    limiter: RateLimiter | None = None,
) -> dict:
    """Inspect an image or video once via Gemini and cache the structured JSON by SHA-256."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_bytes = path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()[:16]
    model = os.environ["GEMINI_MEDIA_MODEL"]
    existing = sorted(cache_dir.glob(f"{sha}_*_v1.json"))
    if existing:
        return MediaObservation.model_validate_json(existing[0].read_text(encoding="utf-8")).model_dump()
    cache_file = cache_dir / f"{sha}_{model.replace('/', '_')}_v1.json"

    is_video = path.suffix.lower() == ".mp4"
    prompt = (
        "Inspect this ad creative factually. List exact on-screen text, CTA buttons, "
        "visible objects with exact counts (e.g., 1 cup vs 2 cups, 4 phones), and for "
        "videos provide a chronological scene breakdown with MM:SS timestamps."
    )

    def _call_once() -> tuple[object, MediaObservation]:
        uploaded = None
        try:
            if is_video:
                uploaded = client.files.upload(file=str(path))
                while uploaded.state.name == "PROCESSING":
                    time.sleep(2)
                    uploaded = client.files.get(name=uploaded.name)
                if uploaded.state.name == "FAILED":
                    raise RuntimeError(f"Gemini video processing failed for {path}")
                media_part = uploaded
            else:
                media_part = types.Part.from_bytes(data=raw_bytes, mime_type="image/jpeg")

            resp = client.models.generate_content(
                model=model,
                contents=[media_part, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=MediaObservation,
                    temperature=MEDIA_INSPECTION_TEMPERATURE,
                ),
            )
            obs = MediaObservation.model_validate_json(resp.text)
            return resp, obs
        finally:
            if uploaded is not None:
                try:
                    client.files.delete(name=uploaded.name)
                except Exception as del_err:  # noqa: BLE001
                    print(f"Warning: failed to delete remote file {uploaded.name}: {del_err}")

    resp, obs = call_with_backoff(_call_once, limiter=limiter)
    _log_usage(cache_dir, path, model, resp)
    cache_file.write_text(obs.model_dump_json(indent=2), encoding="utf-8")
    return obs.model_dump()
