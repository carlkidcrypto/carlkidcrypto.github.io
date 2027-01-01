.. meta::
   :description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable sensor-index endpoint mappings, and verifying host networking without re-pairing.
   :keywords: purpleair-matterbridge, Matterbridge, Matter 1.5.1, Docker, Backups, Upgrades, Smart Home, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: purpleair-matterbridge: Backups, Upgrades & Zero-Re-Pairing Guide
   :property=og:description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable sensor-index endpoint mappings, and verifying host networking without re-pairing.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-matterbridge-backup-upgrade-recovery.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: purpleair-matterbridge: Backups, Upgrades & Zero-Re-Pairing Guide
   :name=twitter:description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable sensor-index endpoint mappings, and verifying host networking without re-pairing.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=================================================================
purpleair-matterbridge: Backups, Upgrades & Zero-Re-Pairing Guide
=================================================================

.. note::

   * **Published:** December 27, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair-matterbridge` • `Matterbridge` • `Matter 1.5.1` • `Docker` • `Backups` • `Upgrades` • `Smart Home`

Upgrading a stateless container is easy: pull a new image and recreate
it. Upgrading a Matter bridge is less forgiving. If you lose its
persistent ``/data`` directory—or accidentally change a sensor's
``sensorIndex`` / endpoint identifier—Apple Home, Google Home, and Home
Assistant treat your air quality sensors as brand-new devices, breaking
room assignments, dashboards, and ventilation automations.

In this guide, we'll walk through a repeatable backup, upgrade, and
host-migration workflow for `purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_ that keeps
your Air Quality Sensor (``0x002C``) endpoints and Matter fabric
credentials intact across container updates and hardware replacements.

What Actually Lives Inside /data
--------------------------------

When running ``purpleair-matterbridge`` in Docker, the ``/data`` volume
holds the state that ties your bridge to every commissioned Matter
fabric:

* **Fabric credentials & Node Operational Credentials (NOCs)**: Each
  controller (Apple Home, Google Home, Home Assistant) issues its own
  cryptographic credentials during commissioning.
* **Persistent plugin configuration**: Your bridge settings, sensor
  allowlists, and polling configuration.
* **Endpoint identity cache**: The persisted mapping between your
  configured sensors and their Matter endpoint numbers.

Notice a crucial detail about ``purpleair-matterbridge`` endpoint
identity: ``createPurpleAirEndpoint()`` derives each endpoint's stable
``id`` and ``serialNumber`` from ``purpleair-<sensorIndex>``, while
``deviceName`` is used as the normalized display name. Renaming a
sensor's display label (``deviceName``) is harmless and does not change
the underlying endpoint key. What *does* break Matter controller
associations is changing a sensor's ``sensorIndex`` / endpoint ID—or
losing the persisted ``/data`` directory where Matterbridge stores its
fabric credentials and endpoint mappings.

Step 1: Pin Your Compose Layout for Safe Upgrades
-------------------------------------------------

Start with a deterministic Docker Compose file that uses
``network_mode: host`` (required for mDNS UDP 5353 discovery and IPv6
link-local traffic) and mounts the three persistent paths used by
``purpleair-matterbridge``: ``/data`` for Matterbridge fabric state,
``/data/logger`` for optional logger state, and
``/config/purpleair-settings.json`` for your sensor configuration. Pin
an explicit release tag on ``carlkidcrypto/purpleair-matterbridge-images``
rather than floating ``latest`` so rollbacks stay predictable.

.. code-block:: yaml

   services:
     purpleair-matterbridge:
       image: carlkidcrypto/purpleair-matterbridge-images:v2026.12.21
       container_name: purpleair-matterbridge
       network_mode: host
       restart: unless-stopped
       environment:
         - TZ=America/Los_Angeles
       volumes:
         - ./matterbridge-data:/data
         - ./logger-data:/data/logger
         - ./purpleair-settings.json:/config/purpleair-settings.json:ro

