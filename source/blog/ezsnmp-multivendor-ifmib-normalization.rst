.. meta::
   :description: Build a multi-vendor IF-MIB normalizer with ezsnmp across Cisco IOS-XE, Arista EOS, and Juniper Junos using safe type parsing and ProcessPoolExecutor fleet polling.
   :keywords: ezsnmp, SNMP, IF-MIB, Cisco, Arista, Juniper, Python, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
   :property=og:description: Build a multi-vendor IF-MIB normalizer with ezsnmp across Cisco IOS-XE, Arista EOS, and Juniper Junos using safe type parsing and ProcessPoolExecutor fleet polling.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-multivendor-ifmib-normalization.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
   :name=twitter:description: Build a multi-vendor IF-MIB normalizer with ezsnmp across Cisco IOS-XE, Arista EOS, and Juniper Junos using safe type parsing and ProcessPoolExecutor fleet polling.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
============================================================

.. note::

   * **Published:** December 10, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `Ezsnmp` • `Snmp` • `If-Mib` • `Cisco` • `Arista` • `Juniper` • `Python`

On paper, ``IF-MIB`` (RFC 2863) provides a vendor-neutral schema for querying
interface names, speeds, operational states, and 64-bit traffic counters. In
multi-vendor production networks spanning Cisco IOS-XE, Arista EOS, and Juniper
Junos, however, each NOS interprets ``IF-MIB`` columns differently.

Without a normalization layer, downstream dashboards and NetBox sync jobs
break on mismatched interface names, 32-bit speed overflows, missing 64-bit
counters on virtual interfaces, and Juniper's logical-unit row splitting.

In this guide, we will build a clean multi-vendor ``IF-MIB`` normalizer using
`ezsnmp <https://github.com/carlkidcrypto/ezsnmp>`_, handling vendor detection,
safe type parsing, and process-isolated fleet polling.

Where Cisco, Arista, and Juniper Diverge in IF-MIB
==================================================

Before writing collector code, it helps to catalog the four places where
vendor ``IF-MIB`` implementations diverge:

1. **Interface Naming (``ifName`` vs ``ifDescr``)**:

   - Cisco IOS-XE puts long names in ``ifDescr`` (``GigabitEthernet1/0/1``)
     and abbreviated names in ``ifName`` (``Gi1/0/1``).
   - Arista EOS uses ``Ethernet1`` or ``Management1`` consistently in both.
   - Juniper Junos emits separate ``ifIndex`` rows for the physical port
     (``xe-0/0/0``) and each logical unit (``xe-0/0/0.0``), often placing
     IPv4/IPv6 traffic counters only on the logical unit.

2. **Speed Saturation (``ifSpeed`` vs ``ifHighSpeed``)**:

   - ``ifSpeed`` is a 32-bit ``Gauge32`` capped at ``4,294,967,295`` bps
     (~4.29 Gbps). On 10G, 25G, or 100G ports, always prefer ``ifHighSpeed``
     (reported in Mbps) and fall back to ``ifSpeed // 1_000_000`` only when
     ``ifHighSpeed`` is zero or absent.

3. **Sparse 64-Bit Counters (``ifHCInOctets``)**:

   - Loopbacks, SVIs, and management interfaces on some platforms return
     ``NOSUCHINSTANCE`` in ``Result.type`` for 64-bit ``ifXTable`` counters
     even during a successful ``bulk_walk()``.

4. **Enumerated Types & MAC Formatting**:

   - ``ifType``, ``ifAdminStatus``, and ``ifOperStatus`` return human-readable
     labels unless ``print_enums_numerically=True`` is set on ``Session``.
   - ``ifPhysAddress`` may arrive as space-separated hex (``"00 1c 73 ..."``)
     or empty on virtual interfaces.

Detecting Vendor Identity with ``session.get()``
================================================

Start each device poll with a single batched ``session.get()`` call for
``sysObjectID.0`` and ``sysDescr.0``. Remember that ``ezsnmp``'s
``session.get()`` always returns a ``tuple[Result, ...]``, so unpack or index
each element directly:

.. code-block:: python

    from ezsnmp import Session
    from ezsnmp.exceptions import GenericError, TimeoutError, ConnectionError

    VENDOR_OIDS = {
        "1.3.6.1.4.1.9.": "cisco",
        "1.3.6.1.4.1.2636.": "juniper",
        "1.3.6.1.4.1.30065.": "arista",
    }


    SNMPV2_SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}


    def detect_vendor(session: Session) -> tuple[str, str]:
        """Return (vendor_key, sys_descr) from a single batched GET."""
        sys_oid_res, sys_descr_res = session.get(
            ["sysObjectID.0", "sysDescr.0"]
        )
        oid_val = (
            ""
            if sys_oid_res.type in SNMPV2_SENTINELS
            else str(sys_oid_res.value)
        )
        descr_val = (
            ""
            if sys_descr_res.type in SNMPV2_SENTINELS
            else str(sys_descr_res.value)
        )
        for prefix, vendor in VENDOR_OIDS.items():
            if oid_val.startswith(prefix):
                return vendor, descr_val
        return "generic", descr_val

📥 `Download this script: 01_detect_vendor.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-multivendor-ifmib-normalization/01_detect_vendor.py>`_

Notice that we import exceptions from ``ezsnmp.exceptions`` (``GenericError``,
``TimeoutError``, ``ConnectionError``)—modern ``ezsnmp`` does not use legacy
``EasySNMP*`` exception names.

Safe Table Walking & Value Normalization
========================================

When walking ``IF-MIB`` tables, configure ``set_max_repeaters_to_num=25`` and
``print_enums_numerically=True`` on the ``Session`` constructor. Never pass
``max_repetitions`` to ``session.bulk_walk(oid)``—it accepts only an OID string
and raises ``TypeError`` if given extra keyword arguments.

Use ``Result.index``, ``Result.oid``, ``Result.value``, and ``Result.type``
(avoiding legacy ``.oid_index`` or ``.snmp_type``), and guard against SNMPv2
``NOSUCHOBJECT``, ``NOSUCHINSTANCE``, and ``ENDOFMIBVIEW`` markers:

.. code-block:: python

    from collections import defaultdict
    from dataclasses import dataclass

    SNMPV2_SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}


    @dataclass
    class NormalizedInterface:
        if_index: int
        vendor: str
        name: str
        parent_port: str
        alias: str
        if_type: int
        speed_mbps: int
        admin_up: bool
        oper_up: bool
        mac_address: str
        hc_in_octets: int | None
        hc_out_octets: int | None


    def parse_int(val: object, default: int = 0) -> int:
        digits = "".join(c for c in str(val) if c.isdigit() or c == "-")
        if not digits or digits == "-":
            return default
        return int(digits)


    def normalize_mac(val: object) -> str:
        raw = str(val).strip()
        if not raw:
            return ""
        cleaned = raw.replace(" ", "").replace(":", "")
        if len(cleaned) != 12:
            return raw.lower()
        octets = bytes.fromhex(cleaned)
        return ":".join(f"{b:02x}" for b in octets)

📥 `Download this script: 02_normalize_mac.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-multivendor-ifmib-normalization/02_normalize_mac.py>`_

Building the Multi-Vendor Normalizer
====================================

Now we can combine ``bulk_walk()`` across the core ``ifTable`` and
``ifXTable`` columns and apply vendor-specific canonicalization:

- **Cisco**: Prefer ``ifDescr`` as the canonical ``name`` so
  ``GigabitEthernet1/0/1`` matches CLI and NetBox conventions.
- **Juniper**: Extract ``parent_port`` by stripping the ``.<unit>`` suffix
  (e.g., ``xe-0/0/0.0`` -> ``xe-0/0/0``) so logical unit counters can be
  correlated back to the physical optic.
- **Arista**: Use ``ifName`` directly and handle ``Port-Channel`` LAGs
  uniformly.

