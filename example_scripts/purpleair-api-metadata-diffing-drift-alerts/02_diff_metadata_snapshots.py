#!/usr/bin/env python3
"""Example script for: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
Source: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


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


@dataclass(frozen=True)
class DriftEvent:
    sensor_index: int
    kind: str
    field: str | None = None
    old_value: Any = None
    new_value: Any = None


def _comparable(field: str, value: Any) -> Any:
    if field in ("latitude", "longitude") and value is not None:
        return round(float(value), 5)
    return value


def diff_metadata_snapshots(
    baseline: dict[int, SensorMetadata],
    current: dict[int, SensorMetadata],
) -> list[DriftEvent]:
    events: list[DriftEvent] = []
    tracked_fields = (
        "name",
        "hardware",
        "firmware_version",
        "latitude",
        "longitude",
        "altitude",
        "channel_flags",
    )

    for idx in sorted(current.keys() - baseline.keys()):
        events.append(DriftEvent(sensor_index=idx, kind="added"))

    for idx in sorted(baseline.keys() - current.keys()):
        events.append(DriftEvent(sensor_index=idx, kind="removed"))

    for idx in sorted(baseline.keys() & current.keys()):
        old = asdict(baseline[idx])
        new = asdict(current[idx])
        for field in tracked_fields:
            ov = _comparable(field, old[field])
            nv = _comparable(field, new[field])
            if ov != nv:
                events.append(
                    DriftEvent(
                        sensor_index=idx,
                        kind="changed",
                        field=field,
                        old_value=ov,
                        new_value=nv,
                    )
                )
    return events
