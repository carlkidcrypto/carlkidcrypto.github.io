#!/usr/bin/env python3
"""Example script for: Exporting PurpleAir Telemetry to GeoJSON and Pandas DataFrames
Source: https://carlkidcrypto.github.io/blog/purpleair-api-geojson-pandas-export.html
"""

import os
import pandas as pd
from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

QUERY_FIELDS = [
    "sensor_index",
    "name",
    "latitude",
    "longitude",
    "pm2.5_atm",
    "temperature",
    "humidity",
    "confidence",
]

def fetch_region_dataframe(
    read_key: str,
    nwlng: float,
    nwlat: float,
    selng: float,
    selat: float,
) -> pd.DataFrame:
    client = PurpleAirReadAPI(api_read_key=read_key)

    try:
        payload = client.request_multiple_sensors_data(
            fields=",".join(QUERY_FIELDS),
            nwlng=nwlng,
            nwlat=nwlat,
            selng=selng,
            selat=selat,
            location_type=0,  # Outdoor sensors only
            max_age=3600,     # Active within the last hour
        )
    except PurpleAirAPIError as err:
        print(f"[-] PurpleAir API request failed: {err}")
        return pd.DataFrame(columns=QUERY_FIELDS)

    fields = payload.get("fields", [])
    rows = payload.get("data", [])
    df = pd.DataFrame(rows, columns=fields)

    # Drop stations missing valid coordinates or PM2.5 readings
    df = df.dropna(subset=["latitude", "longitude", "pm2.5_atm"]).copy()

    # Ensure numeric dtypes for downstream calculations
    numeric_cols = ["latitude", "longitude", "pm2.5_atm", "humidity"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df

if __name__ == "__main__":
    key = os.environ["PURPLEAIR_READ_KEY"]
    # Inland Northwest / Palouse bounding box
    df_palouse = fetch_region_dataframe(
        read_key=key,
        nwlng=-117.35,
        nwlat=46.85,
        selng=-116.85,
        selat=46.60,
    )
    print(f"[+] Loaded {len(df_palouse)} outdoor sensors:")
    print(df_palouse[["name", "pm2.5_atm", "confidence"]].head())
