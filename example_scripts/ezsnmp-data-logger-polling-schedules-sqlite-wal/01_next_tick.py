#!/usr/bin/env python3
"""Example script for: Multi-Device SNMP Polling & SQLite WAL Retention
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-polling-schedules-sqlite-wal.html
"""

import time


def next_tick(deadline: float, interval_s: float) -> float:
    """Advance monotonic deadline without accumulating drift."""
    now = time.monotonic()
    nxt = deadline + interval_s
    if nxt < now:
        # Skip missed intervals rather than bursting after a stall
        missed = int((now - nxt) // interval_s) + 1
        nxt += missed * interval_s
    return nxt
