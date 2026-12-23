#!/usr/bin/env python3
"""Example script for: Auditing Dual-Stack ARP and ND Tables with ezsnmp
Source: https://carlkidcrypto.github.io/blog/ezsnmp-dual-stack-arp-nd-auditing.html
"""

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
