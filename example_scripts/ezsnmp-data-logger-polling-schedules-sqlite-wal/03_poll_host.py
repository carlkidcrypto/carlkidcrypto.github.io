#!/usr/bin/env python3
"""Example script for: Multi-Device SNMP Polling & SQLite WAL Retention
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-polling-schedules-sqlite-wal.html
"""

import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from ezsnmp import Session
from ezsnmp.exceptions import GenericError, TimeoutError, ConnectionError

SNMPV2_SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}


def safe_int(val: object) -> int | None:
    digits = "".join(c for c in str(val) if c.isdigit() or c == "-")
    if not digits or digits == "-":
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def poll_host(target: dict[str, str]) -> list[tuple]:
    ts_utc = int(time.time())
    rows: list[tuple] = []
    try:
        with Session(
            hostname=target["host"],
            version=3,
            security_level="authPriv",
            security_username=target["user"],
            auth_protocol="SHA-256",
            auth_passphrase=target["auth_pass"],
            privacy_protocol="AES",
            privacy_passphrase=target["priv_pass"],
            set_max_repeaters_to_num=25,
            print_enums_numerically=True,
            print_timeticks_numerically=True,
            timeout=3,
            retries=2,
        ) as session:
            uptime_res = session.get("sysUpTime.0")[0]
            sys_uptime = (
                0
                if uptime_res.type in SNMPV2_SENTINELS
                else (safe_int(uptime_res.value) or 0)
            )

            in_map: dict[int, int] = {}
            for var in session.bulk_walk("ifHCInOctets"):
                if var.type in SNMPV2_SENTINELS:
                    continue
                idx = safe_int(var.index or var.oid.rsplit(".", 1)[-1])
                val = safe_int(var.value)
                if idx is not None and val is not None:
                    in_map[idx] = val

            out_map: dict[int, int] = {}
            for var in session.bulk_walk("ifHCOutOctets"):
                if var.type in SNMPV2_SENTINELS:
                    continue
                idx = safe_int(var.index or var.oid.rsplit(".", 1)[-1])
                val = safe_int(var.value)
                if idx is not None and val is not None:
                    out_map[idx] = val

        for idx in sorted(set(in_map) | set(out_map)):
            in_val = str(in_map[idx]) if idx in in_map else None
            out_val = str(out_map[idx]) if idx in out_map else None
            rows.append(
                (
                    ts_utc,
                    target["host"],
                    idx,
                    sys_uptime,
                    in_val,
                    out_val,
                )
            )
    except (TimeoutError, ConnectionError, GenericError):
        return []
    return rows
