#!/usr/bin/env python3
"""Example script for: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-fleet-batch-upserts-pg8000.html
"""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class FlushMetrics:
    attempted: int
    inserted: int
    duplicates_skipped: int
    elapsed_ms: float


class MonotonicFlushGate:
    def __init__(
        self,
        max_batch_size: int = 200,
        max_wait_seconds: float = 5.0,
    ) -> None:
        self.max_batch_size = max_batch_size
        self.max_wait_seconds = max_wait_seconds
        self._last_flush = time.monotonic()

    def should_flush(self, buffered_count: int) -> bool:
        if buffered_count <= 0:
            return False
        if buffered_count >= self.max_batch_size:
            return True
        return time.monotonic() - self._last_flush >= self.max_wait_seconds

    def mark_flushed(self) -> None:
        self._last_flush = time.monotonic()
