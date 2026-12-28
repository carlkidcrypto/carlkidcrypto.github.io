.. meta::
   :description: Design resilient dual-path PurpleAir telemetry collectors with purpleair_api by failing over between Cloud Read API polling and local LAN /json endpoints, normalizing schemas, and using monotonic cooldown timers.
   :keywords: purpleair_api, PurpleAir, Python, local LAN polling, cloud failover, circuit breaker, air quality, IoT, telemetry
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: purpleair_api: Local LAN Polling vs. Cloud API Failover
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-api-local-lan-cloud-failover.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :property=og:description: Design resilient dual-path PurpleAir polling with Cloud Read API and local LAN /json failover using purpleair_api.
   :name=twitter:card: summary
   :name=twitter:title: purpleair_api: Local LAN Polling vs. Cloud API Failover
   :name=twitter:description: Resilient dual-path PurpleAir polling with schema normalization and monotonic circuit-breaker failover.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=======================================================
purpleair_api: Local LAN Polling vs. Cloud API Failover
=======================================================

.. note::

   * **Published:** December 25, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair_api` • `Python` • `IoT` • `Air Quality` • `Telemetry` • `Failover` • `Networking`

When a home ISP link drops or an upstream API returns transient ``5xx``
errors, a cloud-only air quality collector goes blind. Because PurpleAir
cloud history cannot recover sensor-side ISP outages—sensors do not
backfill offline SD-card records to the cloud once connectivity
returns—local LAN polling provides the only reliable way to capture
uninterrupted readings during a WAN outage.

At the same time, polling a sensor's local HTTP ``/json`` endpoint
exclusively misses cloud-only conveniences like multi-sensor bounding
boxes and group membership queries. In this guide, we'll build a
dual-path collector using `purpleair_api
<https://github.com/carlkidcrypto/purpleair_api>`_ that prefers the
cloud read API, fails over cleanly to the local LAN endpoint during WAN
outages, normalizes both payload schemas into a single dataclass, and
surfaces real failures instead of swallowing them.

Why Dual-Path Polling Matters
=============================

Each transport mode in ``purpleair_api`` solves a different operational
constraint:

* **Cloud Read API (``PurpleAirReadAPI``)**: Ideal for multi-sensor
  fleets, remote sites, and group queries via
  ``request_members_data(group_id=..., fields=...)`` or bounding-box
  calls via ``request_multiple_sensors_data(...)``. Costs API points and
  depends on WAN connectivity.
* **Local LAN Endpoint (``PurpleAirLocalAPI``)**: Queries one or more
  sensors' built-in HTTP ``/json`` endpoints directly over your LAN via
  ``PurpleAirLocalAPI(ipv4_address_list=[...])`` and
  ``request_local_sensor_data()``. Zero API point cost and immune to ISP
  outages, but only reachable on the same local network (or VPN) and
  returns a dictionary keyed by each sensor's IPv4 address.

Notice an important boundary when planning recovery: if your *logger*
or *database* goes offline while the sensor keeps internet access, you
can backfill later from the cloud history endpoint (passing
``average=0`` explicitly for raw history, since ``None`` falls back to
the 10-minute default). If the *sensor's WAN connection* drops, the
cloud never receives those samples—local LAN polling is the only source.

Reconciling Local and Cloud Payload Schemas
===========================================

One of the first surprises when combining both clients is that the
local ``/json`` payload and the cloud v1 API do not share identical key
names or nesting.

.. list-table:: Key Field Mapping (Cloud v1 vs. Local ``/json``)
   :header-rows: 1
   :widths: 24 24 24 28

   * - Normalized Field
     - Cloud API Key
     - Local ``/json`` Key
     - Notes
   * - ``sensor_id``
     - ``sensor_index``
     - ``SensorId``
     - Local uses ``SensorId`` (not ``mac``)
   * - ``pm2_5_atm``
     - ``pm2.5_atm``
     - ``pm2_5_atm``
     - Dot vs. underscore in key name
   * - ``temperature_f``
     - ``temperature``
     - ``current_temp_f``
     - Both report Fahrenheit by default
   * - ``humidity_pct``
     - ``humidity``
     - ``current_humidity``
     - Relative humidity percentage
   * - ``pressure_hpa``
     - ``pressure``
     - ``pressure``
     - Station pressure in hPa

