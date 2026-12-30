"""The worker side of `target_df_distribution` (#517, S2).

What reaches the engine (`df_*` kwargs only when the field is present) and what
the result stores (`metrics.target_df_used`). The engine is mocked; see
`test_target_df_distribution.py` for the API side.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation
from apps.simulations.tasks import run_simulation_task
from apps.simulations.tests.test_target_df_distribution import (
    DF_KWARGS,
    _fake_engine_result,
)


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
def project(db: Any) -> Project:
    owner = User.objects.create_user(
        email=f"df-worker-{uuid.uuid4()}@example.com", password="x"
    )
    return Project.objects.create(name="target_df_distribution worker", owner=owner)


# ── Worker: what reaches the engine, and what the result stores ──────


def _make_sim(project: Project, parameters: dict[str, Any]) -> Simulation:
    return Simulation.objects.create(
        project=project, algorithm="tunable_cc", parameters=parameters, seed=42
    )


@pytest.mark.django_db
@patch("aglogen_core.run_tunable_cc")
def test_the_distribution_reaches_the_engine_and_target_df_used_is_stored(
    mock_run: MagicMock, project: Project
) -> None:
    mock_run.return_value = _fake_engine_result(target_df_used=1.23)
    sim = _make_sim(
        project,
        {
            "n_particles": 20,
            "target_df": 1.8,
            "target_df_distribution": {"mode": "uniform", "min": 1.1, "max": 1.3},
        },
    )

    run_simulation_task(str(sim.id))

    kwargs = mock_run.call_args.kwargs
    assert kwargs["df_mode"] == "uniform"
    assert kwargs["df_min"] == 1.1
    assert kwargs["df_max"] == 1.3
    sim.refresh_from_db()
    assert sim.status == "completed", sim.error_message
    assert sim.metrics is not None
    assert sim.metrics["target_df_used"] == 1.23


@pytest.mark.django_db
@patch("aglogen_core.run_tunable_cc")
def test_the_scalar_target_df_is_not_checked_when_a_distribution_supplies_it(
    mock_run: MagicMock, project: Project
) -> None:
    """Mirror of kf: the engine reads the distribution, not the unused scalar."""
    mock_run.return_value = _fake_engine_result(target_df_used=2.2)
    sim = _make_sim(
        project,
        {
            "n_particles": 20,
            "target_df": 0.0,
            "target_df_distribution": {"mode": "fixed", "value": 2.2},
        },
    )

    run_simulation_task(str(sim.id))

    kwargs = mock_run.call_args.kwargs
    assert kwargs["df_mode"] == "fixed"
    assert kwargs["df_value"] == 2.2
    sim.refresh_from_db()
    assert sim.status == "completed", sim.error_message
    assert sim.metrics is not None
    assert sim.metrics["target_df_used"] == 2.2


@pytest.mark.django_db
@patch("aglogen_core.run_tunable_cc")
def test_without_the_field_the_engine_call_is_unchanged(
    mock_run: MagicMock, project: Project
) -> None:
    mock_run.return_value = _fake_engine_result()
    sim = _make_sim(project, {"n_particles": 20, "target_df": 2.0})

    run_simulation_task(str(sim.id))

    kwargs = mock_run.call_args.kwargs
    assert kwargs["target_df"] == 2.0
    assert not set(DF_KWARGS) & set(kwargs), kwargs
    sim.refresh_from_db()
    assert sim.status == "completed", sim.error_message
    assert sim.metrics is not None
    # A wheel that reports no `target_df_used` leaves the key out.
    assert "target_df_used" not in sim.metrics


@pytest.mark.django_db
@patch("aglogen_core.run_tunable_cc")
def test_target_df_used_is_stored_for_a_deterministic_run_too(
    mock_run: MagicMock, project: Project
) -> None:
    mock_run.return_value = _fake_engine_result(target_df_used=2.0)
    sim = _make_sim(project, {"n_particles": 20, "target_df": 2.0})

    run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed", sim.error_message
    assert sim.metrics is not None
    assert sim.metrics["target_df_used"] == 2.0
