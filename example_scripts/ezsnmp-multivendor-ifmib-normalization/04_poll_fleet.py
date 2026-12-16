#!/usr/bin/env python3
"""Example script for: Reconciling Multi-Vendor IF-MIB Quirks with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-multivendor-ifmib-normalization.html
"""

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
