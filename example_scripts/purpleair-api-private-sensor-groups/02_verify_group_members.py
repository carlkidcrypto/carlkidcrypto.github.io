#!/usr/bin/env python3
"""Example script for: Private Sensor Group Lifecycle with purpleair_api
Source: https://carlkidcrypto.github.io/blog/purpleair-api-private-sensor-groups.html
"""

from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI


def verify_group_members(
    read_key: str,
    group_id: int,
    expected_indices: list[int],
) -> dict:
    reader = PurpleAirReadAPI(api_read_key=read_key)
    try:
        payload = reader.request_members_data(
            group_id=group_id,
            fields=["sensor_index", "name", "last_seen", "pm2.5_atm"],
        )
    except PurpleAirAPIError as exc:
        return {
            "status": "error",
            "group_id": group_id,
            "detail": str(exc),
        }

    fields = payload.get("fields", [])
    rows = payload.get("data", [])
    idx_pos = fields.index("sensor_index")
    present = {int(row[idx_pos]) for row in rows if row[idx_pos] is not None}
    missing = sorted(set(expected_indices) - present)

    return {
        "status": "ok" if not missing else "incomplete",
        "group_id": group_id,
        "present_count": len(present),
        "missing_indices": missing,
    }
