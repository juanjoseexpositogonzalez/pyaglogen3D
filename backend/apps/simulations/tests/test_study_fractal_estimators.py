"""#510 — 3D fractal estimators computed after each batch simulation.

Covers `odd/tasks/510-batch-fractal-estimators.md`:
- S1: `ParametricStudy.fractal_estimators` accepted / rejected by the serializer
- S3-S5: `run_fractal_estimators_if_configured` stores the chosen blocks only,
  a refusal or an unexpected error is `measured: false`, never a failure
- S7: a study without the field writes nothing; the single-simulation
  endpoint still stores nothing
"""

from __future__ import annotations

import io
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation
from apps.simulations.serializers import ParametricStudySerializer
from apps.simulations.tasks import run_fractal_estimators_if_configured

aglogen_core = pytest.importorskip("aglogen_core")

# ── Serializer (S1) ────────────────────────────────────────────────────


def _payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "Estimators",
        "base_algorithm": "tunable_cc",
        "base_parameters": {"n_particles": 100, "target_df": 1.8, "target_kf": 1.3},
        "parameter_grid": {"n_particles": [100]},
        "seeds_per_combination": 1,
    }
    data.update(overrides)
    return data


def _validated(data: dict[str, Any]) -> dict[str, Any]:
    serializer = ParametricStudySerializer(data=data)
    serializer.is_valid(raise_exception=True)
    validated: dict[str, Any] = serializer.validated_data
    return validated


def test_accepts_every_estimator() -> None:
    names = ["ph0", "ahlfors", "sandbox", "correlation", "lacunarity"]
    assert _validated(_payload(fractal_estimators=names))["fractal_estimators"] == names


def test_accepts_an_empty_list() -> None:
    assert _validated(_payload(fractal_estimators=[]))["fractal_estimators"] == []


@pytest.mark.parametrize(
    ("value", "named"),
    [
        (["ph0", "minkowski"], "minkowski"),
        (["sandbox", "sandbox"], "sandbox"),
        ("ph0", "list"),
    ],
    ids=["unknown-name", "duplicate", "not-a-list"],
)
def test_rejects_and_names_the_offending_value(value: Any, named: str) -> None:
    with pytest.raises(ValidationError) as exc:
        _validated(_payload(fractal_estimators=value))
    message = str(exc.value.detail["fractal_estimators"])
    assert named in message


@pytest.mark.django_db
def test_absent_field_creates_a_study_without_estimators() -> None:
    user = User.objects.create_user(email="fe-absent@example.com", password="x")
    project = Project.objects.create(name="FE", owner=user)
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        f"/api/v1/projects/{project.id}/studies/", _payload(), format="json"
    )

    assert response.status_code == 201, response.data
    assert response.data["fractal_estimators"] == []
    assert ParametricStudy.objects.get(id=response.data["id"]).fractal_estimators == []


@pytest.mark.django_db
def test_an_unknown_name_is_a_400_through_the_api() -> None:
    user = User.objects.create_user(email="fe-400@example.com", password="x")
    project = Project.objects.create(name="FE", owner=user)
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        f"/api/v1/projects/{project.id}/studies/",
        _payload(fractal_estimators=["minkowski"]),
        format="json",
    )

    assert response.status_code == 400
    assert "minkowski" in str(response.data["fractal_estimators"])
    assert not ParametricStudy.objects.exists()


# ── At simulate time (S3-S5) ───────────────────────────────────────────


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
    metrics: dict[str, Any] = sim.metrics or {}
    return metrics


@pytest.fixture
def project(db: Any) -> Project:
    user = User.objects.create_user(email="fe-task@example.com", password="x")
    return Project.objects.create(name="FE task", owner=user)


def _sim_in_study(project: Project, estimators: list[str] | None, n: int = 400) -> Simulation:
    study_kwargs: dict[str, Any] = {}
    if estimators is not None:
        study_kwargs["fractal_estimators"] = estimators
    study = ParametricStudy.objects.create(
        project=project,
        name="study",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": n},
        parameter_grid={"n_particles": [n]},
        **study_kwargs,
    )
    sim = Simulation.objects.create(
        project=project,
        name="sim",
        algorithm="tunable_cc",
        parameters={"n_particles": n},
        seed=42,
        status="completed",
        geometry=_chain_geometry(n),
        metrics={"radius_of_gyration": 1.0},
    )
    study.simulations.add(sim)
    return sim


