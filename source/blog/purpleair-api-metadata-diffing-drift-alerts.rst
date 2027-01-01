.. meta::
   :description: Detect firmware, hardware, location, and channel_flags drift across private PurpleAir sensor fleets using PurpleAirReadAPI.request_members_data(), deterministic JSON snapshots, and explicit PurpleAirAPIError handling.
   :keywords: purpleair_api, Python, Air Quality, Telemetry, QA/QC, Fleet Monitoring, Metadata Drift, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
   :property=og:description: Detect firmware, hardware, location, and channel_flags drift across private PurpleAir sensor fleets using PurpleAirReadAPI.request_members_data(), deterministic JSON snapshots, and explicit PurpleAirAPIError handling.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-api-metadata-diffing-drift-alerts.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
   :name=twitter:description: Detect firmware, hardware, location, and channel_flags drift across private PurpleAir sensor fleets using PurpleAirReadAPI.request_members_data(), deterministic JSON snapshots, and explicit PurpleAirAPIError handling.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

================================================================
purpleair_api: Sensor Metadata Diffing & Drift Alerts for Fleets
================================================================

.. note::

   * **Published:** December 31, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair_api` • `Python` • `Air Quality` • `Telemetry` • `QA/QC` • `Fleet Monitoring` • `Metadata Drift`

Most air quality monitoring scripts watch PM2.5 spikes and ignore sensor
metadata until a chart suddenly shifts. In a private fleet, silent
metadata changes happen more often than you'd expect: an over-the-air
firmware update changes reporting behavior, a relocated sensor keeps
its old name with new GPS coordinates, or ``channel_flags`` flips from
``0`` (healthy) to nonzero when one laser counter degrades.

In this guide, we'll build a lightweight metadata snapshot and drift
detector using `purpleair_api
<https://github.com/carlkidcrypto/purpleair_api>`_ that queries a
private group in one call via
``PurpleAirReadAPI.request_members_data()``, normalizes the tabular
response into stable records, computes structured diffs, and never
disguises an API failure as "no drift detected."

Why Monitor Metadata Drift Separately from PM2.5?
-------------------------------------------------

PM2.5 anomalies tell you something changed in the air *or* in the
instrument. Metadata diffs isolate instrument changes cleanly:

* **Firmware and hardware revisions**: Correlate sudden shifts in
  baseline readings or uptime resets with ``firmware_version`` and
  ``hardware`` updates.
* **Spatial drift**: Catch sensors moved indoors, mounted at a new site,
  or reassigned with shifted ``latitude``, ``longitude``, or
  ``altitude``.
* **Channel health transitions**: Track ``channel_flags`` transitions
  (for example, ``0 -> 1`` or ``0 -> 3``) before bad readings pollute
  downstream calibration or dashboards.

Step 1: Query Group Metadata with Comma-Separated Fields
--------------------------------------------------------

``PurpleAirReadAPI.request_members_data()`` accepts a ``group_id`` and
a **comma-separated string** for ``fields``. Asking for only metadata
fields keeps API point cost minimal while fetching the entire private
fleet in one request.

.. code-block:: python

   from __future__ import annotations

   from dataclasses import asdict, dataclass
   from typing import Any

   from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
   from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

   METADATA_FIELDS = ",".join(
       [
           "sensor_index",
           "name",
           "hardware",
           "firmware_version",
           "latitude",
           "longitude",
           "altitude",
           "channel_flags",
       ]
   )


   @dataclass(frozen=True)
   class SensorMetadata:
       sensor_index: int
       name: str | None
       hardware: str | None
       firmware_version: str | None
       latitude: float | None
       longitude: float | None
       altitude: int | None
       channel_flags: int | None


   def fetch_group_metadata(
       client: PurpleAirReadAPI,
       group_id: int,
   ) -> dict[int, SensorMetadata]:
       # Propagate PurpleAirAPIError directly rather than returning {}
       # and masking an outage as "zero drift".
       payload = client.request_members_data(
           group_id=group_id,
           fields=METADATA_FIELDS,
           max_age=0,
       )
       field_names: list[str] = payload["fields"]
       rows: list[list[Any]] = payload["data"]

       records: dict[int, SensorMetadata] = {}
       for row in rows:
           mapped = dict(zip(field_names, row))
           idx = int(mapped["sensor_index"])
           records[idx] = SensorMetadata(
               sensor_index=idx,
               name=mapped.get("name"),
               hardware=mapped.get("hardware"),
               firmware_version=mapped.get("firmware_version"),
               latitude=mapped.get("latitude"),
               longitude=mapped.get("longitude"),
               altitude=mapped.get("altitude"),
               channel_flags=mapped.get("channel_flags"),
           )
       return records

