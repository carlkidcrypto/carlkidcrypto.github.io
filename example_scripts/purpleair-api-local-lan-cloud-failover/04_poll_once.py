#!/usr/bin/env python3
"""Example script for: purpleair_api: Local LAN Polling vs. Cloud API Failover
Source: https://carlkidcrypto.github.io/blog/purpleair-api-local-lan-cloud-failover.html
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


class SimulatedAPIError(Exception):
    pass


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


class MonotonicCooldown:
    def __init__(self, cooldown_seconds: float = 60.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._retry_after: float = 0.0

    def trip(self) -> None:
        self._retry_after = time.monotonic() + self.cooldown_seconds

    def reset(self) -> None:
        self._retry_after = 0.0

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._retry_after


class StubCloudClient:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    def request_sensor_data(
        self,
        sensor_index: int,
        fields: str,
    ) -> dict[str, Any]:
        if self.fail:
            raise SimulatedAPIError("Simulated WAN timeout")
        return {
            "sensor": {
                "sensor_index": sensor_index,
                "pm2.5_atm": 8.4,
                "temperature": 41.0,
                "humidity": 68.0,
                "pressure": 925.3,
            }
        }


class StubLocalClient:
    def __init__(self, ipv4: str, fail: bool) -> None:
        self.ipv4 = ipv4
        self.fail = fail

    def request_local_sensor_data(self) -> dict[str, dict[str, Any]]:
        if self.fail:
            raise OSError(f"Device at {self.ipv4} is offline or unreachable")
        return {
            self.ipv4: {
                "SensorId": "aa:bb:cc:dd:ee:ff",
                "pm2_5_atm": 8.2,
                "current_temp_f": 41.0,
                "current_humidity": 69.0,
                "pressure": 925.1,
            }
        }


def poll_once(
    sensor_index: int,
    local_ipv4: str,
    cloud: StubCloudClient,
    local: StubLocalClient,
    breaker: MonotonicCooldown,
) -> NormalizedReading:
    errors: list[str] = []
    if not breaker.is_open:
        try:
            sensor = cloud.request_sensor_data(
                sensor_index=sensor_index,
                fields="sensor_index,pm2.5_atm,temperature,humidity,pressure",
            )["sensor"]
            breaker.reset()
            return NormalizedReading(
                sensor_id=str(sensor["sensor_index"]),
                source="cloud",
                status="ok",
                pm2_5_atm=sensor.get("pm2.5_atm"),
                temperature_f=sensor.get("temperature"),
                humidity_pct=sensor.get("humidity"),
                pressure_hpa=sensor.get("pressure"),
            )
        except (SimulatedAPIError, OSError, TimeoutError) as exc:
            errors.append(f"cloud error: {exc}")
            breaker.trip()

    try:
        payload = local.request_local_sensor_data()[local_ipv4]
        return NormalizedReading(
            sensor_id=str(payload["SensorId"]),
            source="local",
            status="ok",
            pm2_5_atm=payload.get("pm2_5_atm"),
            temperature_f=payload.get("current_temp_f"),
            humidity_pct=payload.get("current_humidity"),
            pressure_hpa=payload.get("pressure"),
        )
    except (KeyError, OSError, TimeoutError, ValueError) as exc:
        errors.append(f"local error: {exc}")

    return NormalizedReading(
        sensor_id=str(sensor_index),
        source="none",
        status="error",
        error="; ".join(errors),
    )


if __name__ == "__main__":
    ip = "192.168.1.50"
    breaker = MonotonicCooldown(cooldown_seconds=60.0)

    # 1. Normal cloud poll
    print(
        "Cloud OK:",
        poll_once(
            12345, ip, StubCloudClient(False), StubLocalClient(ip, False), breaker
        ),
    )

    # 2. WAN outage triggers LAN failover
    print(
        "LAN Failover:",
        poll_once(
            12345, ip, StubCloudClient(True), StubLocalClient(ip, False), breaker
        ),
    )
    print("Breaker open:", breaker.is_open)

    # 3. Both paths down reports explicit error status
    print(
        "Both Down:",
        poll_once(12345, ip, StubCloudClient(True), StubLocalClient(ip, True), breaker),
    )
