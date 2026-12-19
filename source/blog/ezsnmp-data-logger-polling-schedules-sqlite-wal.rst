.. meta::
   :description: Design a drift-free multi-device SNMP polling loop with ezsnmp, ProcessPoolExecutor isolation, SQLite WAL mode, and automated retention checkpointing.
   :keywords: ezsnmp_data_logger, ezsnmp, SNMP, SQLite, WAL, Python, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Multi-Device SNMP Polling & SQLite WAL Retention
   :property=og:description: Design a drift-free multi-device SNMP polling loop with ezsnmp, ProcessPoolExecutor isolation, SQLite WAL mode, and automated retention checkpointing.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-polling-schedules-sqlite-wal.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Multi-Device SNMP Polling & SQLite WAL Retention
   :name=twitter:description: Design a drift-free multi-device SNMP polling loop with ezsnmp, ProcessPoolExecutor isolation, SQLite WAL mode, and automated retention checkpointing.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Multi-Device SNMP Polling & SQLite WAL Retention
============================================================

.. note::

   * **Published:** December 11, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `Ezsnmp_Data_Logger` • `Ezsnmp` • `Snmp` • `Sqlite` • `Wal` • `Python`

Running `ezsnmp_data_logger
<https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ at the network edge
often means polling dozens of switches and routers into a local SQLite
database on a compact Linux host or Raspberry Pi. Without disciplined
scheduling and storage hygiene, two failure modes appear quickly: **polling
drift** from wall-clock adjustments or slow SNMP timeouts, and **unbounded
Write-Ahead Log (WAL) growth** that exhausts disk space.

In this guide, we will design a monotonic multi-device SNMP polling loop,
isolate Net-SNMP calls with ``ProcessPoolExecutor``, and configure SQLite
WAL mode with automated retention pruning and checkpointing.

Why Monotonic Clocks Matter for Polling Loops
=============================================

Using ``time.time()`` to schedule 30-second or 60-second SNMP intervals
introduces subtle bugs whenever NTP slews or steps the system clock. A backward
clock step can stall a ``time.sleep()`` target, while a forward jump triggers
back-to-back burst polls.

Always compute next-run deadlines with ``time.monotonic()`` while storing
UTC Unix timestamps (``time.time()``) in SQLite rows for time-series queries:

.. code-block:: python

    import time


    def next_tick(deadline: float, interval_s: float) -> float:
        """Advance monotonic deadline without accumulating drift."""
        now = time.monotonic()
        nxt = deadline + interval_s
        if nxt < now:
            # Skip missed intervals rather than bursting after a stall
            missed = int((now - nxt) // interval_s) + 1
            nxt += missed * interval_s
        return nxt

📥 `Download this script: 01_next_tick.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-polling-schedules-sqlite-wal/01_next_tick.py>`_

Configuring SQLite WAL for Concurrent Readers
=============================================

In SQLite's default rollback journal mode, writers block readers and readers
block writers. Enabling **Write-Ahead Logging (WAL)** lets Grafana, CLI audit
scripts, or Prometheus exporters query telemetry concurrently while the logger
appends new batches.

Apply these ``PRAGMA`` settings once when initializing the connection:

.. code-block:: python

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

📥 `Download this script: 02_open_telemetry_db.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-polling-schedules-sqlite-wal/02_open_telemetry_db.py>`_

Notice ``WITHOUT ROWID`` with ``PRIMARY KEY (host, if_index, ts_utc)``. This
clusters each device interface's time series contiguously on disk and halves
B-tree index overhead compared to a separate rowid table. Storing
``hc_in_octets`` and ``hc_out_octets`` as decimal ``TEXT`` columns preserves
the full unsigned 64-bit SNMP ``Counter64`` range (up to ``2**64 - 1``), since
SQLite's signed 64-bit ``INTEGER`` rejects values at or above ``2**63`` with
``OverflowError``.

Process-Isolated Polling with Single-Writer Commits
===================================================

Because Net-SNMP maintains process-global C state protected by internal mutexes,
multi-device SNMP crawls should run inside ``ProcessPoolExecutor`` with a
dedicated `ezsnmp <https://github.com/carlkidcrypto/ezsnmp>`_ ``Session`` per
worker process. Rather than having every worker open SQLite write
transactions simultaneously, return collected rows to the parent process and
commit them in one batched transaction:

.. code-block:: python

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

📥 `Download this script: 03_poll_host.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-polling-schedules-sqlite-wal/03_poll_host.py>`_

Automated Retention Pruning & WAL Checkpointing
===============================================

In WAL mode, deleted pages remain in the ``-wal`` file until a checkpoint
transfers them back to the main database file. If a long-running reader holds
an old snapshot open, the ``-wal`` file can grow indefinitely.

Schedule periodic retention pruning and ``PRAGMA wal_checkpoint(TRUNCATE)``
on a monotonic cadence (for example, once every hour):

.. code-block:: python

    def prune_and_checkpoint(
        conn: sqlite3.Connection, retention_days: int = 30
    ) -> int:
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
                        prune_deadline = next_tick(
                            prune_deadline, prune_interval_s
                        )

                    poll_deadline = next_tick(poll_deadline, poll_interval_s)
        finally:
            conn.close()

📥 `Download this script: 04_run_scheduler.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-polling-schedules-sqlite-wal/04_run_scheduler.py>`_

Operational Checklist for Edge Deployments
==========================================

1. **Avoid Over-Aggressive ``VACUUM``**:

   - Full ``VACUUM`` rewrites the entire database file and doubles disk I/O
     on SD cards. Rely on ``DELETE`` + ``PRAGMA wal_checkpoint(TRUNCATE)``
     so freed pages are reused in place.

2. **Bound ``ProcessPoolExecutor`` Workers**:

   - Keep ``max_workers`` aligned with CPU cores (4–8 workers) so SNMP
     retries do not saturate local file descriptors.

3. **Keep ``-shm`` and ``-wal`` Co-Located**:

   - Never copy only the main ``.db`` file for backups while the logger is
     running; use ``sqlite3``'s online backup API (``conn.backup()``) so
     uncheckpointed WAL frames are included consistently.

Summary & What's Next
=====================

Combining ``time.monotonic()`` scheduling, ``ProcessPoolExecutor`` worker
isolation, single-writer SQLite WAL commits, and periodic
``wal_checkpoint(TRUNCATE)`` pruning keeps `ezsnmp_data_logger
<https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ predictable and
disk-safe on edge hosts.

In our next post, we will rotate to `shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, examining how to
enforce automated Python and C++ linting, formatting, and wheel smoke tests
across multi-repo pull requests.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
