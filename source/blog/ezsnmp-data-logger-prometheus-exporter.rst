.. meta::
   :description: Expose fleet SNMP telemetry from ezsnmp_data_logger to Prometheus using scrape-safe metric caches, if_index labels, and bounded cardinality.
   :keywords: ezsnmp_data_logger, ezsnmp, Prometheus, SNMP exporter, ProcessPoolExecutor, CounterMetricFamily, GaugeMetricFamily, time.monotonic
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Exposing Fleet SNMP Telemetry with a Prometheus Exporter
   :property=og:description: Expose fleet SNMP telemetry from ezsnmp_data_logger to Prometheus using scrape-safe metric caches, if_index labels, and bounded cardinality.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-prometheus-exporter.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Exposing Fleet SNMP Telemetry with a Prometheus Exporter
   :name=twitter:description: Expose fleet SNMP telemetry from ezsnmp_data_logger to Prometheus using scrape-safe metric caches, if_index labels, and bounded cardinality.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Exposing Fleet SNMP Telemetry with a Prometheus Exporter
============================================================

.. note::

   * **Published:** December 18, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** ``ezsnmp_data_logger`` • ``ezsnmp`` • ``Prometheus`` • ``Observability``

Why Decouple SNMP Polling from Prometheus Scrapes?
==================================================

When Prometheus scrapes a naive SNMP exporter, the HTTP handler opens a live
SNMP session against the target switch and waits for ``bulk_walk()`` to finish.
For a single fast device that works well enough—until a switch stalls,
timeouts accumulate (~4 seconds per unreachable host under ``ezsnmp``'s
default ``timeout=1`` and ``retries=3``), and Prometheus aborts the entire
scrape.

In `ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_,
which ships a built-in Prometheus HTTP ``/metrics`` sink alongside its
multi-sink persistence pipeline, separating the background collector from the
HTTP ``/metrics`` endpoint gives you deterministic, sub-millisecond scrapes.
Below, we walk through the underlying scrape-safe Python exporter pattern using
``ezsnmp`` and ``prometheus_client``:

* **Process-isolated polling**: Background workers poll devices using
  ``ProcessPoolExecutor`` (one
  `ezsnmp <https://github.com/carlkidcrypto/ezsnmp>`_
  ``Session`` per worker process) to avoid contention on Net-SNMP's
  process-global C state.
* **Atomic in-memory snapshot**: Each completed cycle replaces a single
  immutable snapshot reference behind a lightweight lock so Prometheus always
  reads a consistent view.
* **Zero duplicate-series errors**: Including ``if_index`` in interface metric
  labels prevents scrape rejections when switches expose duplicate ``ifDescr``
  strings across virtual or stacked ports.

Designing a Scrape-Safe Metric Cache
====================================

A scrape-safe cache stores immutable device snapshots stamped with
``time.monotonic()`` (never ``time.time()``, which can jump during NTP step
adjustments). When a scrape arrives, the custom Prometheus ``Collector`` reads
the latest snapshot reference in microseconds without touching UDP sockets.

The following illustrative Python module defines the data structures and a
thread-safe ``TelemetryCache``:

.. code-block:: python

   from dataclasses import dataclass
   import threading
   import time


   @dataclass(frozen=True)
   class InterfaceSample:
       if_index: int
       if_name: str
       if_oper_status: int | None
       hc_in_octets: int | None
       hc_out_octets: int | None


   @dataclass(frozen=True)
   class DeviceSnapshot:
       device: str
       collected_mono: float
       ok: bool
       interfaces: tuple[InterfaceSample, ...]
       error: str | None = None


   class TelemetryCache:
       def __init__(self, stale_after_s: float = 120.0) -> None:
           self._lock = threading.Lock()
           self._snapshots: dict[str, DeviceSnapshot] = {}
           self.stale_after_s = stale_after_s

       def put(self, snapshot: DeviceSnapshot) -> None:
           with self._lock:
               self._snapshots[snapshot.device] = snapshot

       def read_all(self) -> list[DeviceSnapshot]:
           with self._lock:
               return list(self._snapshots.values())

📥 `Download this script: 01_read_all.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-prometheus-exporter/01_read_all.py>`_

Notice that ``hc_in_octets``, ``hc_out_octets``, and ``if_oper_status`` are
typed as ``int | None``. When an SNMP agent returns a sentinel such as
``NOSUCHOBJECT``, ``NOSUCHINSTANCE``, or ``ENDOFMIBVIEW`` in ``res.type``, we
keep the value as ``None`` and omit that sample from the exported metric
family—never coercing a missing counter to ``0``, which would trigger false
counter-reset spikes in Prometheus ``rate()`` queries.

Avoiding High-Cardinality OID Label Explosions
==============================================

