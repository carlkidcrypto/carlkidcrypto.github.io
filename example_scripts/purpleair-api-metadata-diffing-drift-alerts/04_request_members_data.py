#!/usr/bin/env python3
"""Example script for: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
Source: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
"""


class StubReadClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def request_members_data(
        self,
        group_id: int,
        fields: str,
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
