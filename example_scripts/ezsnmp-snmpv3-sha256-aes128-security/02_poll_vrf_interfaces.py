#!/usr/bin/env python3
"""Example script for: Securing SNMPv3 Telemetry: SHA-256 & AES-128 with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-snmpv3-sha256-aes128-security.html
"""

import os
from typing import Dict
from ezsnmp import Session
from ezsnmp.exceptions import ConnectionError, GenericError, TimeoutError

OID_IF_DESCR = "1.3.6.1.2.1.2.2.1.2"

def poll_vrf_interfaces(host: str, vrf_context: str) -> Dict[str, str]:
    interfaces: Dict[str, str] = {}

    try:
        with Session(
            hostname=host,
            version=3,
            security_level="authPriv",
            security_username=os.environ.get("SNMPV3_USER", "netops_ro"),
            auth_protocol="SHA256",
            auth_passphrase=os.environ.get("SNMPV3_AUTH_PASS", "AuthPassphrase123!"),
            privacy_protocol="AES",
            privacy_passphrase=os.environ.get("SNMPV3_PRIV_PASS", "PrivPassphrase123!"),
            context_name=vrf_context,
            timeout=3,
            retries=2,
            set_max_repeaters_to_num=25,
        ) as session:
            for var in session.bulk_walk(OID_IF_DESCR):
                if var.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                    interfaces[var.index] = var.value
    except (TimeoutError, ConnectionError, GenericError) as err:
        print(f"[-] VRF '{vrf_context}' walk failed on {host}: {err}")

    return interfaces
