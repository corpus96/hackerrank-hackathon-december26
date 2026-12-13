"""Rate-limiting and 429 exponential backoff for Gemini API calls."""

import re
import threading
import time
from collections.abc import Callable

from campaign_agent.config import MAXIMUM_TRANSIENT_RETRY_ATTEMPTS


class RateLimiter:
    """Thread-safe minimum-interval pacer for API requests."""

    def __init__(self, min_interval_sec: float = 0.0) -> None:
        self.min_interval_sec = max(0.0, min_interval_sec)
        self._lock = threading.Lock()
        self._last_call = 0.0

    def wait(self) -> None:
        if self.min_interval_sec <= 0:
            return
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            if elapsed < self.min_interval_sec:
                time.sleep(self.min_interval_sec - elapsed)
            self._last_call = time.monotonic()


def parse_retry_delay(err: Exception) -> float | None:
    """Extract retry delay in seconds from Gemini 429/RetryInfo messages."""
    msg = str(err)
    m_sec = re.search(r"retry in (\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if m_sec:
        return float(m_sec.group(1))
    m_proto = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s['\"]", msg)
    if m_proto:
        return float(m_proto.group(1))
    return None


def is_daily_quota_error(err: Exception) -> bool:
    """Return True if the error is a daily (RPD) quota cap so we fail fast instead of looping."""
    msg = str(err)
    if "PerDay" in msg or "requests per day" in msg.lower():
        return True
    if re.search(r"retry in \d+h", msg, re.IGNORECASE):
        return True
    delay = parse_retry_delay(err)
    return delay is not None and delay > 300.0


def is_transient_error(err: Exception) -> bool:
    """Return True for retryable 429 RPM/spend-rate or 503/500 transient errors."""
    msg = str(err)
    return any(tok in msg for tok in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "500"))


def call_with_backoff[T](
    fn: Callable[[], T],
    limiter: RateLimiter | None = None,
    max_retries: int = MAXIMUM_TRANSIENT_RETRY_ATTEMPTS,
) -> T:
    """Execute fn() with pacing and exponential backoff on transient 429/503 errors."""
    for attempt in range(max_retries):
        if limiter is not None:
            limiter.wait()
        try:
            return fn()
        except Exception as err:
            if is_daily_quota_error(err) or not is_transient_error(err) or attempt == max_retries - 1:
                raise
            delay = parse_retry_delay(err)
            backoff = max(delay + 1.5 if delay else 0.0, min(60.0, 5.0 * (2**attempt)))
            time.sleep(backoff)

    raise RuntimeError("Unreachable retry exhaustion")