📥 `Download this script: 01_fetch_group_metadata.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-metadata-diffing-drift-alerts/01_fetch_group_metadata.py>`_

Notice the strict error boundary: if ``request_members_data()`` raises
``PurpleAirAPIError``, ``fetch_group_metadata()`` lets it propagate so
the caller never compares a baseline against an empty dict and reports
every sensor as removed (or silently prints "all clear").

Step 2: Compute Structured Drift Events
---------------------------------------

Comparing two snapshots should handle three distinct cases: newly
enrolled sensors, missing sensors, and field-level drift. Rounding
floating-point coordinates to 5 decimal places (~1.1 meters) prevents
noisy false alerts from minor representation jitter.

.. code-block:: python

   @dataclass(frozen=True)
   class DriftEvent:
       sensor_index: int
       kind: str
       field: str | None = None
       old_value: Any = None
       new_value: Any = None


   def _comparable(field: str, value: Any) -> Any:
       if field in ("latitude", "longitude") and value is not None:
           return round(float(value), 5)
       return value


   def diff_metadata_snapshots(
       baseline: dict[int, SensorMetadata],
       current: dict[int, SensorMetadata],
   ) -> list[DriftEvent]:
       events: list[DriftEvent] = []
       tracked_fields = (
           "name",
           "hardware",
           "firmware_version",
           "latitude",
           "longitude",
           "altitude",
           "channel_flags",
       )

       for idx in sorted(current.keys() - baseline.keys()):
           events.append(DriftEvent(sensor_index=idx, kind="added"))

       for idx in sorted(baseline.keys() - current.keys()):
           events.append(DriftEvent(sensor_index=idx, kind="removed"))

       for idx in sorted(baseline.keys() & current.keys()):
           old = asdict(baseline[idx])
           new = asdict(current[idx])
           for field in tracked_fields:
               ov = _comparable(field, old[field])
               nv = _comparable(field, new[field])
               if ov != nv:
                   events.append(
                       DriftEvent(
                           sensor_index=idx,
                           kind="changed",
                           field=field,
                           old_value=ov,
                           new_value=nv,
                       )
                   )
       return events

📥 `Download this script: 02_diff_metadata_snapshots.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-metadata-diffing-drift-alerts/02_diff_metadata_snapshots.py>`_

Step 3: Save Atomic Baselines & Pacing Guard
--------------------------------------------

Store the baseline snapshot as sorted JSON and replace it atomically
with ``os.replace()`` so a crash mid-write never leaves a truncated
baseline. When auditing multiple private groups, pace requests with
``time.monotonic()`` (never ``time.time()``, which jumps on NTP
adjustments).

.. code-block:: python

   import json
   import os
   import time
   from pathlib import Path


   def save_snapshot_atomic(
       path: Path,
       snapshot: dict[int, SensorMetadata],
   ) -> None:
       serializable = {
           str(idx): asdict(meta)
           for idx, meta in sorted(snapshot.items())
       }
       tmp_path = path.with_suffix(path.suffix + ".tmp")
       tmp_path.write_text(
           json.dumps(serializable, indent=2, sort_keys=True) + "\n",
           encoding="utf-8",
       )
       os.replace(tmp_path, path)


   def pace_between_groups(
       last_call_mono: float,
       min_interval_s: float = 1.5,
   ) -> float:
       elapsed = time.monotonic() - last_call_mono
       if elapsed < min_interval_s:
           time.sleep(min_interval_s - elapsed)
       return time.monotonic()

