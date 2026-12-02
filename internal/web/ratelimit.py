"""Fixed-window, per-key rate limiter (used for login/signup)."""

from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, window_seconds: float = 60.0, max_attempts: int = 10) -> None:
        self._window = window_seconds
        self._max = max_attempts
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            valid = [stamp for stamp in self._attempts.get(key, []) if stamp > cutoff]
            if len(valid) >= self._max:
                self._attempts[key] = valid
                return False
            valid.append(now)
            self._attempts[key] = valid
            return True