def test_stores_only_the_chosen_blocks(project: Project) -> None:
    sim = _sim_in_study(project, ["ph0", "sandbox"])

    run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    blocks = _metrics(sim)["fractal_estimators"]
    assert set(blocks) == {"ph0", "sandbox"}
    assert blocks["sandbox"]["measured"] is True
    assert set(blocks["sandbox"]) >= {"dimension", "stderr", "r2"}
    assert set(blocks["ph0"]) >= {"dimension", "dimension_stderr", "r2", "warnings"}
    assert blocks["ph0"]["measured"] is True
    assert blocks["ph0"]["dimension"] is not None
    # What was already there survives.
    assert _metrics(sim)["radius_of_gyration"] == 1.0
    assert sim.status == "completed"


def test_every_estimator_stores_its_fields(project: Project) -> None:
    # Large enough for Ahlfors too (Phase 0: it refuses below ~300 centres).
    sim = _sim_in_study(
        project, ["ph0", "ahlfors", "sandbox", "correlation", "lacunarity"], n=1500
    )

    run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    blocks = _metrics(sim)["fractal_estimators"]
    assert set(blocks["ahlfors"]) >= {
        "Q", "slope_mean", "slope_std", "c", "C",
        "regularity_ratio", "n_centers_dropped", "warnings",
    }
    assert set(blocks["correlation"]) >= {"dimension", "stderr", "r2"}
    assert all(block["measured"] is True for block in blocks.values()), blocks
    lac = blocks["lacunarity"]
    assert lac["measured"] is True
    assert len(lac["box_sizes"]) == len(lac["lacunarity"]) == len(lac["occupied_boxes"])
    assert lac["lacunarity_mean"] == pytest.approx(float(np.mean(lac["lacunarity"])))


def test_ph0_matches_the_single_simulation_endpoint(project: Project) -> None:
    # Same arguments as `compute_estimators` (S3): the batch and the single
    # page give the same number for the same agglomerate.
    from apps.simulations.services.fractal_estimators import (
        DEFAULTS,
        compute_estimators,
        geometry_centers,
    )

    sim = _sim_in_study(project, ["ph0"])
    run_fractal_estimators_if_configured(str(sim.id))
    sim.refresh_from_db()

    single = compute_estimators(geometry_centers(bytes(sim.geometry or b"")), DEFAULTS, seed=42)
    assert _metrics(sim)["fractal_estimators"]["ph0"]["dimension"] == single["ph0"]["dimension"]
    assert single["ph0"]["measured"] is True


def test_a_refusal_is_stored_and_the_simulation_stays_completed(project: Project) -> None:
    # Ahlfors refuses on a handful of centres (Phase 0: it needs ≳300).
    sim = _sim_in_study(project, ["ahlfors"], n=20)

    run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    block = _metrics(sim)["fractal_estimators"]["ahlfors"]
    assert block["measured"] is False
    assert block["error"]
    assert sim.status == "completed"


def test_an_unexpected_error_is_stored_not_raised(project: Project) -> None:
    sim = _sim_in_study(project, ["sandbox", "correlation"])

    with patch.object(aglogen_core, "sandbox_dimension", side_effect=RuntimeError("boom")):
        run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    blocks = _metrics(sim)["fractal_estimators"]
    assert blocks["sandbox"] == {"measured": False, "error": "boom"}
    # One estimator failing says nothing about the other.
    assert blocks["correlation"]["measured"] is True
    assert sim.status == "completed"


@pytest.mark.parametrize("estimators", [None, []], ids=["absent", "empty"])
def test_a_study_without_estimators_writes_nothing(project: Project, estimators: list[str] | None) -> None:
    sim = _sim_in_study(project, estimators)

    assert run_fractal_estimators_if_configured(str(sim.id)) is None

    sim.refresh_from_db()
    assert "fractal_estimators" not in _metrics(sim)


def test_the_single_simulation_endpoint_still_stores_nothing(project: Project) -> None:
    sim = _sim_in_study(project, ["ph0"])
    client = APIClient()
    client.force_authenticate(user=project.owner)

    response = client.post(
        f"/api/v1/projects/{project.id}/simulations/{sim.id}/fractal-estimators/",
        {},
        format="json",
    )

    assert response.status_code == 200, response.data
    sim.refresh_from_db()
    assert "fractal_estimators" not in _metrics(sim)


