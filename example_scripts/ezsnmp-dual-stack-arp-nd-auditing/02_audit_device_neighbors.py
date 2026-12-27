#!/usr/bin/env python3
"""Example script for: Auditing Dual-Stack ARP and ND Tables with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-dual-stack-arp-nd-auditing.html
"""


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
            parsed = parse_net_to_physical_suffix(OID_PHYS_ADDR, full_numeric_oid(res))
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
            parsed = parse_net_to_physical_suffix(OID_ENTRY_TYPE, full_numeric_oid(res))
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
