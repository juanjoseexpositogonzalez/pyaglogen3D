"""#512 T2: FRAKTAL queued after each batch simulation (S1, S2).

`ParametricStudy.fraktal_config` is validated like the analyze-simulations
request (#456/#497); a completed simulation enqueues one #472 analysis per
distinct configuration its studies ask for, and never waits for it.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation
from apps.simulations.serializers import ParametricStudySerializer
from apps.simulations.tasks import run_fraktal_if_configured

TASK = "apps.fractal_analysis.tasks_analyze_simulations.analyze_projection_single_task.delay"

# ── Serializer (S1) ────────────────────────────────────────────────────


def _payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "Fraktal",
        "base_algorithm": "tunable_cc",
        "base_parameters": {"n_particles": 100, "target_df": 1.8, "target_kf": 1.3},
        "parameter_grid": {"n_particles": [100]},
        "seeds_per_combination": 1,
    }
    data.update(overrides)
    return data


def _validated(value: Any) -> Any:
    serializer = ParametricStudySerializer(data=_payload(fraktal_config=value))
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["fraktal_config"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            {
                "algorithm": "granulated_2012",
                "mode": "grid",
                "config": {"az_step": 45, "el_step": 45},
            },
            {
                "algorithm": "granulated_2012",
                "mode": "grid",
                "config": {"img_size": 512, "az_step": 45.0, "el_step": 45.0},
            },
        ),
        (
            {
                "algorithm": "voxel_2018",
                "mode": "grid",
                "config": {"n_az": 8, "n_el": 5, "img_size": 256},
            },
            {
                "algorithm": "voxel_2018",
                "mode": "grid",
                "config": {"img_size": 256, "n_az": 8, "n_el": 5},
            },
        ),
        (
            {"algorithm": "granulated_2012", "mode": "fibonacci"},
            {
                "algorithm": "granulated_2012",
                "mode": "fibonacci",
                "config": {"img_size": 512, "n": 50},
            },
        ),
        (None, None),
    ],
    ids=["grid-steps", "grid-points", "fibonacci-defaults", "null"],
)
def test_a_valid_config_is_normalized(value: Any, expected: Any) -> None:
    assert _validated(value) == expected


def test_an_absent_config_is_null() -> None:
    serializer = ParametricStudySerializer(data=_payload())
    serializer.is_valid(raise_exception=True)
    assert serializer.validated_data.get("fraktal_config") is None


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        ("grid", "must be an object"),
        ({"algorithm": "fraktal_1999", "mode": "grid"}, "algorithm"),
        ({"algorithm": "granulated_2012", "mode": "spiral"}, "mode"),
        (
            {
                "algorithm": "granulated_2012",
                "mode": "grid",
                "config": {"img_size": 10},
            },
            "img_size",
        ),
        (
            {
                "algorithm": "granulated_2012",
                "mode": "grid",
                "config": {"n_az": 8, "n_el": 5, "az_step": 30},
            },
            "not both",
        ),
        (
            {
                "algorithm": "granulated_2012",
                "mode": "grid",
                "config": {"az_step": 1, "el_step": 1},
            },
            "2000",
        ),
    ],
    ids=["not-object", "algorithm", "mode", "img-size", "both-grid-forms", "over-2000"],
)
def test_an_invalid_config_is_rejected(value: Any, fragment: str) -> None:
    with pytest.raises(ValidationError) as exc:
        _validated(value)
    assert fragment in str(exc.value.detail["fraktal_config"])


def test_an_invalid_config_is_a_400_through_the_api(db: Any) -> None:
    user = User.objects.create_user(email="fk-api@example.com", password="x")
    project = Project.objects.create(name="FK api", owner=user)
    client = APIClient()
    client.force_authenticate(user)

    response = client.post(
        f"/api/v1/projects/{project.id}/studies/",
        _payload(fraktal_config={"algorithm": "granulated_2012", "mode": "spiral"}),
        format="json",
    )

    assert response.status_code == 400
    assert "fraktal_config" in response.data
    assert not ParametricStudy.objects.exists()


# ── Queued after each simulation (S2) ──────────────────────────────────

GRID = {
    "algorithm": "granulated_2012",
    "mode": "grid",
    "config": {"img_size": 64, "az_step": 360.0, "el_step": 360.0},
}


@pytest.fixture
def project(db: Any) -> Project:
    user = User.objects.create_user(email="fk-task@example.com", password="x")
    return Project.objects.create(name="FK task", owner=user)


def _study(
    project: Project, fraktal_config: Any = None, name: str = "study"
) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name=name,
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 60},
        parameter_grid={"n_particles": [60]},
        fraktal_config=fraktal_config,
    )


def _sim(
    project: Project, *studies: ParametricStudy, status: str = "completed"
) -> Simulation:
    sim = Simulation.objects.create(
        project=project,
        name="sim",
        algorithm="tunable_cc",
        parameters={"n_particles": 60, "target_df": 1.8, "target_kf": 1.3},
        seed=42,
        status=status,
    )
    for study in studies:
        study.simulations.add(sim)
    return sim


def test_a_configured_study_enqueues_one_analysis(project: Project) -> None:
    sim = _sim(project, _study(project, GRID))

    with patch(TASK) as delay:
        queued = run_fraktal_if_configured(str(sim.id))

    delay.assert_called_once_with(
        str(sim.id),
        "grid",
        GRID["config"],
        "granulated_2012",
        str(project.id),
        str(project.owner_id),
    )
    assert queued == 1


def test_a_study_without_the_field_enqueues_nothing(project: Project) -> None:
    sim = _sim(project, _study(project))

    with patch(TASK) as delay:
        assert run_fraktal_if_configured(str(sim.id)) == 0
    delay.assert_not_called()


def test_two_studies_with_the_same_config_enqueue_once(project: Project) -> None:
    other = {**GRID, "algorithm": "voxel_2018"}
    sim = _sim(
        project,
        _study(project, GRID, "a"),
        _study(project, GRID, "b"),
        _study(project, other, "c"),
    )

    with patch(TASK) as delay:
        assert run_fraktal_if_configured(str(sim.id)) == 2
    assert [c.args[3] for c in delay.call_args_list] == [
        "granulated_2012",
        "voxel_2018",
    ]


def test_a_broker_failure_is_not_raised(project: Project) -> None:
    sim = _sim(project, _study(project, GRID))

    with patch(TASK, side_effect=ConnectionError("broker down")):
        assert run_fraktal_if_configured(str(sim.id)) == 0


def test_the_simulation_task_enqueues_and_does_not_wait(project: Project) -> None:
    from apps.simulations.tasks import run_simulation_task

    sim = _sim(project, _study(project, GRID), status="queued")
    delay = MagicMock()

    with patch(TASK, delay):
        run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
    delay.assert_called_once()
    assert delay.call_args.args[0] == str(sim.id)


def test_a_panic_in_the_hook_does_not_fail_the_simulation(project: Project) -> None:
    from apps.simulations.tasks import run_simulation_task

    sim = _sim(project, _study(project, GRID), status="queued")

    with patch(
        "apps.simulations.tasks.run_fraktal_if_configured",
        side_effect=BaseException("PanicException"),
    ):
        run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
