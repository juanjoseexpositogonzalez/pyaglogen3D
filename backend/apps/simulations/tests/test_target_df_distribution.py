"""`tunable_cc` accepts `target_df_distribution` like `target_kf_distribution` (#517).

The contract (issue #517, S2): the field is validated with the same validator as kf,
with the Df range 1.0-3.0; a valid one is accepted, an invalid one is a 400 whose
message names the field, and without the field nothing changes. The result stores
`target_df_used` in `metrics`.

The engine is mocked: the installed `aglogen_core` wheel is not rebuilt from this
tree, so these tests pin what the backend sends and stores, not the engine itself
(the engine side is pinned by the `test_517_*` tests in `tunable_cc.rs`).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation

DF_KWARGS = ("df_mode", "df_value", "df_mean", "df_std", "df_min", "df_max")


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


@pytest.fixture
def owner(db: Any) -> User:
    return User.objects.create_user(
        email=f"df-dist-{uuid.uuid4()}@example.com", password="x"
    )


@pytest.fixture
def api_client(owner: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=owner)
    return client


@pytest.fixture
def project(owner: User) -> Project:
    return Project.objects.create(name="target_df_distribution", owner=owner)


def _post(
    api_client: APIClient,
    project: Project,
    mocker: Any,
    parameters: dict[str, Any] | None = None,
    **top_level: Any,
) -> Any:
    mocker.patch(
        "apps.simulations.views.run_simulation_task.apply_async",
        return_value=mocker.Mock(id="task-id"),
    )
    return api_client.post(
        f"/api/v1/projects/{project.id}/simulations/",
        {
            "algorithm": "tunable_cc",
            "parameters": {"n_particles": 20, "target_df": 1.8, **(parameters or {})},
            "seed": 42,
            **top_level,
        },
        format="json",
    )


def _fake_engine_result(target_df_used: float | None = None) -> SimpleNamespace:
    n = 2
    result = SimpleNamespace(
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
    if target_df_used is not None:
        result.target_df_used = target_df_used
    return result


VALID = [
    {"mode": "fixed", "value": 2.2},
    {"mode": "normal", "mean": 1.8, "std": 0.1},
    {"mode": "uniform", "min": 1.1, "max": 1.3},
    {"mode": "uniform", "min": 1.0, "max": 3.0},
]

INVALID = [
    {"mode": "fixed", "value": 0.5},
    {"mode": "fixed", "value": 3.5},
    {"mode": "uniform", "min": 1.3, "max": 1.1},
    {"mode": "uniform", "min": 2.5, "max": 3.2},
    # The engine truncates a normal at mean ± 3σ: that whole support must fit.
    {"mode": "normal", "mean": 1.1, "std": 0.1},
    {"mode": "normal", "mean": 1.8, "std": 0.0},
    {"mode": "lognormal", "mean": 1.8, "std": 0.1},
    {"mode": "fixed"},
    {"mode": "fixed", "value": True},
    "uniform",
]


# ── API: inside `parameters` (the shape the form sends) ───────────────


@pytest.mark.django_db
@pytest.mark.parametrize("dist", VALID)
def test_a_valid_distribution_in_parameters_is_accepted_and_stored(
    api_client: APIClient, project: Project, mocker: Any, dist: dict[str, Any]
) -> None:
    response = _post(api_client, project, mocker, {"target_df_distribution": dist})

    assert response.status_code == 201, response.data
    sim = Simulation.objects.get(id=response.data["id"])
    assert sim.parameters["target_df_distribution"] == dist


@pytest.mark.django_db
@pytest.mark.parametrize("dist", INVALID)
def test_an_invalid_distribution_in_parameters_is_a_400_naming_the_field(
    api_client: APIClient, project: Project, mocker: Any, dist: Any
) -> None:
    response = _post(api_client, project, mocker, {"target_df_distribution": dist})

    assert response.status_code == 400, response.data
    assert "target_df_distribution" in str(response.data)
    assert not Simulation.objects.filter(project=project).exists()


# ── API: as a top-level field (mirror of `target_kf_distribution`) ────


@pytest.mark.django_db
def test_a_valid_top_level_distribution_is_merged_into_parameters(
    api_client: APIClient, project: Project, mocker: Any
) -> None:
    dist = {"mode": "uniform", "min": 1.1, "max": 1.3}
    response = _post(api_client, project, mocker, target_df_distribution=dist)

    assert response.status_code == 201, response.data
    sim = Simulation.objects.get(id=response.data["id"])
    assert sim.parameters["target_df_distribution"] == dist


@pytest.mark.django_db
@pytest.mark.parametrize(
    "dist",
    [
        {"mode": "fixed", "value": 3.5},
        {"mode": "uniform", "min": 1.3, "max": 1.1},
        {"mode": "normal", "mean": 1.1, "std": 0.1},
    ],
)
def test_an_invalid_top_level_distribution_is_a_400_naming_the_field(
    api_client: APIClient, project: Project, mocker: Any, dist: dict[str, Any]
) -> None:
    response = _post(api_client, project, mocker, target_df_distribution=dist)

    assert response.status_code == 400, response.data
    assert "target_df_distribution" in str(response.data)
    assert not Simulation.objects.filter(project=project).exists()


@pytest.mark.django_db
def test_without_the_field_the_request_is_unchanged(
    api_client: APIClient, project: Project, mocker: Any
) -> None:
    response = _post(api_client, project, mocker)

    assert response.status_code == 201, response.data
    sim = Simulation.objects.get(id=response.data["id"])
    assert "target_df_distribution" not in sim.parameters
    assert sim.parameters["target_df"] == 1.8