# ── Wiring into run_simulation_task (S3, S4) ───────────────────────────


def _study_with_queued_sim(project: Project, **study_kwargs: Any) -> Simulation:
    study = ParametricStudy.objects.create(
        project=project,
        name="wired",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 60},
        parameter_grid={"n_particles": [60]},
        **study_kwargs,
    )
    sim = Simulation.objects.create(
        project=project,
        name="wired sim",
        algorithm="tunable_cc",
        parameters={"n_particles": 60, "target_df": 1.8, "target_kf": 1.3},
        seed=42,
    )
    study.simulations.add(sim)
    return sim


def test_the_task_runs_them_after_box_counting(project: Project) -> None:
    from apps.simulations.tasks import run_simulation_task

    sim = _study_with_queued_sim(
        project, include_box_counting=True, fractal_estimators=["sandbox"]
    )

    run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
    # Both survive: the estimators' save re-reads what box counting wrote.
    assert "box_counting" in _metrics(sim)
    assert _metrics(sim)["fractal_estimators"]["sandbox"]["measured"] is True


def test_a_panic_in_the_estimators_does_not_fail_the_simulation(project: Project) -> None:
    from apps.simulations.tasks import run_simulation_task

    sim = _study_with_queued_sim(project, fractal_estimators=["sandbox"])

    with patch(
        "apps.simulations.tasks.run_fractal_estimators_if_configured",
        side_effect=BaseException("PanicException"),
    ):
        run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"


# ── Judgment-day fixes (#510) ──────────────────────────────────────────


def test_ph0_alone_does_not_run_ahlfors(project: Project) -> None:
    sim = _sim_in_study(project, ["ph0"])

    with patch.object(aglogen_core, "ahlfors_regularity") as ahlfors:
        run_fractal_estimators_if_configured(str(sim.id))

    ahlfors.assert_not_called()
    assert set(_metrics(sim.__class__.objects.get(id=sim.id))["fractal_estimators"]) == {"ph0"}


def test_an_ahlfors_panic_keeps_the_measured_ph0(project: Project) -> None:
    sim = _sim_in_study(project, ["ph0", "ahlfors"])

    with patch.object(
        aglogen_core, "ahlfors_regularity", side_effect=BaseException("PanicException")
    ):
        run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    blocks = _metrics(sim)["fractal_estimators"]
    assert blocks["ph0"]["measured"] is True
    assert blocks["ahlfors"] == {"measured": False, "error": "PanicException"}


def test_a_non_finite_value_is_stored_as_null(project: Project) -> None:
    sim = _sim_in_study(project, ["sandbox"])

    with patch.object(
        aglogen_core,
        "sandbox_dimension",
        return_value={"dimension": 1.7, "stderr": float("nan"), "r2": float("inf")},
    ):
        run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    block = _metrics(sim)["fractal_estimators"]["sandbox"]
    assert block["dimension"] == 1.7
    assert block["stderr"] is None and block["r2"] is None


def test_a_soft_time_limit_is_not_swallowed(project: Project) -> None:
    from celery.exceptions import SoftTimeLimitExceeded

    from apps.simulations.services.fractal_estimators import (
        compute_selected_estimators,
    )

    centers = np.zeros((10, 3))
    with patch.object(
        aglogen_core, "sandbox_dimension", side_effect=SoftTimeLimitExceeded()
    ), pytest.raises(SoftTimeLimitExceeded):
        compute_selected_estimators(centers, ["sandbox"])


def test_a_simulation_in_two_studies_computes_what_either_asks(project: Project) -> None:
    sim = _sim_in_study(project, ["sandbox"])
    other = ParametricStudy.objects.create(
        project=project,
        name="other",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 400},
        parameter_grid={"n_particles": [400]},
        fractal_estimators=["lacunarity", "ph0"],
    )
    other.simulations.add(sim)

    run_fractal_estimators_if_configured(str(sim.id))

    sim.refresh_from_db()
    assert list(_metrics(sim)["fractal_estimators"]) == ["ph0", "sandbox", "lacunarity"]