Never assume a local sensor payload contains a ``mac`` key. Use
``SensorId`` for local identification and store the cloud
``sensor_index`` alongside it in your normalized record so downstream
pipelines can correlate both sources unambiguously.

Note that PurpleAir's ``PurpleAirAPI`` facade also accepts optional
``your_api_read_key``, ``your_api_write_key``, and ``your_ipv4_address``
(a list of IPv4 strings) arguments. For explicit failover control,
instantiating ``PurpleAirReadAPI`` and ``PurpleAirLocalAPI`` behind a
small wrapper keeps transport errors and timeouts easy to reason about.

Step 1: Define a Normalized Reading Model
=========================================

Start with a strict dataclass that captures the source path
(``"cloud"`` or ``"local"``), an explicit status (``"ok"`` or
``"error"``), and the normalized environmental fields.

.. code-block:: python

   from __future__ import annotations

   from dataclasses import dataclass
   from typing import Any


   @dataclass(frozen=True)
   class NormalizedReading:
       sensor_id: str
       source: str
       status: str
       pm2_5_atm: float | None = None
       temperature_f: float | None = None
       humidity_pct: float | None = None
       pressure_hpa: float | None = None
       error: str | None = None


   def normalize_cloud(
       payload: dict[str, Any],
       sensor_index: int,
   ) -> NormalizedReading:
       sensor = payload.get("sensor", payload)
       return NormalizedReading(
           sensor_id=str(sensor.get("sensor_index", sensor_index)),
           source="cloud",
           status="ok",
           pm2_5_atm=sensor.get("pm2.5_atm"),
           temperature_f=sensor.get("temperature"),
           humidity_pct=sensor.get("humidity"),
           pressure_hpa=sensor.get("pressure"),
       )


   def normalize_local(payload: dict[str, Any]) -> NormalizedReading:
       sensor_id = payload.get("SensorId")
       if not sensor_id:
           raise ValueError("Local JSON payload missing 'SensorId'")
       return NormalizedReading(
           sensor_id=str(sensor_id),
           source="local",
           status="ok",
           pm2_5_atm=payload.get("pm2_5_atm"),
           temperature_f=payload.get("current_temp_f"),
           humidity_pct=payload.get("current_humidity"),
           pressure_hpa=payload.get("pressure"),
       )

📥 `Download this script: 01_normalize_local.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-local-lan-cloud-failover/01_normalize_local.py>`_

Step 2: Add a Monotonic Circuit Breaker
=======================================

When the WAN goes down, retrying the cloud endpoint on every poll cycle
wastes timeout budget and delays local readings. A simple cooldown
timer built on ``time.monotonic()`` (never ``time.time()``, which jumps
backward or forward on NTP adjustments) holds the collector on the
local LAN path until the cooldown expires, then probes the cloud again.

.. code-block:: python

   import time


   class MonotonicCooldown:
       def __init__(self, cooldown_seconds: float = 60.0) -> None:
           self.cooldown_seconds = cooldown_seconds
           self._retry_after: float = 0.0

       def trip(self) -> None:
           self._retry_after = time.monotonic() + self.cooldown_seconds

       def reset(self) -> None:
           self._retry_after = 0.0

       @property
       def is_open(self) -> bool:
           return time.monotonic() < self._retry_after

📥 `Download this script: 02_is_open.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-local-lan-cloud-failover/02_is_open.py>`_

Step 3: Implement Dual-Path Failover Polling
============================================

Error handling is where many telemetry scripts silently go wrong. If
both the cloud and local paths fail, never return an empty list or
print an "all clear" summary. Either propagate ``PurpleAirAPIError``
(or its ``PurpleAirDeviceOfflineError`` subclass raised by
``PurpleAirLocalAPI.request_local_sensor_data()``) or return an
explicit ``NormalizedReading(..., status="error", ...)`` so monitoring
and alerting immediately see the blind spot.

