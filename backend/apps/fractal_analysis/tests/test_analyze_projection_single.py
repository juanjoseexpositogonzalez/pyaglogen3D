"""Tests for #472 — direct FRAKTAL analysis from the simulation page (T1).

Covers S5 (endpoint POST .../simulations/{sim_pk}/fraktal/analyze-projections/
-> 202 {job_id, status, total_views}) and S4 (guards: unknown project/sim,
not completed, no geometry, total-views cap). The simulation does NOT belong
to a study — that is the whole point of #472.
"""

from __future__ import annotations

import io
import uuid
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch
from apps.projects.models import Project
from apps.simulations.models import Simulation, SimulationStatus

# One view: az 0 only, el -90 only -> 1 direction (same trick as #456).
ONE_VIEW = {"az_step": 360.0, "el_step": 360.0, "img_size": 64}


def _make_user() -> User:
    return User.objects.create_user(
        email=f"aps-{uuid.uuid4()}@example.com", password="irrelevant"
    )


def _authed(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _geometry_bytes(n: int = 6) -> bytes:
    coords = np.zeros((n, 3), dtype=np.float64)
    for i in range(n):
        coords[i] = [float(i % 3) * 2.0, float(i // 3) * 2.0, 0.5 * (i % 2)]
    radii = np.ones((n, 1), dtype=np.float64)
    buf = io.BytesIO()
    np.save(buf, np.concatenate([coords, radii], axis=1))
    return buf.getvalue()


@pytest.fixture
def user(db: Any) -> User:
    return _make_user()


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name=f"proj-{uuid.uuid4()}", owner=user)


@pytest.fixture
def sim(project: Project) -> Simulation:
    """A loose simulation — deliberately NOT attached to any study."""
    return Simulation.objects.create(
        project=project,
        algorithm="dla",
        parameters={"n_particles": 6, "primary_particle_diameter_nm": 25.0},
        seed=1,
        status=SimulationStatus.COMPLETED,
        is_batch=True,
        geometry=_geometry_bytes(),
    )


def _url(project: Project, sim: Simulation) -> str:
    return reverse(
        "project-fraktal-analyze-projections",
        kwargs={"project_pk": str(project.id), "sim_pk": str(sim.id)},
    )


# ---------------------------------------------------------------------------
# S4 — guards
# ---------------------------------------------------------------------------


def test_requires_authentication(project: Project, sim: Simulation) -> None:
    resp = APIClient().post(_url(project, sim), {}, format="json")
    assert resp.status_code in (401, 403)


def test_unknown_project_returns_404(
    user: User, project: Project, sim: Simulation
) -> None:
    """A project the requester does not own is 404 (S4)."""
    stranger = _make_user()
    foreign = Project.objects.create(name="foreign", owner=stranger)
    resp = _authed(user).post(
        reverse(
            "project-fraktal-analyze-projections",
            kwargs={"project_pk": str(foreign.id), "sim_pk": str(sim.id)},
        ),
        {"mode": "grid", "config": ONE_VIEW},
        format="json",
    )
    assert resp.status_code == 404
    assert resp.data["detail"] == "Project not found"


def test_foreign_project_owner_returns_404(
    user: User, project: Project, sim: Simulation
) -> None:
    stranger = _make_user()
    resp = _authed(stranger).post(
        _url(project, sim), {"mode": "grid", "config": ONE_VIEW}, format="json"
    )
    assert resp.status_code == 404


def test_sim_of_another_project_returns_404(
    user: User, project: Project, sim: Simulation
) -> None:
    other_project = Project.objects.create(name="p2", owner=user)
    other_sim = Simulation.objects.create(
        project=other_project,
        algorithm="dla",
        parameters={"n_particles": 6},
        seed=2,
        status=SimulationStatus.COMPLETED,
        is_batch=True,
        geometry=_geometry_bytes(),
    )
    # Ask project A to analyze project B's simulation.
    resp = _authed(user).post(
        reverse(
            "project-fraktal-analyze-projections",
            kwargs={"project_pk": str(project.id), "sim_pk": str(other_sim.id)},
        ),
        {"mode": "grid", "config": ONE_VIEW},
        format="json",
    )
    assert resp.status_code == 404
    assert resp.data["detail"] == "Simulation not found"


def test_not_completed_simulation_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    sim.status = SimulationStatus.FAILED
    sim.save(update_fields=["status"])
    resp = _authed(user).post(
        _url(project, sim), {"mode": "grid", "config": ONE_VIEW}, format="json"
    )
    assert resp.status_code == 400
    assert "completed" in resp.data["detail"].lower()


def test_simulation_without_geometry_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    sim.geometry = None
    sim.save(update_fields=["geometry"])
    resp = _authed(user).post(
        _url(project, sim), {"mode": "grid", "config": ONE_VIEW}, format="json"
    )
    assert resp.status_code == 400
    assert "geometry" in resp.data["detail"].lower()


def test_invalid_mode_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    resp = _authed(user).post(
        _url(project, sim), {"mode": "sphere", "config": ONE_VIEW}, format="json"
    )
    assert resp.status_code == 400
    assert "mode" in resp.data["detail"].lower()


def test_invalid_config_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    resp = _authed(user).post(
        _url(project, sim),
        {"mode": "grid", "config": {"img_size": 10}},
        format="json",
    )
    assert resp.status_code == 400


def test_unknown_algorithm_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    resp = _authed(user).post(
        _url(project, sim),
        {"mode": "grid", "config": ONE_VIEW, "algorithm": "box3d"},
        format="json",
    )
    assert resp.status_code == 400
    assert "algorithm" in resp.data["detail"].lower()


def test_too_many_views_returns_400(
    user: User, project: Project, sim: Simulation
) -> None:
    """S4: the #456 R5 total cap, adapted to one simulation (grid 1°/1°)."""
    resp = _authed(user).post(
        _url(project, sim),
        {"mode": "grid", "config": {"az_step": 1.0, "el_step": 1.0}},
        format="json",
    )
    assert resp.status_code == 400
    assert "too many" in resp.data["detail"].lower()


# ---------------------------------------------------------------------------
# S5 — 202 contract
# ---------------------------------------------------------------------------


def test_enqueues_task_and_returns_202(
    user: User, project: Project, sim: Simulation
) -> None:
    client = _authed(user)
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations."
        "analyze_projection_single_task.delay"
    ) as delay:
        delay.return_value.id = "job-472"
        resp = client.post(
            _url(project, sim),
            {
                "mode": "fibonacci",
                "config": {"n": 4, "img_size": 64},
                "algorithm": "voxel_2018",
            },
            format="json",
        )
    assert resp.status_code == 202
    assert resp.data == {
        "job_id": "job-472",
        "status": "queued",
        "total_views": 4,
    }
    delay.assert_called_once_with(
        sim_id=str(sim.id),
        mode="fibonacci",
        config={"img_size": 64, "n": 4},
        algorithm="voxel_2018",
        project_id=str(project.id),
        user_id=str(user.id),
    )


def test_default_grid_config_is_filled_in(
    user: User, project: Project, sim: Simulation
) -> None:
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations."
        "analyze_projection_single_task.delay"
    ) as delay:
        delay.return_value.id = "job-def"
        resp = _authed(user).post(_url(project, sim), {}, format="json")
    assert resp.status_code == 202
    assert delay.call_args.kwargs["mode"] == "grid"
    assert delay.call_args.kwargs["config"] == {
        "img_size": 512,
        "az_step": 30.0,
        "el_step": 30.0,
    }
    assert delay.call_args.kwargs["algorithm"] == "granulated_2012"
    # 30°/30° grid: az 0..330 (12) × el -90..90 step 30 (7) = 84 views.
    assert resp.data["total_views"] == 84


