.. meta::
   :description: Design hysteresis-driven air purifier and ERV automations with
      purpleair-matterbridge using Matter Air Quality Sensor (0x002C) states.
   :keywords: purpleair-matterbridge, Matterbridge, Matter 1.5.1, Air Quality,
      0x002C, hysteresis, ERV, air purifier, Home Assistant, Apple Home, Docker
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Hysteresis-Driven Air Purifier & ERV Automations
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-matterbridge-hysteresis-automations.html
   :property=og:description: Prevent rapid HVAC and purifier cycling by applying
      dwell timers and asymmetric hysteresis to Matter AirQuality transitions.
   :name=twitter:card: summary
   :name=twitter:title: Hysteresis-Driven Air Purifier & ERV Automations
   :name=twitter:description: Build stable Home Assistant and Apple Home rules
      from purpleair-matterbridge Air Quality Sensor (0x002C) readings.

================================================
Hysteresis-Driven Air Purifier & ERV Automations
================================================

.. note::

   * **Published:** December 21, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     Carlos Santos (@carlkidcrypto)
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** purpleair-matterbridge • Matterbridge • Matter 1.5.1 •
     Hysteresis • Air Purifier • ERV • Home Assistant • Apple Home

Exposing a PurpleAir monitor into Apple Home or Home Assistant via
`purpleair-matterbridge`_ makes it tempting to wire a one-line automation:
*if air quality drops below Good, turn the air purifier to Turbo; if it
returns to Good, switch it off.* In practice, optical PM2.5 readings fluctuate
around EPA breakpoint boundaries during cooking, fireplace use, or wildfire
smoke drift. A naive threshold bounces your purifier or Energy Recovery
Ventilator (ERV) on and off every two minutes.

This guide shows how to build calm, hysteresis-driven automations around
``purpleair-matterbridge``'s Matter 1.5.1 **Air Quality Sensor (``0x002C``)**
endpoint—combining asymmetric enter/exit thresholds, dwell timers, and
minimum runtime guards in both TypeScript controller logic and Home Assistant
YAML.

.. _purpleair-matterbridge:
   https://github.com/carlkidcrypto/purpleair-matterbridge

Why Naive Threshold Rules Rapid-Cycle
=====================================

``purpleair-matterbridge`` operates as a certified `Matterbridge`_ plugin
that reads scaled telemetry from the Python logger's HTTP feed on port
``9855`` (``/health``, ``/matter/sensors``, and ``/matter/sensor/<id>``).
Each sensor is exposed as a Matter 1.5.1 **Air Quality Sensor (``0x002C``)**
endpoint (distinct from ``0x002D``, which is the Air Purifier device type),
with PM2.5, Temperature (``0x0402``), Relative Humidity (``0x0405``), and
Pressure (``0x0403``) cluster servers attached directly to that endpoint.

.. _Matterbridge: https://github.com/Luligu/matterbridge

Every time a sensor polls, a reading hovering near the 2024 US EPA PM2.5
boundary (remember to truncate PM2.5 to 1 decimal place before comparing
against EPA breakpoints) can flip back and forth across a single cutoff:

- ``09:02``: ``12.1`` µg/m³ → purifier switches to **High**
- ``09:04``: ``11.9`` µg/m³ → purifier drops to **Off**
- ``09:06``: ``12.2`` µg/m³ → purifier jumps back to **High**

Without a deadband between the turn-on and turn-off thresholds—and a short
confirmation window—your fans wear out faster, ERV dampers chatter, and
background noise becomes distracting.

Designing Asymmetric Hysteresis & Dwell Windows
=================================================

A reliable air-quality state machine separates **escalation** (reacting fast
when smoke enters) from **de-escalation** (waiting until air stays genuinely
clean):

1. **Asymmetric thresholds (deadband)**:

   - Escalate to **Boost** when PM2.5 reaches ``15.0`` µg/m³ (or the Matter
     ``AirQuality`` enum moves to ``Moderate`` or worse).
   - Step back down to **Auto / Quiet** only after PM2.5 falls below
     ``8.0`` µg/m³—creating a ``7.0`` µg/m³ deadband that absorbs sensor jitter.

2. **Dwell timers (debounce)**:

   - Require an elevated reading to hold for ``2 minutes`` before turning on
     a purifier or ramping an ERV (filters out brief steam or dust spikes).
   - Require a clean reading to hold for ``10 minutes`` before stepping back
     down, ensuring rooms stay cleared after the plume passes.

3. **Minimum runtime & cooldown**:

   - Once a fan switches to **Boost**, keep it active for at least
     ``10 minutes`` before evaluating a step-down—especially important for
     ERV compressors and multi-speed ECM blowers.

Note on outdoor smoke: when running an ERV, always compare **indoor** vs.
**outdoor** PurpleAir sensors. Bringing wildfire air indoors makes indoor
PM2.5 worse, so the ERV should drop to **recirculation / off** when outdoor
PM2.5 exceeds indoor PM2.5 by a safety margin (for example, ``>= 20.0`` µg/m³).

Reference Hysteresis Controller in TypeScript
=============================================

If you orchestrate rules in a custom Node.js service alongside Matterbridge
(consuming the same ``/matter/sensors`` HTTP feed or subscribing to endpoint
attributes), keep the state machine pure and clock-injectable so it is easy
to unit-test:

