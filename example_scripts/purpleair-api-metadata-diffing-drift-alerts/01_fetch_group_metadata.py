#!/usr/bin/env python3
"""Example script for: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
Source: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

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


def fetch_group_metadata(
    client: PurpleAirReadAPI,
    group_id: int,
) -> dict[int, SensorMetadata]:
    # Propagate PurpleAirAPIError directly rather than returning {}
    # and masking an outage as "zero drift".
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
