#!/usr/bin/env python3
"""Example script for: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-multivendor-ifmib-normalization.html
"""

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
