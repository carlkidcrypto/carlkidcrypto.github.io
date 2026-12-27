#!/usr/bin/env python3
"""Example script for: IP SLA & Synthetic Latency Probe Telemetry with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-ip-sla-synthetic-latency-telemetry.html
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from importlib.metadata import version as pkg_version
import os
import time

from ezsnmp import Session
from ezsnmp import exceptions as ez_exc

SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}

OID_RTT = "1.3.6.1.4.1.9.9.42.1.2.10.1.1"
OID_SENSE = "1.3.6.1.4.1.9.9.42.1.2.10.1.2"
OID_OP_TIME = "1.3.6.1.4.1.9.9.42.1.2.10.1.5"
OID_LOSS_SD = "1.3.6.1.4.1.9.9.42.1.5.2.1.26"
OID_LOSS_DS = "1.3.6.1.4.1.9.9.42.1.5.2.1.27"
OID_AVG_JIT = "1.3.6.1.4.1.9.9.42.1.5.2.1.46"


@dataclass(frozen=True)
class ProbeSample:
    host: str
    probe_id: str
    rtt: int | None
    sense: int | None
    op_time_ticks: int | None
    loss_sd: int | None
    loss_ds: int | None
    avg_jitter: int | None


def safe_int(val: str) -> int | None:
    digits = "".join(c for c in str(val) if c.isdigit() or c == "-")
    if not digits or digits == "-":
        return None
    return int(digits)


def walk_column(session: Session, oid: str) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for item in session.bulk_walk(oid):
        if item.type in SENTINELS:
            continue
        idx = item.index or item.oid.rsplit(".", 1)[-1]
        out[idx] = safe_int(item.value)
    return out


def poll_router(host: str) -> tuple[str, list[ProbeSample], str | None]:
    kwargs = {
        "hostname": host,
        "version": "3",
        "security_level": "authPriv",
        "security_username": os.environ["SNMP_USER"],
        "auth_protocol": "SHA-256",
        "auth_passphrase": os.environ["SNMP_AUTH_PASS"],
        "privacy_protocol": "AES",
        "privacy_passphrase": os.environ["SNMP_PRIV_PASS"],
        "set_max_repeaters_to_num": 25,
        "print_enums_numerically": True,
        "print_timeticks_numerically": True,
        "timeout": 1,
        "retries": 3,
    }
    engine_id = os.environ.get("SNMP_ENGINE_ID")
    if engine_id:
        kwargs["security_engine_id"] = engine_id

    try:
        with Session(**kwargs) as session:
            # Scalar check with sentinel guard.
            uptime = session.get("1.3.6.1.2.1.1.3.0")[0]
            if uptime.type in SENTINELS:
                return host, [], f"sysUpTime sentinel: {uptime.type}"

            rtt_map = walk_column(session, OID_RTT)
            sense_map = walk_column(session, OID_SENSE)
            time_map = walk_column(session, OID_OP_TIME)
            loss_sd_map = walk_column(session, OID_LOSS_SD)
            loss_ds_map = walk_column(session, OID_LOSS_DS)
            jitter_map = walk_column(session, OID_AVG_JIT)
    except ez_exc.TimeoutError:
        return host, [], "timeout (or invalid SNMPv3 credentials)"
    except ez_exc.GenericError as exc:
        return host, [], f"snmp error: {exc}"

    ids = sorted(set(rtt_map) | set(sense_map) | set(jitter_map))
    samples = [
        ProbeSample(
            host=host,
            probe_id=pid,
            rtt=rtt_map.get(pid),
            sense=sense_map.get(pid),
            op_time_ticks=time_map.get(pid),
            loss_sd=loss_sd_map.get(pid),
            loss_ds=loss_ds_map.get(pid),
            avg_jitter=jitter_map.get(pid),
        )
        for pid in ids
    ]
    return host, samples, None


if __name__ == "__main__":
    hosts = [
        h.strip()
        for h in os.environ.get("SLA_HOSTS", "").split(",")
        if h.strip()
    ]
    print(f"ezsnmp={pkg_version('ezsnmp')} hosts={len(hosts)}")
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=min(4, max(1, len(hosts)))) as ex:
        futs = [ex.submit(poll_router, h) for h in hosts]
        for fut in as_completed(futs):
            host, rows, err = fut.result()
            if err:
                print(f"[{host}] ERROR: {err}")
                continue
            print(f"[{host}] probes={len(rows)}")
            for row in rows:
                print(f"  probe={row.probe_id} {row}")
    elapsed = time.monotonic() - start
    print(f"completed in {elapsed:.2f}s")
