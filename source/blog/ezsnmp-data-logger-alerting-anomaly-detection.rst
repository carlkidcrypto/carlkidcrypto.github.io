.. meta::
   :description: Collecting SNMP counters into SQLite or TimescaleDB with `ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ gives you a durable...
   :keywords: Ezsnmp, Ezsnmp_Data_Logger, Timescaledb, Alerting, Anomaly, Python, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Automated Alerting & Anomaly Detection with ezsnmp_data_logger
   :property=og:description: Collecting SNMP counters into SQLite or TimescaleDB with `ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ gives you a durable...
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-alerting-anomaly-detection.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Automated Alerting & Anomaly Detection with ezsnmp_data_logger
   :name=twitter:description: Collecting SNMP counters into SQLite or TimescaleDB with `ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ gives you a durable...
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

==============================================================
Automated Alerting & Anomaly Detection with ezsnmp_data_logger
==============================================================

.. note::

   * **Published:** December 5, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `Ezsnmp` • `Ezsnmp_Data_Logger` • `Timescaledb` • `Alerting` • `Anomaly` • `Python`

Collecting SNMP counters into SQLite or TimescaleDB with
`ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_
gives you a durable historical record of interface utilization, errors, and
device uptime. Yet passive dashboards only help after a user reports an
outage. To catch failing optics, saturated WAN uplinks, or duplex mismatches
proactively, your pipeline needs automated alerting.

However, naive threshold alerts on raw SNMP counters generate constant noise:

- **Reboot False Positives**: When a switch reboots, 64-bit counters reset to
  zero, producing negative deltas if your query does not check ``sysUpTime.0``.
- **Alert Storms**: Firing a Slack or webhook notification on every 60-second
  poll while a link sits at 85% utilization floods on-call channels.
- **Clock Drift in Cooldowns**: Comparing wall-clock timestamps for alert
  suppression can misfire during NTP step adjustments or DST transitions.

In this tutorial, we will write reboot-safe TimescaleDB anomaly queries for
interface saturation and error-rate spikes, implement monotonic cooldown
deduplication in Python with ``pg8000``, and dispatch structured Slack/webhook
alerts.

Designing Reboot-Safe Saturation & Error Queries
================================================

In PostgreSQL/TimescaleDB, use ``LAG()`` window functions to compute positive
byte and error rates across consecutive polls while filtering out counter resets
(``delta_uptime >= 0`` and ``delta_in >= 0``):

.. code-block:: sql

    WITH deltas AS (
        SELECT
            time_stamp,
            host,
            if_descr,
            in_octets - LAG(in_octets) OVER w AS d_in,
            out_octets - LAG(out_octets) OVER w AS d_out,
            sys_uptime_cs - LAG(sys_uptime_cs) OVER w AS d_up,
            EXTRACT(
                EPOCH FROM (time_stamp - LAG(time_stamp) OVER w)
            ) AS d_sec
        FROM snmp_interface_counters
        WHERE time_stamp >= NOW() - INTERVAL '15 minutes'
        WINDOW w AS (PARTITION BY host, if_index ORDER BY time_stamp)
    )
    SELECT
        host,
        if_descr,
        ROUND(((d_in * 8.0 / NULLIF(d_sec, 0)) / 1e6)::numeric, 2) AS rx_mbps,
        ROUND(((d_out * 8.0 / NULLIF(d_sec, 0)) / 1e6)::numeric, 2) AS tx_mbps
    FROM deltas
    WHERE d_in >= 0
      AND d_out >= 0
      AND d_up >= 0
      AND d_sec > 0
      AND time_stamp >= NOW() - INTERVAL '3 minutes';

Note that 60-second SNMP polling measures interval-average throughput, not
sub-second microbursts—pair utilization alerts with ``DIFFSERV-MIB`` or
``ifInErrors``/``ifOutDiscards`` checks to detect queue drops early.

Implementing Monotonic Cooldown Alerting in Python
==================================================

To prevent alert storms, track each ``(host, if_descr)`` alert key using
``time.monotonic()`` so notifications respect a strict cooldown window (for
example, 15 minutes) regardless of NTP clock adjustments:

.. code-block:: python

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

        query = '''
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
        '''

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

📥 `Download this script: evaluate_saturation_alerts.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-data-logger-alerting-anomaly-detection/evaluate_saturation_alerts.py>`_

Rolling Z-Score Anomaly Detection
=================================

Static Mbps thresholds miss subtle degradations—such as a backup link climbing
from a 20 Mbps baseline to 180 Mbps during business hours. By comparing the
latest 5-minute window against a 7-day rolling mean and standard deviation
(``AVG`` and ``STDDEV``) over the same hour of day, you catch behavioral
anomalies without manual per-port tuning.

Production Alerting Best Practices
==================================

1. **Require Two Consecutive Breaches**:

   - Trigger pages only when two consecutive polling intervals exceed your
     threshold, filtering single-poll SNMP retry jitter.

2. **Monitor Collector Heartbeats**:

   - Alert if ``MAX(time_stamp)`` for any critical core router falls more than
     3 minutes behind ``NOW()``, catching silent collector or ACL failures.

3. **Include Direct Grafana Links**:

   - Embed the host and interface query parameters in webhook payloads so
     engineers jump straight to the affected chart.

Summary & What's Next
=====================

Combining reboot-safe TimescaleDB ``LAG()`` queries with ``time.monotonic()``
cooldowns turns `ezsnmp_data_logger
<https://github.com/carlkidcrypto/ezsnmp_data_logger>`_ into a proactive,
low-noise network alerting engine.

In our next blog post, we will rotate to `shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, exploring how to
integrate automated security scanning (Dependabot, CodeQL, and ``pip-audit``)
across multi-repository GitHub Actions pipelines.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
