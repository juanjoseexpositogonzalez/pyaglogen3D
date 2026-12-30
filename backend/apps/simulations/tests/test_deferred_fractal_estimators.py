"""#511: a study's fractal estimators run after the fact.

The loop (`run_fractal_estimators_for_study`); the Celery task and its own
claim arrive in the next slice.
"""

from __future__ import annotations

import io
from typing import Any
from unittest.mock import patch

import aglogen_core
import numpy as np
import pytest
from celery.exceptions import SoftTimeLimitExceeded

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations import tasks
from apps.simulations.models import ParametricStudy, Simulation
from apps.simulations.services.fractal_estimators import (
    compute_selected_estimators,
    geometry_centers,
)
from apps.simulations.tasks import run_fractal_estimators_for_study

pytestmark = pytest.mark.django_db


def _chain_geometry(n: int) -> bytes:
    """A wiggly chain of `n` touching unit spheres (radius 0.5)."""
    rng = np.random.default_rng(7)
    points = [np.zeros(3)]
    for _ in range(n - 1):
        step = rng.normal(size=3)
        points.append(points[-1] + step / np.linalg.norm(step))
    coords = np.hstack([np.array(points), np.full((n, 1), 0.5)])
    buf = io.BytesIO()
    np.save(buf, coords)
    return buf.getvalue()


def _metrics(sim: Simulation) -> dict[str, Any]:
    sim.refresh_from_db()
    metrics: dict[str, Any] = sim.metrics or {}
    return metrics


@pytest.fixture
def project() -> Project:
    user = User.objects.create_user(email="fe511@example.com", password="pw")
    return Project.objects.create(name="p511", owner=user)


@pytest.fixture
def study(project: Project) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name="s511",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 400},
        parameter_grid={"n_particles": [400]},
    )


def _add_sim(
    study: ParametricStudy,
    *,
    status: str = "completed",
    metrics: dict[str, Any] | None = None,
    geometry: bool = True,
) -> Simulation:
    sim = Simulation.objects.create(
        project=study.project,
        name="sim",
        algorithm="tunable_cc",
        seed=42,
        parameters={"n_particles": 400},
        status=status,
        geometry=_chain_geometry(400) if geometry else None,
        metrics=metrics or {},
    )
    study.simulations.add(sim)
    return sim


# ── Loop (S2, S6) ──────────────────────────────────────────────────────


def test_computes_only_what_is_missing(study: ParametricStudy) -> None:
    old = {"sandbox": {"measured": True, "dimension": 9.9}}
    done = _add_sim(study, metrics={"box_counting": {"df": 1.8}, "fractal_estimators": old})
    fresh = _add_sim(study)

    result = run_fractal_estimators_for_study(str(study.id), ["sandbox", "lacunarity"], False)

    assert result["total"] == 2 and result["processed"] == 2 and result["skipped"] == 0
    kept = _metrics(done)
    # The stored sandbox block is kept as it was; only lacunarity is added,
    # and the rest of `metrics` survives.
    assert kept["fractal_estimators"]["sandbox"] == {"measured": True, "dimension": 9.9}
    assert kept["fractal_estimators"]["lacunarity"]["measured"] is True
    assert kept["box_counting"] == {"df": 1.8}
    assert list(_metrics(fresh)["fractal_estimators"]) == ["sandbox", "lacunarity"]


def test_skips_a_simulation_that_has_every_asked_estimator(study: ParametricStudy) -> None:
    stored = {"sandbox": {"measured": False, "error": "refused"}}
    sim = _add_sim(study, metrics={"fractal_estimators": stored})

    with patch.object(aglogen_core, "sandbox_dimension") as sandbox:
        result = run_fractal_estimators_for_study(str(study.id), ["sandbox"], False)

    sandbox.assert_not_called()
    assert result["processed"] == 0 and result["skipped"] == 1
    # A stored refusal is a stored answer: it is not retried without force.
    assert _metrics(sim)["fractal_estimators"] == stored


def test_force_recomputes_everything_asked(study: ParametricStudy) -> None:
    sim = _add_sim(study, metrics={"fractal_estimators": {"sandbox": {"measured": True, "dimension": 9.9}}})

    result = run_fractal_estimators_for_study(str(study.id), ["sandbox"], True)

    assert result["processed"] == 1 and result["skipped"] == 0
    assert _metrics(sim)["fractal_estimators"]["sandbox"]["dimension"] != 9.9


def test_gives_the_same_block_as_the_inline_path(study: ParametricStudy) -> None:
    sim = _add_sim(study)

    run_fractal_estimators_for_study(str(study.id), ["ph0", "ahlfors", "correlation"], False)

    inline = compute_selected_estimators(
        geometry_centers(bytes(sim.geometry or b"")), ["ph0", "ahlfors", "correlation"]
    )
    assert _metrics(sim)["fractal_estimators"] == inline


def test_only_completed_simulations_with_geometry_are_in_the_work_set(
    study: ParametricStudy,
) -> None:
    running = _add_sim(study, status="running")
    no_geometry = _add_sim(study, geometry=False)

    result = run_fractal_estimators_for_study(str(study.id), ["sandbox"], False)

    assert result["total"] == 0
    assert "fractal_estimators" not in _metrics(running)
    assert "fractal_estimators" not in _metrics(no_geometry)


def test_a_broken_geometry_is_counted_not_raised(study: ParametricStudy) -> None:
    sim = _add_sim(study)
    Simulation.objects.filter(pk=sim.pk).update(geometry=b"not a npy file")
    _add_sim(study)

    result = run_fractal_estimators_for_study(str(study.id), ["sandbox"], False)

    assert result["failed"] == 1 and result["processed"] == 1
    assert result["errors"][0]["simulation_id"] == str(sim.id)


def test_a_soft_time_limit_stops_the_loop(study: ParametricStudy) -> None:
    _add_sim(study)

    with patch.object(
        tasks, "compute_selected_estimators", side_effect=SoftTimeLimitExceeded()
    ), pytest.raises(SoftTimeLimitExceeded):
        run_fractal_estimators_for_study(str(study.id), ["sandbox"], False)


def test_progress_is_reported_after_each_simulation(study: ParametricStudy) -> None:
    _add_sim(study)
    _add_sim(study, metrics={"fractal_estimators": {"sandbox": {"measured": True}}})
    seen: list[tuple[int, int]] = []

    run_fractal_estimators_for_study(
        str(study.id), ["sandbox"], False, progress_cb=lambda c, t: seen.append((c, t))
    )

    assert seen == [(1, 2), (2, 2)]


# ── Judgment day (#511): box counting no longer erases the estimators ──


def test_box_counting_keeps_estimators_stored_while_it_ran(study: ParametricStudy) -> None:
    sim = _add_sim(study)
    real = aglogen_core.box_counting_agglomerate
    concurrent = {"sandbox": {"measured": True, "dimension": 1.6}}

    def engine_while_estimators_save(*args: Any, **kwargs: Any) -> Any:
        # The deferred estimators run saves its block while box counting
        # is still inside the engine for the same simulation.
        Simulation.objects.filter(pk=sim.pk).update(
            metrics={**(sim.metrics or {}), "fractal_estimators": concurrent}
        )
        return real(*args, **kwargs)

    with patch.object(
        aglogen_core, "box_counting_agglomerate", side_effect=engine_while_estimators_save
    ):
        result = tasks.run_box_counting_for_study(str(study.id), 100, 18, False, False)

    assert result["processed"] == 1
    metrics = _metrics(sim)
    assert metrics["fractal_estimators"] == concurrent
    assert metrics["box_counting"]["dimension"] is not None
