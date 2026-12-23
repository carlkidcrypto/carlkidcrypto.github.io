.. meta::
   :description: Partition regional PurpleAir bounding boxes into uniform grid cells to audit sensor density, staleness, and trusted PM2.5 coverage with purpleair_api.
   :keywords: purpleair_api, Geospatial, Air Quality, Python, Monitoring, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Spatial Grid Aggregation & Coverage Auditing
   :property=og:description: Partition regional PurpleAir bounding boxes into uniform grid cells to audit sensor density, staleness, and trusted PM2.5 coverage with purpleair_api.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-api-spatial-grid-coverage-audit.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Spatial Grid Aggregation & Coverage Auditing
   :name=twitter:description: Partition regional PurpleAir bounding boxes into uniform grid cells to audit sensor density, staleness, and trusted PM2.5 coverage with purpleair_api.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Spatial Grid Aggregation & Coverage Auditing
============================================================

.. note::

   * **Published:** December 13, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `Purpleair_Api` • `Geospatial` • `Air-Quality` • `Python` • `Monitoring`

Querying a single large geographic bounding box in `purpleair_api
<https://github.com/carlkidcrypto/purpleair_api>`_ works well for a single
city, but regional monitoring across an entire state or airshed introduces two
problems: **uneven sensor clustering** (hundreds of downtown sensors masking
rural blind spots) and **payload bloat** when every field is fetched at once.

Partitioning a region into uniform latitude/longitude grid cells lets you
audit sensor density cell by cell, flag stale or low-confidence monitors, and
compute spatially balanced PM2.5 summaries.

In this guide, we will build a spatial grid aggregator and coverage auditor
using ``PurpleAirReadAPI.request_multiple_sensors_data()`` with proper
rate-limit pacing and ``PurpleAirAPIError`` handling.

Why Partition Bounding Boxes into Grid Cells?
=============================================

Subdividing a regional bounding box ``(nwlng, nwlat, selng, selat)`` into an
``M x N`` grid provides three immediate operational benefits:

1. **Blind-Spot Detection**:

   - Computing a regional mean across 200 sensors hides empty agricultural or
     wildfire-corridor cells that have zero active monitors.

2. **Predictable Request Budgets**:

   - Requesting only the six fields needed for coverage auditing
     (``sensor_index`` is always returned automatically by PurpleAir) keeps
     PurpleAir API point consumption low and response payloads compact.

3. **Isolated Fault Handling**:

   - Catching ``PurpleAirAPIError`` per grid cell allows a regional sweep to
     log and retry a single failed tile without discarding the rest of the map.

Building the Spatial Grid Generator
===================================

In PurpleAir's coordinate convention, ``nwlat > selat`` (north is more
positive) and ``nwlng < selng`` (west is more negative in the Western
Hemisphere). We can represent each tile as a lightweight ``dataclass``:

.. code-block:: python

    from dataclasses import dataclass


    @dataclass(frozen=True)
    class GridCell:
        row: int
        col: int
        nwlng: float
        nwlat: float
        selng: float
        selat: float

        @property
        def cell_id(self) -> str:
            return f"r{self.row}_c{self.col}"


    def build_grid(
        nwlng: float,
        nwlat: float,
        selng: float,
        selat: float,
        rows: int,
        cols: int,
    ) -> list[GridCell]:
        """Subdivide a bounding box into rows x cols uniform tiles."""
        lat_step = (nwlat - selat) / rows
        lng_step = (selng - nwlng) / cols
        cells: list[GridCell] = []

        for r in range(rows):
            cell_nwlat = nwlat - r * lat_step
            cell_selat = cell_nwlat - lat_step
            for c in range(cols):
                cell_nwlng = nwlng + c * lng_step
                cell_selng = cell_nwlng + lng_step
                cells.append(
                    GridCell(
                        row=r,
                        col=c,
                        nwlng=round(cell_nwlng, 5),
                        nwlat=round(cell_nwlat, 5),
                        selng=round(cell_selng, 5),
                        selat=round(cell_selat, 5),
                    )
                )
        return cells

📥 `Download this script: 01_cell_id.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-spatial-grid-coverage-audit/01_cell_id.py>`_

Querying Cells with ``PurpleAirReadAPI``
========================================

Use ``PurpleAirReadAPI`` with ``location_type=0`` (outdoor sensors only) so
indoor monitors do not skew ambient regional coverage. Pace consecutive calls
with ``time.monotonic()`` so inter-request spacing stays at or above 1.2
seconds regardless of NTP clock adjustments:

