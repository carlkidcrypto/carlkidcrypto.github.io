#!/usr/bin/env python3
"""Example script for: Exposing Fleet SNMP Telemetry with a Prometheus Exporter
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-prometheus-exporter.html
"""

from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib.metadata import version
from ezsnmp import Session
from ezsnmp.exceptions import GenericError, TimeoutError
from prometheus_client import CollectorRegistry, start_http_server

OID_IF_NAME = ".1.3.6.1.2.1.31.1.1.1.1"
OID_IF_OPER = ".1.3.6.1.2.1.2.2.1.8"
OID_HC_IN = ".1.3.6.1.2.1.31.1.1.1.6"
OID_HC_OUT = ".1.3.6.1.2.1.31.1.1.1.10"
SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}


def safe_int(val: str) -> int | None:
    try:
        return int(str(val).strip())
    except ValueError:
        return None


def poll_device_worker(target: dict) -> DeviceSnapshot:
    device = target["hostname"]
    try:
        names: dict[int, str] = {}
        oper: dict[int, int] = {}
        hc_in: dict[int, int] = {}
        hc_out: dict[int, int] = {}

        with Session(
            hostname=device,
            version=3,
            security_level="authPriv",
            security_username=target["security_username"],
            security_engine_id=target.get("security_engine_id", ""),
            auth_protocol="SHA256",
            auth_passphrase=target["auth_passphrase"],
            privacy_protocol="AES",
            privacy_passphrase=target["privacy_passphrase"],
            print_enums_numerically=True,
            set_max_repeaters_to_num=25,
        ) as session:
            for res in session.bulk_walk(OID_IF_NAME):
                if res.type in SENTINELS:
                    continue
                idx = safe_int(res.index)
                if idx is not None:
                    names[idx] = str(res.value)

            for oid, dest in (
                (OID_IF_OPER, oper),
                (OID_HC_IN, hc_in),
                (OID_HC_OUT, hc_out),
            ):
                for res in session.bulk_walk(oid):
                    if res.type in SENTINELS:
                        continue
                    idx = safe_int(res.index)
                    val = safe_int(res.value)
                    if idx is not None and val is not None:
                        dest[idx] = val

        ifaces = tuple(
            InterfaceSample(
                if_index=idx,
                if_name=names.get(idx, f"ifIndex-{idx}"),
                if_oper_status=oper.get(idx),
                hc_in_octets=hc_in.get(idx),
                hc_out_octets=hc_out.get(idx),
            )
            for idx in sorted(names)
        )
        return DeviceSnapshot(
            device=device,
            collected_mono=time.monotonic(),
            ok=True,
            interfaces=ifaces,
        )
    except (TimeoutError, GenericError) as exc:
        return DeviceSnapshot(
            device=device,
            collected_mono=time.monotonic(),
            ok=False,
            interfaces=(),
            error=str(exc),
        )


def run_exporter(
    targets: list[dict],
    port: int = 9116,
    interval_s: float = 30.0,
) -> None:
    print(f"Starting exporter on :{port} (ezsnmp {version('ezsnmp')})")
    cache = TelemetryCache(stale_after_s=interval_s * 3)
    registry = CollectorRegistry()
    registry.register(FleetSnmpCollector(cache))
    start_http_server(port, registry=registry)

    next_tick = time.monotonic()
    with ProcessPoolExecutor(max_workers=4) as pool:
        while True:
            now_mono = time.monotonic()
            if now_mono < next_tick:
                time.sleep(next_tick - now_mono)
            futures = [pool.submit(poll_device_worker, t) for t in targets]
            for fut in as_completed(futures):
                cache.put(fut.result())
            next_tick = time.monotonic() + interval_s
