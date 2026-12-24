.. meta::
   :description: Poll Cisco IP SLA RTT, jitter, and packet-loss telemetry from
      CISCO-RTTMON-MIB with ezsnmp using ProcessPoolExecutor and SNMPv3.
   :keywords: ezsnmp, IP SLA, CISCO-RTTMON-MIB, RTT, jitter, packet loss,
      WAN monitoring, SNMPv3, ProcessPoolExecutor, Python
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: IP SLA & Synthetic Latency Probe Telemetry with ezsnmp
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-ip-sla-synthetic-latency-telemetry.html
   :property=og:description: Collect synthetic RTT, jitter, and directional
      packet-loss probes across WAN routers safely with modern ezsnmp APIs.
   :name=twitter:card: summary
   :name=twitter:title: IP SLA & Synthetic Latency Probe Telemetry with ezsnmp
   :name=twitter:description: Poll CISCO-RTTMON-MIB with ezsnmp bulk_walk,
      numeric enums/timeticks, sentinel guards, and ProcessPoolExecutor.

======================================================
IP SLA & Synthetic Latency Probe Telemetry with ezsnmp
======================================================

.. note::

   * **Published:** December 22, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     Carlos Santos (@carlkidcrypto)
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** ezsnmp • IP SLA • CISCO-RTTMON-MIB • WAN • RTT • Jitter •
     SNMPv3 • Python

Interface byte counters tell you *how much* traffic crossed a WAN link, not
*how well* that link carried voice, video, or control traffic. A circuit can
run at 20% utilization while suffering 40 ms jitter spikes or asymmetric
packet loss across an upstream ISP peer.

Synthetic **IP SLA** probes (exposed through ``CISCO-RTTMON-MIB``, root OID
``1.3.6.1.4.1.9.9.42``) measure active path quality—round-trip time (RTT),
source-to-destination and destination-to-source packet loss, and average
jitter—directly from edge routers. This guide shows how to poll those tables
safely across a router fleet using the modern `ezsnmp`_ API.

.. _ezsnmp: https://github.com/carlkidcrypto/ezsnmp

Verified ``CISCO-RTTMON-MIB`` OIDs
==================================

Before writing collector code, verify exact numeric column OIDs against the
MIB definition (and confirm unit semantics—for example,
``rttMonLatestRttOperCompletionTime`` reports milliseconds by default, or
microseconds when a jitter probe is configured for microsecond precision):

- **``rttMonLatestRttOperCompletionTime``**
  (``1.3.6.1.4.1.9.9.42.1.2.10.1.1``): Latest completed probe RTT.
- **``rttMonLatestRttOperSense``**
  (``1.3.6.1.4.1.9.9.42.1.2.10.1.2``): Completion status enum
  (``RttResponseSense``).
- **``rttMonLatestRttOperTime``**
  (``1.3.6.1.4.1.9.9.42.1.2.10.1.5``): ``TimeTicks`` timestamp of the latest
  operation.
- **``rttMonLatestJitterOperPacketLossSD``**
  (``1.3.6.1.4.1.9.9.42.1.5.2.1.26``): Packets lost source-to-destination.
- **``rttMonLatestJitterOperPacketLossDS``**
  (``1.3.6.1.4.1.9.9.42.1.5.2.1.27``): Packets lost destination-to-source.
- **``rttMonLatestJitterOperAvgJitter``**
  (``1.3.6.1.4.1.9.9.42.1.5.2.1.46``): Average two-way jitter across SD and
  DS samples.

Each column is indexed by the single integer probe ID
(``rttMonCtrlAdminIndex``), making row reconciliation straightforward—while
still requiring guardrails for missing or sparse rows when a device mixes
ICMP echo and UDP jitter probes.

Configuring ``Session`` for Safe Probe Parsing
==============================================

Three ``ezsnmp`` constructor settings matter specifically for IP SLA tables:

1. **``print_enums_numerically=True``**:

   - Forces ``rttMonLatestRttOperSense`` to return integer codes (e.g., ``1``
     for ``ok``) rather than MIB-dependent strings.

2. **``print_timeticks_numerically=True``**:

   - Prevents ``rttMonLatestRttOperTime`` from formatting as
     ``(123) 0:00:01.23``, which naive digit-stripping helpers mangle.

3. **``set_max_repeaters_to_num=25``**:

   - Tunes ``GETBULK`` repetition batch sizing on the constructor. Remember:
     never pass ``max_repetitions=...`` to ``session.bulk_walk()`` (it raises
     ``TypeError`` in modern ``ezsnmp``).

Also note two ``ezsnmp`` concurrency and error-handling fundamentals:

- Net-SNMP maintains process-global C state protected by internal mutexes.
  To poll a multi-router WAN fleet without global lock contention, use
  ``concurrent.futures.ProcessPoolExecutor`` with one ``Session`` per worker.
- Under RFC 3414, invalid SNMPv3 credentials are silently discarded by the
  agent and surface as ``ez_exc.TimeoutError``. Default timeout is ``1`` s
  with ``3`` retries (~4 s total wait budget).

Fleet IP SLA Collector Example
==============================

The script below uses ``ezsnmp``'s modern ``Result`` attributes (``.oid``,
``.value``, ``.index``, ``.type``), checks SNMPv2c/v3 sentinels
(``NOSUCHOBJECT``, ``NOSUCHINSTANCE``, ``ENDOFMIBVIEW``), keeps missing
metrics as ``None`` (never coercing missing counters to ``0``), and paces
cycles with ``time.monotonic()``.

.. code-block:: python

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

📥 `Download this script: poll_router.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-ip-sla-synthetic-latency-telemetry/poll_router.py>`_

Note that independent ``bulk_walk()`` calls across six columns are **not**
atomic: if a probe refreshes between reading ``rtt_map`` and ``sense_map``,
one column can reflect the previous run. Comparing ``op_time_ticks`` across
polling cycles lets your downstream pipeline detect stale or repeated probe
intervals and avoid double-counting a single synthetic run.

Operational Guardrails
======================

- **Avoid sub-60 s polling on busy edge routers:** IP SLA tables live on the
  control plane; poll at 60–120 s intervals to match the probe schedule and
  prevent SNMP CPU spikes.
- **Keep SNMPv3 discovery fast:** Supply ``security_engine_id`` per router
  when possible so workers skip EngineID discovery round-trips.
- **Never treat missing loss counters as zero:** Non-jitter probes (like
  ICMP echo) omit ``rttMonLatestJitterOperTable`` columns. Returning ``None``
  prevents graphing fake ``0%`` loss on probes that do not measure jitter.

Further Reading
===============

- `ezsnmp repository on GitHub`_
- `CISCO-RTTMON-MIB reference on OIDRef`_
- `More technical articles <https://carlkidcrypto.github.io/blog/>`_

.. _ezsnmp repository on GitHub:
   https://github.com/carlkidcrypto/ezsnmp
.. _CISCO-RTTMON-MIB reference on OIDRef:
   https://oidref.com/1.3.6.1.4.1.9.9.42

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
