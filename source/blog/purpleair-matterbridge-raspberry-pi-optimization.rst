.. meta::
   :description: Profile Node.js V8 heap usage, cap memory with NODE_OPTIONS and Docker limits, and reduce Matter attribute write churn for purpleair-matterbridge on Raspberry Pi.
   :keywords: PurpleAir, purpleair-matterbridge, Matter, Matterbridge, Raspberry Pi, Node.js, Memory Optimization, Docker
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Performance Profiling & Memory Optimization on Raspberry Pi
   :property=og:description: Profile Node.js V8 heap usage, cap memory with NODE_OPTIONS and Docker limits, and reduce Matter attribute write churn for purpleair-matterbridge on Raspberry Pi.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-matterbridge-raspberry-pi-optimization.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Performance Profiling & Memory Optimization on Raspberry Pi
   :name=twitter:description: Profile Node.js V8 heap usage, cap memory with NODE_OPTIONS and Docker limits, and reduce Matter attribute write churn for purpleair-matterbridge on Raspberry Pi.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

===========================================================
Performance Profiling & Memory Optimization on Raspberry Pi
===========================================================

.. note::

   * **Published:** December 9, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `PurpleAir` • `Matter` • `Matterbridge` • `Raspberry-Pi` • `Node.js` • `Optimization`

