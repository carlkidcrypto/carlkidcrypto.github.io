#!/usr/bin/env python3
"""Example script for: Securing SNMPv3 Telemetry: SHA-256 & AES-128 with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-snmpv3-sha256-aes128-security.html
"""

import os
from ezsnmp import Session
from ezsnmp.exceptions import (
    ConnectionError,
    GenericError,
    TimeoutError,
)

def create_snmpv3_session(
    host: str,
    context_name: str = "",
    security_engine_id: str = "",
) -> Session:
    return Session(
        hostname=host,
        version=3,
        security_level="authPriv",
        security_username=os.environ.get("SNMPV3_USER", "netops_ro"),
        auth_protocol="SHA256",
        auth_passphrase=os.environ.get("SNMPV3_AUTH_PASS", "AuthPassphrase123!"),
        privacy_protocol="AES",
        privacy_passphrase=os.environ.get("SNMPV3_PRIV_PASS", "PrivPassphrase123!"),
        security_engine_id=security_engine_id,
        context_name=context_name,
        timeout=3,
        retries=2,
        set_max_repeaters_to_num=25,
        print_enums_numerically=True,
    )

def fetch_system_identity(host: str) -> None:
    try:
        with create_snmpv3_session(host) as session:
            # Unpack scalar Result tuple from session.get()
            results = session.get(["1.3.6.1.2.1.1.5.0", "1.3.6.1.2.1.1.3.0"])
            sys_name = results[0]
            sys_uptime = results[1]

            if sys_name.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                print(f"[+] {host} -> {sys_name.value} ({sys_uptime.value})")
    except (TimeoutError, ConnectionError, GenericError) as err:
        print(f"[-] SNMPv3 authPriv query failed on {host}: {err}")

if __name__ == "__main__":
    fetch_system_identity("10.0.1.10")