Note two exact ``purpleair_api`` signatures:

* ``PurpleAirReadAPI.request_sensor_data(sensor_index, read_key=None, fields=None)``
  expects ``fields`` as a **comma-separated string** (not a Python list).
* ``PurpleAirLocalAPI(ipv4_address_list=[local_ipv4])`` accepts a **list**
  of IPv4 strings, and ``request_local_sensor_data()`` returns a dict
  mapping each IPv4 address string to its sensor payload.

.. code-block:: python

   from __future__ import annotations

   import logging
   import time
   from dataclasses import dataclass
   from typing import Any

   from purpleair_api.PurpleAirAPIError import (
       PurpleAirAPIError,
       PurpleAirDeviceOfflineError,
   )
   from purpleair_api.PurpleAirLocalAPI import PurpleAirLocalAPI
   from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

   logger = logging.getLogger(__name__)

   CLOUD_FIELDS = "sensor_index,pm2.5_atm,temperature,humidity,pressure"


   @dataclass(frozen=True)
   class NormalizedReading:
       sensor_id: str
       source: str
       status: str
       pm2_5_atm: float | None = None
       temperature_f: float | None = None
       humidity_pct: float | None = None
       pressure_hpa: float | None = None
       error: str | None = None


   class MonotonicCooldown:
       def __init__(self, cooldown_seconds: float = 60.0) -> None:
           self.cooldown_seconds = cooldown_seconds
           self._retry_after: float = 0.0

       def trip(self) -> None:
           self._retry_after = time.monotonic() + self.cooldown_seconds

       def reset(self) -> None:
           self._retry_after = 0.0

       @property
       def is_open(self) -> bool:
           return time.monotonic() < self._retry_after


   def normalize_cloud(
       payload: dict[str, Any],
       sensor_index: int,
   ) -> NormalizedReading:
       sensor = payload.get("sensor", payload)
       return NormalizedReading(
           sensor_id=str(sensor.get("sensor_index", sensor_index)),
           source="cloud",
           status="ok",
           pm2_5_atm=sensor.get("pm2.5_atm"),
           temperature_f=sensor.get("temperature"),
           humidity_pct=sensor.get("humidity"),
           pressure_hpa=sensor.get("pressure"),
       )


   def normalize_local(payload: dict[str, Any]) -> NormalizedReading:
       sensor_id = payload.get("SensorId")
       if not sensor_id:
           raise ValueError("Local JSON payload missing 'SensorId'")
       return NormalizedReading(
           sensor_id=str(sensor_id),
           source="local",
           status="ok",
           pm2_5_atm=payload.get("pm2_5_atm"),
           temperature_f=payload.get("current_temp_f"),
           humidity_pct=payload.get("current_humidity"),
           pressure_hpa=payload.get("pressure"),
       )


   class DualPathPurpleAirPoller:
       def __init__(
           self,
           sensor_index: int,
           api_read_key: str,
           local_ipv4: str,
           cooldown_seconds: float = 60.0,
           cloud_client: Any | None = None,
           local_client: Any | None = None,
           clock_breaker: MonotonicCooldown | None = None,
       ) -> None:
           self.sensor_index = sensor_index
           self.local_ipv4 = local_ipv4
           self.cloud = cloud_client or PurpleAirReadAPI(
               api_read_key=api_read_key
           )
           self.local = local_client or PurpleAirLocalAPI(
               ipv4_address_list=[local_ipv4]
           )
           self.breaker = clock_breaker or MonotonicCooldown(
               cooldown_seconds=cooldown_seconds
           )

       def _poll_cloud(self) -> NormalizedReading:
           payload = self.cloud.request_sensor_data(
               sensor_index=self.sensor_index,
               fields=CLOUD_FIELDS,
           )
           return normalize_cloud(payload, self.sensor_index)

       def _poll_local(self) -> NormalizedReading:
           payload_by_ip = self.local.request_local_sensor_data()
           payload = payload_by_ip[self.local_ipv4]
           return normalize_local(payload)

       def poll_once(self) -> NormalizedReading:
           errors: list[str] = []

           if not self.breaker.is_open:
               try:
                   reading = self._poll_cloud()
                   self.breaker.reset()
                   return reading
               except (PurpleAirAPIError, OSError, TimeoutError) as exc:
                   msg = f"cloud error: {exc}"
                   logger.warning("%s; failing over to LAN", msg)
                   errors.append(msg)
                   self.breaker.trip()

           try:
               return self._poll_local()
           except (
               PurpleAirDeviceOfflineError,
               PurpleAirAPIError,
               KeyError,
               OSError,
               TimeoutError,
               ValueError,
           ) as exc:
               msg = f"local error: {exc}"
               logger.error("%s", msg)
               errors.append(msg)

           return NormalizedReading(
               sensor_id=str(self.sensor_index),
               source="none",
               status="error",
               error="; ".join(errors),
           )