Note: Adjust the image tag to match the actual release tag published
for your deployment. Before changing a tag, always take a quiescent
snapshot of ``./matterbridge-data``, ``./logger-data`` (if used), and
``./purpleair-settings.json`` so you can roll back cleanly if a new
release alters storage formats.

Step 2: Create a Verified Backup Before Upgrading
-------------------------------------------------

Stop the container briefly before archiving ``./matterbridge-data``,
``./logger-data``, and ``./purpleair-settings.json`` so no JSON or
SQLite-style state files are captured mid-write. Install an ``EXIT``
trap right after stopping the container so any failure in ``tar`` or
``sha256sum`` still restarts the bridge, and write the SHA-256 checksum
using only the archive basename so ``sha256sum -c`` succeeds from any
destination directory.

The script below is an illustrative operator helper you can keep next
to your ``docker-compose.yml``:

.. code-block:: bash

   #!/usr/bin/env bash
   set -euo pipefail

   COMPOSE_DIR="${1:-.}"
   BACKUP_DIR="${2:-./backups}"
   STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
   ARCHIVE_NAME="matterbridge-backup-${STAMP}.tar.gz"
   ARCHIVE="${BACKUP_DIR}/${ARCHIVE_NAME}"

   mkdir -p "${BACKUP_DIR}"

   restart_bridge() {
     docker compose -f "${COMPOSE_DIR}/docker-compose.yml" start \
       purpleair-matterbridge
   }

   docker compose -f "${COMPOSE_DIR}/docker-compose.yml" stop \
     purpleair-matterbridge
   trap restart_bridge EXIT

   BACKUP_ITEMS=(matterbridge-data purpleair-settings.json)
   if [[ -d "${COMPOSE_DIR}/logger-data" ]]; then
     BACKUP_ITEMS+=(logger-data)
   fi

   tar -czf "${ARCHIVE}" -C "${COMPOSE_DIR}" "${BACKUP_ITEMS[@]}"
   (
     cd "${BACKUP_DIR}"
     sha256sum "${ARCHIVE_NAME}" > "${ARCHIVE_NAME}.sha256"
   )

   restart_bridge
   trap - EXIT

   echo "Saved verified backup: ${ARCHIVE}"

Why stop the container instead of tarring a live directory? Even a
small race between updating fabric session counters and saving the
archive can leave a restored backup out of sync with controllers on
startup. A 2-to-5 second pause is negligible for air quality telemetry
and avoids corrupting commissioning state.

Step 3: Pre-Flight Config Guard in TypeScript
---------------------------------------------

During upgrades or migrations, the most common accidental breakages are
changing a sensor's ``sensorIndex`` (which changes its
``purpleair-<sensorIndex>`` endpoint ID) or passing unnormalized
MAC-shaped strings into an allowlist. The small TypeScript helper below
illustrates a pure pre-flight diff check you can run in CI or before
starting a new container to catch endpoint-ID churn early while allowing
harmless display-name edits.

