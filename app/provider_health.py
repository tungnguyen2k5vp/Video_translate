"""Process-local provider observations; health endpoints never probe paid services."""
import math
import threading
import time
from email.utils import parsedate_to_datetime


def retry_after_seconds(value: str | None) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            return 0.0
    return max(0.0, seconds) if math.isfinite(seconds) else 0.0


class ProviderCircuit:
    def __init__(self):
        self.lock = threading.Lock()
        self.failures = 0
        self.until = 0.0
        self.error = None
        self.checked_at = None

    def success(self):
        with self.lock:
            self.failures, self.until, self.error = 0, 0.0, None
            self.checked_at = time.time()

    def failure(self, code: str, cooldown: float = 0):
        with self.lock:
            self.failures += 1
            self.error, self.checked_at = code, time.time()
            if cooldown or self.failures >= 3:
                self.until = max(self.until, time.monotonic() + max(60 if not cooldown else cooldown, 1))

    def snapshot(self):
        with self.lock:
            remaining = max(0, math.ceil(self.until - time.monotonic()))
            status = "degraded" if self.error else "available" if self.checked_at else "not_checked"
            return {"status": status, "available": not self.error, "circuit_open": remaining > 0,
                    "retry_after_seconds": remaining, "consecutive_failures": self.failures,
                    "last_error": self.error, "checked_at": self.checked_at}
