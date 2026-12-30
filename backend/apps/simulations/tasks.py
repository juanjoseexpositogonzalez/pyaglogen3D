"""Simulation Celery tasks."""

import io
import logging
import math
from typing import Any
from uuid import UUID

import numpy as np
from celery import Task, shared_task
from celery.exceptions import Ignore, SoftTimeLimitExceeded
from celery.result import AsyncResult
from celery.signals import task_revoked
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.simulations.services.params import (
    PRIMARY_SIZE_ALGORITHMS,
    primary_size_center_nm,
    primary_size_nm_to_engine,
)

from .param_policy import rotation_attempts
from .services.fractal_estimators import compute_selected_estimators

logger = logging.getLogger(__name__)

#: Work-set size above which the study box-counting run is dispatched to
#: Celery instead of running inline (design D5, R3).
BC_ASYNC_THRESHOLD = 30


def expand_distribution_kwargs(prefix: str, dist_config: dict | None) -> dict:
    """Expand a distribution config dict into engine keyword arguments.

    Args:
        prefix: Parameter prefix — "dpo", "kf" or "df"
        dist_config: Distribution config dict from parameters JSONField,
            or None for legacy scalar fallback.

    Returns:
        Dict of engine kwargs, e.g. {"dpo_mode": "fixed", "dpo_value": 12.5}.
        Empty dict when dist_config is None or has unknown mode.
    """
    if dist_config is None:
        return {}
    mode = dist_config.get("mode")
    if mode == "fixed":
        return {f"{prefix}_mode": "fixed", f"{prefix}_value": dist_config["value"]}
    if mode == "normal":
        return {
            f"{prefix}_mode": "normal",
            f"{prefix}_mean": dist_config["mean"],
            f"{prefix}_std": dist_config["std"],
        }
    if mode == "uniform":
        return {
            f"{prefix}_mode": "uniform",
            f"{prefix}_min": dist_config["min"],
            f"{prefix}_max": dist_config["max"],
        }
    return {}


def create_simulation_notification(
    simulation, success: bool = True, partial: bool = False
) -> None:
    """Create a notification for simulation completion.

    Args:
        simulation: The Simulation instance
        success: Whether the simulation completed successfully
        partial: Whether a completed simulation stopped at its operation budget
    """
    try:
        from apps.ai_assistant.models import Notification

        Notification.create_simulation_notification(
            user=simulation.project.owner,
            simulation=simulation,
            success=success,
            partial=partial,
        )
        logger.info(f"Created notification for simulation {simulation.id}")
    except Exception as e:
        # Don't fail the task if notification creation fails
        logger.warning(
            f"Failed to create notification for simulation {simulation.id}: {e}"
        )


# ============================================================================
# Limiting Case Geometry Generators
# ============================================================================

# ============================================================================
# Configuration Types and Packing Types
# ============================================================================

# Df=1 configuration types
DF1_CONFIGS = ["lineal", "cruz2d", "asterisco", "cruz3d"]

# Df=2 configuration types
DF2_CONFIGS = ["plano", "dobleplano", "tripleplano"]

# Df=3 configuration types
DF3_CONFIGS = ["cuboctaedro"]

# Packing types for 2D (plane) and 3D (sphere) configurations
PACKING_2D = ["HC", "CS"]  # Hexagonal Compact, Cubic Simple
PACKING_3D = ["HC", "CS", "CCC"]  # + Face-Centered Cubic


def infer_geometry_from_config(configuration_type: str) -> tuple[str, float]:
    """Infer geometry_type and expected Df from configuration_type.

    Args:
        configuration_type: The configuration type string

    Returns:
        Tuple of (geometry_type, df)
    """
    if configuration_type in DF1_CONFIGS:
        return ("chain", 1.0)
    elif configuration_type in DF2_CONFIGS:
        return ("plane", 2.0)
    elif configuration_type in DF3_CONFIGS:
        return ("sphere", 3.0)
    else:
        # Default to chain/lineal
        return ("chain", 1.0)


