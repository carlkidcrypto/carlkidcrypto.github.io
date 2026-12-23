#!/usr/bin/env python3
"""Example script for: Private Sensor Group Lifecycle with purpleair_api
Source: https://carlkidcrypto.github.io/blog/purpleair-api-private-sensor-groups.html
"""

import time
from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirWriteAPI import PurpleAirWriteAPI


def create_and_onboard_group(
    write_key: str,
    group_name: str,
    sensor_indices: list[int],
    min_interval_s: float = 1.2,
) -> dict:
    writer = PurpleAirWriteAPI(api_write_key=write_key)
    created = writer.post_create_group_data(name=group_name)
    group_id = created["group_id"]

    results: dict[int, dict] = {}
    next_call = time.monotonic()

    for sensor_idx in sensor_indices:
        now = time.monotonic()
        if now < next_call:
            time.sleep(next_call - now)

        try:
            resp = writer.post_create_member(
                group_id=group_id,
                sensor_index=sensor_idx,
            )
            results[sensor_idx] = {"status": "enrolled", "detail": resp}
        except PurpleAirAPIError as exc:
            results[sensor_idx] = {"status": "error", "detail": str(exc)}

        next_call = time.monotonic() + min_interval_s

    return {
        "group_id": group_id,
        "group_name": group_name,
        "members": results,
    }