Running `purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_ alongside Home
Assistant, Mosquitto, and a local database on a 2 GB or 4 GB Raspberry Pi is a
popular home automation architecture. Because Matterbridge runs on Node.js and
maintains active Matter CASE encryption sessions over UDP, unmonitored heap
growth or aggressive HTTP polling can trigger Linux Out-Of-Memory (OOM) kills
after weeks of uptime.

Keeping a Matter bridge responsive on an ARM64 single-board computer (SBC)
requires three deliberate practices: **bounding V8 heap memory**, **eliminating
redundant cluster attribute writes**, and **profiling GC pressure** before
deploying to flash storage.

In this tutorial, we will profile Node.js heap usage in Matterbridge, tune
Docker memory limits alongside ``NODE_OPTIONS``, and optimize polling loops
for multi-month Raspberry Pi stability.

Understanding Node.js Memory Overhead on ARM64
==============================================

By default, V8 sets its maximum old-space heap size dynamically based on host
RAM—which on a 4 GB Raspberry Pi can still climb past 1.5 GB before aggressive
garbage collection kicks in. If Docker or other services need that RAM, the
kernel OOM killer terminates the Node.js process abruptly, forcing Matter
controllers to re-establish subscriptions.

Explicitly capping ``--max-old-space-size`` keeps V8's garbage collector
proactive while leaving ample headroom for the OS page cache.

Profiling Heap & Event-Loop Latency
===================================

Before tuning flags, measure your bridge's steady-state RSS and V8 heap
allocation over 24 hours. A lightweight diagnostic sampler inside your plugin
or startup wrapper logs heap growth without external profilers:

.. code-block:: typescript

    // src/diagnostics/memoryMonitor.ts
    export function logMemorySnapshot(prefix = "[Memory]"): void {
      const mem = process.memoryUsage();
      const mb = (bytes: number) => (bytes / (1024 * 1024)).toFixed(1);

      console.log(
        `${prefix} RSS=${mb(mem.rss)}MB ` +
        `HeapUsed=${mb(mem.heapUsed)}MB/${mb(mem.heapTotal)}MB ` +
        `External=${mb(mem.external)}MB`
      );
    }

    // Sample every 15 minutes without keeping strong timer references
    export function startMemoryMonitor(intervalMs = 900_000): NodeJS.Timeout {
      const timer = setInterval(() => logMemorySnapshot(), intervalMs);
      timer.unref();
      return timer;
    }

Notice ``timer.unref()``. Calling ``unref()`` ensures the diagnostic interval
never prevents Matterbridge from exiting cleanly during ``onShutdown()``.

Cutting Polling & Attribute Write Churn
=======================================

Every call to ``endpoint.updateAttribute()`` serializes a Matter TLV payload
and schedules subscription reports across every paired fabric (Apple Home,
Home Assistant, Google Home). On a Raspberry Pi Zero 2 W or Pi 4, pushing
unchanged attributes every 15 seconds wastes CPU cycles and allocates
short-lived objects:

1. **Diff Before Updating**:

   - Cache the last published value per sensor and cluster attribute, and skip
     ``endpoint.updateAttribute()`` unless a reading crosses a meaningful
     deadband (for example, ``0.5 ug/m3`` for PM2.5 or ``0.2 deg C`` for
     temperature).

2. **Reuse HTTP Keep-Alive Agents**:

   - When polling local LAN PurpleAir sensors (``http://<ip>/json``), pass a
     shared ``http.Agent({ keepAlive: true, maxSockets: 4 })`` so Node.js does
     not allocate new TCP sockets on every poll tick.

3. **Set Appropriate Poll Intervals**:

   - PurpleAir sensors update internal averages roughly every 2 minutes
     (outdoor) or 60–120 seconds (local ``/json``). Polling faster than 30
     seconds rarely yields new measurements.

Tuning Docker & ``NODE_OPTIONS`` for Raspberry Pi
=================================================

Below is a ``docker/docker-compose.yml`` configuration for
``purpleair-matterbridge`` tuned for a Raspberry Pi host. It preserves
``network_mode: host`` (required for mDNS UDP 5353 and IPv6 neighbor
discovery), persists ``matterbridge-data:/data`` and
``logger-data:/data/logger``, caps V8 heap at 256 MB, and rotates container
logs to protect SD cards:

.. code-block:: yaml

    services:
      purpleair-matterbridge:
        build:
          context: ..
          dockerfile: docker/Dockerfile
        container_name: purpleair-matterbridge
        restart: unless-stopped
        network_mode: host
        environment:
          PURPLEAIR_LOGGER_MODE: ${PURPLEAIR_LOGGER_MODE:?Set --local or --remote}
          MDNS_INTERFACE: ${MDNS_INTERFACE:-}
          NODE_OPTIONS: "--max-old-space-size=256"
          TZ: "America/Los_Angeles"
        volumes:
          - matterbridge-data:/data
          - logger-data:/data/logger
          - ${PURPLEAIR_SETTINGS_FILE:?Set PURPLEAIR_SETTINGS_FILE}:/config/purpleair-settings.json:ro
        deploy:
          resources:
            limits:
              memory: 384M
        logging:
          driver: "json-file"
          options:
            max-size: "10m"
            max-file: "3"

    volumes:
      matterbridge-data:
      logger-data:

Edge SBC Reliability Checklist
==============================

1. **Leave Headroom Above ``--max-old-space-size``**:

   - Always set Docker's ``memory`` limit at least 100–128 MB higher than
     ``--max-old-space-size`` to accommodate Node.js C++ buffers, libuv
     threads, and Matter cryptographic contexts.

2. **Avoid Synchronous File I/O on SD Cards**:

   - Never write debug JSON snapshots to SD cards on every poll cycle; keep
     ``logLevel`` at ``info`` or ``warn`` in production.

3. **Monitor Process Restarts**:

   - Track ``docker inspect --format='{{.RestartCount}}'`` in your homelab
     monitoring so silent OOM restarts are caught immediately.

Summary & What's Next
=====================

Bounding V8 heap limits, reusing HTTP Keep-Alive sockets, and deadband-filtering
Matter attribute updates keeps `purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_ lean and stable
for months on low-power Raspberry Pi hosts.

In our next blog post, we will rotate to `ezsnmp
<https://github.com/carlkidcrypto/ezsnmp>`_, exploring how to build
multi-vendor SNMP table normalizers that reconcile Cisco, Arista, and Juniper
``IF-MIB`` and optical sensor quirks behind a unified Python interface.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
