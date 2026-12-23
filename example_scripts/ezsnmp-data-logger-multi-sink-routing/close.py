#!/usr/bin/env python3
"""Example script for: Multi-Sink Routing in ezsnmp_data_logger
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-multi-sink-routing.html
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import csv
import json
import os
from pathlib import Path
import queue
import threading
import time
from typing import Any, Protocol

import pg8000


@dataclass(frozen=True)
class TelemetryRecord:
    ts_epoch: float
    host: str
    if_index: int
    if_name: str
    in_octets: int | None
    out_octets: int | None


class Sink(Protocol):
    name: str

    def write_batch(self, batch: list[TelemetryRecord]) -> int: ...

    def close(self) -> None: ...


@dataclass
class SinkStats:
    written: int = 0
    dropped: int = 0
    failed: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return {
                "written": self.written,
                "dropped": self.dropped,
                "failed": self.failed,
            }


class JsonlSink:
    def __init__(self, path: Path) -> None:
        self.name = "jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = path.open("a", encoding="utf-8")

    def write_batch(self, batch: list[TelemetryRecord]) -> int:
        for rec in batch:
            payload = {
                "ts_epoch": rec.ts_epoch,
                "host": rec.host,
                "if_index": rec.if_index,
                "if_name": rec.if_name,
                "in_octets": rec.in_octets,
                "out_octets": rec.out_octets,
            }
            self._fh.write(json.dumps(payload) + "\n")
        self._fh.flush()
        return len(batch)

    def close(self) -> None:
        self._fh.close()


class CsvSink:
    FIELDS = [
        "ts_epoch",
        "host",
        "if_index",
        "if_name",
        "in_octets",
        "out_octets",
    ]

    def __init__(self, path: Path) -> None:
        self.name = "csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_header = not path.exists() or path.stat().st_size == 0
        self._fh = path.open("a", encoding="utf-8", newline="")
        self._writer = csv.DictWriter(self._fh, fieldnames=self.FIELDS)
        if write_header:
            self._writer.writeheader()

    def write_batch(self, batch: list[TelemetryRecord]) -> int:
        for rec in batch:
            self._writer.writerow(
                {
                    "ts_epoch": rec.ts_epoch,
                    "host": rec.host,
                    "if_index": rec.if_index,
                    "if_name": rec.if_name,
                    "in_octets": (
                        "" if rec.in_octets is None else rec.in_octets
                    ),
                    "out_octets": (
                        "" if rec.out_octets is None else rec.out_octets
                    ),
                }
            )
        self._fh.flush()
        return len(batch)

    def close(self) -> None:
        self._fh.close()


class TimescaleDBSink:
    INSERT_SQL = """
    INSERT INTO if_counters
        (ts, host, if_index, if_name, in_octets, out_octets)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (ts, host, if_index) DO NOTHING
    RETURNING 1;
    """

    def __init__(self, conn: Any) -> None:
        self.name = "timescaledb"
        self._conn = conn

    def write_batch(self, batch: list[TelemetryRecord]) -> int:
        inserted = 0
        cur = self._conn.cursor()
        try:
            for rec in batch:
                ts = datetime.fromtimestamp(rec.ts_epoch, tz=timezone.utc)
                cur.execute(
                    self.INSERT_SQL,
                    (
                        ts,
                        rec.host,
                        rec.if_index,
                        rec.if_name,
                        rec.in_octets,
                        rec.out_octets,
                    ),
                )
                if cur.fetchone() is not None:
                    inserted += 1
            self._conn.commit()
            return inserted
        except Exception:
            self._conn.rollback()
            raise
        finally:
            cur.close()

    def close(self) -> None:
        self._conn.close()


class MultiSinkRouter:
    def __init__(self, sinks: list[Sink], max_queue: int = 64) -> None:
        self._stop = object()
        self._entries: list[
            tuple[Sink, queue.Queue[Any], SinkStats, threading.Thread]
        ] = []
        for sink in sinks:
            q: queue.Queue[Any] = queue.Queue(maxsize=max_queue)
            stats = SinkStats()
            t = threading.Thread(
                target=self._worker,
                args=(sink, q, stats),
                name=f"sink-{sink.name}",
                daemon=True,
            )
            t.start()
            self._entries.append((sink, q, stats, t))

    def _worker(
        self,
        sink: Sink,
        q: queue.Queue[Any],
        stats: SinkStats,
    ) -> None:
        while True:
            item = q.get()
            try:
                if item is self._stop:
                    return
                count = sink.write_batch(item)
                with stats.lock:
                    stats.written += count
            except Exception as exc:
                with stats.lock:
                    n = len(item) if isinstance(item, list) else 1
                    stats.failed += n
                print(f"[sink={sink.name}] ERROR: {exc}")
            finally:
                q.task_done()

    def publish(self, batch: list[TelemetryRecord]) -> None:
        if not batch:
            return
        for sink, q, stats, _ in self._entries:
            try:
                q.put_nowait(batch)
            except queue.Full:
                with stats.lock:
                    stats.dropped += len(batch)
                print(
                    f"[sink={sink.name}] BACKPRESSURE: "
                    f"dropped={len(batch)}"
                )

    def close(self, timeout_s: float = 10.0) -> dict[str, dict[str, int]]:
        deadline = time.monotonic() + timeout_s
        for _, q, _, _ in self._entries:
            remaining = max(0.0, deadline - time.monotonic())
            try:
                q.put(self._stop, timeout=remaining)
            except queue.Full:
                pass
        for sink, _, _, t in self._entries:
            remaining = max(0.0, deadline - time.monotonic())
            t.join(timeout=remaining)
            sink.close()
        return {
            sink.name: stats.snapshot()
            for sink, _, stats, _ in self._entries
        }


if __name__ == "__main__":
    sinks: list[Sink] = [
        JsonlSink(Path("out/if_counters.jsonl")),
        CsvSink(Path("out/if_counters.csv")),
    ]
    if os.environ.get("PGHOST"):
        conn = pg8000.connect(
            host=os.environ["PGHOST"],
            port=int(os.environ.get("PGPORT", "5432")),
            database=os.environ["PGDATABASE"],
            user=os.environ["PGUSER"],
            password=os.environ["PGPASSWORD"],
        )
        sinks.append(TimescaleDBSink(conn))

    router = MultiSinkRouter(sinks, max_queue=32)
    sample = [
        TelemetryRecord(
            ts_epoch=time.time(),
            host="edge-rtr-01",
            if_index=1,
            if_name="GigabitEthernet0/0",
            in_octets=102400,
            out_octets=204800,
        )
    ]
    router.publish(sample)
    summary = router.close(timeout_s=5.0)
    print("sink summary:", summary)
