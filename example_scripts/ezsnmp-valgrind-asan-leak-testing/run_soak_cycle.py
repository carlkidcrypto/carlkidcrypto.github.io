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
from ezsnmp.exceptions import GenericError


def run_soak_cycle(
    host: str,
    port: int,
    community: str,
    iterations: int = 200,
) -> dict[str, float | int | str]:
    ez_version = version("ezsnmp")
    started = time.monotonic()
    errors = 0
    results_seen = 0

    gc.collect()
    tracemalloc.start()
    snap_before = tracemalloc.take_snapshot()

    for _ in range(iterations):
        with Session(
            hostname=host,
            remote_port=port,
            community=community,
            version=2,
            timeout=1,
            retries=1,
            set_max_repeaters_to_num=25,
        ) as session:
            try:
                scalar = session.get("sysDescr.0")[0]
                if scalar.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                    results_seen += 1
                rows = session.bulk_walk("ifDescr")
                results_seen += len(rows)
            except (EzSnmpTimeoutError, GenericError):
                errors += 1

    gc.collect()
    snap_after = tracemalloc.take_snapshot()
    tracemalloc.stop()

    stats = snap_after.compare_to(snap_before, "lineno")
    py_delta_kb = sum(s.size_diff for s in stats) / 1024.0
    elapsed_s = time.monotonic() - started

    return {
        "ezsnmp_version": ez_version,
        "iterations": iterations,
        "results_seen": results_seen,
        "errors": errors,
        "python_delta_kb": round(py_delta_kb, 2),
        "elapsed_s": round(elapsed_s, 3),
    }


if __name__ == "__main__":
    target = os.environ.get("SNMP_TEST_HOST", "127.0.0.1")
    port = int(os.environ.get("SNMP_TEST_PORT", "11161"))
    community = os.environ.get("SNMP_TEST_COMMUNITY", "public")
    summary = run_soak_cycle(target, port, community, iterations=50)
    print("Soak summary:", summary)
