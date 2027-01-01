#!/usr/bin/env python3
"""Example script for: ezsnmp: Valgrind & ASan Leak Testing for C++17 Python Extensions
Source: https://carlkidcrypto.github.io/blog/ezsnmp-valgrind-asan-leak-testing.html
"""

from __future__ import annotations

import gc
import os
import time
import tracemalloc
from importlib.metadata import version

from ezsnmp import Session
from ezsnmp.exceptions import TimeoutError as EzSnmpTimeoutError


def run_soak_cycle(
    host: str,
    port: int,
    community: str,
    iterations: int = 200,
    expect_timeout: bool = False,
) -> dict[str, float | int | str]:
    ez_version = version("ezsnmp")
    started = time.monotonic()
    expected_timeouts = 0
    get_hits = 0
    walk_rows = 0

    gc.collect()
    tracemalloc.start()
    snap_before = tracemalloc.take_snapshot()

    for _ in range(iterations):
        with Session(
            hostname=host,
            port_number=port,
            community=community,
            version=2,
            timeout=1,
            retries=1,
            set_max_repeaters_to_num=25,
        ) as session:
            if expect_timeout:
                try:
                    session.get("sysDescr.0")
                except EzSnmpTimeoutError:
                    expected_timeouts += 1
                    continue
                raise RuntimeError("Expected TimeoutError in error-path soak mode")

            scalar = session.get("sysDescr.0")[0]
            if scalar.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                get_hits += 1
            rows = session.bulk_walk("ifDescr")
            walk_rows += len(rows)

    gc.collect()
    snap_after = tracemalloc.take_snapshot()
    tracemalloc.stop()

    if not expect_timeout and (get_hits == 0 or walk_rows == 0):
        raise RuntimeError(
            f"Soak did not exercise both get ({get_hits}) and bulk_walk ({walk_rows})"
        )

    stats = snap_after.compare_to(snap_before, "lineno")
    py_delta_kb = sum(s.size_diff for s in stats) / 1024.0
    elapsed_s = time.monotonic() - started

    return {
        "ezsnmp_version": ez_version,
        "iterations": iterations,
        "get_hits": get_hits,
        "walk_rows": walk_rows,
        "expected_timeouts": expected_timeouts,
        "python_delta_kb": round(py_delta_kb, 2),
        "elapsed_s": round(elapsed_s, 3),
    }


if __name__ == "__main__":
    target = os.environ.get("SNMP_TEST_HOST", "127.0.0.1")
    port = int(os.environ.get("SNMP_TEST_PORT", "11161"))
    community = os.environ.get("SNMP_TEST_COMMUNITY", "public")
    expect_timeout = os.environ.get("SNMP_EXPECT_TIMEOUT", "0") == "1"
    summary = run_soak_cycle(
        target,
        port,
        community,
        iterations=50,
        expect_timeout=expect_timeout,
    )
    print("Soak summary:", summary)
