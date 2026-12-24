.. meta::
   :description: Add or retire PurpleAir sensors at runtime in purpleair-matterbridge while keeping Matter fabric NOCs and endpoint IDs intact.
   :keywords: purpleair-matterbridge, Matterbridge, Matter 1.5.1, 0x002C, dynamic discovery, TypeScript, NOC, smart home, Docker
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Dynamic Sensor Discovery Without Re-Commissioning in purpleair-matterbridge
   :property=og:description: Add or retire PurpleAir sensors at runtime in purpleair-matterbridge while keeping Matter fabric NOCs and endpoint IDs intact.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-matterbridge-dynamic-sensor-discovery.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Dynamic Sensor Discovery Without Re-Commissioning in purpleair-matterbridge
   :name=twitter:description: Add or retire PurpleAir sensors at runtime in purpleair-matterbridge while keeping Matter fabric NOCs and endpoint IDs intact.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

===========================================================================
Dynamic Sensor Discovery Without Re-Commissioning in purpleair-matterbridge
===========================================================================

.. note::

   * **Published:** December 18, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair-matterbridge` • `Matterbridge` • `Matter` • `TypeScript`

Why Re-Commissioning Breaks Smart Home Automations
==================================================

Once you pair `purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_ with Apple Home,
Google Home, or Home Assistant, each bridged PurpleAir monitor receives a
persistent Matter endpoint ID and lives inside a fabric secured by Node
Operational Credentials (NOCs).

If you add a new backyard sensor or retire an aging indoor unit, tearing down
the bridge and re-commissioning it forces you to rebuild room assignments,
dashboard cards, and HVAC automations from scratch. Fortunately, Matter's
Aggregator / Bridged Node model supports adding and removing child endpoints at
runtime without invalidating the bridge's fabric NOCs.

In this guide, we examine how ``purpleair-matterbridge`` preserves endpoint
identities, why ``/data`` persistence and ``unregisterOnShutdown`` matter, and
how to layer an illustrative grace-period retirement loop in TypeScript onto
Matterbridge's dynamic platform model.

How ``purpleair-matterbridge`` Maps Sensor Endpoints
====================================================

``purpleair-matterbridge`` operates as a `Matterbridge
<https://github.com/Luligu/matterbridge>`_ dynamic platform plugin
(``MatterbridgeDynamicPlatform``). On the telemetry side, the companion Python
logger HTTP server (``purpleair_data_logger.PurpleAirMatterDataLogger``,
default port ``9855``) exposes:

* ``/health``: Readiness and logger liveness check.
* ``/matter/sensors``: Full list of active sensors with nested
  ``device.clusters`` attributes already scaled to Matter units.
* ``/matter/sensor/<id>``: Single-sensor payload for targeted lookups.

Inside Matterbridge, each sensor is exposed as a Matter 1.5.1 **Air Quality
Sensor (``0x002C``)** endpoint—never ``0x002D``, which represents an Air
Purifier. On that single endpoint, ``createPurpleAirEndpoint()`` attaches
Bridged Device Basic Information, Air Quality (``0x005B``), Temperature
(``0x0402``), Relative Humidity (``0x0405``), Pressure (``0x0403``), PM1
(``0x042C``), PM2.5 (``0x042A``), PM10 (``0x042D``), and—when reported by the
sensor—TVOC (``0x042E``) cluster servers directly rather than nesting child
endpoints.

Preserving Endpoint Identity Across Restarts and Renames
--------------------------------------------------------

Matterbridge derives each bridged endpoint's persistent identity from its
``uniqueId`` and endpoint identifier. In ``purpleair-matterbridge``, each
endpoint is constructed with ``id: purpleAirSerialNumber(reading.sensorIndex)``
(formatted as ``purpleair-<sensorIndex>``) and populated with a normalized
``deviceName`` derived by ``purpleAirDeviceName(reading.sensorName)``.

To keep existing automations intact during runtime discovery:

