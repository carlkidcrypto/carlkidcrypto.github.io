#!/usr/bin/env python3
"""Example script for: Securing SNMPv3 Telemetry: SHA-256 & AES-128 with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-snmpv3-sha256-aes128-security.html
"""

from typing import Dict

OID_IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
OID_IP_ADDR_TABLE = "1.3.6.1.2.1.4.20.1.1"


def poll_vrf_interfaces(host: str, vrf_context: str) -> Dict[str, str]:
    session = create_snmpv3_session(host, context_name=vrf_context)
    interfaces: Dict[str, str] = {}

    try:
        for var in session.bulk_walk(OID_IF_DESCR):
            if var.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                interfaces[var.index] = var.value
    except (TimeoutError, ConnectionError, GenericError) as err:
        print(f"[-] VRF '{vrf_context}' walk failed on {host}: {err}")

    return interfaces
