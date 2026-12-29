"""2D Projection rendering service.

Renders 2D projections of agglomerates as PNG or SVG images using matplotlib.
"""

import io
from typing import Literal

import numpy as np
import matplotlib

matplotlib.use("Agg")  # Use non-interactive backend
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import Circle
from matplotlib.collections import PatchCollection


def render_projection_png(
    x: list[float],
    y: list[float],
    radii: list[float],
    bounds: tuple[float, float, float, float],
    dpi: int = 150,
    figsize: tuple[float, float] | None = None,
    facecolor: str = "red",
    edgecolor: str = "black",
    background: str = "white",
    img_size: int | None = None,
) -> bytes:
    """Render 2D projection as PNG image.

    Args:
        x: X coordinates of particle centers
        y: Y coordinates of particle centers
        radii: Particle radii
        bounds: Bounding box (min_x, max_x, min_y, max_y)
        dpi: Image resolution (ignored when ``img_size`` is provided)
        figsize: Figure size in inches (width, height). Auto-calculated if None.
            Ignored when ``img_size`` is provided.
        facecolor: Fill color for particles
        edgecolor: Edge color for particles
        background: Background color
        img_size: Target output size in pixels (square). When provided,
            overrides ``dpi`` and ``figsize`` so the PNG is rendered at
            ``img_size × img_size`` pixels. Implementation: dpi=100,
            figsize=(img_size/100, img_size/100), and bbox tightening is
            disabled so final dimensions are predictable. When ``None``,
            legacy behavior is preserved (default dpi=150, auto figsize,
            ``bbox_inches='tight'``).

    Returns:
        PNG image as bytes
    """
    if img_size is not None:
        # Explicit-pixel mode: force dpi=100 and figsize so the output is
        # exactly img_size × img_size. ``bbox_inches='tight'`` would crop
        # the figure based on content and make the final dimensions
        # unpredictable — disable it here.
        effective_dpi = 100
        effective_figsize = (img_size / 100.0, img_size / 100.0)
        fig, _ax = _create_projection_figure(
            x,
            y,
            radii,
            bounds,
            effective_figsize,
            facecolor,
            edgecolor,
            background,
        )
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=effective_dpi, pad_inches=0)
        plt.close(fig)
        buf.seek(0)
        return buf.read()

    fig, ax = _create_projection_figure(
        x, y, radii, bounds, figsize, facecolor, edgecolor, background
    )

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.1)
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def render_projection_svg(
    x: list[float],
    y: list[float],
    radii: list[float],
    bounds: tuple[float, float, float, float],
    figsize: tuple[float, float] | None = None,
    facecolor: str = "red",
    edgecolor: str = "black",
    background: str = "white",
) -> str:
    """Render 2D projection as SVG image.

    Args:
        x: X coordinates of particle centers
        y: Y coordinates of particle centers
        radii: Particle radii
        bounds: Bounding box (min_x, max_x, min_y, max_y)
        figsize: Figure size in inches (width, height). Auto-calculated if None.
        facecolor: Fill color for particles
        edgecolor: Edge color for particles
        background: Background color

    Returns:
        SVG image as string
    """
    fig, ax = _create_projection_figure(
        x, y, radii, bounds, figsize, facecolor, edgecolor, background
    )

    buf = io.StringIO()
    fig.savefig(buf, format="svg", bbox_inches="tight", pad_inches=0.1)
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def render_scientific_png(
    x: list[float],
    y: list[float],
    radii: list[float],
    bounds: tuple[float, float, float, float],
    img_size: int = 512,
) -> bytes:
    """Render scientific PNG: solid black on white, binary B/W, no AA halo.

    The output is a 3-channel RGB PNG where every pixel is exactly
    ``(0,0,0)`` (black particle) or ``(255,255,255)`` (white background).
    Anti-aliasing halos are removed via a post-render binary threshold.

    Geometry layout (bounds, padding, figsize, dpi) is IDENTICAL to the
    presentation render so both images have matching pixel coordinates.

    Args:
        x: X coordinates of particle centers.
        y: Y coordinates of particle centers.
        radii: Particle radii.
        bounds: Bounding box ``(min_x, max_x, min_y, max_y)``.
        img_size: Target output size in pixels (square).

    Returns:
        PNG image as bytes (RGB, strictly binary pixel values).
    """
    from PIL import Image

    effective_dpi = 100
    effective_figsize = (img_size / 100.0, img_size / 100.0)

    fig, ax = plt.subplots(figsize=effective_figsize)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    circles = [Circle((xi, yi), ri) for xi, yi, ri in zip(x, y, radii)]
    collection = PatchCollection(
        circles,
        facecolor="#000000",
        edgecolor="none",
        linewidth=0,
        alpha=1.0,
    )
    ax.add_collection(collection)

    min_x, max_x, min_y, max_y = bounds
    width = max_x - min_x
    height = max_y - min_y
    padding = max(width, height) * 0.02
    ax.set_xlim(min_x - padding, max_x + padding)
    ax.set_ylim(min_y - padding, max_y + padding)
    ax.set_aspect("equal")
    ax.axis("off")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=effective_dpi, pad_inches=0)
    plt.close(fig)

    # Post-render binary threshold: remove anti-aliasing halos
    img = Image.open(io.BytesIO(buf.getvalue())).convert("L")
    arr = np.array(img, dtype=np.uint8)
    arr = np.where(arr > 127, 255, 0).astype(np.uint8)
    out = Image.fromarray(arr, mode="L").convert("RGB")
    out_buf = io.BytesIO()
    out.save(out_buf, format="PNG")
    return out_buf.getvalue()


