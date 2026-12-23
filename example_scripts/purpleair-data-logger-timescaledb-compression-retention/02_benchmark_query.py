#!/usr/bin/env python3
"""Example script for: TimescaleDB Compression & Retention Tuning for PurpleAir
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-timescaledb-compression-retention.html
"""

import os
import statistics
import time
import pg8000

QUERY = """
SELECT
    time_bucket('1 hour', data_time_stamp) AS bucket,
    avg(pm2_5_atm) AS avg_pm2_5
FROM pm2_5_fields
WHERE sensor_index = %s
  AND data_time_stamp >= now() - INTERVAL '30 days'
GROUP BY bucket
ORDER BY bucket DESC;
"""


def benchmark_query(sensor_index: int, runs: int = 5) -> None:
    conn = pg8000.connect(
        host=os.environ["PGHOST"],
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
    )
    try:
        cur = conn.cursor()
        elapsed_ms: list[float] = []
        for _ in range(runs):
            start = time.monotonic()
            cur.execute(QUERY, (sensor_index,))
            rows = cur.fetchall()
            elapsed_ms.append((time.monotonic() - start) * 1000.0)
        med = statistics.median(elapsed_ms)
        print(f"sensor={sensor_index} rows={len(rows)} median={med:.1f}ms")
        cur.close()
    finally:
        conn.close()


if __name__ == "__main__":
    target = int(os.environ.get("SENSOR_INDEX", "12345"))
    benchmark_query(sensor_index=target, runs=5)
