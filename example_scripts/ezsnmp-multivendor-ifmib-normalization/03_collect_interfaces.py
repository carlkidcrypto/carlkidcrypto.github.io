#!/usr/bin/env python3
"""Example script for: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-multivendor-ifmib-normalization.html
"""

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