📥 `Download this script: 03_poll_once.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-local-lan-cloud-failover/03_poll_once.py>`_

Step 4: Runnable Failover Simulation
====================================

You can verify failover, schema normalization, cooldown behavior, and
dual-failure reporting locally without live credentials or a sensor on
your desk by injecting stub clients that match the exact cloud and local
signatures:

.. code-block:: python

   from __future__ import annotations

   import time
   from dataclasses import dataclass
   from typing import Any


   class SimulatedAPIError(Exception):
       pass


   @dataclass(frozen=True)
   class NormalizedReading:
       sensor_id: str
       source: str
       status: str
       pm2_5_atm: float | None = None
       temperature_f: float | None = None
       humidity_pct: float | None = None
       pressure_hpa: float | None = None
       error: str | None = None


   class MonotonicCooldown:
       def __init__(self, cooldown_seconds: float = 60.0) -> None:
           self.cooldown_seconds = cooldown_seconds
           self._retry_after: float = 0.0

       def trip(self) -> None:
           self._retry_after = time.monotonic() + self.cooldown_seconds

       def reset(self) -> None:
           self._retry_after = 0.0

       @property
       def is_open(self) -> bool:
           return time.monotonic() < self._retry_after


   class StubCloudClient:
       def __init__(self, fail: bool) -> None:
           self.fail = fail

       def request_sensor_data(
           self,
           sensor_index: int,
           fields: str,
       ) -> dict[str, Any]:
           if self.fail:
               raise SimulatedAPIError("Simulated WAN timeout")
           return {
               "sensor": {
                   "sensor_index": sensor_index,
                   "pm2.5_atm": 8.4,
                   "temperature": 41.0,
                   "humidity": 68.0,
                   "pressure": 925.3,
               }
           }


   class StubLocalClient:
       def __init__(self, ipv4: str, fail: bool) -> None:
           self.ipv4 = ipv4
           self.fail = fail

       def request_local_sensor_data(self) -> dict[str, dict[str, Any]]:
           if self.fail:
               raise OSError(f"Device at {self.ipv4} is offline or unreachable")
           return {
               self.ipv4: {
                   "SensorId": "aa:bb:cc:dd:ee:ff",
                   "pm2_5_atm": 8.2,
                   "current_temp_f": 41.0,
                   "current_humidity": 69.0,
                   "pressure": 925.1,
               }
           }


   def poll_once(
       sensor_index: int,
       local_ipv4: str,
       cloud: StubCloudClient,
       local: StubLocalClient,
       breaker: MonotonicCooldown,
   ) -> NormalizedReading:
       errors: list[str] = []
       if not breaker.is_open:
           try:
               sensor = cloud.request_sensor_data(
                   sensor_index=sensor_index,
                   fields="sensor_index,pm2.5_atm,temperature,humidity,pressure",
               )["sensor"]
               breaker.reset()
               return NormalizedReading(
                   sensor_id=str(sensor["sensor_index"]),
                   source="cloud",
                   status="ok",
                   pm2_5_atm=sensor.get("pm2.5_atm"),
                   temperature_f=sensor.get("temperature"),
                   humidity_pct=sensor.get("humidity"),
                   pressure_hpa=sensor.get("pressure"),
               )
           except (SimulatedAPIError, OSError, TimeoutError) as exc:
               errors.append(f"cloud error: {exc}")
               breaker.trip()

       try:
           payload = local.request_local_sensor_data()[local_ipv4]
           return NormalizedReading(
               sensor_id=str(payload["SensorId"]),
               source="local",
               status="ok",
               pm2_5_atm=payload.get("pm2_5_atm"),
               temperature_f=payload.get("current_temp_f"),
               humidity_pct=payload.get("current_humidity"),
               pressure_hpa=payload.get("pressure"),
           )
       except (KeyError, OSError, TimeoutError, ValueError) as exc:
           errors.append(f"local error: {exc}")

       return NormalizedReading(
           sensor_id=str(sensor_index),
           source="none",
           status="error",
           error="; ".join(errors),
       )


   if __name__ == "__main__":
       ip = "192.168.1.50"
       breaker = MonotonicCooldown(cooldown_seconds=60.0)

       # 1. Normal cloud poll
       print(
           "Cloud OK:",
           poll_once(12345, ip, StubCloudClient(False), StubLocalClient(ip, False), breaker),
       )

       # 2. WAN outage triggers LAN failover
       print(
           "LAN Failover:",
           poll_once(12345, ip, StubCloudClient(True), StubLocalClient(ip, False), breaker),
       )
       print("Breaker open:", breaker.is_open)

       # 3. Both paths down reports explicit error status
       print(
           "Both Down:",
           poll_once(12345, ip, StubCloudClient(True), StubLocalClient(ip, True), breaker),
       )