📥 `Download this script: 03_pace_between_groups.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-metadata-diffing-drift-alerts/03_pace_between_groups.py>`_

Step 4: Runnable End-to-End Smoke Test
--------------------------------------

You can verify metadata parsing, drift detection, and explicit error
handling locally without an API key:

.. code-block:: python

   class StubReadClient:
       def __init__(self, payload: dict[str, Any]) -> None:
           self.payload = payload

       def request_members_data(
           self,
           group_id: int,
           fields: str,
           max_age: int = 0,
       ) -> dict[str, Any]:
           return self.payload


   if __name__ == "__main__":
       fields = METADATA_FIELDS.split(",")
       baseline_payload = {
           "fields": fields,
           "data": [
               [1001, "Yard", "2.0+OPENLOG", "7.02", 46.7324, -117.0, 785, 0],
               [1002, "Garage", "2.0+OPENLOG", "7.02", 46.7324, -117.0, 785, 0],
           ],
       }
       current_payload = {
           "fields": fields,
           "data": [
               [1001, "Yard", "2.0+OPENLOG", "7.04", 46.7324, -117.0, 785, 1],
               [1003, "Porch", "2.0+OPENLOG", "7.04", 46.7325, -117.0, 786, 0],
           ],
       }

       base = fetch_group_metadata(StubReadClient(baseline_payload), 42)
       curr = fetch_group_metadata(StubReadClient(current_payload), 42)
       for evt in diff_metadata_snapshots(base, curr):
           print(evt)

       class FailingReadClient:
           def request_members_data(
               self,
               group_id: int,
               fields: str,
               max_age: int = 0,
           ) -> dict[str, Any]:
               raise RuntimeError("simulated PurpleAirAPIError")

       try:
           fetch_group_metadata(FailingReadClient(), 42)
           raise AssertionError("Expected error propagation from fetch_group_metadata")
       except RuntimeError as exc:
           print("Propagated API error:", exc)

📥 `Download this script: 04_request_members_data.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-metadata-diffing-drift-alerts/04_request_members_data.py>`_

Running that script prints:

.. code-block:: text

   DriftEvent(sensor_index=1003, kind='added', field=None, ...)
   DriftEvent(sensor_index=1002, kind='removed', field=None, ...)
   DriftEvent(sensor_index=1001, kind='changed',
     field='firmware_version', old_value='7.02', new_value='7.04')
   DriftEvent(sensor_index=1001, kind='changed',
     field='channel_flags', old_value=0, new_value=1)

Notice how cleanly every category surfaces: enrollment (``1003``),
missing member (``1002``), firmware upgrade (``7.02 -> 7.04``), and
degraded laser channel (``0 -> 1``).

Fleet Monitoring Checklist
--------------------------

1. **Schedule metadata diffs separately from telemetry**:

   - Run a daily or hourly metadata diff rather than polling static
     fields on every 2-minute PM2.5 cycle.

2. **Treat ``PurpleAirAPIError`` as a hard audit failure**:

   - Never overwrite your baseline JSON snapshot when a group request
     fails—preserve the last known good baseline and emit an error
     status to your alerting channel.

3. **Pair ``channel_flags`` alerts with dual-channel QA/QC**:

   - When ``channel_flags`` flips nonzero, inspect ``pm2.5_cf_1_a`` and ``pm2.5_cf_1_b`` A/B
     channel agreement before excluding the sensor from fleet averages.

Further Reading
---------------

- `purpleair_api repository
  <https://github.com/carlkidcrypto/purpleair_api>`_
- `More technical posts on carlkidcrypto.github.io
  <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human
   does review this, but we are only human.