def render_projection_dual_png(
    positions: np.ndarray,
    radii: np.ndarray,
    azimuth: float,
    elevation: float,
    img_size: int = 512,
) -> tuple[bytes, bytes, float, float]:
    """Render both presentation and scientific PNGs for a single direction.

    Calls ``aglogen_core.compute_2d_bbox`` once to obtain the 2D projected
    positions and bounding box, then passes the SAME geometry + bounds to
    both render functions so pixel coordinates match exactly.

    Args:
        positions: 3D particle positions, shape ``(N, 3)``.
        radii: Particle radii, shape ``(N,)``.
        azimuth: View azimuth in degrees.
        elevation: View elevation in degrees.
        img_size: Target output size in pixels (square).

    Returns:
        Tuple of ``(presentation_bytes, scientific_bytes,
        bbox_2d_w, bbox_2d_h)`` where bbox dimensions are in engine
        units (include particle radii on each side).
    """
    import aglogen_core

    coords_tuples = [(float(p[0]), float(p[1]), float(p[2])) for p in positions]
    radii_list = [float(r) for r in radii]

    bbox_w, bbox_h, positions_2d = aglogen_core.compute_2d_bbox(
        coords_tuples, radii_list, azimuth, elevation
    )

    # Extract projected x, y from 2D positions
    x_2d = [p[0] for p in positions_2d]
    y_2d = [p[1] for p in positions_2d]
    radii_flat = radii_list

    # Compute bounds from projected positions + radii (same as bbox logic)
    if len(x_2d) > 0:
        x_arr = np.array(x_2d)
        y_arr = np.array(y_2d)
        r_arr = np.array(radii_flat)
        min_x = float((x_arr - r_arr).min())
        max_x = float((x_arr + r_arr).max())
        min_y = float((y_arr - r_arr).min())
        max_y = float((y_arr + r_arr).max())
    else:
        min_x = max_x = min_y = max_y = 0.0

    bounds = (min_x, max_x, min_y, max_y)

    pres_bytes = render_projection_png(
        x=x_2d,
        y=y_2d,
        radii=radii_flat,
        bounds=bounds,
        img_size=img_size,
    )

    sci_bytes = render_scientific_png(
        x=x_2d,
        y=y_2d,
        radii=radii_flat,
        bounds=bounds,
        img_size=img_size,
    )

    return pres_bytes, sci_bytes, float(bbox_w), float(bbox_h)


def _create_projection_figure(
    x: list[float],
    y: list[float],
    radii: list[float],
    bounds: tuple[float, float, float, float],
    figsize: tuple[float, float] | None,
    facecolor: str,
    edgecolor: str,
    background: str,
) -> tuple[Figure, Axes]:
    """Create matplotlib figure with projected circles.

    Args:
        x: X coordinates
        y: Y coordinates
        radii: Radii
        bounds: (min_x, max_x, min_y, max_y)
        figsize: Figure size or None for auto
        facecolor: Circle fill color
        edgecolor: Circle edge color
        background: Figure background color

    Returns:
        Tuple of (figure, axes)
    """
    min_x, max_x, min_y, max_y = bounds

    # Calculate aspect ratio and figure size
    width = max_x - min_x
    height = max_y - min_y

    if figsize is None:
        # Auto-calculate figure size maintaining aspect ratio
        base_size = 8.0  # inches
        if width >= height:
            figsize = (
                base_size,
                base_size * height / width if width > 0 else base_size,
            )
        else:
            figsize = (
                base_size * width / height if height > 0 else base_size,
                base_size,
            )

    fig, ax = plt.subplots(figsize=figsize)
    fig.patch.set_facecolor(background)
    ax.set_facecolor(background)

    # Create circles
    circles = [Circle((xi, yi), ri) for xi, yi, ri in zip(x, y, radii)]

    # Add to collection for efficient rendering
    collection = PatchCollection(
        circles,
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=0.5,
        alpha=1.0,
    )
    ax.add_collection(collection)

    # Set axis limits with small padding
    padding = max(width, height) * 0.02
    ax.set_xlim(min_x - padding, max_x + padding)
    ax.set_ylim(min_y - padding, max_y + padding)

    # Equal aspect ratio and clean appearance
    ax.set_aspect("equal")
    ax.axis("off")

    return fig, ax


