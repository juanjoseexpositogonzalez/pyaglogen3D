"""#512 T3: `analyze-simulations` for the whole study, skipping what is done (S3, S4, S7).

`"simulation_ids": "all"` takes every completed simulation of the study;
`force: false` (the default with "all") skips a simulation that already has
a finished batch with the same configuration. An explicit list keeps the
#456 behaviour unless `force` is sent.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch
from apps.fractal_analysis.tests.test_analyze_simulations import (
    ONE_VIEW,
    _authed,
    _geometry_bytes,
    _url,
)
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation, SimulationStatus

DELAY = "apps.fractal_analysis.tasks_analyze_simulations.analyze_simulations_task.delay"
CONFIG = {"img_size": 64, "az_step": 360.0, "el_step": 360.0}


def _add_sims(
    project: Project, study: ParametricStudy, n: int, **kw: Any
) -> list[Simulation]:
    out = []
    for i in range(n):
        fields: dict[str, Any] = {
            "project": project,
            "algorithm": "dla",
            "parameters": {"n_particles": 6},
            "seed": i,
            "status": SimulationStatus.COMPLETED,
            "geometry": _geometry_bytes(),
        }
        fields.update(kw)
        sim = Simulation.objects.create(**fields)
        study.simulations.add(sim)
        out.append(sim)
    return out


def _finished(project: Project, sim: Simulation, **kw: Any) -> FraktalBatch:
    fields: dict[str, Any] = {
        "project": project,
        "algorithm": "granulated_2012",
        "calibration_source": "manual",
        "pixels_per_100nm": 1.0,
        "dpo_used": 50.0,
        "sim_id": sim.id,
        "origin": "simulation",
        "n_images": 1,
        "n_successful": 1,
        "projection_mode": "grid",
        "projection_config": CONFIG,
    }
    fields.update(kw)
    return FraktalBatch.objects.create(**fields)


def _post(
    client: APIClient, project: Project, study: ParametricStudy, **body: Any
) -> tuple[Any, MagicMock]:
    payload: dict[str, Any] = {"mode": "grid", "config": ONE_VIEW, **body}
    with patch(DELAY) as delay:
        delay.return_value.id = "job-512"
        response = client.post(_url(project, study), payload, format="json")
    return response, delay


@pytest.fixture
def user(db: Any) -> User:
    return User.objects.create_user(email="as-all@example.com", password="x")


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name="all", owner=user)


@pytest.fixture
def study(project: Project) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name="S512",
        base_algorithm="dla",
        base_parameters={"n_particles": 6},
        parameter_grid={"n_particles": [6]},
    )


def test_all_takes_every_completed_simulation(
    user: User, project: Project, study: ParametricStudy
) -> None:
    done = _add_sims(project, study, 2)
    _add_sims(project, study, 1, status=SimulationStatus.FAILED)
    _add_sims(project, study, 1, geometry=None)

    response, delay = _post(_authed(user), project, study, simulation_ids="all")

    assert response.status_code == 202
    assert response.data["total_sims"] == 2 and response.data["skipped"] == 0
    assert delay.call_args.kwargs["simulation_ids"] == [str(s.id) for s in done]


def test_all_goes_past_the_explicit_cap_of_50(
    user: User, project: Project, study: ParametricStudy
) -> None:
    _add_sims(project, study, 51)

    response, delay = _post(_authed(user), project, study, simulation_ids="all")

    assert response.status_code == 202
    assert len(delay.call_args.kwargs["simulation_ids"]) == 51


def test_an_explicit_list_keeps_the_cap_of_50(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 51)

    response, delay = _post(
        _authed(user), project, study, simulation_ids=[str(s.id) for s in sims]
    )

    assert response.status_code == 400
    delay.assert_not_called()


def test_all_skips_what_is_done_unless_force(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 3)
    _finished(project, sims[0])
    _finished(
        project, sims[1], projection_mode="", projection_config=None
    )  # pre-#512 batch
    client = _authed(user)

    response, delay = _post(client, project, study, simulation_ids="all")
    assert response.status_code == 202
    assert response.data["skipped"] == 2
    assert delay.call_args.kwargs["simulation_ids"] == [str(sims[2].id)]

    response, delay = _post(client, project, study, simulation_ids="all", force=True)
    assert response.data["skipped"] == 0
    assert len(delay.call_args.kwargs["simulation_ids"]) == 3


def test_another_configuration_is_not_skipped(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 2)
    _finished(project, sims[0], projection_config={**CONFIG, "img_size": 128})
    _finished(project, sims[1], algorithm="voxel_2018")

    response, delay = _post(_authed(user), project, study, simulation_ids="all")

    assert response.data["skipped"] == 0
    assert len(delay.call_args.kwargs["simulation_ids"]) == 2


def test_nothing_left_to_do_answers_200_without_a_task(
    user: User, project: Project, study: ParametricStudy
) -> None:
    (sim,) = _add_sims(project, study, 1)
    _finished(project, sim)

    response, delay = _post(_authed(user), project, study, simulation_ids="all")

    assert response.status_code == 200
    assert response.data["status"] == "done"
    assert response.data["total_sims"] == 0 and response.data["skipped"] == 1
    delay.assert_not_called()


def test_an_explicit_list_with_force_false_skips_too(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 2)
    _finished(project, sims[0])

    response, delay = _post(
        _authed(user),
        project,
        study,
        simulation_ids=[str(s.id) for s in sims],
        force=False,
    )

    assert response.data["skipped"] == 1
    assert delay.call_args.kwargs["simulation_ids"] == [str(sims[1].id)]


def test_an_explicit_list_without_force_is_unchanged(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 2)
    _finished(project, sims[0])

    response, delay = _post(
        _authed(user), project, study, simulation_ids=[str(s.id) for s in sims]
    )

    assert response.status_code == 202
    assert "skipped" not in response.data
    assert len(delay.call_args.kwargs["simulation_ids"]) == 2


@pytest.mark.parametrize(
    "body", [{"simulation_ids": "some"}, {"simulation_ids": "all", "force": "yes"}]
)
def test_a_bad_shape_is_a_400(
    user: User, project: Project, study: ParametricStudy, body: dict[str, Any]
) -> None:
    _add_sims(project, study, 1)

    response, delay = _post(_authed(user), project, study, **body)

    assert response.status_code == 400
    delay.assert_not_called()