def test_broker_outage_within_inline_limit_runs_synchronously(
    user: User, project: Project, sim: Simulation
) -> None:
    """K.6 second branch: broker down + <=30 views -> the task runs inline
    and the 200 carries the #456 outcome shape (JD472-A-003/B-003)."""
    from kombu.exceptions import OperationalError

    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations."
        "analyze_projection_single_task.delay",
        side_effect=OperationalError("broker down"),
    ):
        resp = _authed(user).post(
            _url(project, sim),
            {"mode": "fibonacci", "config": {"n": 2, "img_size": 64}},
            format="json",
        )
    assert resp.status_code == 200
    assert resp.data["status"] == "done"
    assert resp.data["total_sims"] == 1
    assert resp.data["successful_sims"] == 1
    assert len(resp.data["batches"]) == 1
    assert resp.data["batches"][0]["sim_id"] == str(sim.id)
    assert resp.data["batches"][0]["batch_id"]
    assert FraktalBatch.objects.filter(
        project=project, sim_id=sim.id, origin="simulation"
    ).exists()


def test_broker_outage_over_inline_limit_returns_503(
    user: User, project: Project, sim: Simulation
) -> None:
    """Above the zip-path inline limit a broker outage is a retryable 503."""
    from kombu.exceptions import OperationalError

    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations."
        "analyze_projection_single_task.delay",
        side_effect=OperationalError("broker down"),
    ):
        resp = _authed(user).post(
            _url(project, sim),
            {"mode": "fibonacci", "config": {"n": 50}},
            format="json",
        )
    assert resp.status_code == 503
    assert "queue unavailable" in resp.data["detail"].lower()
