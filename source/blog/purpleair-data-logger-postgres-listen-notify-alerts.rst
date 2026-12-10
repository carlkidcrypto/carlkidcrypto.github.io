.. meta::
   :description: Build real-time PM2.5 particulate spike alerts for purpleair_data_logger using PostgreSQL LISTEN/NOTIFY triggers on pm2_5_fields, pg8000.native, and monotonic cooldowns.
   :keywords: PurpleAir, purpleair_data_logger, PostgreSQL, TimescaleDB, LISTEN, NOTIFY, pg8000, Webhooks, Python
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Real-Time Particulate Spike Alerting with PostgreSQL LISTEN/NOTIFY
   :property=og:description: Build real-time PM2.5 particulate spike alerts for purpleair_data_logger using PostgreSQL LISTEN/NOTIFY triggers on pm2_5_fields, pg8000.native, and monotonic cooldowns.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-data-logger-postgres-listen-notify-alerts.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Real-Time Particulate Spike Alerting with PostgreSQL LISTEN/NOTIFY
   :name=twitter:description: Build real-time PM2.5 particulate spike alerts for purpleair_data_logger using PostgreSQL LISTEN/NOTIFY triggers on pm2_5_fields, pg8000.native, and monotonic cooldowns.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

==================================================================
Real-Time Particulate Spike Alerting with PostgreSQL LISTEN/NOTIFY
==================================================================

.. note::

   * **Published:** December 8, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `PurpleAir` • `PostgreSQL` • `TimescaleDB` • `LISTEN-NOTIFY` • `Webhooks` • `Python`

When `purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_ (published on PyPI
as `purpleair-data-logger
<https://pypi.org/project/purpleair-data-logger/>`_) continuously ingests
air quality readings into PostgreSQL and TimescaleDB, most teams inspect
smoke spikes either via Grafana dashboards or periodic cron-based alert
scripts.

Polling the database every few minutes works for long-term trends, but during
sudden wildfire smoke arrivals or indoor HVAC failures, event-driven alerting
delivers sub-second responsiveness without wasteful ``SELECT`` loops.

PostgreSQL's built-in **``LISTEN`` / ``NOTIFY``** asynchronous messaging
mechanism lets an ``AFTER INSERT`` trigger emit lightweight JSON notifications
the instant a new PurpleAir row in ``pm2_5_fields`` breaches your PM2.5
threshold—allowing a Python listener to dispatch Slack, Discord, or Home
Assistant webhooks immediately.

In this tutorial, we will create a PostgreSQL trigger function using
``pg_notify()``, build a Python ``LISTEN`` daemon using ``pg8000.native`` with
``time.monotonic()`` cooldown deduplication, and discuss TimescaleDB chunk
trigger caveats.

Designing the PostgreSQL Trigger & ``pg_notify`` Function
=========================================================

PostgreSQL's ``pg_notify(channel, payload)`` function sends an asynchronous
message (up to 8,000 bytes) to any connected client listening on ``channel``
once the enclosing ``INSERT`` transaction commits.

In ``purpleair_data_logger``, PM2.5 measurements are written into the
``pm2_5_fields`` hypertable with columns ``data_time_stamp``, ``sensor_index``,
``pm2_5_atm``, ``pm2_5_atm_a``, and ``pm2_5_atm_b`` (while human-readable
station names live in ``station_information_and_status_fields``). Create a
trigger function that checks incoming ``pm2_5_atm`` values against a threshold
(for example, ``35.5 ug/m3``, the US EPA Unhealthy for Sensitive Groups
boundary) and emits a compact JSON payload:

.. code-block:: postgresql

    CREATE OR REPLACE FUNCTION notify_pm25_spike()
    RETURNS trigger AS $$
    DECLARE
        payload JSON;
    BEGIN
        IF NEW.pm2_5_atm IS NOT NULL AND NEW.pm2_5_atm >= 35.5 THEN
            payload := json_build_object(
                'sensor_index', NEW.sensor_index,
                'pm2_5_atm', ROUND(NEW.pm2_5_atm::numeric, 2),
                'pm2_5_atm_a', NEW.pm2_5_atm_a,
                'pm2_5_atm_b', NEW.pm2_5_atm_b,
                'data_time_stamp', NEW.data_time_stamp
            );
            PERFORM pg_notify('purpleair_pm25_alerts', payload::text);
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;

    DROP TRIGGER IF EXISTS trg_purpleair_pm25_spike
    ON pm2_5_fields;

    CREATE TRIGGER trg_purpleair_pm25_spike
    AFTER INSERT ON pm2_5_fields
    FOR EACH ROW
    EXECUTE FUNCTION notify_pm25_spike();

Note that because ``pg_notify()`` fires *after* transaction commit, aborted
or rolled-back inserts never trigger false alerts.

Building the Python Listener & Webhook Dispatcher
=================================================

A dedicated Python worker opens a persistent PostgreSQL connection via
``pg8000.native.Connection`` (which exposes incoming notifications directly on
the ``conn.notifications`` deque), issues ``LISTEN purpleair_pm25_alerts;``,
and forwards qualifying events to your webhook endpoint while enforcing a
per-sensor ``time.monotonic()`` cooldown:

.. code-block:: python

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

📥 `Download this script: run_listener.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-postgres-listen-notify-alerts/run_listener.py>`_

TimescaleDB & Production Best Practices
=======================================

When running ``LISTEN``/``NOTIFY`` over TimescaleDB hypertables:

1. **Attach Triggers to the Parent Hypertable**:

   - Always execute ``CREATE TRIGGER`` on the root hypertable
     (``pm2_5_fields``). TimescaleDB automatically propagates the trigger
     definition to every newly created temporal chunk.

2. **Keep Trigger Logic Lightweight**:

   - Never make HTTP calls inside PostgreSQL triggers. Keep triggers limited to
     a fast threshold check and ``pg_notify()`` so slow external webhooks never
     block ``purpleair_data_logger`` inserts.

3. **Pair with ``time.monotonic()`` Cooldowns**:

   - Because ``LISTEN``/``NOTIFY`` fires on every breaching insert, always
     enforce per-sensor cooldowns using ``time.monotonic()`` in the Python
     consumer to avoid alert floods during multi-hour smoke events.

Summary & What's Next
=====================

PostgreSQL ``LISTEN``/``NOTIFY`` turns `purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_ into a real-time
event source—delivering instant particulate spike alerts with zero polling
overhead and clean decoupling between database writes and webhook delivery.

In our next blog post, we will rotate to `purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_, exploring
performance profiling, memory footprint optimization, and long-running bridge
stability on low-power Raspberry Pi hosts.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