.. code-block:: typescript

   export type AirMode = "idle" | "boost" | "lockout";

   export interface PolicyConfig {
     enterPm25: number;      // e.g. 15.0 ug/m3
     exitPm25: number;       // e.g. 8.0 ug/m3
     enterDwellMs: number;   // e.g. 120_000 (2 min)
     exitDwellMs: number;    // e.g. 600_000 (10 min)
     minRunMs: number;       // e.g. 600_000 (10 min)
     outdoorLockPm25: number; // e.g. 35.5 ug/m3 (ERV intake guard)
   }

   export interface ControllerState {
     mode: AirMode;
     modeSinceMs: number;
     pendingSinceMs: number | null;
   }

   export function stepAirController(
     state: ControllerState,
     indoorPm25: number | null,
     outdoorPm25: number | null,
     nowMs: number,
     cfg: PolicyConfig,
   ): ControllerState {
     if (indoorPm25 === null) {
       return { ...state, pendingSinceMs: null };
     }

     // Lock out ERV fresh-air intake during heavy outdoor smoke.
     if (outdoorPm25 !== null && outdoorPm25 >= cfg.outdoorLockPm25) {
       if (state.mode !== "lockout") {
         return { mode: "lockout", modeSinceMs: nowMs, pendingSinceMs: null };
       }
       return { ...state, pendingSinceMs: null };
     }

     if (state.mode === "lockout") {
       // Exit lockout once outdoor air clears below exit threshold.
       if (outdoorPm25 === null || outdoorPm25 <= cfg.exitPm25) {
         return { mode: "idle", modeSinceMs: nowMs, pendingSinceMs: null };
       }
       return state;
     }

     if (state.mode === "idle") {
       if (indoorPm25 >= cfg.enterPm25) {
         const start = state.pendingSinceMs ?? nowMs;
         if (nowMs - start >= cfg.enterDwellMs) {
           return { mode: "boost", modeSinceMs: nowMs, pendingSinceMs: null };
         }
         return { ...state, pendingSinceMs: start };
       }
       return { ...state, pendingSinceMs: null };
     }

     // Currently in "boost": respect minimum runtime before exit dwell.
     const elapsedRun = nowMs - state.modeSinceMs;
     if (indoorPm25 <= cfg.exitPm25 && elapsedRun >= cfg.minRunMs) {
       const start = state.pendingSinceMs ?? nowMs;
       if (nowMs - start >= cfg.exitDwellMs) {
         return { mode: "idle", modeSinceMs: nowMs, pendingSinceMs: null };
       }
       return { ...state, pendingSinceMs: start };
     }

     return { ...state, pendingSinceMs: null };
   }

Use a monotonic clock source (``performance.now()`` in Node.js) when driving
``nowMs`` so NTP adjustments never cut a dwell timer short or stall a
minimum runtime window. Notice also that ``null`` readings leave the mode
unchanged instead of coercing missing telemetry to ``0`` and falsely shutting
off a purifier mid-event.

Home Assistant Hysteresis Blueprint
===================================

Most smart home setups run these rules directly inside Home Assistant against
the Matter ``sensor.<room>_pm2_5`` and ``sensor.<room>_air_quality`` entities
bridged from ``purpleair-matterbridge``. Use ``for:`` durations on both
triggers to enforce dwell windows cleanly:

.. code-block:: yaml

   alias: Living Room Purifier - Hysteresis Control
   mode: single
   trigger:
     - platform: numeric_state
       id: boost_on
       entity_id: sensor.living_room_pm2_5
       above: 15.0
       for:
         minutes: 2
     - platform: numeric_state
       id: boost_off
       entity_id: sensor.living_room_pm2_5
       below: 8.0
       for:
         minutes: 10
   action:
     - choose:
         - conditions:
             - condition: trigger
               id: boost_on
           sequence:
             - service: fan.set_percentage
               target:
                 entity_id: fan.living_room_purifier
               data:
                 percentage: 100
         - conditions:
             - condition: trigger
               id: boost_off
           sequence:
             - service: fan.set_percentage
               target:
                 entity_id: fan.living_room_purifier
               data:
                 percentage: 25

If you prefer triggering on the qualitative Matter ``AirQuality`` enum
instead of raw PM2.5, replace ``numeric_state`` with a ``state`` trigger
matching ``["moderate", "poor", "very_poor", "extremely_poor"]`` for 2
minutes to escalate, and ``"good"`` for 10 minutes to step back down. Keep
the purifier's quiet baseline at ``25%`` instead of ``0%`` during wildfire
season so air continues circulating gently across the room.

Deployment Prerequisites That Keep Automations Stable
=====================================================

Even the best hysteresis rule breaks if your bridge loses pairing or endpoint
IDs shift after a container upgrade. Verify these two Docker settings in your
``purpleair-matterbridge`` deployment:

.. code-block:: yaml

   services:
     purpleair-matterbridge:
       image: ghcr.io/carlkidcrypto/purpleair-matterbridge:latest
       network_mode: host
       restart: unless-stopped
       volumes:
         - ./data:/data

- **``network_mode: host``** is required so mDNS / DNS-SD (UDP ``5353``) and
  IPv6 link-local discovery packets reach Apple Home and Home Assistant.
- **Persist ``/data``** (the container sets ``HOME=/data``) to retain Matter
  fabric identities, pairing credentials, and stable endpoint assignments.
- Remember that ``deviceName`` is hashed into ``uniqueId``—avoid renaming
  sensors casually after building controller automations, or your controller
  may treat the renamed sensor as a brand-new entity.

Further Reading
===============

- `purpleair-matterbridge on GitHub`_
- `Matterbridge upstream project`_
- `More technical articles <https://carlkidcrypto.github.io/blog/>`_

.. _purpleair-matterbridge on GitHub:
   https://github.com/carlkidcrypto/purpleair-matterbridge
.. _Matterbridge upstream project:
   https://github.com/Luligu/matterbridge

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
