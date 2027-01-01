#!/usr/bin/env python3
"""Example script for: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
Source: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

METADATA_FIELDS = ",".join(
    [
        "sensor_index",
        "name",
        "hardware",
        "firmware_version",
        "latitude",
        "longitude",
        "altitude",
        "channel_flags",
    ]
)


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


def fetch_group_metadata(
    client: Any,
    group_id: int,
) -> dict[int, SensorMetadata]:
    payload = client.request_members_data(
        group_id=group_id,
        fields=METADATA_FIELDS,
        max_age=0,
    )
    field_names: list[str] = payload["fields"]
    rows: list[list[Any]] = payload["data"]

    records: dict[int, SensorMetadata] = {}
    for row in rows:
        mapped = dict(zip(field_names, row))
        idx = int(mapped["sensor_index"])
        records[idx] = SensorMetadata(
            sensor_index=idx,
            name=mapped.get("name"),
            hardware=mapped.get("hardware"),
            firmware_version=mapped.get("firmware_version"),
            latitude=mapped.get("latitude"),
            longitude=mapped.get("longitude"),
            altitude=mapped.get("altitude"),
            channel_flags=mapped.get("channel_flags"),
        )
    return records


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


class StubReadClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def request_members_data(
        self,
        group_id: int,
        fields: str,
        max_age: int = 0,
    ) -> dict[str, Any]:
        return self.payload


if __name__ == "__main__":
    fields = METADATA_FIELDS.split(",")
    baseline_payload = {
        "fields": fields,
        "data": [
            [1001, "Yard", "2.0+OPENLOG", "7.02", 46.7324, -117.0, 785, 0],
            [1002, "Garage", "2.0+OPENLOG", "7.02", 46.7324, -117.0, 785, 0],
        ],
    }
    current_payload = {
        "fields": fields,
        "data": [
            [1001, "Yard", "2.0+OPENLOG", "7.04", 46.7324, -117.0, 785, 1],
            [1003, "Porch", "2.0+OPENLOG", "7.04", 46.7325, -117.0, 786, 0],
        ],
    }

    base = fetch_group_metadata(StubReadClient(baseline_payload), 42)
    curr = fetch_group_metadata(StubReadClient(current_payload), 42)
    for evt in diff_metadata_snapshots(base, curr):
        print(evt)

    class FailingReadClient:
        def request_members_data(
            self,
            group_id: int,
            fields: str,
            max_age: int = 0,
        ) -> dict[str, Any]:
            raise RuntimeError("simulated PurpleAirAPIError")

    try:
        fetch_group_metadata(FailingReadClient(), 42)
        raise AssertionError("Expected error propagation from fetch_group_metadata")
    except RuntimeError as exc:
        print("Propagated API error:", exc)