📥 `Download this script: 04_poll_once.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-local-lan-cloud-failover/04_poll_once.py>`_

Running this script produces:

.. code-block:: text

   Cloud OK: NormalizedReading(sensor_id='12345', source='cloud',
     status='ok', pm2_5_atm=8.4, temperature_f=41.0,
     humidity_pct=68.0, pressure_hpa=925.3, error=None)
   LAN Failover: NormalizedReading(sensor_id='aa:bb:cc:dd:ee:ff',
     source='local', status='ok', pm2_5_atm=8.2,
     temperature_f=41.0, humidity_pct=69.0, pressure_hpa=925.1,
     error=None)
   Breaker open: True
   Both Down: NormalizedReading(sensor_id='12345', source='none',
     status='error', pm2_5_atm=None, temperature_f=None,
     humidity_pct=None, pressure_hpa=None,
     error='local error: Device at 192.168.1.50 is offline or unreachable')

Notice how on poll #3 the breaker was already open, so the cloud call
was skipped immediately and only the local error was recorded—keeping
your collector responsive while never disguising a total outage as a
healthy empty result.

Operational Checklist
=====================

When deploying dual-path polling in production:

1. **Assign static DHCP leases**:

   * Bind each sensor's LAN IPv4 address on your router so local
     failover targets do not drift after a reboot.
   * Monitor local reachability using ``SensorId`` rather than IP alone.

2. **Watch API point budgets vs. latency**:

   * Poll local ``/json`` for high-frequency indoor dashboards (no API
     point cost) and reserve cloud polling for remote sensors or group
     queries via ``request_members_data(group_id=..., fields=...)``.

3. **Record source provenance in storage**:

   * Tag each row with ``source`` (``"cloud"`` or ``"local"``) so you
     can audit WAN outage windows and compare ``pm2.5_atm`` readings
     after connectivity returns.

4. **Preserve strict error visibility**:

   * Never convert ``PurpleAirAPIError`` or ``PurpleAirDeviceOfflineError``
     into an empty list ``[]``.
   * Alert on consecutive ``status="error"`` records so hardware or
     power loss is caught promptly.

Further Reading
===============

* `purpleair_api repository <https://github.com/carlkidcrypto/purpleair_api>`_
* `More technical posts on carlkidcrypto.github.io <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does review this, but we are only human.
