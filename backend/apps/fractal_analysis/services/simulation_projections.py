"""Server-side projection rendering for the direct simulation FRAKTAL flow (#456).

Reuses the exact pipeline of the study projection export: the same
direction generator (``_compute_directions``), the same dual renderer
(``render_projection_dual_png``) and the same per-image scale rule
(``100 * img_size / (max(bw, bh) * 1.04 * scale_factor_nm)``), so the batch
persisted from a simulation carries the numbers the export→upload path would
have produced for the same views.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

import numpy as np

from apps.simulations.services.params import (
    get_primary_particle_diameter_nm,
    get_scale_factor_nm,
)
from apps.simulations.services.projection import (
    _compute_directions,
    render_projection_dual_png,
)
from apps.simulations.services.projections import (
    build_metadata_json,
    build_projection_filename,
)


@dataclass
class SimulationProjections:
    """Everything the batch analysis needs from one simulation's renders."""

    directions: list[tuple[float, float]]
    presentation_pngs: list[bytes]
    scientific_pngs: list[bytes]
    per_image_scales: list[float]
    filenames: list[str]
    metadata: dict[str, Any]


def compute_per_direction_scales(
    bbox_dims: list[tuple[float, float]],
    img_size: int,
    scale_factor_nm: float,
) -> list[float]:
    """Per-direction ``pixels_per_100nm`` from the rendered bbox.

    Same rule as the export (``_build_batch_projections_zip_impl``):
    ``span_engine = max(bw, bh) * 1.04`` (the 1.04 accounts for the 2%
    padding on each side), ``span_nm = span_engine * scale_factor_nm``,
    ``pixels_per_100nm = 100 * img_size / span_nm``.
    """
    scales: list[float] = []
    for bw, bh in bbox_dims:
        span_nm = max(bw, bh) * 1.04 * scale_factor_nm
        scales.append(100.0 * float(img_size) / span_nm if span_nm > 0 else 0.0)
    return scales


def simulation_dpo_nm(simulation: Any) -> float:
    """Primary-particle diameter in nm for the simulation (``dpo`` hint)."""
    return float(get_primary_particle_diameter_nm(simulation.parameters))


def render_simulation_projections(
    simulation: Any,
    mode: str,
    config: dict[str, Any],
) -> SimulationProjections:
    """Render the dual projections for one simulation.

    Raises:
        ValueError: when the simulation has no stored geometry.
    """
    if simulation.geometry is None:
        raise ValueError(f"Simulation {simulation.id} has no geometry data")

    img_size = int(config.get("img_size", 512))
    geometry_array = np.load(io.BytesIO(simulation.geometry))
    coords = np.ascontiguousarray(geometry_array[:, :3])
    radii = np.ascontiguousarray(geometry_array[:, 3])

    directions = _compute_directions(mode, config)
    presentation: list[bytes] = []
    scientific: list[bytes] = []
    bbox_dims: list[tuple[float, float]] = []
    for azimuth, elevation in directions:
        pres, sci, bw, bh = render_projection_dual_png(
            positions=coords,
            radii=radii,
            azimuth=azimuth,
            elevation=elevation,
            img_size=img_size,
        )
        presentation.append(pres)
        scientific.append(sci)
        bbox_dims.append((bw, bh))

    scale_factor_nm = get_scale_factor_nm(simulation.parameters)
    per_image_scales = compute_per_direction_scales(
        bbox_dims, img_size, scale_factor_nm
    )
    filenames = [
        build_projection_filename(i, az, el)
        for i, (az, el) in enumerate(directions)
    ]
    metadata = build_metadata_json(
        mode=mode,
        n_requested=len(directions),
        directions=directions,
        parameters={
            "img_size": img_size,
            "scale_factor_nm": float(scale_factor_nm),
        },
        per_direction_scale=per_image_scales,
    )
    return SimulationProjections(
        directions=directions,
        presentation_pngs=presentation,
        scientific_pngs=scientific,
        per_image_scales=per_image_scales,
        filenames=filenames,
        metadata=metadata,
    )
