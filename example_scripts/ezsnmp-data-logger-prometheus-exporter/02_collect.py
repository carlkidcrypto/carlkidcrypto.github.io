#!/usr/bin/env python3
"""Example script for: Exposing Fleet SNMP Telemetry with a Prometheus Exporter
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-prometheus-exporter.html
"""

from prometheus_client.core import (
    CounterMetricFamily,
    GaugeMetricFamily,
)


class FleetSnmpCollector:
    def __init__(self, cache: TelemetryCache) -> None:
        self._cache = cache

    def collect(self):
        now_mono = time.monotonic()

        device_up = GaugeMetricFamily(
            "ezsnmp_device_up",
            "1 if the most recent SNMP poll succeeded, else 0",
            labels=["device"],
        )
        snapshot_age = GaugeMetricFamily(
            "ezsnmp_snapshot_age_seconds",
            "Age of the cached SNMP snapshot in seconds",
            labels=["device"],
        )
        if_oper = GaugeMetricFamily(
            "ezsnmp_if_oper_status",
            "IF-MIB ifOperStatus numeric value",
            labels=["device", "if_index", "if_name"],
        )
        in_octets = CounterMetricFamily(
            "ezsnmp_if_hc_in_octets",
            "IF-MIB ifHCInOctets 64-bit inbound counter",
            labels=["device", "if_index", "if_name"],
        )
        out_octets = CounterMetricFamily(
            "ezsnmp_if_hc_out_octets",
            "IF-MIB ifHCOutOctets 64-bit outbound counter",
            labels=["device", "if_index", "if_name"],
        )

        for snap in self._cache.read_all():
            age_s = max(0.0, now_mono - snap.collected_mono)
            is_fresh = age_s <= self._cache.stale_after_s
            up_val = 1 if (snap.ok and is_fresh) else 0
            device_up.add_metric([snap.device], up_val)
            snapshot_age.add_metric([snap.device], age_s)

            if not (snap.ok and is_fresh):
                continue

            for iface in snap.interfaces:
                labels = [
                    snap.device,
                    str(iface.if_index),
                    iface.if_name,
                ]
                if iface.if_oper_status is not None:
                    if_oper.add_metric(labels, iface.if_oper_status)
                if iface.hc_in_octets is not None:
                    in_octets.add_metric(labels, iface.hc_in_octets)
                if iface.hc_out_octets is not None:
                    out_octets.add_metric(labels, iface.hc_out_octets)

        yield device_up
        yield snapshot_age
        yield if_oper
        yield in_octets
        yield out_octets