One of the fastest ways to overload a Prometheus TSDB is turning raw SNMP
data into unbounded metric labels. Avoid these three patterns:

1. **Never put raw OID strings in labels**:

   Exposing ``oid="1.3.6.1.2.1.31.1.1.1.6.10101"`` creates a separate metric
   series per OID and mixes semantic types inside one metric family. Use
   dedicated metric names (for example, ``ezsnmp_if_hc_in_octets_total``)
   instead.

2. **Always include ``if_index`` alongside ``if_name``**:

   ``ifDescr`` and ``ifName`` are not guaranteed unique across every vendor or
   virtual interface stack. Including ``if_index`` in the label set guarantees
   unique series keys so Prometheus never rejects a scrape for duplicate
   samples.

3. **Keep error text out of labels**:

   Never attach raw exception strings or timestamps as labels. Export a binary
   ``ezsnmp_device_up`` gauge (``1`` or ``0``) and a freshness gauge
   ``ezsnmp_snapshot_age_seconds`` so alerts can fire on stale or failing
   targets without blowing up cardinality.

Implementing the Custom Prometheus Collector
============================================

With ``prometheus_client.core``, a custom ``Collector`` builds
``CounterMetricFamily`` and ``GaugeMetricFamily`` objects on demand from the
cached snapshots:

.. code-block:: python

   from prometheus_client.core import (
       CounterMetricFamily,
       GaugeMetricFamily,
   )


   class FleetSnmpCollector:
       def __init__(self, cache: TelemetryCache) -> None:
           self._cache = cache

       def collect(self):
           now_mono = time.monotonic()

           device_up = GaugeMetricFamily(
               "ezsnmp_device_up",
               "1 if the most recent SNMP poll succeeded, else 0",
               labels=["device"],
           )
           snapshot_age = GaugeMetricFamily(
               "ezsnmp_snapshot_age_seconds",
               "Age of the cached SNMP snapshot in seconds",
               labels=["device"],
           )
           if_oper = GaugeMetricFamily(
               "ezsnmp_if_oper_status",
               "IF-MIB ifOperStatus numeric value",
               labels=["device", "if_index", "if_name"],
           )
           in_octets = CounterMetricFamily(
               "ezsnmp_if_hc_in_octets",
               "IF-MIB ifHCInOctets 64-bit inbound counter",
               labels=["device", "if_index", "if_name"],
           )
           out_octets = CounterMetricFamily(
               "ezsnmp_if_hc_out_octets",
               "IF-MIB ifHCOutOctets 64-bit outbound counter",
               labels=["device", "if_index", "if_name"],
           )

           for snap in self._cache.read_all():
               age_s = max(0.0, now_mono - snap.collected_mono)
               is_fresh = age_s <= self._cache.stale_after_s
               up_val = 1 if (snap.ok and is_fresh) else 0
               device_up.add_metric([snap.device], up_val)
               snapshot_age.add_metric([snap.device], age_s)

               if not (snap.ok and is_fresh):
                   continue

               for iface in snap.interfaces:
                   labels = [
                       snap.device,
                       str(iface.if_index),
                       iface.if_name,
                   ]
                   if iface.if_oper_status is not None:
                       if_oper.add_metric(labels, iface.if_oper_status)
                   if iface.hc_in_octets is not None:
                       in_octets.add_metric(labels, iface.hc_in_octets)
                   if iface.hc_out_octets is not None:
                       out_octets.add_metric(labels, iface.hc_out_octets)

           yield device_up
           yield snapshot_age
           yield if_oper
           yield in_octets
           yield out_octets

📥 `Download this script: 02_collect.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-prometheus-exporter/02_collect.py>`_

Notice how ``prometheus_client`` automatically appends ``_total`` to
``CounterMetricFamily`` metrics (so ``ezsnmp_if_hc_in_octets`` is emitted as
``ezsnmp_if_hc_in_octets_total`` in the Prometheus exposition format).

Polling Workers with ``ProcessPoolExecutor``
============================================

To keep the cache warm without hitting Net-SNMP's global C lock contention,
each worker process creates its own ``Session`` with
``print_enums_numerically=True`` and ``set_max_repeaters_to_num=25`` (and an
optional ``security_engine_id`` to bypass SNMPv3 EngineID discovery
round-trips). Note that independent ``bulk_walk()`` calls across multiple
table columns execute sequentially rather than atomically, so we join rows by
``ifIndex`` and omit missing optional columns safely:

.. code-block:: python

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

📥 `Download this script: 03_run_exporter.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-prometheus-exporter/03_run_exporter.py>`_

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/ezsnmp_data_logger on GitHub
  <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_
* **Underlying SNMP Library**:
  `carlkidcrypto/ezsnmp on GitHub <https://github.com/carlkidcrypto/ezsnmp>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
