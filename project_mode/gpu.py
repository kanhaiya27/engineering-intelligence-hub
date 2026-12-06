"""GPU temperature guard for indexing: one NVML temperature read per check, never a power read.

CLAUDE.md: never poll GPU power. A check reads the temperature once, at most every
``min_interval_s``; above ``max_c`` indexing waits (one read per ``cool_wait_s``) until the GPU is
at least 10 C cooler."""

from __future__ import annotations

import time
from typing import Callable, Optional


def gpu_temperature() -> Optional[int]:
    try:
        import pynvml
        pynvml.nvmlInit()
        try:
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            return int(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU))
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - no GPU / no NVML: nothing to guard
        return None


class TempGuard:
    def __init__(self, max_c: int = 85, min_interval_s: float = 15.0, cool_wait_s: float = 20.0,
                 read: Callable[[], Optional[int]] = gpu_temperature, sleep: Callable[[float], None] = time.sleep,
                 on_wait: Optional[Callable[[int], None]] = None):
        self.max_c, self.min_interval_s, self.cool_wait_s = max_c, min_interval_s, cool_wait_s
        self._read, self._sleep, self._on_wait = read, sleep, on_wait
        self._last = 0.0
        self.max_seen: Optional[int] = None
        self.paused_s = 0.0

    def _note(self, t: Optional[int]) -> Optional[int]:
        if t is not None:
            self.max_seen = t if self.max_seen is None else max(self.max_seen, t)
        return t

    def check(self) -> None:
        now = time.monotonic()
        if now - self._last < self.min_interval_s:
            return
        self._last = now
        t = self._note(self._read())
        if t is None or t <= self.max_c:
            return
        start = time.monotonic()
        while t is not None and t > self.max_c - 10:
            if self._on_wait:
                self._on_wait(t)
            self._sleep(self.cool_wait_s)
            t = self._note(self._read())
        self.paused_s += time.monotonic() - start
        self._last = time.monotonic()