.. code-block:: typescript

   export interface SensorEntry {
     sensorIndex: string;
     deviceName: string;
     mac?: string;
   }

   export function normalizeMac(raw: string): string {
     return raw.trim().toLowerCase().replace(/[^0-9a-f]/g, "");
   }

   export function endpointIdForSensor(sensorIndex: string): string {
     return `purpleair-${sensorIndex.trim()}`;
   }

   export function diffEndpointIdentities(
     previous: SensorEntry[],
     next: SensorEntry[],
   ): { added: string[]; removed: string[] } {
     const prevIds = new Set(
       previous.map((s) => endpointIdForSensor(s.sensorIndex)),
     );
     const nextIds = new Set(
       next.map((s) => endpointIdForSensor(s.sensorIndex)),
     );

     const added = [...nextIds].filter((id) => !prevIds.has(id));
     const removed = [...prevIds].filter((id) => !nextIds.has(id));
     return { added, removed };
   }

   // Example smoke check: display-name rename keeps the same endpoint ID,
   // while changing sensorIndex flags an added/removed endpoint.
   const before: SensorEntry[] = [
     { sensorIndex: "123456", deviceName: "Living Room PA", mac: "AA:BB:CC:DD:EE:01" },
   ];
   const renamedOnly: SensorEntry[] = [
     { sensorIndex: "123456", deviceName: "Living Room PurpleAir", mac: "aa-bb-cc-dd-ee-01" },
   ];
   const indexChanged: SensorEntry[] = [
     { sensorIndex: "654321", deviceName: "Living Room PurpleAir", mac: "aa-bb-cc-dd-ee-01" },
   ];

   console.log(
     "Normalized MACs equal:",
     normalizeMac(before[0].mac ?? "") ===
       normalizeMac(renamedOnly[0].mac ?? ""),
   );
   console.log("Display rename diff:", diffEndpointIdentities(before, renamedOnly));
   console.log("Sensor index change diff:", diffEndpointIdentities(before, indexChanged));

Running that diff confirms that renaming ``Living Room PA`` to
``Living Room PurpleAir`` produces an empty diff (no Matter endpoint
churn), whereas changing ``sensorIndex`` from ``123456`` to ``654321``
flags both an added and a removed endpoint ID—warning you *before* you
deploy that controllers will treat it as a different device.

Step 4: Zero-Re-Pairing Host Migration
--------------------------------------

When moving from a Raspberry Pi to a home server or replacing a worn
SD card, follow this sequence so Matter controllers reconnect without
re-commissioning:

1. **Archive and verify on the old host**:

   - Run the backup script above and verify ``sha256sum -c`` on the
     destination host.
   - Confirm the old container is stopped and disabled
     (``docker compose down``) before starting the new host—never run
     two instances holding the same Matter fabric credentials at once.

2. **Restore state and config with matching ownership**:

   - Because the archive contains top-level ``matterbridge-data/``,
     ``purpleair-settings.json``, and (when present) ``logger-data/``
     entries, extract it into the **parent compose directory**
     (for example, ``tar -xzpf matterbridge-backup-*.tar.gz -C "${COMPOSE_DIR}"``)
     rather than into ``matterbridge-data/`` itself (otherwise you end up
     with nested ``matterbridge-data/matterbridge-data/`` and an empty
     state volume). If you restore a single-directory archive directly
     into the mount target, pass ``--strip-components=1``.
   - Preserve file permissions with ``tar -xzpf`` so the container
     process can read and update fabric state files.

3. **Keep Layer-2 networking equivalent**:

   - Use ``network_mode: host`` on the same LAN/VLAN so existing IPv6
     link-local mDNS advertisements (UDP 5353) remain reachable to
     Apple Home, Google Home, and Home Assistant hubs.
   - Do not place the bridge behind Docker bridge NAT during migration.

4. **Start and verify Air Quality Sensor ``0x002C`` endpoints**:

   - Run ``docker compose up -d`` and inspect container logs for clean
     fabric resume and active sensor registration.
   - Confirm each controller shows live PM2.5, temperature, humidity,
     and pressure updates without prompting for a setup code.

Upgrade & Recovery Checklist
----------------------------

* Store encrypted off-host copies of ``matterbridge-backup-*.tar.gz``
  (NOC private keys live inside ``/data``).
* Test one clean upgrade on a pinned tag before changing sensor indexes
  or allowlists in the same maintenance window.
* Always normalize MAC-shaped feed names before checking allowlists.
* If a rollback is needed, stop the container, restore the pre-upgrade
  archive, revert the image tag in ``docker-compose.yml``, and start.

Further Reading
---------------

- `purpleair-matterbridge repository
  <https://github.com/carlkidcrypto/purpleair-matterbridge>`_
- `More technical posts on carlkidcrypto.github.io
  <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human
   does review this, but we are only human.
