.. meta::
   :description: Correlate IPv4 ARP and IPv6 Neighbor Discovery entries to MAC addresses and switch ports using ezsnmp, IP-MIB ipNetToPhysicalTable, and bytes.fromhex().
   :keywords: ezsnmp, IP-MIB, ipNetToPhysicalTable, ARP, Neighbor Discovery, IPv6, SNMP, network automation, ProcessPoolExecutor
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Auditing Dual-Stack ARP and ND Tables with ezsnmp
   :property=og:description: Correlate IPv4 ARP and IPv6 Neighbor Discovery entries to MAC addresses and switch ports using ezsnmp, IP-MIB ipNetToPhysicalTable, and bytes.fromhex().
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-dual-stack-arp-nd-auditing.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Auditing Dual-Stack ARP and ND Tables with ezsnmp
   :name=twitter:description: Correlate IPv4 ARP and IPv6 Neighbor Discovery entries to MAC addresses and switch ports using ezsnmp, IP-MIB ipNetToPhysicalTable, and bytes.fromhex().
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Auditing Dual-Stack ARP and ND Tables with ezsnmp
============================================================

.. note::

   * **Published:** December 18, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** ``ezsnmp`` • ``IP-MIB`` • ``ARP`` • ``IPv6``

Why ``ipNetToPhysicalTable`` Replaces Legacy ARP Walks
======================================================

Historically, network automation scripts polled ``ipNetToMediaTable``
(RFC 1213 / RFC 2011) to map IPv4 addresses to MAC addresses. That table only
supports 32-bit IPv4 addresses, leaving IPv6 Neighbor Discovery (ND) caches
invisible—or forcing engineers to parse vendor-specific CLI output.

RFC 4293 introduced ``ipNetToPhysicalTable`` (``1.3.6.1.2.1.4.35``) in
**IP-MIB** to unify IPv4 ARP and IPv6 Neighbor Discovery into a single
address-family-agnostic table. Using `ezsnmp
<https://github.com/carlkidcrypto/ezsnmp>`_, you can walk
``ipNetToPhysicalTable`` with ``bulk_walk()``, decode binary MAC addresses
with ``bytes.fromhex()``, and correlate neighbor entries to physical switch
ports in one pass.

Anatomy of ``ipNetToPhysicalTable`` Indices
===========================================

Every row in ``ipNetToPhysicalTable`` is keyed by a three-part composite
index:

.. code-block:: text

   [ifIndex].[ipNetToPhysicalNetAddressType].[ipNetToPhysicalNetAddress]

1. **``ifIndex``**:

   The Layer 3 interface index (for example, an SVI or routed subinterface)
   matching ``IF-MIB::ifName``.

2. **``ipNetToPhysicalNetAddressType`` (``InetAddressType``)**:

   ``1`` for IPv4 (``ipv4``) and ``2`` for IPv6 (``ipv6``).

3. **``ipNetToPhysicalNetAddress`` (``InetAddress``)**:

   Encoded as a length-prefixed octet sequence in standard SNMP table indexing:
   ``4.a.b.c.d`` for IPv4, or ``16.<16 decimal octets>`` for IPv6. Because
   ``ezsnmp`` splits the trailing component of numeric OIDs into ``res.index``
   (and symbolic MIB output may render quoted address strings), enabling
   ``print_oids_numerically=True`` on ``Session(...)`` and reconstructing the
   full numeric OID from ``res.oid`` and ``res.index`` is the safest
   cross-vendor approach.

Key Columns to Poll
-------------------

When auditing dual-stack neighbor tables, three ``ipNetToPhysicalTable``
columns (paired with ``IF-MIB::ifName``) give you complete visibility:

* ``ipNetToPhysicalPhysAddress`` (``1.3.6.1.2.1.4.35.1.4``): Neighbor MAC
  address, typically formatted by Net-SNMP as a ``Hex-STRING`` such as
  ``"00 1A 2B 3C 4D 5E"``.
* ``ipNetToPhysicalType`` (``1.3.6.1.2.1.4.35.1.6``): Entry origin—``3``
  (``dynamic``), ``4`` (``static``), or ``5`` (``local``).
* ``ipNetToPhysicalState`` (``1.3.6.1.2.1.4.35.1.7``): Neighbor reachability
  state—``1`` (``reachable``), ``2`` (``stale``), ``3`` (``delay``), ``4``
  (``probe``), or ``7`` (``incomplete``).

Decoding Composite Indices and ``Hex-STRING`` MACs
==================================================

