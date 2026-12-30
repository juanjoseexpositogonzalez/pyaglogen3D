"""#512: the limiting-case completion path queues FRAKTAL too (S2).

`run_simulation_task` has a separate completion branch for limiting-case
geometry; its FRAKTAL hook keeps the never-fail, never-wait contract.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.tests.test_study_fraktal_config import GRID, TASK, _sim, _study


@pytest.fixture
def project(db: Any) -> Project:
    user = User.objects.create_user(email="fk-limiting@example.com", password="x")
    return Project.objects.create(name="FK limiting", owner=user)


def test_a_limiting_case_also_enqueues_without_waiting(project: Project) -> None:
    # #512 JD: the limiting-case completion path has its own hook call.
    from apps.simulations.tasks import run_simulation_task

    sim = _sim(project, _study(project, GRID), status="queued")
    sim.algorithm = "limiting"
    sim.parameters = {"n_particles": 10, "geometry_type": "chain"}
    sim.save(update_fields=["algorithm", "parameters"])
    delay = MagicMock()

    with patch(TASK, delay):
        run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
    delay.assert_called_once()
    assert delay.call_args.args[0] == str(sim.id)


def test_a_panic_in_the_limiting_case_hook_does_not_fail_it(project: Project) -> None:
    from apps.simulations.tasks import run_simulation_task

    sim = _sim(project, _study(project, GRID), status="queued")
    sim.algorithm = "limiting"
    sim.parameters = {"n_particles": 10, "geometry_type": "chain"}
    sim.save(update_fields=["algorithm", "parameters"])

    with patch(
        "apps.simulations.tasks.run_fraktal_if_configured",
        side_effect=BaseException("PanicException"),
    ):
        run_simulation_task(str(sim.id))

    sim.refresh_from_db()
    assert sim.status == "completed"
