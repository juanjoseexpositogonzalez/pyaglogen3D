"""#508 R2: the simulation row persists the engine version that computed it.

``run_simulation_task`` stamps ``Simulation.engine_version`` with
``aglogen_core.version()`` — the compiled-in ``aglogen-engine`` crate version,
not a constant. This is the traceability contract the issue locked: a saved
row must name the engine that computed it, so a recalculation never has to
rebuild historical wheels per commit to know which engine produced a result
(the #493 §3 finding).

The two other ``engine_version`` writers in this app are honest non-engine
stamps and are deliberately left alone: ``"python-import"`` marks rows whose
metrics were computed by the Python import path, and ``"python"`` marks rows
built by the Python limiting-geometry generators. Stamping either with the
Rust engine's version would be a traceability lie — that engine did not
compute those rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import aglogen_core
import numpy as np
import pytest

from apps.projects.models import Project
from apps.simulations.models import Simulation
from apps.simulations.tasks import run_simulation_task


@pytest.fixture
def project(db: Any) -> Project:
    return Project.objects.create(name="Engine version traceability")


@pytest.fixture(autouse=True)
def _silence_side_effects() -> Iterator[None]:
    """Stub post-run side-effects that need richer DB fixtures."""
    with (
        patch("apps.simulations.tasks.create_simulation_notification"),
        patch(
            "apps.simulations.tasks.run_box_counting_if_configured",
            return_value=None,
        ),
    ):
        yield


def _fake_engine_result(n: int = 2) -> SimpleNamespace:
    """Minimal stand-in for an engine result."""
    return SimpleNamespace(
        coordinates=np.zeros((n, 3), dtype=np.float64),
        radii=np.ones(n, dtype=np.float64),
        fractal_dimension=1.8,
        fractal_dimension_std=0.0,
        prefactor=1.0,
        radius_of_gyration=1.0,
        porosity=0.5,
        coordination_mean=2.0,
        coordination_std=0.0,
        rg_evolution=np.array([], dtype=np.float64),
        anisotropy=1.0,
        asphericity=0.0,
        acylindricity=0.0,
        principal_moments=np.array([1.0, 1.0, 1.0]),
        principal_axes=np.eye(3),
        execution_time_ms=1,
    )


@patch("aglogen_core.run_tunable_cc")
def test_the_simulation_row_carries_the_engine_version_that_computed_it(
    mock_run: MagicMock, project: Project
) -> None:
    """A completed row names the engine build that computed it (#508 R2)."""
    mock_run.return_value = _fake_engine_result()
    sim = Simulation.objects.create(
        project=project,
        algorithm="tunable_cc",
        parameters={"n_particles": 20},
        seed=42,
    )

    run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
    # Not a constant: whatever build of the engine is linked in is the
    # version the row must carry (0.2.0 after the #508 bump).
    assert sim.engine_version == aglogen_core.version(), (
        "the saved row must name the engine that computed it, so a "
        "recalculation never has to guess which build produced it"
    )