1. **Understand MAC-shaped feed name normalization**:

   When a PurpleAir feed reports a raw MAC address as ``sensorName`` (such as
   ``AA:BB:CC:DD:EE:FF``), ``purpleAirDeviceName()`` normalizes it to
   ``purple-air-<last-3-octets>`` (for example, ``purple-air-dd-ee-ff``).
   During registration, ``PurpleAirPlatform.pollOnce()`` calls
   ``this.validateDevice([reading.sensorName, deviceName, serialNumber])``, so
   ``whiteList`` and ``blackList`` rules can match the raw name, the
   normalized device name, or the ``purpleair-<sensorIndex>`` serial number.

2. **Keep ``deviceName`` stable after commissioning**:

   Avoid renaming an already-paired sensor's ``sensorName`` in the feed; if
   you want a friendly label in Apple Home or Home Assistant, rename it inside
   the smart home controller UI instead.

3. **Keep ``unregisterOnShutdown: false`` (the default)**:

   In ``purpleair-matterbridge.schema.json``, ``unregisterOnShutdown``
   defaults to ``false``. Leaving it disabled prevents ``onShutdown()`` from
   calling ``unregisterAllDevices()`` and wiping bridged endpoints during
   routine container restarts or upgrades.

Runtime Discovery and Grace-Period Retirement
=============================================

