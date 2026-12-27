.. meta::
   :description: Build a bounded multi-sink router in ezsnmp_data_logger that
      fans out SNMP batches to TimescaleDB, JSONL, and CSV with backpressure.
   :keywords: ezsnmp_data_logger, ezsnmp, TimescaleDB, pg8000, JSONL, CSV,
      multi-sink, backpressure, ProcessPoolExecutor, Python
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Multi-Sink Routing in ezsnmp_data_logger
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-multi-sink-routing.html
   :property=og:description: Decouple ProcessPoolExecutor SNMP collectors from
      TimescaleDB, JSONL, and CSV storage sinks with bounded queues.
   :name=twitter:card: summary
   :name=twitter:title: Multi-Sink Routing in ezsnmp_data_logger
   :name=twitter:description: Fan out SNMP telemetry batches safely to Postgres,
      JSONL, and CSV without blocking collectors or exhausting RAM.

========================================
Multi-Sink Routing in ezsnmp_data_logger
========================================

.. note::

   * **Published:** December 23, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     Carlos Santos (@carlkidcrypto)
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** ezsnmp_data_logger • ezsnmp • TimescaleDB • pg8000 • JSONL •
     CSV • Backpressure • Python

When an SNMP collector writes directly into PostgreSQL from the same loop
that schedules polls, a single slow TimescaleDB checkpoint or transient link
hiccup delays the next polling cycle for the entire fleet. Add a secondary
audit archive in JSONL or CSV and failure modes multiply: a full local disk
should never stall database ingestion, and a database maintenance window
should never stop your local JSONL capture.

This guide shows how to decouple `ezsnmp_data_logger`_ collectors from
downstream storage using a bounded multi-sink router that fans each
collected batch out to **TimescaleDB**, **JSONL**, and **CSV**—with explicit
backpressure, fault isolation, and honest drop/error accounting.

.. _ezsnmp_data_logger: https://github.com/carlkidcrypto/ezsnmp_data_logger

Why Per-Sink Bounded Queues Matter
==================================

Because Net-SNMP maintains process-global C state protected by internal
mutexes, high-throughput collection uses
``concurrent.futures.ProcessPoolExecutor`` (one ``ezsnmp.Session`` per worker
process). Once workers return immutable telemetry batches to the coordinator
process, pushing directly to sinks sequentially creates head-of-line
blocking.

Giving each sink its own dedicated writer thread and bounded
``queue.Queue(maxsize=N)`` solves three problems at once:

1. **Fault isolation**:

   - A stalled TimescaleDB connection fills only the database queue; JSONL
     and CSV writers keep draining at full disk speed.

2. **Bounded memory**:

   - An unbounded queue turns a 30-minute database outage into an OOM kill.
     A fixed ``maxsize`` puts a hard ceiling on buffered batches.

3. **Explicit backpressure policy**:

   - When a sink queue is full, you choose explicitly what happens—block
     briefly, drop the batch while incrementing a ``dropped`` counter, or
     spool to disk—never silently discarding samples as "all clear."

Reference Multi-Sink Router Architecture
========================================

Each sink implements a minimal ``write_batch(batch)`` protocol. The router
owns one bounded queue, one worker thread, and thread-safe counters per sink:

- ``written``: Batches successfully persisted by the sink.
- ``dropped``: Batches rejected because the sink queue hit ``maxsize``.
- ``failed``: Batches that raised an exception inside ``write_batch()``.

.. code-block:: python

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

📥 `Download this script: close.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-multi-sink-routing/close.py>`_

Key Design Details Worth Calling Out
====================================

- **Count real inserts under ``ON CONFLICT DO NOTHING``:** Using
  ``RETURNING 1`` ensures ``written`` reflects rows actually inserted into
  TimescaleDB rather than counting deduplicated replays.
- **Preserve ``None`` for missing counters:** ``TelemetryRecord`` uses
  ``int | None`` (serialized as JSON ``null``, SQL ``NULL``, and empty string
  in CSV) so missing SNMP values are never silently logged as ``0``.
- **Use ``time.monotonic()`` for shutdown budgets:** Wall-clock adjustments
  never stall ``close()`` or extend drain timeouts unexpectedly.
- **Expose per-sink counters to your health check:** Surface ``dropped`` and
  ``failed`` alongside queue depth so operators see immediately when one sink
  lags behind the collector.

Further Reading
===============

- `ezsnmp_data_logger on GitHub`_
- `ezsnmp on GitHub`_
- `More technical articles <https://carlkidcrypto.github.io/blog/>`_

.. _ezsnmp_data_logger on GitHub:
   https://github.com/carlkidcrypto/ezsnmp_data_logger
.. _ezsnmp on GitHub:
   https://github.com/carlkidcrypto/ezsnmp

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
