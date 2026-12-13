#!/usr/bin/env python3
"""Example script for: Multi-Device SNMP Polling & SQLite WAL Retention
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-polling-schedules-sqlite-wal.html
"""

import sqlite3
from pathlib import Path


def open_telemetry_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS if_counters (
            ts_utc INTEGER NOT NULL,
            host TEXT NOT NULL,
            if_index INTEGER NOT NULL,
            sys_uptime INTEGER NOT NULL,
            hc_in_octets TEXT,
            hc_out_octets TEXT,
            PRIMARY KEY (host, if_index, ts_utc)
        ) WITHOUT ROWID;
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_if_counters_ts
        ON if_counters (ts_utc);
        """
    )
    conn.commit()
    return conn
