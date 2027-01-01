#!/usr/bin/env python3
"""Example script for: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
Source: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
import time
from pathlib import Path


@dataclass(frozen=True)
class SensorMetadata:
    sensor_index: int
    name: str | None
    hardware: str | None
    firmware_version: str | None
    latitude: float | None
    longitude: float | None
    altitude: int | None
    channel_flags: int | None


def save_snapshot_atomic(
    path: Path,
    snapshot: dict[int, SensorMetadata],
) -> None:
    serializable = {str(idx): asdict(meta) for idx, meta in sorted(snapshot.items())}
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(serializable, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def pace_between_groups(
    last_call_mono: float,
    min_interval_s: float = 1.5,
) -> float:
    elapsed = time.monotonic() - last_call_mono
    if elapsed < min_interval_s:
        time.sleep(min_interval_s - elapsed)
    return time.monotonic()
