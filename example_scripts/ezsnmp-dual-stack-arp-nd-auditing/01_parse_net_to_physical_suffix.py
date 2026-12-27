#!/usr/bin/env python3
"""Example script for: Auditing Dual-Stack ARP and ND Tables with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-dual-stack-arp-nd-auditing.html
"""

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
        octets = rest[1:17] if len(rest) == 17 and rest[0] == 16 else rest[:16]
        if len(octets) != 16:
            return None
        ip_str = str(ipaddress.IPv6Address(bytes(octets)))
        return if_index, ip_str, 6

    return None
