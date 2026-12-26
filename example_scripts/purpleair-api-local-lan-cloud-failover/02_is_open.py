#!/usr/bin/env python3
"""Example script for: purpleair_api: Local LAN Polling vs. Cloud API Failover
Source: https://carlkidcrypto.github.io/blog/purpleair-api-local-lan-cloud-failover.html
"""

import time


class MonotonicCooldown:
    def __init__(self, cooldown_seconds: float = 60.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._retry_after: float = 0.0

    def trip(self) -> None:
        self._retry_after = time.monotonic() + self.cooldown_seconds

    def reset(self) -> None:
        self._retry_after = 0.0

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._retry_after
