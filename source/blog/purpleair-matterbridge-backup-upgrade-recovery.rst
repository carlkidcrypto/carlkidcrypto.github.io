.. meta::
   :description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable uniqueId mappings, and verifying host networking without re-pairing.
   :keywords: purpleair-matterbridge, Matterbridge, Matter 1.5.1, Docker, Backups, Upgrades, Smart Home, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: purpleair-matterbridge: Backups, Upgrades & Zero-Re-Pairing Guide
   :property=og:description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable uniqueId mappings, and verifying host networking without re-pairing.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-matterbridge-backup-upgrade-recovery.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: purpleair-matterbridge: Backups, Upgrades & Zero-Re-Pairing Guide
   :name=twitter:description: Back up, upgrade, and migrate purpleair-matterbridge Docker deployments safely by preserving /data fabric state, keeping stable uniqueId mappings, and verifying host networking without re-pairing.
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
persistent ``/data`` directory—or accidentally change how sensor names
map to endpoint identifiers—Apple Home, Google Home, and Home Assistant
treat your air quality sensors as brand-new devices, breaking room
assignments, dashboards, and ventilation automations.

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
identity: ``deviceName`` is hashed into ``uniqueId``. If you rename a
sensor's ``deviceName`` during an upgrade—even if the underlying
hardware MAC or sensor index is unchanged—the hashed ``uniqueId``
changes, and Matter controllers can register a duplicate endpoint or
drop automations tied to the old one.

Step 1: Pin Your Compose Layout for Safe Upgrades
-------------------------------------------------

Start with a deterministic Docker Compose file that uses
``network_mode: host`` (required for mDNS UDP 5353 discovery and IPv6
link-local traffic) and mounts a named or bind-mounted host directory
at ``/data``. Pin an explicit release tag rather than floating
``latest`` so rollbacks stay predictable.

.. code-block:: yaml

   services:
     purpleair-matterbridge:
       image: ghcr.io/carlkidcrypto/purpleair-matterbridge:1.0.0
       container_name: purpleair-matterbridge
       network_mode: host
       restart: unless-stopped
       environment:
         - TZ=America/Los_Angeles
       volumes:
         - ./matterbridge-data:/data

Note: Adjust the image tag to match the actual release tag published
for your deployment. Before changing a tag, always take a quiescent
snapshot of ``./matterbridge-data`` so you can roll back cleanly if a
new release alters storage formats.

Step 2: Create a Verified Backup Before Upgrading
-------------------------------------------------

Stop the container briefly before archiving ``./matterbridge-data`` so
no JSON or SQLite-style state files are captured mid-write. Compute a
SHA-256 checksum alongside the archive so you can verify integrity
before restoring onto a replacement host.

The script below is an illustrative operator helper you can keep next
to your ``docker-compose.yml``:

.. code-block:: bash

   #!/usr/bin/env bash
   set -euo pipefail

   COMPOSE_DIR="${1:-.}"
   BACKUP_DIR="${2:-./backups}"
   STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
   ARCHIVE="${BACKUP_DIR}/matterbridge-data-${STAMP}.tar.gz"

   mkdir -p "${BACKUP_DIR}"

   docker compose -f "${COMPOSE_DIR}/docker-compose.yml" stop \
     purpleair-matterbridge

   tar -czf "${ARCHIVE}" -C "${COMPOSE_DIR}" matterbridge-data
   sha256sum "${ARCHIVE}" > "${ARCHIVE}.sha256"

   docker compose -f "${COMPOSE_DIR}/docker-compose.yml" start \
     purpleair-matterbridge

   echo "Saved verified backup: ${ARCHIVE}"

Why stop the container instead of tarring a live directory? Even a
small race between updating fabric session counters and saving the
archive can leave a restored backup out of sync with controllers on
startup. A 2-to-5 second pause is negligible for air quality telemetry
and avoids corrupting commissioning state.

Step 3: Pre-Flight Config Guard in TypeScript
---------------------------------------------

During upgrades or migrations, the most common accidental breakage is
renaming a ``deviceName`` or passing unnormalized MAC-shaped strings
into an allowlist. The small TypeScript helper below illustrates a
pure pre-flight diff check you can run in CI or before starting a new
container to catch identity-breaking edits early.

.. code-block:: typescript

   import { createHash } from "node:crypto";

   export interface SensorEntry {
     deviceName: string;
     mac?: string;
   }

   export function normalizeMac(raw: string): string {
     return raw.trim().toLowerCase().replace(/[^0-9a-f]/g, "");
   }

   export function illustrativeUniqueId(deviceName: string): string {
     return createHash("sha256")
       .update(deviceName.trim())
       .digest("hex")
       .slice(0, 16);
   }

   export function diffEndpointIdentities(
     previous: SensorEntry[],
     next: SensorEntry[],
   ): { added: string[]; removed: string[] } {
     const prevIds = new Set(
       previous.map((s) => illustrativeUniqueId(s.deviceName)),
     );
     const nextIds = new Set(
       next.map((s) => illustrativeUniqueId(s.deviceName)),
     );

     const added = [...nextIds].filter((id) => !prevIds.has(id));
     const removed = [...prevIds].filter((id) => !nextIds.has(id));
     return { added, removed };
   }

   // Example smoke check
   const before: SensorEntry[] = [
     { deviceName: "Living Room PA", mac: "AA:BB:CC:DD:EE:01" },
   ];
   const after: SensorEntry[] = [
     { deviceName: "Living Room PurpleAir", mac: "aa-bb-cc-dd-ee-01" },
   ];

   console.log(
     "Normalized MACs equal:",
     normalizeMac(before[0].mac ?? "") ===
       normalizeMac(after[0].mac ?? ""),
   );
   console.log("Identity diff:", diffEndpointIdentities(before, after));

Note: ``illustrativeUniqueId`` demonstrates the principle that hashing
``deviceName`` makes renames breaking changes; check the exact hashing
implementation in ``carlkidcrypto/purpleair-matterbridge`` if you need
byte-for-byte ID matching.

Running that diff on the sample input flags both an added and a
removed endpoint ID—warning you *before* you deploy that renaming
``Living Room PA`` to ``Living Room PurpleAir`` will churn your
controller endpoint IDs.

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

2. **Restore ``/data`` with matching ownership**:

   - Extract ``matterbridge-data`` into the exact bind-mount path
     configured in ``docker-compose.yml``.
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

* Store encrypted off-host copies of ``matterbridge-data-*.tar.gz``
  (NOC private keys live inside ``/data``).
* Test one clean upgrade on a pinned tag before changing sensor names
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