def generate_linear_chain(
    n_particles: int, radius: float = 1.0, sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate a linear chain of particles (Df=1, config='lineal').

    Particles are arranged in a straight line along the x-axis, centered at origin.

    Args:
        n_particles: Number of particles
        radius: Particle radius
        sintering_coeff: Contact coefficient (1.0 = touching, <1.0 = overlapping)

    Examples:
        N=1: [(0, 0, 0)]
        N=2: [(-r, 0, 0), (r, 0, 0)]
        N=3: [(-2r, 0, 0), (0, 0, 0), (2r, 0, 0)]
    """
    if n_particles <= 0:
        return np.zeros((0, 3))

    coords = np.zeros((n_particles, 3))
    d = sintering_coeff * 2.0 * radius  # Center-to-center distance (sintered contact)

    # Position particles along x-axis
    for i in range(n_particles):
        coords[i, 0] = d * i

    # Center at origin
    coords -= coords.mean(axis=0)
    return coords


def generate_cruz2d(
    n_branches: int, radius: float = 1.0, sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate a 2D cross structure (Df=1, config='cruz2d').

    Based on MATLAB casosLimiteEsferas.m 'cruz2d' case.
    Two perpendicular branches of particles in the xy-plane.

    Args:
        n_branches: Number of particles per branch arm
        radius: Particle radius
        sintering_coeff: Contact coefficient (1.0 = touching, <1.0 = overlapping)

    Returns:
        Coordinates array centered at origin
    """
    if n_branches <= 0:
        return np.zeros((0, 3))

    d = sintering_coeff * 2.0 * radius
    coords = []

    if n_branches % 2 != 0:  # Odd
        # Main horizontal branch (along x)
        for i in range(n_branches):
            coords.append([d * i, 0.0, 0.0])

        # Center of the cross is at x = (n-1)*d/2
        center_x = (n_branches - 1) * d / 2.0

        # Vertical branch (positive y)
        for j in range(1, n_branches // 2 + 1):
            coords.append([center_x, d * j, 0.0])

        # Vertical branch (negative y)
        for k in range(1, n_branches // 2 + 1):
            coords.append([center_x, -d * k, 0.0])
    else:  # Even
        half = n_branches // 2
        gap = 2 * (math.sqrt(2) - 1)  # Gap at junction

        # Left horizontal half
        for i in range(half):
            coords.append([d * i, 0.0, 0.0])

        # Right horizontal half (with gap)
        for j in range(half):
            coords.append([half * d + gap + d * j, 0.0, 0.0])

        # Vertical center x
        center_x = half * d + gap / 2.0 - radius

        # Upper vertical half
        for k in range(half):
            coords.append([center_x, math.sqrt(2) + d * k, 0.0])

        # Lower vertical half
        for s in range(half):
            coords.append([center_x, -math.sqrt(2) - d * s, 0.0])

    coords = np.array(coords)
    coords -= coords.mean(axis=0)
    return coords


def generate_asterisco(
    n_branches: int, radius: float = 1.0, sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate an asterisk structure with 6 branches at 60° (Df=1, config='asterisco').

    Based on MATLAB casosLimiteEsferas.m 'asterisco' case.
    Six branches radiating from center at 60° intervals in xy-plane.

    Args:
        n_branches: Number of particles per branch arm (must be odd, will be adjusted)
        radius: Particle radius
        sintering_coeff: Contact coefficient (1.0 = touching, <1.0 = overlapping)

    Returns:
        Coordinates array centered at origin
    """
    if n_branches <= 0:
        return np.zeros((0, 3))

    # Ensure odd number for proper geometry
    if n_branches % 2 == 0:
        n_branches += 1

    d = sintering_coeff * 2.0 * radius
    half = n_branches // 2
    coords = []

    # Branch 1: Vertical (along y)
    for i in range(n_branches):
        x = half * d
        y = half * d - d * i
        coords.append([x, y, 0.0])

    # Branch 2: 60° (positive slope)
    for j in range(n_branches):
        x = (half * d + radius - half * math.sqrt(3)) + j * math.sqrt(3)
        y = -half * radius + j * radius
        coords.append([x, y, 0.0])

    # Branch 3: -60° (negative slope)
    for k in range(n_branches):
        x = (half * d + radius - half * math.sqrt(3)) + k * math.sqrt(3)
        y = half * radius - k * radius
        coords.append([x, y, 0.0])

    coords = np.array(coords)
    coords -= coords.mean(axis=0)
    return np.unique(coords, axis=0)  # Remove duplicates at center


def generate_cruz3d(
    n_branches: int, radius: float = 1.0, sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate a 3D cross structure (Df=1, config='cruz3d').

    Based on MATLAB casosLimiteEsferas.m 'cruz3d' case.
    Three orthogonal branches: along x, y, and z axes.

    Args:
        n_branches: Number of particles per branch arm (must be odd, will be adjusted)
        radius: Particle radius
        sintering_coeff: Contact coefficient (1.0 = touching, <1.0 = overlapping)

    Returns:
        Coordinates array centered at origin
    """
    if n_branches <= 0:
        return np.zeros((0, 3))

    # Ensure odd number for proper geometry
    if n_branches % 2 == 0:
        n_branches += 1

    d = sintering_coeff * 2.0 * radius
    half = n_branches // 2
    coords = []

    # Vertical branch (along z)
    center_x = half * d
    for i in range(n_branches):
        z = radius + half * d - d * i
        coords.append([center_x, 0.0, z])

    # Branch in xy-plane at +60° from x-axis
    for j in range(n_branches):
        x = (half * d + radius - half * math.sqrt(3)) + j * math.sqrt(3)
        y = -half * radius + j * radius
        coords.append([x, y, 0.0])

    # Branch in xy-plane at -60° from x-axis
    for k in range(n_branches):
        x = (half * d + radius - half * math.sqrt(3)) + k * math.sqrt(3)
        y = half * radius - k * radius
        coords.append([x, y, 0.0])

    coords = np.array(coords)
    coords -= coords.mean(axis=0)
    return np.unique(coords, axis=0)  # Remove duplicates at center


def get_complete_hexagonal_counts() -> list[int]:
    """Return particle counts for complete hexagonal arrangements.

    Formula: N(k) = 1 + 3k(k+1) for k complete rings.
    k=0: 1, k=1: 7, k=2: 19, k=3: 37, k=4: 61, k=5: 91, ...
    """
    counts = []
    for k in range(20):  # Up to 20 rings
        n = 1 + 3 * k * (k + 1)
        counts.append(n)
    return counts


def generate_hexagonal_plane(
    n_particles: int = None,
    layers: int = None,
    radius: float = 1.0,
    packing: str = "HC",
    complete_rings: bool = True,
    sintering_coeff: float = 1.0,
) -> np.ndarray:
    """Generate a single-layer plane (Df=2, config='plano').

    Based on MATLAB casosLimiteEsferas.m 'plano' case.

    Args:
        n_particles: Target number of particles (ignored if layers is set)
        layers: Number of layers/rings (k for HC, produces specific N)
        radius: Particle radius
        packing: 'HC' (Hexagonal Compact) or 'CS' (Cubic Simple)
        complete_rings: If True, adjusts n_particles to nearest complete number
        sintering_coeff: Contact coefficient (1.0 = touching, <1.0 = overlapping)

    Returns:
        Coordinates array centered at origin
    """
    d = sintering_coeff * 2.0 * radius

    if packing.upper() == "CS":
        # Cubic Simple: square grid
        if layers is not None:
            n_side = layers + 1
            n_particles = n_side * n_side
        elif n_particles is None:
            n_particles = 1

        n_side = int(math.ceil(math.sqrt(n_particles)))
        coords = []
        for j in range(n_side):
            for i in range(n_side):
                if len(coords) >= n_particles:
                    break
                coords.append([d * i, d * j, 0.0])

        coords = np.array(coords) if coords else np.zeros((0, 3))
        if len(coords) > 0:
            coords -= coords.mean(axis=0)
        return coords

    # Hexagonal Compact (HC) packing
    if layers is not None:
        # Direct formula: N = 1 + 3*k*(k+1) for k rings
        n_particles = 1 + 3 * layers * (layers + 1)
    elif n_particles is None:
        n_particles = 1

    # For complete hexagonal geometry, adjust to nearest hexagonal number
    if complete_rings and n_particles > 6:
        hex_counts = get_complete_hexagonal_counts()
        actual_n = 1
        for hc in hex_counts:
            if hc <= n_particles:
                actual_n = hc
            else:
                break
        n_particles = actual_n

    coords = []
    max_ring = int(math.ceil(math.sqrt(n_particles))) + 2

    # Generate hexagonal grid positions
    all_positions = []
    for ring in range(max_ring + 1):
        if ring == 0:
            all_positions.append((0.0, 0.0, 0.0))
        else:
            for side in range(6):
                angle = side * math.pi / 3.0
                next_angle = (side + 1) * math.pi / 3.0
                corner_x = ring * d * math.cos(angle)
                corner_y = ring * d * math.sin(angle)
                next_corner_x = ring * d * math.cos(next_angle)
                next_corner_y = ring * d * math.sin(next_angle)
                for j in range(ring):
                    t = j / ring
                    px = corner_x + t * (next_corner_x - corner_x)
                    py = corner_y + t * (next_corner_y - corner_y)
                    all_positions.append((px, py, 0.0))

    all_positions.sort(key=lambda p: p[0] ** 2 + p[1] ** 2)
    coords = np.array(all_positions[:n_particles])

    if len(coords) > 0:
        coords -= coords.mean(axis=0)

    return coords


def generate_doble_plano(
    layers: int, radius: float = 1.0, packing: str = "HC", sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate two perpendicular planes (Df=2, config='dobleplano').

    Based on MATLAB casosLimiteEsferas.m 'dobleplano' case.
    Two planes intersecting at 90° along a shared axis.

    Args:
        layers: Number of layers (k for HC packing, n for CS)
        radius: Particle radius
        packing: 'HC' (Hexagonal Compact) or 'CS' (Cubic Simple)
        sintering_coeff: Sintering coefficient (1.0 = touching, <1 = overlap)

    Returns:
        Coordinates array centered at origin
    """
    d = sintering_coeff * 2.0 * radius
    coords = []

    if packing.upper() == "HC":
        esferas2 = layers * 2 + 1

        # First plane (xy-plane, horizontal)
        for i in range(1, esferas2 // 2 + 2):
            for j in range(i, esferas2 + 1):
                xx = d * (j - 1) - (i - 1)
                yy = math.sqrt(3) * (i - 1)
                coords.append([xx, yy, 0.0])
                if i > 1:
                    coords.append([xx, -yy, 0.0])

        # Second plane (xz-plane, vertical)
        for i in range(1, esferas2 // 2 + 2):
            for j in range(i, esferas2 + 1):
                xx = d * (j - 1) - (i - 1)
                zz = math.sqrt(3) * (i - 1)
                coords.append([xx, 0.0, zz])
                coords.append([xx, 0.0, -zz])

    else:  # CS packing
        n_side = layers + 1

        # First plane (xy-plane)
        for j in range(n_side):
            for i in range(n_side):
                coords.append([d * i, d * j, 0.0])

        # Second plane (xz-plane, offset to share central axis)
        center_y = layers * d / 2.0
        for j in range(n_side):
            for i in range(n_side):
                z = (j - layers / 2.0) * d
                if abs(z) > 0.01:  # Skip overlap with first plane
                    coords.append([d * i, center_y, z])

    coords = np.array(coords)
    coords = np.unique(np.round(coords, 10), axis=0)  # Remove duplicates
    coords -= coords.mean(axis=0)
    return coords


def generate_triple_plano(
    layers: int, radius: float = 1.0, sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate three planes at 60° angles (Df=2, config='tripleplano').

    Based on MATLAB casosLimiteEsferas.m 'tripleplano' case.
    Three planes sharing a common axis, separated by 60° rotations.
    Only available with HC (Hexagonal Compact) packing.

    Args:
        layers: Number of layers (k value)
        radius: Particle radius
        sintering_coeff: Sintering coefficient (1.0 = touching, <1 = overlap)

    Returns:
        Coordinates array centered at origin
    """
    d = sintering_coeff * 2.0 * radius
    coords = []
    esferas2 = layers * 2 + 1

    # Plane 1: xy-plane
    for i in range(1, esferas2 // 2 + 2):
        for j in range(i, esferas2 + 1):
            xx = d * (j - 1) - (i - 1)
            yy = math.sqrt(3) * (i - 1)
            coords.append([xx, yy, 0.0])
            coords.append([xx, -yy, 0.0])

    # Plane 2: rotated 60° around x-axis
    for i in range(1, esferas2 // 2 + 2):
        for j in range(i, esferas2 + 1):
            xx = d * (j - 1) - (i - 1)
            yy = math.sqrt(3) / 2 * (i - 1)
            zz = 1.5 * (i - 1)  # 3/2
            coords.append([xx, yy, zz])
            coords.append([xx, -yy, -zz])

    # Plane 3: rotated -60° around x-axis
    for i in range(1, esferas2 // 2 + 2):
        for j in range(i, esferas2 + 1):
            xx = d * (j - 1) - (i - 1)
            yy = -math.sqrt(3) / 2 * (i - 1)
            zz = 1.5 * (i - 1)
            coords.append([xx, yy, zz])
            coords.append([xx, -yy, -zz])

    coords = np.array(coords)
    coords = np.unique(np.round(coords, 10), axis=0)
    coords -= coords.mean(axis=0)
    return coords


def get_complete_shell_counts() -> list[tuple[int, str]]:
    """Return particle counts for notable 3D close-packed arrangements.

    These are "magic numbers" for compact clusters.
    """
    return [
        (1, "single"),
        (4, "tetrahedron"),
        (6, "octahedron"),
        (13, "icosahedron / cuboctahedron"),  # First shell
        (55, "second Mackay icosahedron"),
        (147, "third Mackay icosahedron"),
    ]


def generate_cuboctaedro(
    layers: int, radius: float = 1.0, packing: str = "HC", sintering_coeff: float = 1.0
) -> np.ndarray:
    """Generate a 3D compact structure (Df=3, config='cuboctaedro').

    Based on MATLAB casosLimiteEsferas.m 'cuboctaedro' case.

    Args:
        layers: Number of layers/shells
        radius: Particle radius
        packing: 'HC' (Hexagonal Compact), 'CS' (Cubic Simple), or 'CCC' (Face-Centered Cubic)
        sintering_coeff: Sintering coefficient (1.0 = touching, <1 = overlap)

    Returns:
        Coordinates array centered at origin
    """
    d = sintering_coeff * 2.0 * radius
    coords = []

    if packing.upper() == "HC":
        esferas2 = layers * 2 + 1

        # Base hexagonal layer
        for i in range(1, esferas2 // 2 + 2):
            for j in range(i, esferas2 + 1):
                xx = d * (j - 1) - (i - 1)
                yy = math.sqrt(3) * (i - 1)
                coords.append([xx, yy, 0.0])
                coords.append([xx, -yy, 0.0])

        # Upper layers (triangular regions above hexagon)
        for j in range(1, layers):
            for k in range(1, layers - j + 1):
                for i in range(1, esferas2 - k - j + 1):
                    xx = d + d * (i - 1) + radius * (j - 1) + radius * (k - 1)
                    yy = math.sqrt(3) * j + math.sqrt(3) / 3 * k
                    zz = 1.6345 * k  # sqrt(8/3) ≈ 1.6345
                    coords.append([xx, yy, zz])

        # Triangular regions on sides
        for k in range(1, esferas2 // 2):
            for j in range(1, esferas2 // 2 + 1):
                for i in range(1, esferas2 - j - (k - 1) + 1):
                    xx = (k - 1) * radius + radius * j + d * (i - 1)
                    yy = (
                        math.sqrt(3) / 3
                        - math.sqrt(3) * (j - 1)
                        + (k - 1) * math.sqrt(3) / 3
                    )
                    zz = 1.6345 * k
                    coords.append([xx, yy, zz])

        # Lower layers (mirror of upper)
        for j in range(1, layers):
            for k in range(1, layers - j + 1):
                for i in range(1, esferas2 - k - j + 1):
                    xx = d + d * (i - 1) + radius * (j - 1) + radius * (k - 1)
                    yy = -math.sqrt(3) * j - math.sqrt(3) / 3 * k
                    zz = -1.6345 * k
                    coords.append([xx, yy, zz])

        for k in range(1, esferas2 // 2):
            for j in range(1, esferas2 // 2 + 1):
                for i in range(1, esferas2 - j - (k - 1) + 1):
                    xx = (k - 1) * radius + radius * j + d * (i - 1)
                    yy = (
                        -math.sqrt(3) / 3
                        + math.sqrt(3) * (j - 1)
                        - (k - 1) * math.sqrt(3) / 3
                    )
                    zz = -1.6345 * k
                    coords.append([xx, yy, zz])

    elif packing.upper() == "CS":
        # Cubic Simple packing
        n_side = layers + 1
        for j in range(n_side):
            for i in range(n_side):
                for k in range(n_side):
                    coords.append([d * i, d * j, d * k])

    elif packing.upper() == "CCC":
        # Face-Centered Cubic packing
        n_side = layers + 1
        spacing = 4 / math.sqrt(3)

        # Corner positions
        for j in range(n_side):
            for i in range(n_side):
                for k in range(n_side):
                    coords.append(
                        [
                            spacing * radius * i,
                            spacing * radius * j,
                            spacing * radius * k,
                        ]
                    )

        # Face-center positions (offset)
        offset = 2 / math.sqrt(3)
        for j in range(layers):
            for i in range(layers):
                for k in range(layers):
                    coords.append(
                        [
                            offset + spacing * radius * i,
                            offset + spacing * radius * j,
                            offset + spacing * radius * k,
                        ]
                    )

    coords = np.array(coords) if coords else np.zeros((0, 3))
    coords = np.unique(np.round(coords, 10), axis=0)
    if len(coords) > 0:
        coords -= coords.mean(axis=0)
    return coords


def generate_hcp_sphere(
    n_particles: int = None,
    layers: int = None,
    radius: float = 1.0,
    packing: str = "HC",
    sintering_coeff: float = 1.0,
) -> np.ndarray:
    """Generate a 3D compact structure (Df=3).

    Wrapper that handles both direct n_particles input and layer-based input.
    For small N (1-6), uses special compact configurations.

    Args:
        n_particles: Target number of particles (used for small N)
        layers: Number of layers (used for larger structures via cuboctaedro)
        radius: Particle radius
        packing: 'HC', 'CS', or 'CCC'
        sintering_coeff: Sintering coefficient (1.0 = touching, <1 = overlap)

    Returns:
        Coordinates array centered at origin
    """
    d = sintering_coeff * 2.0 * radius

    # Handle layer-based input for larger structures
    if layers is not None and layers > 0:
        return generate_cuboctaedro(layers, radius, packing, sintering_coeff)

    # Handle small N special cases
    if n_particles is None or n_particles <= 0:
        return np.zeros((0, 3))

    if n_particles == 1:
        return np.array([[0.0, 0.0, 0.0]])

    if n_particles == 2:
        return np.array([[-radius, 0.0, 0.0], [radius, 0.0, 0.0]])

    if n_particles == 3:
        coords = np.array(
            [
                [0.0, 0.0, 0.0],
                [d, 0.0, 0.0],
                [d / 2.0, d * math.sqrt(3.0) / 2.0, 0.0],
            ]
        )
        coords -= coords.mean(axis=0)
        return coords

    if n_particles == 4:
        h = d * math.sqrt(2.0 / 3.0)
        coords = np.array(
            [
                [0.0, 0.0, 0.0],
                [d, 0.0, 0.0],
                [d / 2.0, d * math.sqrt(3.0) / 2.0, 0.0],
                [d / 2.0, d * math.sqrt(3.0) / 6.0, h],
            ]
        )
        coords -= coords.mean(axis=0)
        return coords

    if n_particles == 5:
        h = d * math.sqrt(2.0 / 3.0)
        coords = np.array(
            [
                [0.0, 0.0, 0.0],
                [d, 0.0, 0.0],
                [d / 2.0, d * math.sqrt(3.0) / 2.0, 0.0],
                [d / 2.0, d * math.sqrt(3.0) / 6.0, h],
                [d / 2.0, d * math.sqrt(3.0) / 6.0, -h],
            ]
        )
        coords -= coords.mean(axis=0)
        return coords

    if n_particles == 6:
        a = d / math.sqrt(2.0)
        return np.array(
            [
                [a, 0.0, 0.0],
                [-a, 0.0, 0.0],
                [0.0, a, 0.0],
                [0.0, -a, 0.0],
                [0.0, 0.0, a],
                [0.0, 0.0, -a],
            ]
        )

    # For larger N, use cuboctaedro with appropriate layers
    # Estimate layers needed (rough approximation)
    estimated_layers = int(math.ceil((n_particles / 13) ** (1 / 3)))
    return generate_cuboctaedro(max(1, estimated_layers), radius, packing)


def compute_limiting_metrics(
    coords: np.ndarray, n_particles: int, radius: float = 1.0
) -> dict:
    """Compute metrics for a limiting case geometry.

    These are deterministic geometries, so no random seed or simulation time.

    Args:
        coords: Particle coordinates (N x 3)
        n_particles: Number of particles
        radius: Primary particle radius

    Returns:
        Dictionary with all computed metrics
    """
    if len(coords) == 0:
        return {
            "fractal_dimension": 0.0,
            "fractal_dimension_std": 0.0,
            "prefactor": 0.0,
            "radius_of_gyration": 0.0,
            "porosity": 0.0,
            "coordination": {"mean": 0.0, "std": 0.0},
            "rg_evolution": [],
            "rg_evolution_n": [],
            "anisotropy": 1.0,
            "asphericity": 0.0,
            "acylindricity": 0.0,
            "principal_moments": [0.0, 0.0, 0.0],
            "principal_axes": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        }

    # Center of mass
    cdg = coords.mean(axis=0)
    centered = coords - cdg

    # Radius of gyration
    rg = math.sqrt(np.sum(centered**2) / n_particles)

    # Porosity calculation
    # Porosity = 1 - (total particle volume) / (effective aggregate volume)
    # Effective volume is based on a sphere with radius = Rg + radius (to enclose particles)
    particle_volume = (4.0 / 3.0) * math.pi * (radius**3)
    total_particle_volume = n_particles * particle_volume
    effective_radius = rg + radius  # Rg plus one particle radius to enclose
    aggregate_volume = (4.0 / 3.0) * math.pi * (effective_radius**3)
    porosity = (
        max(0.0, 1.0 - total_particle_volume / aggregate_volume)
        if aggregate_volume > 0
        else 0.0
    )

    # Compute coordination numbers via unified service (per-particle + distribution).
    # Historical note: old threshold was 2.1 * radius (~5% tolerance for
    # monodisperse r=1.0). New unified threshold: (r_i + r_j) * 1.01 (~1%).
    # Drift is ~1-4% at boundary distances; see CHANGELOG.
    from apps.simulations.services.coordination import compute_coordination_data

    _radii = np.full(n_particles, radius)
    coord_data = compute_coordination_data(coords, _radii)

    # Inertia tensor
    inertia = np.zeros((3, 3))
    for coord in centered:
        r2 = np.dot(coord, coord)
        inertia += r2 * np.eye(3) - np.outer(coord, coord)
    inertia /= n_particles

    # Principal moments and axes
    eigenvalues, eigenvectors = np.linalg.eigh(inertia)
    idx = np.argsort(eigenvalues)
    eigenvalues = eigenvalues[idx]
    eigenvectors = eigenvectors[:, idx]

    # Shape descriptors
    I1, I2, I3 = eigenvalues
    I_mean = (I1 + I2 + I3) / 3.0
    anisotropy = I3 / I1 if I1 > 1e-10 else 1.0
    asphericity = I3 - 0.5 * (I1 + I2)
    acylindricity = I2 - I1

    # Rg evolution (for limiting cases, Rg grows predictably)
    rg_evolution = []
    # Issue #275: the prefix size behind each point. Here it is a regular stride,
    # but it is recorded rather than inferred: every screen reads the same key.
    rg_evolution_n = []
    for n in range(1, n_particles + 1, max(1, n_particles // 100)):
        subset = centered[:n]
        rg_n = math.sqrt(np.sum(subset**2) / n)
        rg_evolution.append(float(rg_n))
        rg_evolution_n.append(int(n))

    return {
        "fractal_dimension": 0.0,  # Will be computed from geometry type
        "fractal_dimension_std": 0.0,
        "prefactor": 0.0,  # Will be computed from geometry type
        "radius_of_gyration": float(rg),
        "porosity": float(porosity),
        "coordination": {
            "mean": coord_data.mean,
            "std": coord_data.std,
            "per_particle": [
                {
                    "particle_id": p.particle_id,
                    "n_contacts": p.n_contacts,
                    "contact_neighbors": p.contact_neighbors,
                }
                for p in coord_data.per_particle
            ],
            "distribution": coord_data.distribution,
            "threshold_strategy": coord_data.threshold_strategy,
            "tolerance": coord_data.tolerance,
        },
        "rg_evolution": rg_evolution,
        "rg_evolution_n": rg_evolution_n,
        "anisotropy": float(anisotropy),
        "asphericity": float(asphericity),
        "acylindricity": float(acylindricity),
        "principal_moments": eigenvalues.tolist(),
        "principal_axes": eigenvectors.T.tolist(),
    }


def compute_kf_chain(n: int) -> float:
    """Prefactor for linear chain (Df=1)."""
    if n <= 1:
        return 1.0
    return n / math.sqrt(3.0 / 5.0 + (n**2 - 1) / 3.0)


def compute_kf_plane(n: int) -> float:
    """Prefactor for hexagonal plane (Df=2)."""
    if n <= 1:
        return 1.0
    denominator = 3.0 / 5.0 + (5.0 * n**2 - 4.0 * n - 1.0) / (9.0 * n)
    return n / denominator


def compute_kf_sphere(n: int) -> float:
    """Prefactor for compact sphere (Df=3)."""
    # For ideal HCP packing, kf ≈ 1.0
    return 1.0


def run_box_counting_if_configured(simulation_id: str) -> dict | None:
    """Run box-counting on completed simulation if study requires it.

    Checks if the simulation belongs to a ParametricStudy with
    include_box_counting=True and runs box-counting analysis if so.

    Args:
        simulation_id: UUID string of the simulation

    Returns:
        Box-counting results dict if performed, None otherwise
    """
    from .models import Simulation

    try:
        simulation = Simulation.objects.get(id=simulation_id)
    except Simulation.DoesNotExist:
        logger.warning(f"Simulation not found for box-counting: {simulation_id}")
        return None

    # Check if simulation belongs to a study with box-counting enabled
    studies = simulation.studies.filter(include_box_counting=True)
    if not studies.exists():
        return None

    if simulation.geometry is None:
        logger.warning(f"No geometry available for box-counting: {simulation_id}")
        return None

    # Get box-counting params from first study (they should all be the same)
    study = studies.first()
    bc_params = study.box_counting_params or {}
    points_per_sphere = bc_params.get("points_per_sphere", 100)
    precision = bc_params.get("precision", 18)

    logger.info(f"Running box-counting for simulation {simulation_id}")

    # Load geometry
    buf = io.BytesIO(simulation.geometry)
    geometry_array = np.load(buf)
    coords = np.ascontiguousarray(geometry_array[:, :3])
    radii = np.ascontiguousarray(geometry_array[:, 3])

    # Run box-counting
    import aglogen_core

    result = aglogen_core.box_counting_agglomerate(
        coords,
        radii,
        points_per_sphere=points_per_sphere,
        precision=precision,
    )

    # Prepare results
    box_counting_results = {
        "dimension": float(result.dimension),
        "r_squared": float(result.r_squared),
        "std_error": float(result.std_error),
        "confidence_interval": list(result.confidence_interval),
        "log_scales": result.log_scales.tolist(),
        "log_values": result.log_values.tolist(),
        "execution_time_ms": int(result.execution_time_ms),
        # `fit_window` is None whenever the fit had fewer than 3 effective
        # levels, which is the COMMON case, not an edge: list(None) raises
        # TypeError and the caller silently reports zero processed simulations.
        "fit_window": (
            list(result.fit_window) if result.fit_window is not None else None
        ),
        "window_source": result.window_source,
        "parameters": {
            "points_per_sphere": points_per_sphere,
            "precision": precision,
        },
    }

    # Update simulation metrics
    metrics = simulation.metrics or {}
    metrics["box_counting"] = box_counting_results
    # Windowed passthrough (design D6/D8): the auto-run path honors the
    # study's persisted windowed flag; the fit window is derived from the
    # legacy result's effective_levels (D1/D2) — zero extra legacy calls.
    if bc_params.get("windowed"):
        metrics["box_counting_windowed"] = run_windowed_bc(
            coords,
            radii,
            points_per_sphere,
            precision,
            result.effective_levels,
            {"points_per_sphere": points_per_sphere, "precision": precision},
        )
    simulation.metrics = metrics
    simulation.save(update_fields=["metrics"])

    logger.info(
        f"Box-counting for simulation {simulation_id}: "
        f"Df_bc={result.dimension:.3f}, R2={result.r_squared:.4f}"
    )

    return box_counting_results


def run_fraktal_if_configured(simulation_id: str) -> int:
    """#512: queue one FRAKTAL analysis per distinct study ``fraktal_config``.

    Reuses the #472 single-simulation task, which renders the projections
    and creates the simulation's ``FraktalBatch``. Nothing waits for it: the
    simulation is already ``completed``, and a FRAKTAL failure stays with
    its batch or its task. Returns the number of analyses queued; a broker
    failure is logged and queues nothing.
    """
    from apps.fractal_analysis.tasks_analyze_simulations import (
        analyze_projection_single_task,
    )

    from .models import Simulation

    simulation = Simulation.objects.filter(id=simulation_id).first()
    if simulation is None:
        return 0
    seen: list[dict[str, Any]] = []
    queued = 0
    for study in simulation.studies.filter(fraktal_config__isnull=False).select_related(
        "project"
    ).order_by("created_at"):
        cfg = study.fraktal_config
        if not isinstance(cfg, dict) or cfg in seen:
            continue
        seen.append(cfg)
        try:
            analyze_projection_single_task.delay(
                str(simulation.id),
                cfg["mode"],
                cfg["config"],
                cfg["algorithm"],
                str(study.project_id),
                str(study.project.owner_id),
            )
        except Exception as exc:  # noqa: BLE001 - a broker outage must not fail the run
            logger.warning(f"Could not queue FRAKTAL for simulation {simulation_id}: {exc}")
            continue
        queued += 1
    return queued


def run_fractal_estimators_if_configured(
    simulation_id: str,
) -> dict[str, dict[str, Any]] | None:
    """#510: compute the study's 3D estimators on a completed simulation.

    Stores `metrics["fractal_estimators"][<name>]` for each name the parent
    study lists; returns the stored blocks, or None when no study asks. A
    refusal or an error is a `measured: false` block, never a raise.
    """
    from .models import Simulation
    from .services.fractal_estimators import (
        ESTIMATOR_NAMES,
        compute_selected_estimators,
        geometry_centers,
    )

    try:
        simulation = Simulation.objects.get(id=simulation_id)
    except Simulation.DoesNotExist:
        logger.warning(f"Simulation not found for fractal estimators: {simulation_id}")
        return None

    # A simulation can sit in several studies: it computes what any of them
    # asks for, in the fixed storage order, so the result never depends on
    # which study the database happens to list first.
    asked = {
        name
        for study in simulation.studies.all()
        for name in (study.fractal_estimators or [])
    }
    names = [name for name in ESTIMATOR_NAMES if name in asked]
    if not names:
        return None
    if simulation.geometry is None:
        logger.warning(f"No geometry available for fractal estimators: {simulation_id}")
        return None

    blocks = compute_selected_estimators(
        geometry_centers(bytes(simulation.geometry)), names
    )

    # Re-read just before writing: box counting saved `metrics` a moment ago
    # through another instance, and its blocks must survive this save.
    simulation.refresh_from_db(fields=["metrics"])
    metrics = simulation.metrics or {}
    metrics["fractal_estimators"] = blocks
    simulation.metrics = metrics
    simulation.save(update_fields=["metrics"])
    logger.info(f"Fractal estimators for simulation {simulation_id}: {sorted(blocks)}")
    return blocks


def derive_fit_window(effective_levels: int) -> tuple[int, int] | None:
    """Derive the locked windowed fit window from the effective level count.

    Design D2 (Cycle 3.2 diagnostic): ``s = max(0, min(1, eff-3))``,
    ``e = eff-1``. With ``eff == 3`` the window is ``(0, 2)`` (≡ legacy fit,
    archive Log L4); with ``eff < 3`` NO window is derived — the caller writes
    ``status: "insufficient_levels"`` without calling the windowed estimator
    (R2.2/R9: avoids the ``eff-1`` underflow and the pyo3 ``(usize, usize)``
    constraint).
    """
    if effective_levels < 3:
        return None
    s = max(0, min(1, effective_levels - 3))
    return (s, effective_levels - 1)


def build_bc_block(
    result, params: dict, status: str, fit_window_used, error_message=None
) -> dict:
    """Build the windowed box-counting storage block (R2, design D3).

    ONE schema for all three statuses (``ok | insufficient_levels | error``):
    always the 13 keys ``dimension, r_squared, std_error, confidence_interval,
    log_scales, log_values, execution_time_ms, parameters, status,
    fit_window, fit_window_used, requested_window, error_message``. Key parity is enforced
    by code, not by prose (spec-review r2):

    - value fields are ``None`` when ``status != "ok"``;
    - ``error_message`` is a string only when ``status == "error"``;
    - ``fit_window_used`` and ``requested_window`` are ``[s, e]`` only when
      ``status == "ok"``.
    """
    ok = status == "ok" and result is not None
    return {
        "dimension": float(result.dimension) if ok else None,
        "r_squared": float(result.r_squared) if ok else None,
        "std_error": float(result.std_error) if ok else None,
        "confidence_interval": list(result.confidence_interval) if ok else None,
        "log_scales": result.log_scales.tolist() if ok else None,
        "log_values": result.log_values.tolist() if ok else None,
        "execution_time_ms": int(result.execution_time_ms) if ok else 0,
        "parameters": dict(params),
        "status": status,
        "fit_window": list(result.fit_window) if ok and result.fit_window is not None else None,
        "fit_window_used": list(fit_window_used) if ok else None,
        "requested_window": list(fit_window_used) if ok else None,
        "error_message": str(error_message) if status == "error" else None,
    }


def run_windowed_bc(
    coords: np.ndarray,
    radii: np.ndarray,
    points_per_sphere: int,
    precision: int,
    effective_levels: int,
    params: dict,
) -> dict:
    """Run the windowed estimator for one simulation (R2, design D2/D4).

    Refusals (``effective_levels < 3``) NEVER call the windowed estimator and
    yield ``status: "insufficient_levels"``; any other windowed-side failure
    yields ``status: "error"`` with the message — never aborts the run and
    never touches the legacy block.
    """
    import aglogen_core

    window = derive_fit_window(effective_levels)
    if window is None:
        return build_bc_block(None, params, "insufficient_levels", None)
    try:
        result = aglogen_core.box_counting_agglomerate(
            coords,
            radii,
            points_per_sphere=points_per_sphere,
            precision=precision,
            fit_window=window,
        )
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as e:  # noqa: BLE001 — error status never aborts the run (D4)
        # A Rust panic belongs in the same block as any other windowing
        # failure: the rule is that an error status never aborts the run.
        return build_bc_block(None, params, "error", None, error_message=str(e))
    return build_bc_block(result, params, "ok", window)


def run_box_counting_for_study(
    study_id: str,
    points_per_sphere: int,
    precision: int,
    windowed: bool,
    force: bool,
    progress_cb=None,
) -> dict:
    """Run box-counting over a study's work set (R3, design D5/D6).

    The work set is completed simulations WITH geometry (``geometry__isnull=False``)
    — the same filter as the pre-change processing loop (spec-review M8).
    Sims already holding a legacy block are skipped unless ``force`` (R2.3).
    When ``windowed`` is set, every processed simulation additionally stores
    the windowed block at ``metrics["box_counting_windowed"]``; the legacy
    block construction is byte-identical to the pre-change loop (R2.1).

    ``progress_cb(current, total)`` is invoked after each simulation (used by
    the async Celery task to publish job state; design D5).
    """
    import aglogen_core

    from .models import ParametricStudy

    study = ParametricStudy.objects.get(id=study_id)
    simulations = study.simulations.filter(
        status="completed",
        geometry__isnull=False,
    ).order_by("created_at")

    total = simulations.count()
    results = {
        "total": total,
        "processed": 0,
        "skipped": 0,
        "failed": 0,
        "errors": [],
        "windowed": bool(windowed),
        "windowed_insufficient_levels": 0,
        "windowed_errors": 0,
    }
    bc_params = {"points_per_sphere": points_per_sphere, "precision": precision}

    for current, sim in enumerate(simulations, start=1):
        # Check if already has box-counting (R2.3: skipped exactly as today
        # unless force re-runs it)
        if sim.metrics and sim.metrics.get("box_counting") and not force:
            results["skipped"] += 1
        else:
            try:
                # Load geometry
                buf = io.BytesIO(sim.geometry)
                geometry_array = np.load(buf)
                coords = np.ascontiguousarray(geometry_array[:, :3])
                radii = np.ascontiguousarray(geometry_array[:, 3])

                # Run box-counting (legacy estimator first — D1: the window
                # is derived from ITS effective_levels, zero extra calls)
                bc_result = aglogen_core.box_counting_agglomerate(
                    coords,
                    radii,
                    points_per_sphere=points_per_sphere,
                    precision=precision,
                )

                # Update metrics (legacy block byte-identical to pre-change)
                legacy_block = {
                    "dimension": float(bc_result.dimension),
                    "r_squared": float(bc_result.r_squared),
                    "std_error": float(bc_result.std_error),
                    "confidence_interval": list(bc_result.confidence_interval),
                    "log_scales": bc_result.log_scales.tolist(),
                    "log_values": bc_result.log_values.tolist(),
                    "execution_time_ms": int(bc_result.execution_time_ms),
                    # Same None guard as the legacy builder above: most clouds
                    # have no published window at all.
                    "fit_window": (
                        list(bc_result.fit_window)
                        if bc_result.fit_window is not None
                        else None
                    ),
                    "window_source": bc_result.window_source,
                    "parameters": {
                        "points_per_sphere": points_per_sphere,
                        "precision": precision,
                    },
                }
                block = None
                if windowed:
                    block = run_windowed_bc(
                        coords,
                        radii,
                        points_per_sphere,
                        precision,
                        bc_result.effective_levels,
                        bc_params,
                    )
                    if block["status"] == "insufficient_levels":
                        results["windowed_insufficient_levels"] += 1
                    elif block["status"] == "error":
                        results["windowed_errors"] += 1
                # #511: re-read just before writing. The queryset was loaded
                # when the loop started, and a deferred fractal-estimators
                # run may have stored its blocks since; writing the stale
                # dict back would erase them. Only the box-counting keys
                # change here.
                sim.refresh_from_db(fields=["metrics"])
                metrics = sim.metrics or {}
                metrics["box_counting"] = legacy_block
                if block is not None:
                    metrics["box_counting_windowed"] = block
                elif force:
                    # JD-A-004: a forced legacy-only re-run must not leave a
                    # stale windowed block computed under earlier parameters
                    # or an earlier windowed flag.
                    metrics.pop("box_counting_windowed", None)
                sim.metrics = metrics
                sim.save(update_fields=["metrics"])
                results["processed"] += 1

            except (KeyboardInterrupt, SystemExit):
                raise
            except SoftTimeLimitExceeded:
                # The soft time limit fires inside the engine call, but it
                # inherits from Exception, so it must be re-raised
                # explicitly: absorbing it here would let the task
                # continue, finish SUCCESS with a `finished` tombstone,
                # and skip the worker-side burial entirely (L65).
                raise
            except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
                # A panic here used to escape the per-simulation loop and kill
                # the whole async box-counting job, leaving the remaining
                # children unprocessed. One child failing is one child failing.
                results["failed"] += 1
                results["errors"].append(
                    {
                        "simulation_id": str(sim.id),
                        "error": str(e),
                    }
                )

        if progress_cb is not None:
            progress_cb(current, total)

    return results


def _bc_legacy_marker_names_delivery(task_id: str, study_id: str) -> bool:
    """JD-A-001 (ledger 1b7fb42e): pre-T15 dispatch evidence.

    Production at the deploy base stamps the per-study marker
    ``bc-inflight-<study_id>`` (not ``bc-owner-<task_id>``, which was
    born in the T15 change) with ``{task_id, study_id}``. A pre-upgrade
    message queued across the deploy carries no owner record, but its
    dispatch stamped exactly this marker, so the marker naming this
    delivery is equally valid adoption proof. Best-effort: an unreadable
    backend adopts nothing (the caller already fails closed on the
    owner lookup; a False here just falls through to Ignore).
    """
    try:
        marker = AsyncResult(f"bc-inflight-{study_id}")
        meta = marker.info if isinstance(marker.info, dict) else {}
    except Exception:  # noqa: BLE001 - marker read is best-effort
        logger.warning("box-counting legacy marker lookup failed", exc_info=True)
        return False
    return (
        marker.state == "PROGRESS"
        and meta.get("task_id") == task_id
        and meta.get("study_id") == study_id
    )


def _bury_box_counting_claim(
    task_id: Any,
    args: Any,
    *,
    expected_states: tuple[str, ...] = ("running",),
) -> None:
    """L65 amendment to T18 R2: write the durable `failed` tombstone for
    this worker's own claim.

    Matching-only by construction: the study row must still carry this
    delivery's task id in one of `expected_states`, so a newer dispatch —
    always a different task id now that every recovery dispatches fresh
    ids (JD-B-001) — is never buried. Admission treats `failed` as
    terminal exactly like `cancelled`, releasing the study immediately
    instead of waiting out the phase lease; that lease remains the bound
    only for a worker death no handler witnesses (SIGKILL).

    JD-B-002: the revocation hook passes `("dispatched", "running")` —
    an operator revoke of a still-queued run inserts the id into the
    worker's persistent revoked set while the durable row stays
    `dispatched`, and without a burial the study would wedge in
    409/recover cycles for the rest of the ~65-minute queue lease.
    `on_failure` keeps the `running`-only default: a failed run can only
    be running-side, because the worker's claim stamped `running` before
    the body ever executed.
    """
    if not task_id or not args:
        return
    from .models import ParametricStudy

    ParametricStudy.objects.filter(
        pk=str(args[0]),
        box_counting_task_id=str(task_id),
        box_counting_task_state__in=expected_states,
    ).update(
        box_counting_task_state="failed",
        box_counting_task_reserved_at=None,
    )


def _finish_box_counting_claim(study_id: str, task_id: str) -> None:
    """Write the success tombstone for this worker's own claim (#379).

    The success write is fenced on live states (JD-A-001/JD-B-002 of
    ledger 3d5d3698): cancel and supersede retire a claim by writing a
    terminal tombstone (`cancelled`) while LEAVING this task id on the row,
    so matching pk + task id alone would let a run that completes after a
    retirement resurrect the tombstone as `finished` — the API would have
    answered 200 cancelled and then report `done`. A claim in any live
    state (`pending`/`dispatched`/`running`) is the only one this worker
    legitimately owns; everything else belongs to a retirement path, and
    its tombstone wins. Extracted as a helper so the fence is the seam a
    witness pins, not an inline queryset only the task can reach.
    """
    from .models import ParametricStudy

    ParametricStudy.objects.filter(
        pk=study_id,
        box_counting_task_id=task_id,
        box_counting_task_state__in=("pending", "dispatched", "running"),
    ).update(
        box_counting_task_state="finished",
        box_counting_task_reserved_at=None,
    )


class _BoxCountingClaimBurialTask(Task):  # type: ignore[misc]
    """Task base for `run_box_counting_async` only (L65): the worker
    buries its own durable claim when Celery reports the task failed, so
    the single admission authority learns of the death from the only
    party that knows — with no cross-store read in admission.

    `on_failure` runs after Celery has already recorded the failure in the
    result backend, so it must neither re-raise nor swallow the original
    exception: it only writes the tombstone, and its own errors are logged
    and leave the claim to the running lease.
    """

    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: Any,
        kwargs: Any,
        einfo: Any,
    ) -> None:
        try:
            _bury_box_counting_claim(task_id, args)
        except Exception:  # noqa: BLE001
            logger.warning(
                "box-counting claim burial failed for task %s",
                task_id,
                exc_info=True,
            )


@shared_task(
    bind=True,
    base=_BoxCountingClaimBurialTask,
    name="apps.simulations.tasks.run_box_counting_async",
)
def run_box_counting_async(
    self,
    study_id: str,
    points_per_sphere: int,
    precision: int,
    windowed: bool,
    force: bool,
) -> dict:
    """Async box-counting run for work sets above BC_ASYNC_THRESHOLD (R3, D5).

    Job state lives in Celery ``AsyncResult`` via ``update_state`` (NOT Django
    cache: LocMemCache is per-process and invisible across the Gunicorn
    workers). Payload: ``{current, total, progress 0..1}`` under state
    PROGRESS; the final return value lands under SUCCESS.
    """

    def _report(current: int, total: int) -> None:
        self.update_state(
            state="PROGRESS",
            meta={
                "current": current,
                "total": total,
                "progress": (current / total) if total else 1.0,
            },
        )

    from .models import ParametricStudy

    task_id = str(self.request.id or "")
    with transaction.atomic():
        locked_study = ParametricStudy.objects.select_for_update().get(pk=study_id)
        if locked_study.box_counting_task_id:
            if (
                locked_study.box_counting_task_id != task_id
                or locked_study.box_counting_task_state not in ("pending", "dispatched")
            ):
                raise Ignore()
        else:
            if task_id:
                try:
                    owner = self.AsyncResult(f"bc-owner-{task_id}")
                    owner_meta = owner.info if isinstance(owner.info, dict) else {}
                except Exception:  # noqa: BLE001 — legacy adoption fails closed
                    logger.warning("box-counting legacy owner lookup failed", exc_info=True)
                    raise Ignore() from None
                # JD-A-001 (ledger 1b7fb42e): production at the deploy
                # base never wrote `bc-owner-<task_id>` — that record
                # was born in the T15 change — but it DID stamp the
                # per-study marker `bc-inflight-<study_id>` at dispatch
                # with exactly this task id. A pre-upgrade message queued
                # across the deploy would otherwise be silently discarded
                # here, so the study marker is an equally valid adoption
                # proof: a pre-T15 dispatch stamped it with the same task
                # id and study id this delivery carries.
                owner_names_delivery = (
                    owner.state == "PROGRESS"
                    and owner_meta.get("task_id") == task_id
                    and owner_meta.get("study_id") == study_id
                )
                if not (
                    owner_names_delivery
                    or _bc_legacy_marker_names_delivery(task_id, study_id)
                ):
                    raise Ignore()
            # Legacy queued messages created before the durable dispatch
            # migration remain executable and become protected once claimed.
            locked_study.box_counting_task_id = task_id
            locked_study.box_counting_task_payload = {
                "points_per_sphere": points_per_sphere,
                "precision": precision,
                "windowed": windowed,
                "force": force,
            }
        locked_study.box_counting_task_state = "running"
        # T18 R2: the worker refreshes the lease at claim time, marking the
        # start of the running phase distinctly from the queued phase the
        # publisher stamped. Applies uniformly whether this claims an
        # existing durable row or adopts a legacy queued message.
        locked_study.box_counting_task_reserved_at = timezone.now()
        locked_study.save(
            update_fields=[
                "box_counting_task_id",
                "box_counting_task_state",
                "box_counting_task_payload",
                "box_counting_task_reserved_at",
            ]
        )

    # Terminalize the durable claim and release the result-backend marker.
    # L65 amendment to T18: a successful run keeps writing its matching
    # `finished` tombstone, but a failure no longer terminalizes here —
    # Celery's failure/revocation handling (the `_BoxCountingClaimBurialTask`
    # base and the `task_revoked` hook below) buries the claim with the
    # distinct `failed` tombstone instead, so a failed run never
    # masquerades as `finished`. A hard worker death that runs no handler
    # at all (SIGKILL) stays bounded by the running lease. Each write is
    # matching-only: a newer dispatch may already own the study claim.
    marker_id = f"bc-inflight-{study_id}"
    try:
        result = run_box_counting_for_study(
            study_id,
            points_per_sphere,
            precision,
            windowed,
            force,
            progress_cb=_report,
        )
    except BaseException:
        # The re-raise keeps the `else` clause success-only: the claim is
        # left for the failure handling that owns the burial, and this
        # handler must never mask the original exception.
        raise
    else:
        # The fenced success write lives in its own helper (see
        # `_finish_box_counting_claim`) so the fence is the seam a witness
        # pins — a retirement (cancel/supersede) tombstone is never
        # resurrected as `finished` by a run completing after it.
        _finish_box_counting_claim(study_id, task_id)
        return result
    finally:
        try:
            marker = self.AsyncResult(marker_id)
            meta = marker.info if isinstance(marker.info, dict) else {}
            if meta.get("task_id") == self.request.id:
                self.backend.store_result(marker_id, None, state="SUCCESS")
        except Exception:  # noqa: BLE001 — cleanup must never mask the result
            logger.debug("box-counting in-flight marker cleanup skipped", exc_info=True)


def _bury_box_counting_claim_on_revoked(
    sender: Any = None,
    request: Any = None,
    terminated: bool = False,
    signum: Any = None,
    expired: bool = False,
    **kwargs: Any,
) -> None:
    """L65: revocation handling buries the claim exactly like failure.

    Celery 5.6 has no ``Task.on_revoked``, so this is the equivalent hook:
    ``celery.signals.task_revoked``, dispatched by the worker both for a
    terminate-revoke of a running task and for a revoke/expiry of a task
    still queued. Scoped by task name so no other task in this module is
    affected. JD-B-002: a revoke of a task still queued must bury its
    `dispatched` claim too — the revoked id will never execute, so the
    durable row may not keep answering 409 for the rest of the queue
    lease — while a `pending` row (a publisher mid-reservation whose
    message was not published yet) stays untouched.

    No user-facing cancel/revoke endpoint reaches the study box-counting
    task: the simulation cancel path revokes ``simulation.task_id`` only,
    and the study's ``box_counting_task_id`` is never stored on a
    simulation or passed to any revoke. This hook therefore serves
    operator-driven revokes — and buries the claim either way.
    """
    if getattr(sender, "name", None) != run_box_counting_async.name:
        return
    try:
        context = request or {}
        _bury_box_counting_claim(
            context.get("id"),
            context.get("args") or (),
            expected_states=("dispatched", "running"),
        )
    except Exception:  # noqa: BLE001
        logger.warning("box-counting revocation burial failed", exc_info=True)


task_revoked.connect(_bury_box_counting_claim_on_revoked)


# ── #511: the study's fractal estimators, after the fact ───────────────
#
# A lightweight claim of its own (`fractal_estimators_task_*`): admission
# in the view takes it under `select_for_update` as `dispatched`, the
# worker moves it to `running` only when the delivery is the one the row
# names, the end writes `finished` fenced on a live state, and a failure
# or a revocation buries it as `failed`. An expired claim is superseded by
# admission (lease in the view); no legacy adoption — these fields are new.


def run_fractal_estimators_for_study(
    study_id: str,
    names: list[str],
    force: bool,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Compute the asked estimators over a study's completed simulations.

    The work set is the box-counting one: completed simulations with
    geometry. A simulation is skipped when every asked estimator already
    has a stored block (a stored refusal included), unless `force`. Only
    the missing names are computed, with #510's function, and merged into
    `metrics["fractal_estimators"]` so the blocks it does not recompute
    survive.
    """
    from .models import ParametricStudy
    from .services.fractal_estimators import ESTIMATOR_NAMES, geometry_centers

    asked = [name for name in ESTIMATOR_NAMES if name in names]
    study = ParametricStudy.objects.get(id=study_id)
    simulations = study.simulations.filter(
        status="completed",
        geometry__isnull=False,
    ).order_by("created_at")

    total = simulations.count()
    results: dict[str, Any] = {
        "total": total,
        "processed": 0,
        "skipped": 0,
        "failed": 0,
        "errors": [],
        "estimators": asked,
    }

    for current, sim in enumerate(simulations, start=1):
        stored = (sim.metrics or {}).get("fractal_estimators") or {}
        missing = asked if force else [name for name in asked if name not in stored]
        if not missing:
            results["skipped"] += 1
        else:
            try:
                blocks = compute_selected_estimators(
                    geometry_centers(bytes(sim.geometry or b"")), missing
                )
                # Re-read just before writing so a box-counting save made
                # meanwhile survives, then merge name by name.
                sim.refresh_from_db(fields=["metrics"])
                metrics = sim.metrics or {}
                merged = dict(metrics.get("fractal_estimators") or {})
                merged.update(blocks)
                metrics["fractal_estimators"] = {
                    name: merged[name] for name in ESTIMATOR_NAMES if name in merged
                }
                sim.metrics = metrics
                sim.save(update_fields=["metrics"])
                results["processed"] += 1
            except (KeyboardInterrupt, SystemExit, SoftTimeLimitExceeded):
                raise
            except BaseException as exc:  # noqa: BLE001 - a Rust panic is not an Exception
                logger.warning(f"Fractal estimators failed for simulation {sim.id}: {exc}")
                results["failed"] += 1
                results["errors"].append({"simulation_id": str(sim.id), "error": str(exc)})
        if progress_cb is not None:
            progress_cb(current, total)

    return results


def _bury_fractal_estimators_claim(
    task_id: Any,
    args: Any,
    *,
    expected_states: tuple[str, ...] = ("running",),
) -> None:
    """Write `failed` on this delivery's own claim only (pk + task id + state)."""
    if not task_id or not args:
        return
    from .models import ParametricStudy

    ParametricStudy.objects.filter(
        pk=str(args[0]),
        fractal_estimators_task_id=str(task_id),
        fractal_estimators_task_state__in=expected_states,
    ).update(
        fractal_estimators_task_state="failed",
        fractal_estimators_task_reserved_at=None,
    )


def _finish_fractal_estimators_claim(study_id: str, task_id: str) -> None:
    """Write `finished`, fenced on a live state so a cancel's tombstone wins."""
    from .models import ParametricStudy

    ParametricStudy.objects.filter(
        pk=study_id,
        fractal_estimators_task_id=task_id,
        fractal_estimators_task_state__in=("dispatched", "running"),
    ).update(
        fractal_estimators_task_state="finished",
        fractal_estimators_task_reserved_at=None,
    )


class _FractalEstimatorsClaimBurialTask(Task):  # type: ignore[misc]
    """Task base for `run_fractal_estimators_async`: bury the claim on failure."""

    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: Any,
        kwargs: Any,
        einfo: Any,
    ) -> None:
        try:
            _bury_fractal_estimators_claim(task_id, args)
        except Exception:  # noqa: BLE001
            logger.warning(
                "fractal-estimators claim burial failed for task %s",
                task_id,
                exc_info=True,
            )


@shared_task(  # type: ignore[untyped-decorator]
    bind=True,
    base=_FractalEstimatorsClaimBurialTask,
    name="apps.simulations.tasks.run_fractal_estimators_async",
)
def run_fractal_estimators_async(
    self: Any,
    study_id: str,
    names: list[str],
    force: bool,
) -> dict[str, Any]:
    """Deferred fractal estimators for work sets above BC_ASYNC_THRESHOLD.

    Progress goes to the Celery result backend as PROGRESS
    `{current, total, progress}`; the final return value lands under
    SUCCESS.
    """

    def _report(current: int, total: int) -> None:
        self.update_state(
            state="PROGRESS",
            meta={
                "current": current,
                "total": total,
                "progress": (current / total) if total else 1.0,
            },
        )

    from .models import ParametricStudy

    task_id = str(self.request.id or "")
    with transaction.atomic():
        locked = ParametricStudy.objects.select_for_update().get(pk=study_id)
        if (
            not task_id
            or locked.fractal_estimators_task_id != task_id
            or locked.fractal_estimators_task_state != "dispatched"
        ):
            raise Ignore()
        locked.fractal_estimators_task_state = "running"
        locked.fractal_estimators_task_reserved_at = timezone.now()
        locked.save(
            update_fields=[
                "fractal_estimators_task_state",
                "fractal_estimators_task_reserved_at",
            ]
        )

    result = run_fractal_estimators_for_study(study_id, names, force, progress_cb=_report)
    _finish_fractal_estimators_claim(study_id, task_id)
    return result


def _bury_fractal_estimators_claim_on_revoked(
    sender: Any = None,
    request: Any = None,
    terminated: bool = False,
    signum: Any = None,
    expired: bool = False,
    **kwargs: Any,
) -> None:
    """A revoke of a queued or running delivery buries its claim, scoped by task name."""
    if getattr(sender, "name", None) != run_fractal_estimators_async.name:
        return
    try:
        context = request or {}
        _bury_fractal_estimators_claim(
            context.get("id"),
            context.get("args") or (),
            expected_states=("dispatched", "running"),
        )
    except Exception:  # noqa: BLE001
        logger.warning("fractal-estimators revocation burial failed", exc_info=True)


task_revoked.connect(_bury_fractal_estimators_claim_on_revoked)


def fit_power_law_rg(
    n_values: list[int], rg_values: list[float], rp: float = 1.0
) -> tuple[float, float, float]:
    """Fit power-law relationship N = kf * (Rg/rp)^Df to get Df and kf.

    Args:
        n_values: List of particle counts
        rg_values: List of corresponding Rg values
        rp: Primary particle radius

    Returns:
        Tuple of (Df, kf, R²)
    """
    if len(n_values) < 3 or len(rg_values) < 3:
        return 0.0, 0.0, 0.0

    # Filter out invalid values
    valid = [(n, rg) for n, rg in zip(n_values, rg_values) if n > 0 and rg > 0]
    if len(valid) < 3:
        return 0.0, 0.0, 0.0

    n_arr = np.array([v[0] for v in valid], dtype=np.float64)
    rg_arr = np.array([v[1] for v in valid], dtype=np.float64)

    # Take log: log(N) = log(kf) + Df * log(Rg/rp)
    log_n = np.log(n_arr)
    log_rg_rp = np.log(rg_arr / rp)

    # Linear fit: y = a + b*x where y=log(N), x=log(Rg/rp), b=Df, a=log(kf)
    # Using least squares
    A = np.vstack([log_rg_rp, np.ones(len(log_rg_rp))]).T
    try:
        result = np.linalg.lstsq(A, log_n, rcond=None)
        df, log_kf = result[0]
        kf = math.exp(log_kf)

        # R² calculation
        residuals = log_n - (df * log_rg_rp + log_kf)
        ss_res = np.sum(residuals**2)
        ss_tot = np.sum((log_n - np.mean(log_n)) ** 2)
        r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        return float(df), float(kf), float(r_squared)
    except Exception:
        return 0.0, 0.0, 0.0


def compute_import_metrics(coords: np.ndarray, radii: np.ndarray) -> dict:
    """Compute all metrics for imported geometry.

    Similar to compute_limiting_metrics but also estimates Df/kf from Rg evolution.

    Args:
        coords: Particle coordinates (N x 3)
        radii: Particle radii (N,)

    Returns:
        Dictionary with all computed metrics
    """
    n_particles = len(coords)
    if n_particles == 0:
        return {
            # Df removed from imports: the Rg-law fit (compute_import_metrics
            # before T4) was misleading because per-particle add order is not
            # preserved across formats. T6 will wire
            # aglogen_core.box_counting_agglomerate as the primary Df source.
            "fractal_dimension": None,
            "fractal_dimension_std": None,
            "prefactor": 0.0,
            "radius_of_gyration": 0.0,
            "porosity": 0.0,
            "coordination": {"mean": 0.0, "std": 0.0},
            "anisotropy": 1.0,
            "asphericity": 0.0,
            "acylindricity": 0.0,
            "principal_moments": [0.0, 0.0, 0.0],
            "principal_axes": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        }

    # Use mean radius for calculations
    mean_radius = float(np.mean(radii))

    # Center of mass (mass-weighted for polydisperse)
    masses = radii**3  # Mass proportional to volume
    total_mass = masses.sum()
    cdg = (coords.T @ masses / total_mass) if total_mass > 0 else coords.mean(axis=0)
    centered = coords - cdg

    # Radius of gyration (mass-weighted)
    r_sq = np.sum(centered**2, axis=1)
    rg = math.sqrt(np.sum(masses * r_sq) / total_mass) if total_mass > 0 else 0.0

    # Porosity calculation
    particle_volumes = (4.0 / 3.0) * math.pi * radii**3
    total_particle_volume = particle_volumes.sum()
    effective_radius = rg + mean_radius
    aggregate_volume = (4.0 / 3.0) * math.pi * (effective_radius**3)
    porosity = (
        max(0.0, 1.0 - total_particle_volume / aggregate_volume)
        if aggregate_volume > 0
        else 0.0
    )

    # Coordination numbers via unified service (per-particle + distribution).
    # Historical note: old tolerance was 5% → now 1% (unified with neighbor_graph).
    # Drift documented in CHANGELOG.
    from apps.simulations.services.coordination import compute_coordination_data

    coord_data = compute_coordination_data(coords, radii)

    # Inertia tensor (mass-weighted)
    inertia = np.zeros((3, 3))
    for k, coord in enumerate(centered):
        m = masses[k]
        r2 = np.dot(coord, coord)
        inertia += m * (r2 * np.eye(3) - np.outer(coord, coord))
    inertia /= total_mass if total_mass > 0 else 1.0

    # Principal moments and axes
    eigenvalues, eigenvectors = np.linalg.eigh(inertia)
    idx = np.argsort(eigenvalues)
    eigenvalues = eigenvalues[idx]
    eigenvectors = eigenvectors[:, idx]

    # Shape descriptors
    I1, I2, I3 = eigenvalues
    anisotropy = float(I3 / I1) if I1 > 1e-10 else 1.0
    asphericity = float(I3 - 0.5 * (I1 + I2))
    acylindricity = float(I2 - I1)

    # Fractal dimension via box-counting (T6).
    #
    # Why box-counting instead of an Rg-law fit: the Rg-law approach depended
    # on the particle add-order which is not preserved (or even meaningful)
    # for CSV / .mat imports and produced misleading values (see explore.md
    # §4.3). Box-counting is order-independent — it measures how the sphere-
    # coverage scales with box size — so it's the correct primary Df source
    # for imported geometries.
    #
    # Threshold: we require N >= 50 before trusting the fit. Below ~50
    # particles there aren't enough points to resolve the power-law region
    # at multiple scales and any Df < 3.0 is noise-dominated.
    #
    # Failure policy: if aglogen_core raises (ffi, degenerate geometry,
    # installation issue) we log a warning, set Df to None with a note, and
    # keep the rest of the metrics — a metrics failure must NEVER crash an
    # import task.
    fractal_dimension: float | None = None
    fractal_dimension_std: float | None = None
    notes: dict[str, str] = {}

    if n_particles < 50:
        notes["fractal_dimension"] = (
            "Insufficient particles for stable box-counting (N < 50)"
        )
    else:
        try:
            import aglogen_core

            bc_result = aglogen_core.box_counting_agglomerate(
                np.ascontiguousarray(coords, dtype=np.float64),
                np.ascontiguousarray(radii, dtype=np.float64),
                precision=18,
            )
            fractal_dimension = float(bc_result.dimension)
            # aglogen_core returns the intrinsic std-error of the log-log
            # fit slope; prefer it over a crude R²-derived approximation.
            std_err = float(bc_result.std_error)
            fractal_dimension_std = std_err if math.isfinite(std_err) else None
            if not math.isfinite(fractal_dimension):
                fractal_dimension = None
                fractal_dimension_std = None
                notes["fractal_dimension"] = (
                    "Box-counting returned non-finite dimension"
                )
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:  # noqa: BLE001 — metrics must never crash import
            # A Rust panic is not an Exception. This guard's own docstring promised
            # a metrics failure never crashes an import, and it let the panic
            # through: the row was left `running` forever (measured by a judge on
            # PR #255). Widened for the same reason as the worker's outer net.
            logger.warning(
                "Box-counting failed for imported geometry: %s", exc, exc_info=True
            )
            fractal_dimension = None
            fractal_dimension_std = None
            notes["fractal_dimension"] = f"Box-counting failed: {exc}"

    result = {
        "fractal_dimension": fractal_dimension,
        "fractal_dimension_std": fractal_dimension_std,
        "radius_of_gyration": float(rg),
        "porosity": float(porosity),
        "coordination": {
            "mean": coord_data.mean,
            "std": coord_data.std,
            "per_particle": [
                {
                    "particle_id": p.particle_id,
                    "n_contacts": p.n_contacts,
                    "contact_neighbors": p.contact_neighbors,
                }
                for p in coord_data.per_particle
            ],
            "distribution": coord_data.distribution,
            "threshold_strategy": coord_data.threshold_strategy,
            "tolerance": coord_data.tolerance,
        },
        "anisotropy": anisotropy,
        "asphericity": asphericity,
        "acylindricity": acylindricity,
        "principal_moments": eigenvalues.tolist(),
        "principal_axes": eigenvectors.T.tolist(),
    }
    if notes:
        result["notes"] = notes
    return result


@shared_task(bind=True, max_retries=1)
def compute_import_metrics_task(self, simulation_id: str) -> dict:
    """Compute metrics for imported geometry.

    This task is used when importing agglomerate geometry from CSV files.
    The geometry is already stored, we just need to compute the metrics.

    Args:
        simulation_id: UUID string of the simulation

    Returns:
        Dictionary with task result status and metrics
    """
    import time

    from .models import Simulation, SimulationStatus

    simulation = Simulation.objects.get(id=UUID(simulation_id))

    # Update status to running
    simulation.status = SimulationStatus.RUNNING
    simulation.started_at = timezone.now()
    simulation.save(update_fields=["status", "started_at"])

    try:
        start_time = time.perf_counter()

        # Load geometry
        if simulation.geometry is None:
            raise ValueError("No geometry data found for imported simulation")

        buf = io.BytesIO(simulation.geometry)
        geometry_array = np.load(buf)
        coords = np.ascontiguousarray(geometry_array[:, :3])
        radii = np.ascontiguousarray(geometry_array[:, 3])

        # Compute metrics
        metrics = compute_import_metrics(coords, radii)

        execution_time_ms = int((time.perf_counter() - start_time) * 1000)

        # Update simulation
        simulation.metrics = metrics
        simulation.execution_time_ms = execution_time_ms
        simulation.engine_version = "python-import"
        simulation.status = SimulationStatus.COMPLETED
        simulation.completed_at = timezone.now()
        simulation.save()

        df = metrics.get("fractal_dimension")
        df_str = f"{df:.3f}" if isinstance(df, (int, float)) else "N/A"
        logger.info(
            f"Import metrics computed for simulation {simulation_id}: "
            f"Df={df_str}, "
            f"Rg={metrics['radius_of_gyration']:.2f}, "
            f"time={execution_time_ms}ms"
        )

        # Create notification
        create_simulation_notification(simulation, success=True)

        return {
            "status": "completed",
            "simulation_id": simulation_id,
            "fractal_dimension": metrics["fractal_dimension"],
            "radius_of_gyration": metrics["radius_of_gyration"],
            "execution_time_ms": execution_time_ms,
        }

    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
        logger.exception(f"Import metrics computation failed: {e}")
        simulation.status = SimulationStatus.FAILED
        simulation.error_message = str(e)
        simulation.completed_at = timezone.now()
        simulation.save()

        create_simulation_notification(simulation, success=False)

        return {
            "status": "failed",
            "simulation_id": simulation_id,
            "error": str(e),
        }


def dispatch_simulation_task(
    task: Any, simulation_id: UUID | str, algorithm: str
) -> Any:
    """Dispatch one simulation with algorithm-specific Celery time limits."""
    simulation_id_str = str(simulation_id)
    if algorithm == "tunable_cc":
        return task.apply_async(
            args=[simulation_id_str],
            time_limit=settings.CELERY_TUNABLE_CC_TASK_TIME_LIMIT,
            soft_time_limit=settings.CELERY_TUNABLE_CC_TASK_SOFT_TIME_LIMIT,
        )
    return task.delay(simulation_id_str)


@shared_task(bind=True, max_retries=1)
def run_simulation_task(self, simulation_id: str) -> dict:
    """Execute simulation using Rust engine."""
    from .models import Simulation, SimulationStatus

    simulation = Simulation.objects.get(id=UUID(simulation_id))

    # Update status to running
    simulation.status = SimulationStatus.RUNNING
    simulation.started_at = timezone.now()
    simulation.save(update_fields=["status", "started_at"])

    try:
        import aglogen_core

        algorithm = simulation.algorithm
        params = simulation.parameters
        seed = simulation.seed

        logger.info(
            f"Running {algorithm} simulation {simulation_id} "
            f"with {params.get('n_particles', 1000)} particles"
        )

        # NOTE on units: the Rust engine is dimensionless. The primary-particle
        # diameter (`primary_particle_diameter_nm`, v2) / radius
        # (`primary_particle_radius_nm`, v1) is NOT an engine input — it is a
        # display/export scale applied at every read boundary via
        # apps.simulations.services.params.get_scale_factor_nm. Below, the
        # engine receives the per-particle distribution sizes (`radius_min` /
        # `radius_max`) directly from the stored parameters in engine units,
        # unchanged across schema versions.

        # Get radius parameters (support both old and new parameter names)
        radius_min = (
            params.get("radius_min")
            or params.get("seed_radius")
            or params.get("particle_radius")
            or 1.0
        )
        radius_max = params.get(
            "radius_max"
        )  # None means monodisperse (same as radius_min)

        # Get sintering parameters
        sintering_coeff = params.get("sintering_coeff", 1.0)  # 1.0 = no sintering
        sintering_type = params.get(
            "sintering_type", "fixed"
        )  # "fixed", "uniform", or "normal"
        sintering_min = params.get("sintering_min", 0.85)  # For uniform distribution
        sintering_max = params.get("sintering_max", 0.95)  # For uniform distribution
        sintering_std = params.get("sintering_std", 0.05)  # For normal distribution

        # #460: primary_size distribution (nm) -> engine units. The
        # conversion reference is the distribution's own center (D1: the
        # engine is dimensionless; μ→1.0, σ→σ/μ). None = legacy
        # radius_min/radius_max path, untouched.
        primary_size_cfg = params.get("primary_size")
        primary_size_engine = None
        # JD460-A-002/B-002: only the algorithms that sample each
        # primary's size receive the kwarg — fracval's sizes come from
        # its lognormal geometric_std, so a row carrying the key must
        # not produce an audit describing a distribution the engine
        # never saw (PS.1/PS.3). The serializer already refuses the
        # key for these algorithms; this is defense in depth.
        if primary_size_cfg and algorithm in PRIMARY_SIZE_ALGORITHMS:
            primary_size_engine = primary_size_nm_to_engine(primary_size_cfg)
        center_nm = (
            primary_size_center_nm(primary_size_cfg)
            if primary_size_engine is not None
            else None
        )

        # Run the appropriate algorithm
        if algorithm == "dla":
            result = aglogen_core.run_dla(
                n_particles=params.get("n_particles", 1000),
                sticking_probability=params.get("sticking_probability", 1.0),
                lattice_size=params.get("lattice_size", 200),
                radius_min=radius_min,
                radius_max=radius_max,
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "cca":
            result = aglogen_core.run_cca(
                n_particles=params.get("n_particles", 1000),
                sticking_probability=params.get("sticking_probability", 1.0),
                radius_min=radius_min,
                radius_max=radius_max,
                box_size=params.get("box_size", 100.0),
                single_agglomerate=params.get("single_agglomerate", True),
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "ballistic":
            result = aglogen_core.run_ballistic(
                n_particles=params.get("n_particles", 1000),
                sticking_probability=params.get("sticking_probability", 1.0),
                radius_min=radius_min,
                radius_max=radius_max,
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "ballistic_cc":
            # Ballistic Cluster-Cluster aggregation (thesis section 6.2)
            result = aglogen_core.run_ballistic_cc(
                n_particles=params.get("n_particles", 1000),
                sticking_probability=params.get("sticking_probability", 1.0),
                radius_min=radius_min,
                radius_max=radius_max,
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "tunable":
            # Tunable PC with controllable fractal dimension.
            # `target_kf` is guarded for the same reason as in `tunable_cc`
            # (#232, #293): 0.0 and negatives make the binding never return, so
            # the child stayed `queued` for ever and the study never settled.
            # `kf > 0` is the boundary measured against the engine, which
            # completes at 0.05 and returns for 2.8 or 3.0.
            # `isinstance` first and bools refused: a list would raise inside the
            # comparison and `true` would pass as 1.0 (#231's class).
            target_kf = params.get("target_kf", 1.3)
            if isinstance(target_kf, bool) or not isinstance(
                target_kf, (int, float)
            ):
                raise ValueError(
                    f"target_kf must be a number, got {type(target_kf).__name__}"
                )
            if not target_kf > 0:
                raise ValueError("target_kf must be greater than 0")

            result = aglogen_core.run_tunable(
                n_particles=params.get("n_particles", 1000),
                target_df=params.get("target_df", 1.8),
                target_kf=target_kf,
                radius_min=radius_min,
                radius_max=radius_max,
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "tunable_cc":
            # Tunable CC with controllable fractal dimension (cluster-cluster)
            # The range is its siblings' *policy*, not the engine's panic boundary:
            # `run_tunable_cc` runs 0.5 or 9.9 happily and panics on 1e308 and on
            # negatives, while `fracval` and `box_rfa` refuse anything outside
            # [1.0, 3.0]. Same policy and same message, so a value the UI already
            # restricts cannot mean something different here than in the batch
            # algorithms (#232, approved as that decision).
            # `target_kf` is guarded for a sharper reason: 0.0 and negatives panic
            # the binding for real, and the binding validates neither value where
            # `run_fracval` and `run_gcca` validate both.
            # `isinstance` first and bools refused: a list would raise inside the
            # comparison and `true` would pass as 1.0 (#231's class).
            # #517: expanded first, like kf below. When a Df distribution is
            # present the engine reads it, so the scalar check is skipped.
            df_kwargs = expand_distribution_kwargs(
                "df", params.get("target_df_distribution")
            )
            target_df = params.get("target_df", 1.8)
            if not df_kwargs:
                if isinstance(target_df, bool) or not isinstance(
                    target_df, (int, float)
                ):
                    raise ValueError(
                        f"target_df must be a number, got {type(target_df).__name__}"
                    )
                if not (1.0 <= target_df <= 3.0):
                    raise ValueError("target_df must be between 1.0 and 3.0")

            # PYA-15: expand distribution configs first. When a distribution is
            # present it is what the engine reads, so the scalar checks below have
            # to know whether they are used at all.
            # When absent, empty dict → engine uses legacy scalars.
            dpo_kwargs = expand_distribution_kwargs(
                "dpo", params.get("dpo_distribution")
            )
            kf_kwargs = expand_distribution_kwargs(
                "kf", params.get("target_kf_distribution")
            )

            # `kf > 0` is the domain the spec states and the engine's own
            # boundary: it panics at 0.0 and at negatives and completes at 0.05,
            # 2.8 and 3.0. This branch's first attempt borrowed `fracval`'s policy
            # window (0.1-2.7) and judgment day caught it deleting runs that used
            # to finish, so it now refuses only what panics.
            # Skipped when a distribution supplies kf: the engine then reads the
            # distribution, and a 0.0 scalar next to `{mode: fixed, value: 1.3}`
            # is not a fault.
            target_kf = params.get("target_kf", 1.3)
            if not kf_kwargs:
                if isinstance(target_kf, bool) or not isinstance(
                    target_kf, (int, float)
                ):
                    raise ValueError(
                        f"target_kf must be a number, got {type(target_kf).__name__}"
                    )
                if not target_kf > 0:
                    raise ValueError("target_kf must be greater than 0")
            # seed_type: read from the model field (set via API/serializer).
            # The binding accepts None (→ monomers default) for backward compat.
            sim_seed_type: str | None = getattr(simulation, "seed_type", None)

            result = aglogen_core.run_tunable_cc(
                n_particles=params.get("n_particles", 1000),
                target_df=target_df,
                target_kf=target_kf,
                radius_min=radius_min,
                radius_max=radius_max,
                seed_cluster_size=params.get("seed_cluster_size"),
                # #290: refused with a message, never clipped to a ceiling.
                # `max_placement_attempts` in the `fracval` branch above is clamped
                # (`min(max(10, x), 10_000)`) and that is the shape this branch must
                # not copy: measured, a bigger value changes the result, so a clipped
                # value is a different experiment returned as the one that was asked
                # for. The window lives in `param_policy` so the 400 and this refusal
                # are the same sentence.
                max_rotation_attempts=rotation_attempts(params),
                sintering_coeff=sintering_coeff,
                sintering_type=sintering_type,
                sintering_min=sintering_min,
                sintering_max=sintering_max,
                sintering_std=sintering_std,
                seed=seed,
                seed_type=sim_seed_type,
                primary_size=primary_size_engine,
                **dpo_kwargs,
                **kf_kwargs,
                **df_kwargs,
            )
        elif algorithm == "fracval":
            # FracVAL algorithm (Morán et al. 2019) - polydisperse cluster-cluster
            # Server-side parameter validation to prevent DoS and invalid inputs
            n_particles = params.get("n_particles", 100)
            target_df = params.get("target_df", 1.8)
            target_kf = params.get("target_kf", 1.3)
            geometric_mean = params.get("geometric_mean", 1.0)
            geometric_std = params.get("geometric_std", 1.0)
            max_placement_attempts = params.get("max_placement_attempts", 1000)

            # Validation with safe limits
            if not (2 <= n_particles <= 10000):
                raise ValueError("n_particles must be between 2 and 10000")
            if not (1.0 <= target_df <= 3.0):
                raise ValueError("target_df must be between 1.0 and 3.0")
            if not (0.1 <= target_kf <= 2.7):
                raise ValueError("target_kf must be between 0.1 and 2.7")
            if not (0.1 <= geometric_mean <= 100.0):
                raise ValueError("geometric_mean must be between 0.1 and 100.0")
            if not (1.0 <= geometric_std <= 5.0):
                raise ValueError("geometric_std must be between 1.0 and 5.0")
            # Cap max_placement_attempts to prevent DoS
            max_placement_attempts = min(max(10, max_placement_attempts), 10000)

            result = aglogen_core.run_fracval(
                n_particles=n_particles,
                target_df=target_df,
                target_kf=target_kf,
                geometric_mean=geometric_mean,
                geometric_std=geometric_std,
                max_placement_attempts=max_placement_attempts,
                seed=seed,
            )
        elif algorithm == "gcca":
            # Generalized CCA (Tomchuk & Avdeev 2020)
            result = aglogen_core.run_gcca(
                n_particles=params.get("n_particles", 100),
                target_df=params.get("target_df", 1.8),
                target_kf=params.get("target_kf", 1.3),
                radius_min=radius_min,
                radius_max=radius_max if radius_max else radius_min,
                split_strategy=params.get("split_strategy", "symmetric"),
                stochastic_mean_ratio=params.get("stochastic_mean_ratio", 0.5),
                stochastic_std_ratio=params.get("stochastic_std_ratio", 0.1),
                max_placement_attempts=params.get("max_placement_attempts", 1000),
                seed=seed,
                primary_size=primary_size_engine,
            )
        elif algorithm == "box_rfa":
            # Box-Counting RFA (Brown et al. 2010) - grid-based fractal construction
            # Server-side validation to prevent DoS and invalid inputs
            target_df = params.get("target_df", 1.8)
            n_levels = params.get("n_levels", 6)
            connectivity_method = params.get("connectivity_method", "random_walk")
            target_n_particles = params.get("n_particles")
            # single_aggregate: if True, ensures a single connected component (may have higher Df)
            # if False, allows multiple clusters but achieves more accurate target Df
            single_aggregate = params.get(
                "single_aggregate", False
            )  # Default to accurate Df

            # Validation with safe limits to prevent OOM/DoS
            if not (1.0 <= target_df <= 3.0):
                raise ValueError("target_df must be between 1.0 and 3.0")
            if not (3 <= n_levels <= 8):
                raise ValueError(
                    "n_levels must be between 3 and 8 (higher values cause excessive memory usage)"
                )
            if connectivity_method not in ("random_walk", "nearest_neighbor"):
                raise ValueError(
                    "connectivity_method must be 'random_walk' or 'nearest_neighbor'"
                )
            if target_n_particles is not None and not (
                10 <= target_n_particles <= 10000
            ):
                raise ValueError("target_n_particles must be between 10 and 10000")

            result = aglogen_core.run_box_rfa(
                target_df=target_df,
                n_levels=n_levels,
                particle_radius=radius_min,
                connectivity_method=connectivity_method,
                target_n_particles=target_n_particles,
                single_aggregate=single_aggregate,
                seed=seed,
            )
        elif algorithm == "limiting":
            # Limiting case geometry (deterministic, no simulation)
            import time

            start_time = time.perf_counter()

            n_particles = params.get("n_particles", 100)
            configuration_type = params.get("configuration_type", None)
            packing = params.get("packing", "HC")
            layers = params.get("layers")  # Optional: layer-based input
            sintering_coeff = params.get("sintering_coeff", 1.0)
            radius = radius_min

            # If configuration_type is provided, infer geometry_type from it
            # This allows varying configuration_type in batch studies
            if configuration_type:
                geometry_type, _ = infer_geometry_from_config(configuration_type)
            else:
                geometry_type = params.get("geometry_type", "chain")

            # Generate coordinates based on geometry type and configuration
            if geometry_type == "chain":
                df = 1.0
                config = configuration_type or "lineal"

                if config == "lineal":
                    coordinates = generate_linear_chain(
                        n_particles, radius, sintering_coeff
                    )
                elif config == "cruz2d":
                    coordinates = generate_cruz2d(n_particles, radius, sintering_coeff)
                elif config == "asterisco":
                    coordinates = generate_asterisco(
                        n_particles, radius, sintering_coeff
                    )
                elif config == "cruz3d":
                    coordinates = generate_cruz3d(n_particles, radius, sintering_coeff)
                else:
                    coordinates = generate_linear_chain(
                        n_particles, radius, sintering_coeff
                    )

            elif geometry_type == "plane":
                df = 2.0
                config = configuration_type or "plano"

                if config == "plano":
                    coordinates = generate_hexagonal_plane(
                        n_particles=n_particles if layers is None else None,
                        layers=layers,
                        radius=radius,
                        packing=packing,
                        complete_rings=True,
                        sintering_coeff=sintering_coeff,
                    )
                elif config == "dobleplano":
                    use_layers = (
                        layers
                        if layers is not None
                        else max(1, int(math.sqrt(n_particles / 4)))
                    )
                    coordinates = generate_doble_plano(
                        use_layers, radius, packing, sintering_coeff
                    )
                elif config == "tripleplano":
                    use_layers = (
                        layers
                        if layers is not None
                        else max(1, int(math.sqrt(n_particles / 6)))
                    )
                    coordinates = generate_triple_plano(
                        use_layers, radius, sintering_coeff
                    )
                else:
                    coordinates = generate_hexagonal_plane(
                        n_particles=n_particles,
                        radius=radius,
                        packing=packing,
                        complete_rings=True,
                        sintering_coeff=sintering_coeff,
                    )

            elif geometry_type == "sphere":
                df = 3.0
                config = configuration_type or "cuboctaedro"

                # For small N (1-6), use special configurations
                if n_particles <= 6 and layers is None:
                    coordinates = generate_hcp_sphere(
                        n_particles=n_particles,
                        radius=radius,
                        packing=packing,
                        sintering_coeff=sintering_coeff,
                    )
                else:
                    # Use layer-based or estimate layers from n_particles
                    use_layers = (
                        layers
                        if layers is not None
                        else max(1, int((n_particles / 13) ** (1 / 3)))
                    )
                    coordinates = generate_cuboctaedro(
                        use_layers, radius, packing, sintering_coeff
                    )
            else:
                raise ValueError(f"Unknown geometry type: {geometry_type}")

            # Update n_particles to actual count (may differ for complete geometries)
            actual_n = len(coordinates)
            if actual_n != n_particles:
                logger.info(
                    f"Limiting geometry: adjusted particle count from {n_particles} to {actual_n} "
                    f"for {configuration_type or geometry_type} geometry"
                )
                n_particles = actual_n

            # Compute prefactor with actual particle count
            if geometry_type == "chain":
                kf = compute_kf_chain(n_particles)
            elif geometry_type == "plane":
                kf = compute_kf_plane(n_particles)
            else:
                kf = compute_kf_sphere(n_particles)

            radii = np.full(n_particles, radius)
            execution_time_ms = int((time.perf_counter() - start_time) * 1000)

            # Compute metrics (pass radius for porosity calculation)
            metrics = compute_limiting_metrics(coordinates, n_particles, radius)
            metrics["fractal_dimension"] = df
            metrics["prefactor"] = kf

            # Convert coordinates to bytes (N x 4: x, y, z, radius)
            geometry_array = np.column_stack([coordinates, radii.reshape(-1, 1)])
            buffer = io.BytesIO()
            np.save(buffer, geometry_array)
            simulation.geometry = buffer.getvalue()
            simulation.metrics = metrics
            simulation.execution_time_ms = execution_time_ms
            simulation.engine_version = "python"

            # Update parameters to reflect actual N and configuration
            updated_params = dict(simulation.parameters)
            updated_params["n_particles"] = n_particles
            updated_params["geometry_type"] = geometry_type
            updated_params["configuration_type"] = configuration_type or config
            updated_params["packing"] = packing
            updated_params["fractal_dimension"] = df
            simulation.parameters = updated_params

            simulation.status = SimulationStatus.COMPLETED
            simulation.completed_at = timezone.now()
            simulation.save()

            logger.info(
                f"Limiting geometry {simulation_id} ({config}, packing={packing}) completed: "
                f"Df={df:.1f}, kf={kf:.3f}, N={n_particles}, Rg={metrics['radius_of_gyration']:.2f}, "
                f"porosity={metrics['porosity']:.3f}, time={execution_time_ms}ms"
            )

            # Run box-counting if configured in parent study
            bc_result = None
            try:
                bc_result = run_box_counting_if_configured(simulation_id)
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
                # Runs AFTER the row was saved COMPLETED: a panic reaching the
                # outer net would rewrite a finished run as failed while its
                # study stayed completed. The first version of this fix widened
                # one of the two box-counting guards and left this one blind
                # (measured by a judge on PR #255).
                logger.warning(
                    f"Box-counting failed for limiting case {simulation_id}: {e}"
                )
                # Don't fail the whole simulation for box-counting error

            # #510: the study's 3D estimators, same never-fail contract.
            try:
                run_fractal_estimators_if_configured(simulation_id)
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
                logger.warning(
                    f"Fractal estimators failed for limiting case {simulation_id}: {e}"
                )

            # #512: FRAKTAL is queued, never awaited; same never-fail contract.
            try:
                run_fraktal_if_configured(simulation_id)
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
                logger.warning(f"FRAKTAL enqueue failed for limiting case {simulation_id}: {e}")

            # Create notification for user
            create_simulation_notification(simulation, success=True)

            return {
                "status": "completed",
                "simulation_id": simulation_id,
                "fractal_dimension": df,
                "box_counting": bc_result,
                "execution_time_ms": execution_time_ms,
            }
        else:
            raise ValueError(f"Unknown algorithm: {algorithm}")

        # Convert coordinates to bytes (N x 4: x, y, z, radius)
        geometry_array = np.column_stack(
            [result.coordinates, result.radii.reshape(-1, 1)]
        )
        buffer = io.BytesIO()
        np.save(buffer, geometry_array)
        simulation.geometry = buffer.getvalue()

        # Compute per-particle coordination data via unified service.
        # The Rust engine already computes mean/std, but we need the full
        # per-particle contact list + distribution histogram for exports.
        from apps.simulations.services.coordination import compute_coordination_data

        coord_data = compute_coordination_data(result.coordinates, result.radii)

        budget_exhausted = bool(getattr(result, "budget_exhausted", False))
        operations_used = int(getattr(result, "operations_used", 0))

        # Store metrics
        simulation.metrics = {
            "fractal_dimension": float(result.fractal_dimension),
            "fractal_dimension_std": float(result.fractal_dimension_std),
            "prefactor": float(result.prefactor),
            "radius_of_gyration": float(result.radius_of_gyration),
            "porosity": float(result.porosity),
            "coordination": {
                "mean": coord_data.mean,
                "std": coord_data.std,
                "per_particle": [
                    {
                        "particle_id": p.particle_id,
                        "n_contacts": p.n_contacts,
                        "contact_neighbors": p.contact_neighbors,
                    }
                    for p in coord_data.per_particle
                ],
                "distribution": coord_data.distribution,
                "threshold_strategy": coord_data.threshold_strategy,
                "tolerance": coord_data.tolerance,
            },
            "rg_evolution": result.rg_evolution.tolist(),
            # Issue #275: the particle count of each rg_evolution point, as the
            # engine recorded them. One point is one successful merge, so these
            # jump and repeat; a client must not rebuild them from the array length.
            #
            # Read defensively: a wheel built before #275 has no such attribute, and
            # an AttributeError here would turn a completed run into a failed one.
            # Absent counts are a supported state -- the client says the axis was
            # rebuilt -- so the key is always present and may be empty.
            "rg_evolution_n": [int(n) for n in getattr(result, "rg_evolution_n", [])],
            # Inertia tensor analysis
            "anisotropy": float(result.anisotropy),
            "asphericity": float(result.asphericity),
            "acylindricity": float(result.acylindricity),
            "principal_moments": result.principal_moments.tolist(),
            "principal_axes": result.principal_axes.tolist(),
            "budget_exhausted": budget_exhausted,
            "operations_used": operations_used,
        }
        # Persist per-merge diagnostic trace (R16.7). The attribute is
        # always present on the binding (Vec<MergeTraceEntry> → PyList);
        # non-CC algorithms return an empty list so the key is safe to
        # include unconditionally. Legacy rows without the key are
        # handled by the consumer (R16.8).
        merge_trace = getattr(result, "merge_trace", None)
        if merge_trace is not None:
            simulation.metrics["merge_trace"] = list(merge_trace)

        # #517: the Df the run actually aimed at (sampled from
        # `target_df_distribution`, or `target_df` itself). Read defensively: a
        # wheel built before #517 has no such attribute.
        target_df_used = getattr(result, "target_df_used", None)
        if target_df_used is not None:
            simulation.metrics["target_df_used"] = float(target_df_used)

        # #460 S3 — distribution audit: what was INTRODUCED (the nm
        # distribution, verbatim) and what the simulation GENERATED
        # (realized values, re-scaled to nm). Read defensively: a wheel
        # built before #460 has no distribution_inputs, and its absence
        # must not turn a completed run into a failed one.
        if primary_size_engine is not None and center_nm is not None:
            radii_nm = [
                float(r) * center_nm
                for r in result.radii.tolist()
            ]
            audit: dict[str, dict[str, object] | None] = {
                "primary_size": {
                    # input: EXACTLY what was introduced (nm), verbatim.
                    "input_nm": primary_size_cfg,
                    "center_nm": center_nm,
                    # realized: per-primary diameters, re-scaled (D1).
                    "realized_nm": {
                        "min": min(radii_nm) if radii_nm else None,
                        "max": max(radii_nm) if radii_nm else None,
                        "mean": (
                            sum(radii_nm) / len(radii_nm) if radii_nm else None
                        ),
                    },
                }
            }
            engine_specs: dict[str, dict[str, float | str] | None] = {}
            distribution_inputs = getattr(result, "distribution_inputs", None)
            if distribution_inputs is not None:
                engine_specs = distribution_inputs()
                # The engine spec (relative units) is reported alongside
                # for cross-checking: input_nm × (spec/1.0) ≈ realized.
                audit["engine_specs"] = {
                    k: (dict(v) if v is not None else None)
                    for k, v in engine_specs.items()
                }
            # JD460-A-007/B-005: S3 pairs every sampled parameter's input
            # with its generated value — kf was input-only. The realized
            # target_kf travels beside its input spec (engine units: kf
            # is dimensionless, no nm re-scaling applies).
            target_kf_used = getattr(result, "target_kf_used", None)
            if target_kf_used is not None:
                kf_input = engine_specs.get("target_kf")
                audit["target_kf"] = {
                    "input": dict(kf_input) if kf_input is not None else None,
                    "realized": float(target_kf_used),
                }
            simulation.metrics["distribution_audit"] = audit

        simulation.execution_time_ms = result.execution_time_ms
        simulation.engine_version = aglogen_core.version()

        simulation.status = SimulationStatus.COMPLETED
        simulation.completed_at = timezone.now()
        simulation.save()

        logger.info(
            f"Simulation {simulation_id} completed: "
            f"Df={result.fractal_dimension:.3f}, Rg={result.radius_of_gyration:.2f}, "
            f"time={result.execution_time_ms}ms"
        )

        # Run box-counting if configured in parent study
        bc_result = None
        try:
            bc_result = run_box_counting_if_configured(simulation_id)
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
            # Box-counting must not fail the simulation, and that includes a panic
            # from the engine. The row is already COMPLETED on this line, so
            # letting it reach the outer handler rewrote a finished run as
            # `failed` while its study stayed `completed` - a pair no other path
            # can produce for an engine panic (measured by a judge on PR #255).
            logger.warning(f"Box-counting failed for {simulation_id}: {e}")
            # Don't fail the whole simulation for box-counting error

        # #510: the study's 3D estimators, same never-fail contract.
        try:
            run_fractal_estimators_if_configured(simulation_id)
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
            logger.warning(f"Fractal estimators failed for {simulation_id}: {e}")

        # #512: FRAKTAL is queued, never awaited; same never-fail contract.
        try:
            run_fraktal_if_configured(simulation_id)
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
            logger.warning(f"FRAKTAL enqueue failed for {simulation_id}: {e}")

        # A budget-exhausted tunable run is a valid, persisted partial result;
        # do not present it to the user as an ordinary full success.
        create_simulation_notification(
            simulation,
            success=True,
            partial=budget_exhausted,
        )

        # TODO: Enable RAG indexing when pgvector is available (see docs/RAG_IMPLEMENTATION_STATUS.md)
        # try:
        #     from apps.rag.tasks import index_simulation_task
        #     index_simulation_task.delay(str(simulation.id))
        # except Exception as e:
        #     logger.warning(f"Failed to queue RAG indexing for simulation {simulation_id}: {e}")

        return {
            "status": "completed",
            "simulation_id": simulation_id,
            "fractal_dimension": simulation.metrics["fractal_dimension"],
            "execution_time_ms": simulation.execution_time_ms,
            "box_counting": bc_result,
            "budget_exhausted": budget_exhausted,
            "operations_used": operations_used,
        }

    except ImportError as e:
        logger.error(f"aglogen_core not installed: {e}")
        simulation.status = SimulationStatus.FAILED
        simulation.error_message = "Rust engine not installed. Run: cd aglogen_core && maturin develop --release"
        simulation.completed_at = timezone.now()
        simulation.save()

        # Create notification for user
        create_simulation_notification(simulation, success=False)

        return {
            "status": "failed",
            "simulation_id": simulation_id,
            "error": str(simulation.error_message),
        }

    except (KeyboardInterrupt, SystemExit):
        # Operator signals are not simulation failures: a worker being stopped or
        # a deploy must not record healthy work as broken (#115, point 15).
        raise

    except BaseException as e:  # noqa: BLE001 - a Rust panic is not an Exception
        # `PanicException` derives from `BaseException`, so the old `except
        # Exception` let it escape: in production the task died and the row kept
        # its status, leaving the study `running` with a child that never
        # settles. Measured in #232 (`target_df`) and recorded in #115 point 15
        # (`kf_std`): the set of inputs that panic the engine has never been
        # enumerated, so the fix is here rather than one guard per door.
        logger.exception(f"Simulation {simulation_id} failed: {e}")
        simulation.status = SimulationStatus.FAILED
        simulation.error_message = str(e)
        simulation.completed_at = timezone.now()
        simulation.save()

        # Create notification for user
        create_simulation_notification(simulation, success=False)

        return {
            "status": "failed",
            "simulation_id": simulation_id,
            "error": str(e),
        }


@shared_task(bind=True, max_retries=1)
def run_optical_task(
    self,
    simulation_id: str,
    wavelength: float = 550.0,
    refractive_index_n: float = 1.95,
    refractive_index_k: float = 0.79,
    medium_index: float = 1.0,
) -> dict:
    """Compute optical properties of a simulation using T-Matrix method.

    Args:
        simulation_id: UUID of the completed simulation
        wavelength: Wavelength in vacuum (nm)
        refractive_index_n: Real part of particle refractive index
        refractive_index_k: Imaginary part of particle refractive index
        medium_index: Refractive index of surrounding medium

    Returns:
        Dictionary with optical properties results
    """
    from .models import Simulation, SimulationStatus

    simulation = Simulation.objects.get(id=UUID(simulation_id))

    # Check simulation is completed
    if simulation.status != SimulationStatus.COMPLETED:
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": f"Simulation must be completed. Current status: {simulation.status}",
        }

    if simulation.geometry is None:
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": "Simulation has no geometry data",
        }

    try:
        import aglogen_core

        # Load geometry
        buf = io.BytesIO(simulation.geometry)
        geometry_array = np.load(buf)
        coords = geometry_array[:, :3].flatten()  # Flatten for T-Matrix function
        radii = geometry_array[:, 3]

        logger.info(
            f"Running T-Matrix optical calculation for simulation {simulation_id} "
            f"with {len(radii)} particles at λ={wavelength}nm"
        )

        # Run T-Matrix calculation
        result = aglogen_core.run_tmatrix(
            coordinates=coords,
            radii=radii,
            wavelength=wavelength,
            refractive_index_n=refractive_index_n,
            refractive_index_k=refractive_index_k,
            medium_index=medium_index,
            orientation_averaging=False,
            n_angles=181,
        )

        # Build optical results dictionary
        optical_results = {
            "wavelength": wavelength,
            "refractive_index": {"n": refractive_index_n, "k": refractive_index_k},
            "medium_index": medium_index,
            "c_ext": float(result.c_ext),
            "c_sca": float(result.c_sca),
            "c_abs": float(result.c_abs),
            "q_ext": float(result.q_ext),
            "q_sca": float(result.q_sca),
            "q_abs": float(result.q_abs),
            "asymmetry_g": float(result.asymmetry_g),
            "single_scatter_albedo": float(result.single_scatter_albedo),
            "geometric_cross_section": float(result.geometric_cross_section),
            "execution_time_ms": int(result.execution_time_ms),
        }

        # Store in simulation metrics
        metrics = simulation.metrics or {}
        metrics["optical"] = optical_results
        simulation.metrics = metrics
        simulation.save(update_fields=["metrics"])

        logger.info(
            f"Optical calculation for {simulation_id} completed: "
            f"Cext={result.c_ext:.4e}, Csca={result.c_sca:.4e}, g={result.asymmetry_g:.4f}"
        )

        return {
            "status": "completed",
            "simulation_id": simulation_id,
            "optical": optical_results,
        }

    except ImportError as e:
        logger.error(f"aglogen_core not installed: {e}")
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": "Rust engine not installed",
        }

    except Exception as e:
        logger.exception(f"Optical calculation for {simulation_id} failed: {e}")
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": str(e),
        }


@shared_task(bind=True, max_retries=1)
def run_dda_task(
    self,
    simulation_id: str,
    wavelength: float = 550.0,
    refractive_index_n: float = 1.95,
    refractive_index_k: float = 0.79,
    medium_index: float = 1.0,
    dipoles_per_wavelength: float = 10.0,
    polarizability: str = "ldr",
    solver_tolerance: float = 1e-5,
    max_iterations: int = 1000,
) -> dict:
    """Compute optical properties using Discrete Dipole Approximation (DDA).

    Args:
        simulation_id: UUID of the completed simulation
        wavelength: Wavelength in vacuum (nm)
        refractive_index_n: Real part of particle refractive index
        refractive_index_k: Imaginary part of particle refractive index
        medium_index: Refractive index of surrounding medium
        dipoles_per_wavelength: Dipole spacing control (10-20 typical)
        polarizability: 'cm' (Clausius-Mossotti), 'ldr' (Lattice Dispersion), 'dgf'
        solver_tolerance: BiCGSTAB solver tolerance
        max_iterations: Maximum solver iterations

    Returns:
        Dictionary with optical properties results
    """
    from .models import Simulation, SimulationStatus

    simulation = Simulation.objects.get(id=UUID(simulation_id))

    if simulation.status != SimulationStatus.COMPLETED:
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": f"Simulation must be completed. Current status: {simulation.status}",
        }

    if simulation.geometry is None:
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": "Simulation has no geometry data",
        }

    try:
        import aglogen_core

        buf = io.BytesIO(simulation.geometry)
        geometry_array = np.load(buf)
        coords = geometry_array[:, :3].flatten()
        radii = geometry_array[:, 3]

        logger.info(
            f"Running DDA optical calculation for simulation {simulation_id} "
            f"with {len(radii)} particles at λ={wavelength}nm"
        )

        result = aglogen_core.run_dda(
            coordinates=coords,
            radii=radii,
            wavelength=wavelength,
            refractive_index_n=refractive_index_n,
            refractive_index_k=refractive_index_k,
            medium_index=medium_index,
            dipoles_per_wavelength=dipoles_per_wavelength,
            polarizability=polarizability,
            solver_tolerance=solver_tolerance,
            max_iterations=max_iterations,
        )

        optical_results = {
            "method": "dda",
            "wavelength": wavelength,
            "refractive_index": {"n": refractive_index_n, "k": refractive_index_k},
            "medium_index": medium_index,
            "c_ext": float(result.c_ext),
            "c_sca": float(result.c_sca),
            "c_abs": float(result.c_abs),
            "q_ext": float(result.q_ext),
            "q_sca": float(result.q_sca),
            "q_abs": float(result.q_abs),
            "asymmetry_g": float(result.asymmetry_g),
            "single_scatter_albedo": float(result.single_scatter_albedo),
            "geometric_cross_section": float(result.geometric_cross_section),
            "execution_time_ms": int(result.execution_time_ms),
            "dda_params": {
                "dipoles_per_wavelength": dipoles_per_wavelength,
                "polarizability": polarizability,
            },
        }

        metrics = simulation.metrics or {}
        metrics["optical_dda"] = optical_results
        simulation.metrics = metrics
        simulation.save(update_fields=["metrics"])

        logger.info(
            f"DDA calculation for {simulation_id} completed: "
            f"Cext={result.c_ext:.4e}, Csca={result.c_sca:.4e}"
        )

        return {
            "status": "completed",
            "simulation_id": simulation_id,
            "optical_dda": optical_results,
        }

    except ImportError as e:
        logger.error(f"aglogen_core not installed: {e}")
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": "Rust engine not installed",
        }

    except Exception as e:
        logger.exception(f"DDA calculation for {simulation_id} failed: {e}")
        return {
            "status": "error",
            "simulation_id": simulation_id,
            "error": str(e),
        }


# ============================================================================
# Batch projection export
# ============================================================================


def _batch_storage_dir() -> str:
    """Return (and lazily create) the directory for batch projection ZIPs."""
    import os as _os

    from django.conf import settings

    media_root = getattr(settings, "MEDIA_ROOT", None)
    base = str(media_root) if media_root else str(settings.BASE_DIR)
    storage_dir = _os.path.join(base, "projections")
    _os.makedirs(storage_dir, exist_ok=True)
    return storage_dir


def _build_batch_projections_zip_impl(
    task_self,
    study_id: str,
    simulation_ids: list[str],
    mode: str,
    config: dict,
) -> dict:
    """Core logic for batch projection ZIP (callable from tests with a fake self).

    Args:
        task_self: Celery task instance or test fake with ``update_state``.
        study_id: UUID string of the ParametricStudy.
        simulation_ids: List of simulation UUID strings.
        mode: ``"grid"`` | ``"fibonacci"`` | ``"legacy"``.
        config: Mode-specific config dict.

    Returns:
        Dict with ``zip_path``, ``download_filename``, ``total_sims_processed``,
        ``successful_sims``, ``failed_sims``, ``duration_sec``.
    """
    import json
    import os
    import tempfile
    import time
    import zipfile
    from datetime import date
    from pathlib import Path

    from apps.simulations.models import Simulation
    from apps.simulations.services.projection import render_or_reuse_projections

    start = time.monotonic()
    total = len(simulation_ids)
    successful = 0
    failed_sims: list[dict] = []
    manifest_sims: list[dict] = []
    study_name = ""

    storage_dir = _batch_storage_dir()
    zip_filename = f"study_{study_id}_projections_{date.today().isoformat()}.zip"
    zip_path = os.path.join(
        storage_dir, f"batch_{study_id}_{date.today().isoformat()}.zip"
    )

    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, sim_id in enumerate(simulation_ids):
            task_self.update_state(
                state="PROGRESS",
                meta={
                    "current": idx + 1,
                    "total": total,
                    "current_sim_id": sim_id,
                },
            )

            try:
                sim = Simulation.objects.get(id=sim_id)
                if not study_name and hasattr(sim, "name"):
                    study_name = str(sim.name)

                # Create temp dir for this sim's renders
                with tempfile.TemporaryDirectory() as tmpdir:
                    output_dir = Path(tmpdir)
                    paths = render_or_reuse_projections(
                        simulation=sim,
                        mode=mode,
                        config=config,
                        output_dir=output_dir,
                    )

                    sim_folder = f"sim_{sim_id}"
                    for p in paths:
                        arcname = f"{sim_folder}/{p.name}"
                        zf.write(str(p), arcname)

                successful += 1
                manifest_sims.append(
                    {
                        "sim_id": sim_id,
                        "sim_name": getattr(sim, "name", ""),
                        "projection_count": len(paths),
                        "status": "success",
                        "error": None,
                    }
                )
            except Exception as exc:
                logger.warning(
                    "Batch export: sim %s failed: %s",
                    sim_id,
                    exc,
                    exc_info=True,
                )
                failed_sims.append({"sim_id": sim_id, "error": str(exc)})
                manifest_sims.append(
                    {
                        "sim_id": sim_id,
                        "sim_name": "",
                        "projection_count": 0,
                        "status": "failed",
                        "error": str(exc),
                    }
                )

        # Write manifest.json at root
        manifest = {
            "study_id": study_id,
            "study_name": study_name,
            "exported_at": date.today().isoformat(),
            "mode": mode,
            "config": config,
            "simulations": manifest_sims,
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    # Write ZIP to disk
    with open(zip_path, "wb") as fp:
        fp.write(zip_buffer.getvalue())

    duration = time.monotonic() - start

    return {
        "zip_path": zip_path,
        "download_filename": zip_filename,
        "total_sims_processed": total,
        "successful_sims": successful,
        "failed_sims": failed_sims,
        "duration_sec": round(duration, 2),
    }


@shared_task(bind=True, name="apps.simulations.tasks.build_batch_projections_zip")
def build_batch_projections_zip(
    self,
    study_id: str,
    simulation_ids: list[str],
    mode: str,
    config: dict,
) -> dict:
    """Celery task wrapper for batch projection ZIP build."""
    return _build_batch_projections_zip_impl(
        self,
        study_id,
        simulation_ids,
        mode,
        config,
    )


# ============================================================================
# Projection ZIP async builder (R6)
# ============================================================================


def _projections_storage_dir() -> str:
    """Return (and lazily create) the directory where async projection ZIPs live.

    No ``MEDIA_ROOT`` is configured in ``config/settings/base.py``, so we fall
    back to a dedicated ``projections/`` directory under ``BASE_DIR``. Using a
    separate subdirectory (not next to ``simulation.geometry`` — which lives
    inside Postgres as a ``BinaryField``) avoids polluting any
    future media storage with large ephemeral archives.
    """
    import os

    from django.conf import settings

    media_root = getattr(settings, "MEDIA_ROOT", None)
    base = str(media_root) if media_root else str(settings.BASE_DIR)
    storage_dir = os.path.join(base, "projections")
    os.makedirs(storage_dir, exist_ok=True)
    return storage_dir


@shared_task(bind=True, name="apps.simulations.tasks.build_projections_zip")
def build_projections_zip_task(
    self,
    simulation_id: str,
    mode: str,
    n_requested: int,
    directions: list,
    parameters: dict,
) -> dict:
    """Build a projections ZIP asynchronously when N > 200 (R6).

    **Ordering contract (T3.7)**:
      1. Render ALL directions first (dual: presentation + scientific)
      2. Measure per-image scale AFTER the render loop
      3. Write metadata.json ONCE before ZIP close

    Per-direction inline stamping is FORBIDDEN — the scale computation
    depends on ALL rendered bboxes being available.

    Progress reporting: every 10 rendered projections we call
    ``self.update_state(state="PROGRESS", meta={...})`` with a
    ``{progress: float in [0,1], current: int, total: int}`` meta.

    On completion, the ZIP is written to :func:`_projections_storage_dir`
    as ``{task_id}.zip`` and the returned payload includes both
    ``download_url`` (used by the frontend) and ``zip_path`` (used by the
    download view to locate the file on disk).
    """
    import io
    import os

    from apps.simulations.services.projection import render_projection_dual_png
    from apps.simulations.services.projections import build_projection_zip

    from .models import Simulation

    try:
        simulation = Simulation.objects.get(id=UUID(simulation_id))
        if simulation.geometry is None:
            raise ValueError("Simulation has no geometry data")

        buf = io.BytesIO(simulation.geometry)
        geometry_array = np.load(buf)
        coords = np.ascontiguousarray(geometry_array[:, :3])
        radii = np.ascontiguousarray(geometry_array[:, 3])

        # Normalize directions — Celery serializes as list-of-lists.
        directions_py = [(float(a), float(e)) for (a, e) in directions]

        total = len(directions_py)
        img_size = parameters.get("img_size", 512) if parameters else 512

        # ── Phase 1: Render ALL directions (dual) ──────────────────────
        pres_list: list[bytes] = []
        sci_list: list[bytes] = []
        bbox_dims: list[tuple[float, float]] = []

        for i, (az, el) in enumerate(directions_py):
            pres, sci, bw, bh = render_projection_dual_png(
                positions=coords,
                radii=radii,
                azimuth=az,
                elevation=el,
                img_size=img_size,
            )
            pres_list.append(pres)
            sci_list.append(sci)
            bbox_dims.append((bw, bh))

            # Progress every 10 projections (and always on the last one).
            if (i + 1) % 10 == 0 or (i + 1) == total:
                self.update_state(
                    state="PROGRESS",
                    meta={
                        "progress": float(i + 1) / float(total) if total else 1.0,
                        "current": i + 1,
                        "total": total,
                    },
                )

        # ── Phase 2: Measure per-image scale ───────────────────────────
        # pixels_per_100nm = (100 * img_size) / (max(bbox_w, bbox_h) * 1.04)
        # The 1.04 factor accounts for the 2% padding on each side.
        from apps.simulations.services.params import get_scale_factor_nm

        scale_factor_nm = get_scale_factor_nm(simulation.parameters)
        per_direction_scale: list[float] = []
        for bw, bh in bbox_dims:
            span_engine = max(bw, bh) * 1.04
            span_nm = span_engine * scale_factor_nm
            if span_nm > 0:
                pix = 100.0 * float(img_size) / span_nm
            else:
                pix = 0.0
            per_direction_scale.append(pix)

        parameters["scale_factor_nm"] = float(scale_factor_nm)

        # ── Phase 3: Build ZIP with metadata (stamped ONCE) ───────────
        zip_bytes = build_projection_zip(
            directions=directions_py,
            image_bytes_list=pres_list,
            mode=mode,
            n_requested=n_requested,
            parameters=parameters,
            scientific_bytes_list=sci_list,
            per_direction_scale=per_direction_scale,
        )

        storage_dir = _projections_storage_dir()
        zip_path = os.path.join(storage_dir, f"{self.request.id}.zip")
        with open(zip_path, "wb") as fp:
            fp.write(zip_bytes)

        download_url = f"/api/v1/projections-status/{self.request.id}/download/"
        logger.info(
            f"Projection ZIP built for simulation {simulation_id}: "
            f"{total} projections, {len(zip_bytes)} bytes -> {zip_path}"
        )
        return {
            "download_url": download_url,
            "zip_path": zip_path,
            "n_generated": total,
            "mode": mode,
        }
    except Exception as exc:
        logger.exception(
            f"Projection ZIP build failed for simulation {simulation_id}: {exc}"
        )
        raise
