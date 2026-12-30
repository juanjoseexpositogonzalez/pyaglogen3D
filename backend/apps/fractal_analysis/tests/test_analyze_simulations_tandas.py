"""#512 T3: the image caps of `analyze-simulations` and the tandas of its task (S3).

With `"simulation_ids": "all"` the 2000-projection cap is per simulation and
the task works in tandas of 50; an explicit list keeps its total cap.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from apps.accounts.models import User
from apps.fractal_analysis.tasks_analyze_simulations import analyze_simulations_task
from apps.fractal_analysis.tests.test_analyze_simulations import ONE_VIEW, _authed
from apps.fractal_analysis.tests.test_analyze_simulations_all import _add_sims, _post
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation


@pytest.fixture
def user(db: Any) -> User:
    return User.objects.create_user(email="as-tandas@example.com", password="x")


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name="tandas", owner=user)


@pytest.fixture
def study(project: Project) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name="S512-tandas",
        base_algorithm="dla",
        base_parameters={"n_particles": 6},
        parameter_grid={"n_particles": [6]},
    )


def test_all_caps_projections_per_simulation(
    user: User, project: Project, study: ParametricStudy
) -> None:
    _add_sims(project, study, 60)
    client = _authed(user)

    # The default grid (84 views) over 60 simulations is 5040 projections:
    # allowed, the cap is per simulation as for a study's fraktal_config.
    response, _ = _post(
        client, project, study, simulation_ids="all", config={"az_step": 30, "el_step": 30}
    )
    assert response.status_code == 202
    response, delay = _post(
        client, project, study, simulation_ids="all", config={"az_step": 1, "el_step": 1}
    )
    assert response.status_code == 400
    assert "per simulation" in response.data["detail"]
    delay.assert_not_called()


def test_an_explicit_list_keeps_the_total_cap_and_message(
    user: User, project: Project, study: ParametricStudy
) -> None:
    sims = _add_sims(project, study, 30)

    response, _ = _post(
        _authed(user),
        project,
        study,
        simulation_ids=[str(s.id) for s in sims],
        config={"az_step": 30, "el_step": 30},
    )

    assert response.status_code == 400
    assert response.data["detail"] == "Too many projections requested (2520 > 2000)"


def test_a_bad_list_keeps_its_message(user: User, project: Project, study: ParametricStudy) -> None:
    response, _ = _post(_authed(user), project, study, simulation_ids=[])

    assert response.data == {"detail": "simulation_ids must be a non-empty list"}


def test_a_failed_tanda_load_fails_that_tanda_only(project: Project, study: ParametricStudy) -> None:
    ids = [str(s.id) for s in _add_sims(project, study, 3)]
    real_filter = Simulation.objects.filter
    calls = {"n": 0}

    def flaky(*args: Any, **kwargs: Any) -> Any:
        if "id__in" in kwargs:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("db hiccup")
        return real_filter(*args, **kwargs)

    def fake(sim: Simulation, **_kw: Any) -> dict[str, Any]:
        return {"sim_id": str(sim.id), "batch_id": None, "n_images": 1}

    with (
        patch("apps.fractal_analysis.tasks_analyze_simulations.TANDA_SIZE", 2),
        patch("apps.fractal_analysis.tasks_analyze_simulations._analyze_one_simulation", side_effect=fake),
        patch.object(Simulation.objects, "filter", side_effect=flaky),
    ):
        result = analyze_simulations_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            study_id=str(study.id), simulation_ids=ids, mode="grid", config=ONE_VIEW
        )

    assert [f["sim_id"] for f in result["failed_sims"]] == ids[:2]
    assert [b["sim_id"] for b in result["batches"]] == ids[2:]


def test_the_task_works_in_tandas_of_50(
    project: Project, study: ParametricStudy
) -> None:
    ids = [str(s.id) for s in _add_sims(project, study, 3)]
    seen: list[str] = []

    def fake(sim: Simulation, **_kw: Any) -> dict[str, Any]:
        seen.append(str(sim.id))
        return {"sim_id": str(sim.id), "batch_id": None, "n_images": 1}

    loads: list[list[str]] = []
    real_filter = Simulation.objects.filter

    def spy(*args: Any, **kwargs: Any) -> Any:
        if "id__in" in kwargs:
            loads.append([str(x) for x in kwargs["id__in"]])
        return real_filter(*args, **kwargs)

    with (
        patch("apps.fractal_analysis.tasks_analyze_simulations.TANDA_SIZE", 2),
        patch(
            "apps.fractal_analysis.tasks_analyze_simulations._analyze_one_simulation",
            side_effect=fake,
        ),
        patch.object(Simulation.objects, "filter", side_effect=spy),
    ):
        result = analyze_simulations_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            study_id=str(study.id), simulation_ids=ids, mode="grid", config=ONE_VIEW
        )

    assert seen == ids
    assert loads == [ids[:2], ids[2:]]  # one load per tanda
    assert result["successful_sims"] == 3 and result["total_sims"] == 3
