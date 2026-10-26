"""One monotonic wall-clock budget, including setup and finalization."""
from __future__ import annotations

import threading
import time


class BudgetExhausted(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


class Budget:
    def __init__(self, seconds: float, max_calls: int, cancel: threading.Event):
        self.started = time.monotonic()
        self.deadline = self.started + seconds
        self.reserve = min(1.0, seconds * 0.1)
        self.max_calls = max_calls
        self.calls = 0
        self.cancel = cancel

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    @property
    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("Run cancellation requested")
        if self.remaining <= self.reserve:
            raise BudgetExhausted("Wall-clock budget reached; finalizing saved evidence")

    def consume(self, timeout: float) -> float:
        self.check()
        if self.calls >= self.max_calls:
            raise BudgetExhausted("Tool/inference call budget reached")
        self.calls += 1
        return min(timeout, max(0.001, self.remaining - self.reserve))
