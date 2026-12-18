#!/usr/bin/env python3
"""Example script for: Multi-Device SNMP Polling & SQLite WAL Retention
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-polling-schedules-sqlite-wal.html
"""


def prune_and_checkpoint(conn: sqlite3.Connection, retention_days: int = 30) -> int:
    cutoff = int(time.time()) - (retention_days * 86_400)
    cur = conn.execute(
        "DELETE FROM if_counters WHERE ts_utc < ?;",
        (cutoff,),
    )
    deleted = cur.rowcount
    conn.commit()
    # Reclaim -wal file space back to zero bytes when readers allow
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    conn.execute("PRAGMA optimize;")
    return deleted


def run_scheduler(
    db_path: Path,
    targets: list[dict[str, str]],
    poll_interval_s: float = 60.0,
    prune_interval_s: float = 3600.0,
) -> None:
    conn = open_telemetry_db(db_path)
    poll_deadline = time.monotonic()
    prune_deadline = time.monotonic() + prune_interval_s

    try:
        with ProcessPoolExecutor(max_workers=4) as pool:
            while True:
                now = time.monotonic()
                if now < poll_deadline:
                    time.sleep(poll_deadline - now)

                futures = [pool.submit(poll_host, t) for t in targets]
                batch: list[tuple] = []
                for fut in as_completed(futures):
                    batch.extend(fut.result())

                if batch:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO if_counters (
                            ts_utc, host, if_index, sys_uptime,
                            hc_in_octets, hc_out_octets
                        ) VALUES (?, ?, ?, ?, ?, ?);
                        """,
                        batch,
                    )
                    conn.commit()

                if time.monotonic() >= prune_deadline:
                    prune_and_checkpoint(conn, retention_days=30)
                    prune_deadline = next_tick(prune_deadline, prune_interval_s)

                poll_deadline = next_tick(poll_deadline, poll_interval_s)
    finally:
        conn.close()
