#!/usr/bin/env python3
"""Example script for: Spatial Grid Aggregation & Coverage Auditing
Source: https://carlkidcrypto.github.io/blog/purpleair-api-spatial-grid-coverage-audit.html
"""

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
