#!/usr/bin/env python3
"""Example script for: purpleair_api: Local LAN Polling vs. Cloud API Failover
Source: https://carlkidcrypto.github.io/blog/purpleair-api-local-lan-cloud-failover.html
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from purpleair_api.PurpleAirAPIError import (
    PurpleAirAPIError,
    PurpleAirDeviceOfflineError,
)
from purpleair_api.PurpleAirLocalAPI import PurpleAirLocalAPI
from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

logger = logging.getLogger(__name__)

CLOUD_FIELDS = "sensor_index,pm2.5_atm,temperature,humidity,pressure"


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


class DualPathPurpleAirPoller:
    def __init__(
        self,
        sensor_index: int,
        api_read_key: str,
        local_ipv4: str,
        cooldown_seconds: float = 60.0,
        cloud_client: Any | None = None,
        local_client: Any | None = None,
        clock_breaker: MonotonicCooldown | None = None,
    ) -> None:
        self.sensor_index = sensor_index
        self.local_ipv4 = local_ipv4
        self.cloud = cloud_client or PurpleAirReadAPI(api_read_key=api_read_key)
        self.local = local_client or PurpleAirLocalAPI(ipv4_address_list=[local_ipv4])
        self.breaker = clock_breaker or MonotonicCooldown(
            cooldown_seconds=cooldown_seconds
        )

    def _poll_cloud(self) -> NormalizedReading:
        payload = self.cloud.request_sensor_data(
            sensor_index=self.sensor_index,
            fields=CLOUD_FIELDS,
        )
        return normalize_cloud(payload, self.sensor_index)

    def _poll_local(self) -> NormalizedReading:
        payload_by_ip = self.local.request_local_sensor_data()
        payload = payload_by_ip[self.local_ipv4]
        return normalize_local(payload)

    def poll_once(self) -> NormalizedReading:
        errors: list[str] = []

        if not self.breaker.is_open:
            try:
                reading = self._poll_cloud()
                self.breaker.reset()
                return reading
            except (PurpleAirAPIError, OSError, TimeoutError) as exc:
                msg = f"cloud error: {exc}"
                logger.warning("%s; failing over to LAN", msg)
                errors.append(msg)
                self.breaker.trip()

        try:
            return self._poll_local()
        except (
            PurpleAirDeviceOfflineError,
            PurpleAirAPIError,
            KeyError,
            OSError,
            TimeoutError,
            ValueError,
        ) as exc:
            msg = f"local error: {exc}"
            logger.error("%s", msg)
            errors.append(msg)

        return NormalizedReading(
            sensor_id=str(self.sensor_index),
            source="none",
            status="error",
            error="; ".join(errors),
        )
