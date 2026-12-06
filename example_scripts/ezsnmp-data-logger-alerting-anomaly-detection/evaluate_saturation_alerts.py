#!/usr/bin/env python3
"""Example script for: Automated Alerting & Anomaly Detection with ezsnmp_data_logger
Source: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-alerting-anomaly-detection.html
"""

import json
import os
import time
import urllib.request
from typing import Dict, Tuple

import pg8000.native

COOLDOWN_SECONDS = 900.0  # 15-minute suppression window
_last_alert_monotonic: Dict[Tuple[str, str], float] = {}


def should_notify(host: str, iface: str) -> bool:
    now = time.monotonic()
    key = (host, iface)
    prev = _last_alert_monotonic.get(key)
    if prev is not None and (now - prev) < COOLDOWN_SECONDS:
        return False
    _last_alert_monotonic[key] = now
    return True


def send_webhook_alert(webhook_url: str, text: str) -> None:
    payload = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Webhook returned HTTP {resp.status}")


def evaluate_saturation_alerts(threshold_mbps: float = 800.0) -> None:
    conn = pg8000.native.Connection(
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ.get("DB_NAME", "net_telemetry"),
    )
    webhook_url = os.environ["ALERT_WEBHOOK_URL"]

    query = """
        WITH deltas AS (
            SELECT
                time_stamp,
                host,
                if_descr,
                in_octets - LAG(in_octets) OVER w AS d_in,
                sys_uptime_cs - LAG(sys_uptime_cs) OVER w AS d_up,
                EXTRACT(
                    EPOCH FROM (time_stamp - LAG(time_stamp) OVER w)
                ) AS d_sec
            FROM snmp_interface_counters
            WHERE time_stamp >= NOW() - INTERVAL '10 minutes'
            WINDOW w AS (
                PARTITION BY host, if_index ORDER BY time_stamp
            )
        )
        SELECT
            host,
            if_descr,
            ROUND(((d_in * 8.0 / NULLIF(d_sec, 0)) / 1e6)::numeric, 2)
        FROM deltas
        WHERE d_in >= 0 AND d_up >= 0 AND d_sec > 0
          AND time_stamp >= NOW() - INTERVAL '3 minutes'
    """

    try:
        for host, iface, rx_mbps in conn.run(query):
            mbps = float(rx_mbps)
            if mbps >= threshold_mbps and should_notify(host, iface):
                msg = (
                    f"[ALERT] {host} {iface}: "
                    f"RX {mbps:.2f} Mbps >= {threshold_mbps:.0f} Mbps"
                )
                send_webhook_alert(webhook_url, msg)
                print(msg)
    finally:
        conn.close()


if __name__ == "__main__":
    evaluate_saturation_alerts()