def create_projection_filename(
    base_name: str,
    azimuth: float,
    elevation: float,
    format: Literal["png", "svg"] = "png",
) -> str:
    """Create filename for projection following Matlab convention.

    Args:
        base_name: Base name for the file (e.g., simulation ID)
        azimuth: Azimuth angle in degrees
        elevation: Elevation angle in degrees
        format: Image format

    Returns:
        Filename like "Sim123_Az045_El030.png"
    """
    return f"{base_name}_Az{int(azimuth):03d}_El{int(elevation):03d}.{format}"


# ============================================================================
# Batch projection export — render-or-reuse helper
# ============================================================================

import logging
import math
from pathlib import Path
from typing import Any

_logger = logging.getLogger(__name__)


# #497 — shared bounds for the two grid forms.
# Filenames round each angle to whole degrees (build_projection_filename), so
# a grid finer than 1° collides on names: azimuths must fit in 0..359
# (n_az <= 360) and elevations in -90..+90 stepped by 1° (n_el <= 181).
GRID_MAX_AZ = 360
GRID_MAX_EL = 181
GRID_STEP_MIN = 1.0
GRID_STEP_MAX = 360.0


def _grid_int(value: Any) -> int | None:
    """A true integer: 10.6, True and non-numeric strings are rejected.

    Integer strings (``"10"``) are accepted: the single-simulation export did
    ``int(n_az)`` before #497, and form-encoded clients rely on it.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def parse_points_grid(config: dict[str, Any]) -> tuple[tuple[int, int] | None, str | None]:
    """Parse the count form of a grid config (#497).

    Returns ((n_az, n_el), None) when valid, or (None, message). Shared by the
    analyses, the batch export serializer and the single-simulation export so
    the three entry points validate the same rules.
    """
    for key in ("n_az", "n_el"):
        if key not in config:
            return None, f"grid requires '{key}' in config"
    n_az = _grid_int(config["n_az"])
    n_el = _grid_int(config["n_el"])
    if n_az is None or n_el is None:
        return None, "n_az and n_el must be integers"
    if n_az < 1:
        return None, "n_az must be >= 1"
    if n_el < 2:
        return None, "n_el must be >= 2 (both poles required)"
    if n_az > GRID_MAX_AZ:
        return None, f"n_az must be <= {GRID_MAX_AZ}"
    if n_el > GRID_MAX_EL:
        return None, f"n_el must be <= {GRID_MAX_EL}"
    return (n_az, n_el), None


def _compute_directions(
    mode: str, config: dict[str, Any]
) -> list[tuple[float, float]]:
    """Compute the list of (azimuth, elevation) directions for a given mode.

    Args:
        mode: One of ``"grid"``, ``"fibonacci"``, ``"legacy"``.
        config: Mode-specific parameters.

    Returns:
        List of ``(azimuth_deg, elevation_deg)`` tuples.
    """
    if mode == "fibonacci":
        n = int(config.get("n", 10))
        directions: list[tuple[float, float]] = []
        golden_ratio = (1.0 + math.sqrt(5.0)) / 2.0
        for i in range(n):
            theta = math.acos(1.0 - 2.0 * (i + 0.5) / n)
            phi = 2.0 * math.pi * i / golden_ratio
            elevation = 90.0 - math.degrees(theta)
            azimuth = math.degrees(phi) % 360.0
            directions.append((round(azimuth, 6), round(elevation, 6)))
        return directions

    if mode == "grid" and "n_az" in config and "n_el" in config:
        # #497: grid by number of points. Must match the engine's
        # generate_direction_grid exactly (R1): elevations ascend from -90
        # to +90 with n_el rings, the two poles emit ONE direction each
        # (azimuth 0), every intermediate ring emits n_az azimuths.
        # Gated on mode == "grid": extra n_az/n_el keys in a legacy config
        # must not silently switch the legacy sweep to the points grid.
        n_az = _grid_int(config["n_az"]) or 0
        n_el = _grid_int(config["n_el"]) or 0
        point_directions: list[tuple[float, float]] = []
        for i in range(n_el):
            if i == 0:
                elevation = -90.0
            elif i == n_el - 1:
                elevation = 90.0
            else:
                elevation = -90.0 + (180.0 * i) / (n_el - 1.0)
            if abs(abs(elevation) - 90.0) < 1e-12:
                point_directions.append((0.0, elevation))
            else:
                for j in range(n_az):
                    point_directions.append((((360.0 * j) / n_az), elevation))
        return point_directions

    # grid and legacy share the same step-based logic
    az_step = float(config.get("az_step", 30))
    el_step = float(config.get("el_step", 30))

    directions = []
    az = 0.0
    while az < 360.0:
        el = -90.0
        while el <= 90.0:
            directions.append((round(az, 6), round(el, 6)))
            el += el_step
        az += az_step

    return directions


def _render_single_direction(
    simulation: Any,
    azimuth: float,
    elevation: float,
    output_dir: Path,
    img_format: str = "png",
) -> Path:
    """Render a single projection direction and write to disk.

    This is the default implementation that uses ``aglogen_core``.
    In tests it is typically mocked so no Rust engine is required.

    Args:
        simulation: Simulation model instance with ``.geometry`` and ``.id``.
        azimuth: Azimuth in degrees.
        elevation: Elevation in degrees.
        output_dir: Directory to write the rendered file.
        img_format: ``"png"`` or ``"svg"``.

    Returns:
        Path to the written file.
    """
    import aglogen_core

    buf = io.BytesIO(simulation.geometry)
    geometry_array = np.load(buf)
    coords = np.ascontiguousarray(geometry_array[:, :3])
    radii_arr = np.ascontiguousarray(geometry_array[:, 3])

    proj = aglogen_core.project_to_2d(coords, radii_arr, azimuth, elevation)

    bounds = (proj.bounds[0], proj.bounds[1], proj.bounds[2], proj.bounds[3])
    image_data: str | bytes
    if img_format == "svg":
        image_data = render_projection_svg(proj.x, proj.y, proj.radii, bounds)
    else:
        image_data = render_projection_png(
            proj.x, proj.y, proj.radii, bounds, img_size=512,
        )

    base_name = f"sim_{str(simulation.id)[:8]}"
    # The branch above already decided: "svg" renders SVG, anything else renders
    # PNG. Handing that same decision to the filename keeps the extension and the
    # bytes in agreement, and gives the signature its Literal without a cast.
    decided_format: Literal["png", "svg"] = (
        "svg" if img_format == "svg" else "png"
    )
    fname = create_projection_filename(
        base_name, azimuth, elevation, decided_format
    )
    out_path = output_dir / fname
    if isinstance(image_data, str):
        out_path.write_text(image_data)
    else:
        out_path.write_bytes(image_data)
    return out_path


def render_or_reuse_projections(
    simulation: Any,
    mode: str,
    config: dict[str, Any],
    output_dir: Path,
    img_format: str = "png",
) -> list[Path]:
    """Render projections for a simulation, reusing existing files on disk.

    For each direction determined by ``mode`` + ``config``, checks whether
    the deterministic filename already exists in ``output_dir``. If it does,
    the path is appended to the result without re-rendering. If not, the
    direction is rendered via :func:`_render_single_direction`.

    Per-direction failures are isolated: a failed render logs a warning and
    skips that direction without aborting the rest.

    Args:
        simulation: Simulation model instance.
        mode: ``"grid"``, ``"fibonacci"``, or ``"legacy"``.
        config: Mode-specific config dict (``az_step``/``el_step`` or ``n``).
        output_dir: Directory for rendered files.
        img_format: ``"png"`` or ``"svg"``.

    Returns:
        List of ``Path`` objects for all successfully produced projections
        (both reused and freshly rendered).
    """
    directions = _compute_directions(mode, config)
    base_name = f"sim_{str(simulation.id)[:8]}"
    result: list[Path] = []

    # Same decision as `_render_single_direction`: the extension follows the
    # format that will actually be rendered.
    decided_format: Literal["png", "svg"] = (
        "svg" if img_format == "svg" else "png"
    )
    for az, el in directions:
        fname = create_projection_filename(base_name, az, el, decided_format)
        file_path = output_dir / fname

        if file_path.exists():
            _logger.debug("Reusing cached projection: %s", fname)
            result.append(file_path)
            continue

        try:
            rendered_path = _render_single_direction(
                simulation, az, el, output_dir, img_format,
            )
            result.append(rendered_path)
        except Exception:
            _logger.warning(
                "Render failed for direction Az=%.1f El=%.1f on sim %s",
                az, el, simulation.id,
                exc_info=True,
            )
            # Per-direction failure isolation: skip, don't abort

    return result
