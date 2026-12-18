#!/usr/bin/env python3
"""Example script for: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-multivendor-ifmib-normalization.html
"""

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
