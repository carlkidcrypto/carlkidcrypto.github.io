#!/usr/bin/env python3
"""Example script for: Spatial Grid Aggregation & Coverage Auditing
Source: https://carlkidcrypto.github.io/blog/purpleair-api-spatial-grid-coverage-audit.html
"""

import time
from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

AUDIT_FIELDS = "name,latitude,longitude,last_seen,confidence,pm2.5_atm"


def fetch_cell_sensors(
    client: PurpleAirReadAPI,
    cell: GridCell,
) -> list[dict]:
    """Fetch outdoor sensors inside one grid cell."""
    payload = client.request_multiple_sensors_data(
        fields=AUDIT_FIELDS,
        nwlng=cell.nwlng,
        nwlat=cell.nwlat,
        selng=cell.selng,
        selat=cell.selat,
        location_type=0,
    )
    if not payload:
        return []
    field_names = payload.get("fields", [])
    raw_rows = payload.get("data", [])
    return [dict(zip(field_names, row)) for row in raw_rows]