.. code-block:: python

    import time
    from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
    from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI

    AUDIT_FIELDS = (
        "name,latitude,longitude,last_seen,confidence,pm2.5_atm"
    )


    def fetch_cell_sensors(
        client: PurpleAirReadAPI,
        cell: GridCell,
    ) -> list[dict]:
        """Fetch outdoor sensors inside one grid cell."""
        payload = client.request_multiple_sensors_data(
            fields=AUDIT_FIELDS,
            nwlng=cell.nwlng,
            nwlat=cell.nwlat,
            selng=cell.selng,
            selat=cell.selat,
            location_type=0,
        )
        if not payload:
            return []
        field_names = payload.get("fields", [])
        raw_rows = payload.get("data", [])
        return [dict(zip(field_names, row)) for row in raw_rows]

📥 `Download this script: 02_fetch_cell_sensors.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-spatial-grid-coverage-audit/02_fetch_cell_sensors.py>`_

Notice ``dict(zip(field_names, row))``. PurpleAir's multi-sensor endpoint
returns columnar ``fields`` and ``data`` arrays, so zipping them into
dictionaries keeps downstream auditing readable and resilient to field order.

Auditing Density, Staleness & Trusted PM2.5
===========================================

For each cell, classify sensors as **active** (seen within the last 30 minutes)
and **trusted** (``confidence >= 80`` with a non-null ``pm2.5_atm`` reading).
Cells with zero trusted sensors are flagged as ``blind_spot``, cells with 1–2
trusted sensors as ``sparse``, and cells with 3 or more as ``healthy``:

.. code-block:: python

    @dataclass
    class CellAuditReport:
        cell_id: str
        total_sensors: int
        active_sensors: int
        trusted_sensors: int
        stale_sensors: int
        mean_pm25: float | None
        coverage_status: str


    def audit_cell(
        cell: GridCell,
        sensors: list[dict],
        now_utc: int,
        max_age_s: int = 1800,
    ) -> CellAuditReport:
        active = 0
        stale = 0
        trusted_pm: list[float] = []

        for s in sensors:
            last_seen = s.get("last_seen") or 0
            if (now_utc - int(last_seen)) <= max_age_s:
                active += 1
                conf = s.get("confidence")
                pm = s.get("pm2.5_atm")
                if conf is not None and conf >= 80 and pm is not None:
                    trusted_pm.append(float(pm))
            else:
                stale += 1

        trusted_count = len(trusted_pm)
        if trusted_count == 0:
            status = "blind_spot"
        elif trusted_count < 3:
            status = "sparse"
        else:
            status = "healthy"

        mean_pm = (
            round(sum(trusted_pm) / trusted_count, 2)
            if trusted_pm
            else None
        )
        return CellAuditReport(
            cell_id=cell.cell_id,
            total_sensors=len(sensors),
            active_sensors=active,
            trusted_sensors=trusted_count,
            stale_sensors=stale,
            mean_pm25=mean_pm,
            coverage_status=status,
        )


    def run_regional_audit(
        api_read_key: str,
        cells: list[GridCell],
        min_delay_s: float = 1.2,
    ) -> list[CellAuditReport]:
        client = PurpleAirReadAPI(api_read_key=api_read_key)
        reports: list[CellAuditReport] = []
        last_req = 0.0

        for cell in cells:
            elapsed = time.monotonic() - last_req
            if last_req > 0.0 and elapsed < min_delay_s:
                time.sleep(min_delay_s - elapsed)

            last_req = time.monotonic()
            try:
                sensors = fetch_cell_sensors(client, cell)
                reports.append(
                    audit_cell(cell, sensors, now_utc=int(time.time()))
                )
            except PurpleAirAPIError as exc:
                print(f"Cell {cell.cell_id} failed: {exc}")
                reports.append(
                    CellAuditReport(
                        cell_id=cell.cell_id,
                        total_sensors=0,
                        active_sensors=0,
                        trusted_sensors=0,
                        stale_sensors=0,
                        mean_pm25=None,
                        coverage_status="error",
                    )
                )
        return reports

📥 `Download this script: 03_run_regional_audit.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-spatial-grid-coverage-audit/03_run_regional_audit.py>`_

Operational Tips for Spatial Audits
===================================

1. **Avoid Overlapping Cell Edges**:

   - If you run strict sensor counts across adjacent cells, treat north/west
     edges as inclusive and south/east edges as exclusive so sensors sitting
     on exact boundaries are never double-counted.

2. **Filter Indoor Units Explicitly**:

   - Always pass ``location_type=0`` when auditing outdoor airsheds; omitting
     it mixes indoor sensors into ambient averages.

3. **Track Stale Sensor Ratios**:

   - A cell with five total sensors and four stale units is functionally a
     ``sparse`` or ``blind_spot`` cell during a wildfire event.

Summary & What's Next
=====================

Subdividing regional bounding boxes into ``GridCell`` tiles, zipping columnar
``PurpleAirReadAPI.request_multiple_sensors_data()`` responses, and auditing
staleness alongside ``confidence >= 80`` gives air-quality teams clear
visibility into both PM2.5 hotspots and monitoring blind spots.

In our next post, we will rotate to `purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_, exploring how to
build automated daily CSV and Parquet archival exports from TimescaleDB
hypertables.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
