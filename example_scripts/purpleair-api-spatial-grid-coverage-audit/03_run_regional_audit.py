#!/usr/bin/env python3
"""Example script for: Spatial Grid Aggregation & Coverage Auditing
Source: https://carlkidcrypto.github.io/blog/purpleair-api-spatial-grid-coverage-audit.html
"""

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
