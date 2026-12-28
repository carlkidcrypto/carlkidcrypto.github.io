#!/usr/bin/env python3
"""Example script for: purpleair_api: Local LAN Polling vs. Cloud API Failover
Source: https://carlkidcrypto.github.io/blog/purpleair-api-local-lan-cloud-failover.html
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NormalizedReading:
    sensor_id: str
    source: str
    status: str
    pm2_5_atm: float | None = None
    temperature_f: float | None = None
    humidity_pct: float | None = None
    pressure_hpa: float | None = None
    error: str | None = None


def normalize_cloud(
    payload: dict[str, Any],
    sensor_index: int,
) -> NormalizedReading:
    sensor = payload.get("sensor", payload)
    return NormalizedReading(
        sensor_id=str(sensor.get("sensor_index", sensor_index)),
        source="cloud",
        status="ok",
        pm2_5_atm=sensor.get("pm2.5_atm"),
        temperature_f=sensor.get("temperature"),
        humidity_pct=sensor.get("humidity"),
        pressure_hpa=sensor.get("pressure"),
    )


def normalize_local(payload: dict[str, Any]) -> NormalizedReading:
    sensor_id = payload.get("SensorId")
    if not sensor_id:
        raise ValueError("Local JSON payload missing 'SensorId'")
    return NormalizedReading(
        sensor_id=str(sensor_id),
        source="local",
        status="ok",
        pm2_5_atm=payload.get("pm2_5_atm"),
        temperature_f=payload.get("current_temp_f"),
        humidity_pct=payload.get("current_humidity"),
        pressure_hpa=payload.get("pressure"),
    )
