#!/usr/bin/env python3
"""Example script for: Real-Time Particulate Spike Alerting with PostgreSQL LISTEN/NOTIFY
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-postgres-listen-notify-alerts.html
"""

import json
import os
import time
import urllib.request
from typing import Dict

import pg8000.native

COOLDOWN_SECONDS = 900.0  # 15-minute cooldown per sensor
_last_sent: Dict[int, float] = {}


def should_alert(sensor_index: int) -> bool:
    now = time.monotonic()
    prev = _last_sent.get(sensor_index)
    if prev is not None and (now - prev) < COOLDOWN_SECONDS:
        return False
    _last_sent[sensor_index] = now
    return True


def post_webhook(url: str, event: dict) -> None:
    text = (
        f"[SMOKE ALERT] Sensor #{event['sensor_index']}: "
        f"PM2.5 = {event['pm2_5_atm']} ug/m3 at {event['data_time_stamp']}"
    )
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Webhook HTTP {resp.status}")


def run_listener() -> None:
    webhook_url = os.environ["ALERT_WEBHOOK_URL"]
    conn = pg8000.native.Connection(
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ.get("DB_NAME", "airquality"),
    )
    conn.run("LISTEN purpleair_pm25_alerts;")
    print("[*] Listening for PostgreSQL PM2.5 spike notifications...")

    try:
        while True:
            # Poll connection notifications cleanly
            conn.run("SELECT 1;")
            while conn.notifications:
                _pid, _channel, raw_payload = conn.notifications.popleft()
                event = json.loads(raw_payload)
                sid = int(event["sensor_index"])
                if should_alert(sid):
                    post_webhook(webhook_url, event)
                    print(f"[!] Dispatched alert for sensor {sid}")
            time.sleep(2.0)
    finally:
        conn.close()


if __name__ == "__main__":
    run_listener()
