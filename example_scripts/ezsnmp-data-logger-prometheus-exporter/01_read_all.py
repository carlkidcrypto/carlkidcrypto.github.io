#!/usr/bin/env python3
"""Example script for: Exposing Fleet SNMP Telemetry with a Prometheus Exporter
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-prometheus-exporter.html
"""

from dataclasses import dataclass
import threading
import time


@dataclass(frozen=True)
class InterfaceSample:
    if_index: int
    if_name: str
    if_oper_status: int | None
    hc_in_octets: int | None
    hc_out_octets: int | None


@dataclass(frozen=True)
class DeviceSnapshot:
    device: str
    collected_mono: float
    ok: bool
    interfaces: tuple[InterfaceSample, ...]
    error: str | None = None


class TelemetryCache:
    def __init__(self, stale_after_s: float = 120.0) -> None:
        self._lock = threading.Lock()
        self._snapshots: dict[str, DeviceSnapshot] = {}
        self.stale_after_s = stale_after_s

    def put(self, snapshot: DeviceSnapshot) -> None:
        with self._lock:
            self._snapshots[snapshot.device] = snapshot

    def read_all(self) -> list[DeviceSnapshot]:
        with self._lock:
            return list(self._snapshots.values())