.. code-block:: python

    IF_COLUMNS = {
        "name": "ifName",
        "descr": "ifDescr",
        "alias": "ifAlias",
        "if_type": "ifType",
        "speed": "ifSpeed",
        "high_speed": "ifHighSpeed",
        "admin": "ifAdminStatus",
        "oper": "ifOperStatus",
        "mac": "ifPhysAddress",
        "hc_in": "ifHCInOctets",
        "hc_out": "ifHCOutOctets",
    }


    def extract_if_index(var) -> int | None:
        idx = var.index if var.index else var.oid.rsplit(".", 1)[-1]
        parsed = parse_int(idx, default=-1)
        return parsed if parsed >= 0 else None


    def collect_interfaces(
        session: Session, vendor: str
    ) -> list[NormalizedInterface]:
        rows: dict[int, dict[str, str]] = defaultdict(dict)

        for field, oid in IF_COLUMNS.items():
            for var in session.bulk_walk(oid):
                if var.type in SNMPV2_SENTINELS:
                    continue
                if_idx = extract_if_index(var)
                if if_idx is not None:
                    rows[if_idx][field] = str(var.value)

        results: list[NormalizedInterface] = []
        for if_idx, cols in sorted(rows.items()):
            if_name = cols.get("name", "").strip()
            if_descr = cols.get("descr", "").strip()

            if vendor == "cisco":
                canon_name = if_descr or if_name or f"ifIndex-{if_idx}"
            else:
                canon_name = if_name or if_descr or f"ifIndex-{if_idx}"

            parent_port = (
                canon_name.split(".", 1)[0]
                if vendor == "juniper" and "." in canon_name
                else canon_name
            )

            high_mbps = parse_int(cols.get("high_speed", 0))
            low_bps = parse_int(cols.get("speed", 0))
            speed_mbps = high_mbps if high_mbps > 0 else low_bps // 1_000_000

            hc_in = (
                parse_int(cols["hc_in"]) if "hc_in" in cols else None
            )
            hc_out = (
                parse_int(cols["hc_out"]) if "hc_out" in cols else None
            )

            results.append(
                NormalizedInterface(
                    if_index=if_idx,
                    vendor=vendor,
                    name=canon_name,
                    parent_port=parent_port,
                    alias=cols.get("alias", "").strip(),
                    if_type=parse_int(cols.get("if_type", 0)),
                    speed_mbps=speed_mbps,
                    admin_up=parse_int(cols.get("admin", 2)) == 1,
                    oper_up=parse_int(cols.get("oper", 2)) == 1,
                    mac_address=normalize_mac(cols.get("mac", "")),
                    hc_in_octets=hc_in,
                    hc_out_octets=hc_out,
                )
            )
        return results

📥 `Download this script: 03_collect_interfaces.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-multivendor-ifmib-normalization/03_collect_interfaces.py>`_

Process-Isolated Fleet Polling
==============================

Because Net-SNMP maintains process-global C state protected by internal mutexes,
scaling multi-vendor ``IF-MIB`` crawls across dozens of switches and routers
requires ``concurrent.futures.ProcessPoolExecutor`` rather than sharing a
single ``Session`` across threads. Each worker process creates its own
``Session`` instance:

.. code-block:: python

    from concurrent.futures import ProcessPoolExecutor, as_completed


    def poll_device(target: dict[str, str]) -> dict[str, object]:
        try:
            with Session(
                hostname=target["host"],
                version=3,
                security_level="authPriv",
                security_username=target["user"],
                auth_protocol="SHA256",
                auth_passphrase=target["auth_pass"],
                privacy_protocol="AES",
                privacy_passphrase=target["priv_pass"],
                set_max_repeaters_to_num=25,
                print_enums_numerically=True,
                timeout=3,
                retries=2,
            ) as session:
                vendor, _ = detect_vendor(session)
                ifaces = collect_interfaces(session, vendor)
            return {
                "host": target["host"],
                "vendor": vendor,
                "count": len(ifaces),
                "interfaces": ifaces,
            }
        except (TimeoutError, ConnectionError, GenericError) as exc:
            return {"host": target["host"], "error": str(exc)}


    def poll_fleet(targets: list[dict[str, str]]) -> list[dict[str, object]]:
        output: list[dict[str, object]] = []
        with ProcessPoolExecutor(max_workers=8) as pool:
            futures = {
                pool.submit(poll_device, t): t["host"] for t in targets
            }
            for fut in as_completed(futures):
                output.append(fut.result())
        return output

📥 `Download this script: 04_poll_fleet.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-multivendor-ifmib-normalization/04_poll_fleet.py>`_

Summary & What's Next
=====================

Normalizing ``IF-MIB`` across Cisco, Arista, and Juniper comes down to
detecting vendor identity from ``sysObjectID.0``, preferring ``ifHighSpeed``
over 32-bit ``ifSpeed``, filtering SNMPv2 sentinel types, and isolating
Net-SNMP sessions inside ``ProcessPoolExecutor`` workers.

In our next post, we will rotate to `ezsnmp_data_logger
<https://github.com/carlkidcrypto/ezsnmp_data_logger>`_, exploring how to
persist normalized multi-vendor interface telemetry into SQLite and
TimescaleDB pipelines.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
