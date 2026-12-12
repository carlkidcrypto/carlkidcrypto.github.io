.. meta::
   :description: Implement US EPA Barkjohn et al. and wildfire smoke piecewise PM2.5 calibration equations and 2024 AQI calculations in Python with purpleair_api.
   :keywords: PurpleAir, purpleair_api, Python, US EPA, PM2.5 Calibration, Wildfire Smoke, AQI, Air Quality
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Building EPA & Wildfire Smoke Calibration Pipelines with purpleair_api
   :property=og:description: Implement US EPA Barkjohn et al. and wildfire smoke piecewise PM2.5 calibration equations and 2024 AQI calculations in Python with purpleair_api.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-api-epa-wildfire-calibration.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Building EPA & Wildfire Smoke Calibration Pipelines with purpleair_api
   :name=twitter:description: Implement US EPA Barkjohn et al. and wildfire smoke piecewise PM2.5 calibration equations and 2024 AQI calculations in Python with purpleair_api.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

======================================================================
Building EPA & Wildfire Smoke Calibration Pipelines with purpleair_api
======================================================================

.. note::

   * **Published:** December 7, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `PurpleAir` • `Python` • `EPA` • `Calibration` • `Wildfire` • `Air-Quality`

Raw Plantower laser particle counters inside PurpleAir monitors tend to
overestimate ambient PM2.5 mass concentrations—especially under high relative
humidity (hygroscopic particle growth) and dense wildfire smoke plumes. Without
calibration, a raw reading can easily overstate health risks compared to
federal regulatory monitors.

The US Environmental Protection Agency (EPA) developed nationwide correction
equations (Barkjohn et al., 2021 and 2022) that adjust raw ``cf=1`` readings
using the sensor's measured relative humidity (RH) and a quadratic extension for
extreme smoke events.

Using `purpleair_api <https://github.com/carlkidcrypto/purpleair_api>`_
(published on PyPI as `purpleair-api
<https://pypi.org/project/purpleair-api/>`_), you can fetch ``pm2.5_cf_1``,
``pm2.5_atm``, and ``humidity`` directly from ``PurpleAirReadAPI`` and apply
reproducible calibration pipelines in pure Python.

In this tutorial, we will compare ``cf=1`` versus ``atm`` channels, implement
the US EPA and extreme wildfire smoke piecewise equations, and build a
calibrated group-polling pipeline.

Understanding ``cf=1`` vs. ``atm`` Telemetry Fields
===================================================

Plantower PMS5003 sensors emit two distinct PM2.5 mass series:

- **``pm2.5_cf_1`` (Calibration Factor = 1)**: Raw particle counts converted to
  mass concentration using indoor laboratory assumptions. Most US EPA
  nationwide equations (including Barkjohn et al.) operate directly on
  ``pm2.5_cf_1``.
- **``pm2.5_atm`` (Atmospheric)**: Applies Plantower's proprietary outdoor
  atmospheric scaling factor above ~25 ug/m3.

Note also that PurpleAir's internal ``humidity`` sensor runs slightly warmer
than ambient air due to Wi-Fi chip self-heating, which the EPA regression
coefficients already account for empirically.

The US EPA & Wildfire Smoke Equations
=====================================

For typical ambient conditions and moderate smoke (``PA_cf1 <= 343 ug/m3``),
the Barkjohn et al. (2021) US-wide correction equation is:

.. code-block:: text

    PM2.5_corrected = 0.524 * PA_cf1 - 0.0862 * RH + 5.75

During extreme wildfire smoke episodes (``PA_cf1 > 343 ug/m3``), the linear
term underpredicts reference monitors as optical sensors saturate. The EPA
applies a quadratic fit (and clamps negative low-end values to ``0.0``):

.. code-block:: text

    PM2.5_smoke = 0.46 * PA_cf1 + 3.93e-4 * (PA_cf1 ** 2) + 2.97

Implementing the Calibration Pipeline with purpleair_api
========================================================

Below is a complete calibration module that queries a sensor group via
``PurpleAirReadAPI.request_members_data()``, validates channel confidence,
applies the EPA piecewise correction (with a 50% RH fallback if a humidity
sensor fails), and computes the 2024 US EPA AQI using EPA's 1-decimal
truncation rule:

.. code-block:: python

    import math
    import os
    from typing import Any, Dict, List

    from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
    from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

    CALIBRATION_FIELDS = [
        "name",
        "pm2.5_cf_1",
        "pm2.5_atm",
        "humidity",
        "confidence",
    ]
    FALLBACK_RH = 50.0


    def apply_epa_correction(pm25_cf1: float, rh: float) -> float:
        """Apply US EPA Barkjohn et al. correction with smoke extension."""
        rh_clamped = max(0.0, min(100.0, rh))

        if pm25_cf1 <= 343.0:
            corrected = (0.524 * pm25_cf1) - (0.0862 * rh_clamped) + 5.75
        else:
            corrected = (0.46 * pm25_cf1) + (3.93e-4 * (pm25_cf1**2)) + 2.97

        return round(max(0.0, corrected), 2)


    def pm25_to_aqi(pm25: float) -> int:
        """Convert calibrated PM2.5 (ug/m3) to 2024 US EPA AQI."""
        breakpoints = [
            (0.0, 9.0, 0, 50),
            (9.1, 35.4, 51, 100),
            (35.5, 55.4, 101, 150),
            (55.5, 125.4, 151, 200),
            (125.5, 225.4, 201, 300),
            (225.5, 325.4, 301, 500),
        ]
        # EPA truncates PM2.5 concentrations to 1 decimal place
        c = math.floor(max(0.0, pm25) * 10.0) / 10.0
        for c_low, c_high, i_low, i_high in breakpoints:
            if c <= c_high:
                aqi = ((i_high - i_low) / (c_high - c_low)) * (c - c_low)
                return round(aqi + i_low)
        return 500


    def fetch_calibrated_group(
        read_key: str, group_id: int
    ) -> List[Dict[str, Any]]:
        client = PurpleAirReadAPI(api_read_key=read_key)
        output: List[Dict[str, Any]] = []

        try:
            resp = client.request_members_data(
                group_id=group_id,
                fields=",".join(CALIBRATION_FIELDS),
            )
        except PurpleAirAPIError as err:
            print(f"[-] PurpleAir API error: {err}")
            return output

        headers = resp.get("fields", [])
        for row in resp.get("data", []):
            rec = dict(zip(headers, row))
            cf1 = rec.get("pm2.5_cf_1")
            rh = rec.get("humidity")
            conf = rec.get("confidence", 100)

            if cf1 is None or conf is None or conf < 80:
                continue

            rh_estimated = rh is None
            effective_rh = FALLBACK_RH if rh_estimated else float(rh)

            calibrated = apply_epa_correction(float(cf1), effective_rh)
            output.append(
                {
                    "name": rec.get("name"),
                    "raw_cf1": cf1,
                    "raw_atm": rec.get("pm2.5_atm"),
                    "humidity": effective_rh,
                    "humidity_estimated": rh_estimated,
                    "epa_pm25": calibrated,
                    "epa_aqi": pm25_to_aqi(calibrated),
                }
            )

        return output


    if __name__ == "__main__":
        key = os.environ["PURPLEAIR_READ_KEY"]
        gid = int(os.environ.get("PURPLEAIR_GROUP_ID", "1234"))
        for station in fetch_calibrated_group(key, gid):
            print(
                f"[+] {station['name']}: raw={station['raw_cf1']} -> "
                f"EPA={station['epa_pm25']} ug/m3 (AQI {station['epa_aqi']})"
            )

📥 `Download this script: fetch_calibrated_group.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-epa-wildfire-calibration/fetch_calibrated_group.py>`_

Best Practices for Calibration Pipelines
========================================

1. **Always Store Raw Telemetry Alongside Calibrated Values**:

   - Calibration equations evolve (such as the 2024 EPA AQI breakpoint update).
     Persist raw ``pm2.5_cf_1``, ``pm2.5_atm``, and ``humidity`` in your
     database so historical archives can be recalibrated without re-querying
     the PurpleAir API.

2. **Handle Missing Humidity Sensors Gracefully**:

   - If a sensor's BME280/BME680 chip fails and ``humidity`` returns ``None``,
     substitute a regional 50% RH fallback (and flag ``humidity_estimated``)
     rather than dropping valid PM2.5 readings or crashing the pipeline.

3. **Gate Calibration on ``confidence >= 80``**:

   - Never feed single-channel degraded sensors into regional AQI averages
     without verifying dual-channel agreement first.

Summary & What's Next
=====================

Applying the Barkjohn et al. US EPA and wildfire smoke equations directly on
`purpleair_api <https://github.com/carlkidcrypto/purpleair_api>`_ ``cf=1`` and
``humidity`` fields aligns low-cost sensor networks with regulatory air quality
monitors.

In our next blog post, we will rotate to `purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_, exploring real-time
particulate spike alerting with PostgreSQL ``LISTEN``/``NOTIFY`` and webhooks.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
