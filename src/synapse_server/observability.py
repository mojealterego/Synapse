from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque

_SECRET_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9_.-]+", re.IGNORECASE),
    re.compile(r"(token|authorization|jwt)(\s*[=:]\s*)[^\s,;]+", re.IGNORECASE),
]


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for pattern in _SECRET_PATTERNS:
            if pattern.groups == 2:
                message = pattern.sub(r"\1\2[REDACTED]", message)
            else:
                message = pattern.sub("Bearer [REDACTED]", message)
        record.msg = message
        record.args = ()
        return True


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = defaultdict(int)
        self._latencies: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=2000))

    def record(self, name: str, duration_seconds: float) -> None:
        with self._lock:
            self._counts[name] += 1
            self._latencies[name].append(max(0.0, duration_seconds) * 1000)

    def snapshot(self) -> dict:
        with self._lock:
            output = {}
            for name, values in self._latencies.items():
                ordered = sorted(values)

                def percentile(p: float) -> float:
                    if not ordered:
                        return 0.0
                    return round(ordered[min(len(ordered) - 1, int((len(ordered) - 1) * p))], 3)

                output[name] = {
                    "count": self._counts[name],
                    "p50_ms": percentile(0.50),
                    "p95_ms": percentile(0.95),
                    "p99_ms": percentile(0.99),
                }
            return output


class SlidingWindowLimiter:
    """Bounded single-process guard. Replace with shared Redis for multi-worker deployments."""

    def __init__(self, maximum: int, window_seconds: int, maximum_keys: int = 4096):
        self.maximum = max(1, maximum)
        self.window_seconds = max(1, window_seconds)
        self.maximum_keys = max(1, maximum_keys)
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            events = self._events.get(key)
            if events is not None:
                while events and events[0] <= cutoff:
                    events.popleft()
                if not events:
                    self._events.pop(key, None)
                    events = None
            if events is None and len(self._events) >= self.maximum_keys:
                for stale_key, stale_events in list(self._events.items()):
                    while stale_events and stale_events[0] <= cutoff:
                        stale_events.popleft()
                    if not stale_events:
                        self._events.pop(stale_key, None)
                if len(self._events) >= self.maximum_keys:
                    return False
            if events is None:
                events = deque()
                self._events[key] = events
            if len(events) >= self.maximum:
                return False
            events.append(now)
            return True
