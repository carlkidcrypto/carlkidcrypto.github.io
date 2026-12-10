#!/usr/bin/env python3
"""Example script for: Building EPA & Wildfire Smoke Calibration Pipelines with purpleair_api
Source: https://carlkidcrypto.github.io/blog/purpleair-api-epa-wildfire-calibration.html
"""

import math
import os
from typing import Any, Dict, List

from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

CALIBRATION_FIELDS = [
    "name",
    "pm2.5_cf_1",
    "pm2.5_atm",
    "humidity",
    "confidence",
]
FALLBACK_RH = 50.0


def apply_epa_correction(pm25_cf1: float, rh: float) -> float:
    """Apply US EPA Barkjohn et al. correction with smoke extension."""
    rh_clamped = max(0.0, min(100.0, rh))

    if pm25_cf1 <= 343.0:
        corrected = (0.524 * pm25_cf1) - (0.0862 * rh_clamped) + 5.75
    else:
        corrected = (0.46 * pm25_cf1) + (3.93e-4 * (pm25_cf1**2)) + 2.97

    return round(max(0.0, corrected), 2)


def pm25_to_aqi(pm25: float) -> int:
    """Convert calibrated PM2.5 (ug/m3) to 2024 US EPA AQI."""
    breakpoints = [
        (0.0, 9.0, 0, 50),
        (9.1, 35.4, 51, 100),
        (35.5, 55.4, 101, 150),
        (55.5, 125.4, 151, 200),
        (125.5, 225.4, 201, 300),
        (225.5, 325.4, 301, 500),
    ]
    # EPA truncates PM2.5 concentrations to 1 decimal place
    c = math.floor(max(0.0, pm25) * 10.0) / 10.0
    for c_low, c_high, i_low, i_high in breakpoints:
        if c <= c_high:
            aqi = ((i_high - i_low) / (c_high - c_low)) * (c - c_low)
            return round(aqi + i_low)
    return 500


def fetch_calibrated_group(
    read_key: str, group_id: int
) -> List[Dict[str, Any]]:
    client = PurpleAirReadAPI(api_read_key=read_key)
    output: List[Dict[str, Any]] = []

    try:
        resp = client.request_members_data(
            group_id=group_id,
            fields=",".join(CALIBRATION_FIELDS),
        )
    except PurpleAirAPIError as err:
        print(f"[-] PurpleAir API error: {err}")
        return output

    headers = resp.get("fields", [])
    for row in resp.get("data", []):
        rec = dict(zip(headers, row))
        cf1 = rec.get("pm2.5_cf_1")
        rh = rec.get("humidity")
        conf = rec.get("confidence", 100)

        if cf1 is None or conf is None or conf < 80:
            continue

        rh_estimated = rh is None
        effective_rh = FALLBACK_RH if rh_estimated else float(rh)

        calibrated = apply_epa_correction(float(cf1), effective_rh)
        output.append(
            {
                "name": rec.get("name"),
                "raw_cf1": cf1,
                "raw_atm": rec.get("pm2.5_atm"),
                "humidity": effective_rh,
                "humidity_estimated": rh_estimated,
                "epa_pm25": calibrated,
                "epa_aqi": pm25_to_aqi(calibrated),
            }
        )

    return output


if __name__ == "__main__":
    key = os.environ["PURPLEAIR_READ_KEY"]
    gid = int(os.environ.get("PURPLEAIR_GROUP_ID", "1234"))
    for station in fetch_calibrated_group(key, gid):
        print(
            f"[+] {station['name']}: raw={station['raw_cf1']} -> "
            f"EPA={station['epa_pm25']} ug/m3 (AQI {station['epa_aqi']})"
        )