In ``ezsnmp``, configure ``print_enums_numerically=True``,
``print_oids_numerically=True``, and ``set_max_repeaters_to_num=25`` on
``Session(...)``, then call ``session.bulk_walk(oid)`` (never pass
``max_repetitions=`` directly to ``bulk_walk()``). Also check ``res.type`` for
``NOSUCHOBJECT``, ``NOSUCHINSTANCE``, and ``ENDOFMIBVIEW`` before processing
values.

To decode MAC addresses from ``Hex-STRING`` output, strip whitespace and call
``bytes.fromhex()`` rather than ``.encode("latin1")``:

.. code-block:: python

   from dataclasses import dataclass
   import ipaddress
   from ezsnmp import Session
   from ezsnmp.exceptions import GenericError, TimeoutError

   OID_PHYS_ADDR = ".1.3.6.1.2.1.4.35.1.4"
   OID_ENTRY_TYPE = ".1.3.6.1.2.1.4.35.1.6"
   OID_ENTRY_STATE = ".1.3.6.1.2.1.4.35.1.7"
   OID_IF_NAME = ".1.3.6.1.2.1.31.1.1.1.1"
   SENTINELS = {"NOSUCHOBJECT", "NOSUCHINSTANCE", "ENDOFMIBVIEW"}


   @dataclass
   class NeighborEntry:
       if_index: int
       if_name: str
       ip_address: str
       ip_version: int
       mac_address: str
       entry_type: int
       state: int


   def decode_mac(raw_value: str) -> str:
       text = raw_value.strip()
       if ":" in text and len(text.split(":")) == 6:
           cleaned = "".join(part.zfill(2) for part in text.split(":"))
       else:
           cleaned = text.replace(" ", "").replace("-", "")
       if len(cleaned) == 12:
           try:
               raw_bytes = bytes.fromhex(cleaned)
               return ":".join(f"{b:02x}" for b in raw_bytes)
           except ValueError:
               return text
       return text


   def full_numeric_oid(res) -> str:
       return f"{res.oid}.{res.index}" if res.index else res.oid


   def parse_net_to_physical_suffix(
       base_oid: str, full_oid: str
   ) -> tuple[int, str, int] | None:
       prefix = base_oid.lstrip(".") + "."
       oid_norm = full_oid.lstrip(".")
       if not oid_norm.startswith(prefix):
           return None
       parts = [int(p) for p in oid_norm[len(prefix) :].split(".") if p]
       if len(parts) < 3:
           return None

       if_index = parts[0]
       addr_type = parts[1]
       rest = parts[2:]

       if addr_type == 1:
           octets = rest[1:5] if len(rest) == 5 and rest[0] == 4 else rest[:4]
           if len(octets) != 4:
               return None
           ip_str = str(ipaddress.IPv4Address(bytes(octets)))
           return if_index, ip_str, 4

       if addr_type == 2:
           octets = (
               rest[1:17] if len(rest) == 17 and rest[0] == 16 else rest[:16]
           )
           if len(octets) != 16:
               return None
           ip_str = str(ipaddress.IPv6Address(bytes(octets)))
           return if_index, ip_str, 6

       return None

📥 `Download this script: 01_parse_net_to_physical_suffix.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-dual-stack-arp-nd-auditing/01_parse_net_to_physical_suffix.py>`_

Notice how ``parse_net_to_physical_suffix()`` strips the base column OID and
handles both length-prefixed (``4.a.b.c.d`` / ``16.<octets>``) and
unprefixed octet suffixes cleanly.

Correlating Neighbors and Detecting Anomalies
=============================================

Once we can parse composite indices and normalize MACs, we can walk the three
``ipNetToPhysicalTable`` columns plus ``ifName`` inside a ``with Session(...)``
context manager. Because independent column walks execute sequentially and are
not atomic during active ARP/ND churn, we merge rows by ``(if_index, ip_str)``
and fill missing optional columns safely:

.. code-block:: python

   def safe_int(val: str, default: int = -1) -> int:
       try:
           return int(str(val).strip())
       except ValueError:
           return default


   def audit_device_neighbors(
       hostname: str,
       security_username: str,
       auth_passphrase: str,
       privacy_passphrase: str,
       security_engine_id: str = "",
   ) -> list[NeighborEntry]:
       if_names: dict[int, str] = {}
       rows: dict[tuple[int, str], dict] = {}

       with Session(
           hostname=hostname,
           version=3,
           security_level="authPriv",
           security_username=security_username,
           security_engine_id=security_engine_id,
           auth_protocol="SHA256",
           auth_passphrase=auth_passphrase,
           privacy_protocol="AES",
           privacy_passphrase=privacy_passphrase,
           print_enums_numerically=True,
           print_oids_numerically=True,
           set_max_repeaters_to_num=25,
       ) as session:
           for res in session.bulk_walk(OID_IF_NAME):
               if res.type in SENTINELS:
                   continue
               idx = safe_int(res.index)
               if idx >= 0:
                   if_names[idx] = str(res.value)

           for res in session.bulk_walk(OID_PHYS_ADDR):
               if res.type in SENTINELS:
                   continue
               parsed = parse_net_to_physical_suffix(
                   OID_PHYS_ADDR, full_numeric_oid(res)
               )
               if parsed is None:
                   continue
               if_idx, ip_str, ip_ver = parsed
               rows[(if_idx, ip_str)] = {
                   "ip_version": ip_ver,
                   "mac": decode_mac(str(res.value)),
                   "type": -1,
                   "state": -1,
               }

           for res in session.bulk_walk(OID_ENTRY_TYPE):
               if res.type in SENTINELS:
                   continue
               parsed = parse_net_to_physical_suffix(
                   OID_ENTRY_TYPE, full_numeric_oid(res)
               )
               if parsed and (parsed[0], parsed[1]) in rows:
                   rows[(parsed[0], parsed[1])]["type"] = safe_int(res.value)

           for res in session.bulk_walk(OID_ENTRY_STATE):
               if res.type in SENTINELS:
                   continue
               parsed = parse_net_to_physical_suffix(
                   OID_ENTRY_STATE, full_numeric_oid(res)
               )
               if parsed and (parsed[0], parsed[1]) in rows:
                   rows[(parsed[0], parsed[1])]["state"] = safe_int(res.value)

       return [
           NeighborEntry(
               if_index=if_idx,
               if_name=if_names.get(if_idx, f"ifIndex-{if_idx}"),
               ip_address=ip_str,
               ip_version=data["ip_version"],
               mac_address=data["mac"],
               entry_type=data["type"],
               state=data["state"],
           )
           for (if_idx, ip_str), data in rows.items()
       ]

📥 `Download this script: 02_audit_device_neighbors.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-dual-stack-arp-nd-auditing/02_audit_device_neighbors.py>`_

Scaling Fleet Audits with ``ProcessPoolExecutor``
=================================================

Net-SNMP maintains process-global C state protected by internal mutexes, so
high-throughput fleet audits should use ``ProcessPoolExecutor`` with one
``Session`` per worker process rather than spawning dozens of threads inside a
single Python process.

Remember also that ``ezsnmp`` defaults to ``timeout=1`` and ``retries=3``
(~4-second wait budget), and per RFC 3414, invalid SNMPv3 credentials are
silently dropped by agents and surface as ``TimeoutError``:

.. code-block:: python

   from concurrent.futures import ProcessPoolExecutor, as_completed
   from importlib.metadata import version


   def poll_worker(target: dict) -> tuple[str, list[NeighborEntry] | str]:
       host = target["hostname"]
       try:
           entries = audit_device_neighbors(**target)
           return host, entries
       except TimeoutError as exc:
           return host, f"timeout (unreachable or bad v3 creds): {exc}"
       except GenericError as exc:
           return host, f"snmp error: {exc}"


   def audit_fleet(targets: list[dict], max_workers: int = 4) -> None:
       print(f"Auditing {len(targets)} devices with ezsnmp {version('ezsnmp')}")
       with ProcessPoolExecutor(max_workers=max_workers) as pool:
           futures = [pool.submit(poll_worker, t) for t in targets]
           for fut in as_completed(futures):
               host, result = fut.result()
               if isinstance(result, str):
                   print(f"[ERROR] {host}: {result}")
                   continue
               incomplete = [e for e in result if e.state == 7]
               v6_count = sum(1 for e in result if e.ip_version == 6)
               print(
                   f"[OK] {host}: {len(result)} entries "
                   f"({v6_count} IPv6, {len(incomplete)} incomplete)"
               )

📥 `Download this script: 03_audit_fleet.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-dual-stack-arp-nd-auditing/03_audit_fleet.py>`_

Notice how we inspect ``version("ezsnmp")`` via ``importlib.metadata`` (since
``ezsnmp`` does not expose ``__version__``) and flag ``state == 7``
(``incomplete``) entries—an early indicator of scanning activity, blackholed
subnets, or broken Neighbor Solicitation reachability.

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/ezsnmp on GitHub <https://github.com/carlkidcrypto/ezsnmp>`_
* **PyPI Distribution**:
  `ezsnmp on PyPI <https://pypi.org/project/ezsnmp/>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