Out of the box, ``PurpleAirPlatform.pollOnce()`` dynamically registers newly
discovered sensors from ``feedUrl`` (default
``http://127.0.0.1:9855/matter/sensors``) into ``this.endpoints`` via
``this.registerDevice(endpoint)`` without requiring re-commissioning, and
preserves last-known-good Matter attribute values if an HTTP poll fails.

If you extend a dynamic Matterbridge platform to also retire decommissioned
sensors automatically, a common pitfall is immediately calling
``unregisterDevice()`` the moment a sensor disappears from a single HTTP poll.
A brief Wi-Fi drop or sensor reboot should **not** delete the endpoint from
the fabric. Instead, use a two-stage lifecycle:

.. code-block:: text

   New sensor in /matter/sensors  --> registerDevice(endpoint)
   Missing < grace period         --> set reachable = false (keep endpoint)
   Missing >= grace period        --> unregisterDevice(endpoint)

The following illustrative TypeScript helper demonstrates this reconciliation
pattern using the same MAC-to-``purple-air-*`` normalization and serial
number keying used in ``purpleair-matterbridge``:

.. code-block:: typescript

   export interface SensorClusterPayload {
     sensorIndex: string;
     sensorName: string;
     pm25?: number | null;
     temperature?: number | null;
     humidity?: number | null;
     pressure?: number | null;
   }

   export interface TrackedEndpoint {
     sensorIndex: string;
     lastSeenMs: number;
     reachable: boolean;
     setReachable: (state: boolean) => Promise<void>;
     updateClusters: (payload: SensorClusterPayload) => Promise<void>;
   }

   const MAC_ADDRESS_PATTERN = /^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i;

   export function purpleAirDeviceName(sensorName: string): string {
     const trimmed = sensorName.trim();
     if (!MAC_ADDRESS_PATTERN.test(trimmed)) {
       return trimmed;
     }
     return `purple-air-${trimmed.toLowerCase().split(/[:-]/).slice(-3).join("-")}`;
   }

   export async function reconcileSensors(
     incoming: SensorClusterPayload[],
     tracked: Map<string, TrackedEndpoint>,
     allowSet: Set<string>,
     nowMs: number,
     gracePeriodMs: number,
     registerFn: (sensor: SensorClusterPayload) => Promise<TrackedEndpoint>,
     unregisterFn: (endpoint: TrackedEndpoint) => Promise<void>
   ): Promise<void> {
     const seenIndexes = new Set<string>();

     for (const sensor of incoming) {
       const deviceName = purpleAirDeviceName(sensor.sensorName);
       const serialNumber = `purpleair-${sensor.sensorIndex}`;
       const allowed =
         allowSet.size === 0 ||
         allowSet.has(sensor.sensorName) ||
         allowSet.has(deviceName) ||
         allowSet.has(serialNumber);
       if (!allowed) {
         continue;
       }
       seenIndexes.add(sensor.sensorIndex);
       const existing = tracked.get(sensor.sensorIndex);

       if (!existing) {
         const created = await registerFn(sensor);
         tracked.set(sensor.sensorIndex, created);
         continue;
       }

       existing.lastSeenMs = nowMs;
       if (!existing.reachable) {
         await existing.setReachable(true);
         existing.reachable = true;
       }
       await existing.updateClusters(sensor);
     }

     for (const [sensorIndex, ep] of tracked.entries()) {
       if (seenIndexes.has(sensorIndex)) {
         continue;
       }
       const elapsedMs = nowMs - ep.lastSeenMs;
       if (elapsedMs < gracePeriodMs) {
         if (ep.reachable) {
           await ep.setReachable(false);
           ep.reachable = false;
         }
       } else {
         await unregisterFn(ep);
         tracked.delete(sensorIndex);
       }
     }
   }

Notice two important details in this reconciliation function:

* **Multi-key allowlist matching**: Checking ``sensor.sensorName``, the
  normalized ``purpleAirDeviceName()``, and ``purpleair-<sensorIndex>`` mirrors
  ``PurpleAirPlatform.validateDevice()``, while existing allowed endpoints
  remain untouched unless they exceed ``gracePeriodMs``.
* **Reachability toggles before removal**: Marking an endpoint unreachable
  gives Matter controllers an accurate offline indicator during short sensor
  outages without destroying room bindings or historical graphs.

Persisting Matter Fabric NOCs in Docker
=======================================

Even with flawless runtime discovery, losing the bridge's Matter storage
directory forces a full re-commissioning. The ``purpleair-matterbridge``
``docker/Dockerfile`` sets ``HOME=/data`` and declares ``/data`` as its
volume—persist ``/data`` (not only ``/root/.matterbridge``) so fabric NOCs and
pairing keys survive container recreations.

The bundled container entrypoint starts
``python3 -m purpleair_data_logger.PurpleAirMatterDataLogger`` internally on
``127.0.0.1:9855`` alongside Matterbridge, while ``feedUrl`` (defaulting to
``http://127.0.0.1:9855/matter/sensors``) is configured in Matterbridge's
plugin settings. You must also run with ``network_mode: host`` so mDNS /
DNS-SD (UDP port ``5353``) and Matter commissioning traffic (UDP port
``5540``) reach Apple Home, Google Home, and Home Assistant directly:

.. code-block:: yaml

   services:
     purpleair-matterbridge:
       build:
         context: ..
         dockerfile: docker/Dockerfile
       container_name: purpleair-matterbridge
       network_mode: host
       restart: unless-stopped
       environment:
         PURPLEAIR_LOGGER_MODE: ${PURPLEAIR_LOGGER_MODE:?Set local or remote}
         MDNS_INTERFACE: ${MDNS_INTERFACE:-}
       volumes:
         - matterbridge-data:/data
         - logger-data:/data/logger
         - ${PURPLEAIR_SETTINGS_FILE:?Set PURPLEAIR_SETTINGS_FILE}:/config/purpleair-settings.json:ro

   volumes:
     matterbridge-data:
     logger-data:

Verifying Runtime Endpoints Safely
==================================

Before assuming a sensor was added or retired cleanly, verify both the
upstream Python HTTP feed and the Matterbridge logs:

.. code-block:: bash

   # 1. Confirm the logger HTTP server is healthy on port 9855
   curl -fsS http://127.0.0.1:9855/health

   # 2. Inspect active sensors and pre-scaled Matter clusters
   curl -fsS http://127.0.0.1:9855/matter/sensors | python3 -m json.tool

   # 3. Watch Matterbridge endpoint registration events
   docker logs -f --tail 50 purpleair-matterbridge

Keeping ``/data`` persistent, stabilizing ``sensorName`` values, understanding
``purpleAirDeviceName()`` allowlist matching, and applying a grace period
before calling ``unregisterDevice()`` lets your ``purpleair-matterbridge``
deployment grow or retire sensors seamlessly without ever re-commissioning
your Matter fabric.

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/purpleair-matterbridge on GitHub
  <https://github.com/carlkidcrypto/purpleair-matterbridge>`_
* **Matterbridge Upstream**:
  `Luligu/matterbridge on GitHub <https://github.com/Luligu/matterbridge>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
