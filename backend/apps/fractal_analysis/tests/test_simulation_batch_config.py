"""#512 T1: a simulation batch records its projection configuration (S4).

The batch keeps the projection `mode` and the normalized `config` it was
rendered with, so a later run can tell "same configuration". A batch made
before #512 has no stored config and counts when its algorithm matches.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage
from apps.fractal_analysis.services.simulation_batches import (
    batch_medians,
    latest_finished_batches,
)
from apps.fractal_analysis.tasks_analyze_simulations import (
    analyze_projection_single_task,
)
from apps.fractal_analysis.tests.test_analyze_projection_single_task import (
    ONE_VIEW,
    _geometry_bytes,
)
from apps.projects.models import Project
from apps.simulations.models import Simulation, SimulationStatus

GRID: dict[str, Any] = {
    "mode": "grid",
    "config": {"img_size": 64, "az_step": 360.0, "el_step": 360.0},
}


@pytest.fixture
def user(db: Any) -> User:
    return User.objects.create_user(
        email=f"sbc-{uuid.uuid4()}@example.com", password="x"
    )


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name=f"proj-{uuid.uuid4()}", owner=user)


@pytest.fixture
def sim(project: Project) -> Simulation:
    return Simulation.objects.create(
        project=project,
        algorithm="dla",
        parameters={"n_particles": 6},
        seed=1,
        status=SimulationStatus.COMPLETED,
        geometry=_geometry_bytes(),
    )


def _batch(project: Project, sim: Simulation, **kw: Any) -> FraktalBatch:
    fields: dict[str, Any] = {
        "project": project,
        "algorithm": "granulated_2012",
        "calibration_source": "manual",
        "pixels_per_100nm": 1.0,
        "dpo_used": 50.0,
        "sim_id": sim.id,
        "origin": "simulation",
        "n_images": 3,
        "n_successful": 3,
        "median_df": 1.8,
    }
    fields.update(kw)
    return FraktalBatch.objects.create(**fields)


def _image(batch: FraktalBatch, i: int, df: float | None, kf: float | None) -> None:
    FraktalBatchImage.objects.create(
        batch=batch,
        index=i,
        filename=f"p{i}.png",
        fractal_dimension=df,
        prefactor=kf,
        dpo_used=50.0,
        image_png=b"",
    )


def test_a_simulation_batch_stores_its_projection_config(
    user: User, project: Project, sim: Simulation
) -> None:
    result = analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
        sim_id=str(sim.id),
        mode="grid",
        config=ONE_VIEW,
        algorithm="granulated_2012",
        project_id=str(project.id),
        user_id=str(user.id),
    )

    batch = FraktalBatch.objects.get(id=result["batches"][0]["batch_id"])
    assert batch.projection_mode == "grid"
    assert batch.projection_config == {
        "img_size": 64,
        "az_step": 360.0,
        "el_step": 360.0,
    }


def test_the_latest_finished_batch_with_the_same_config_is_chosen(
    project: Project, sim: Simulation
) -> None:
    _batch(
        project,
        sim,
        projection_mode="grid",
        projection_config=GRID["config"],
        median_df=1.7,
    )
    newest = _batch(
        project,
        sim,
        projection_mode="grid",
        projection_config=GRID["config"],
        median_df=1.9,
    )
    _batch(
        project,
        sim,
        projection_mode="fibonacci",
        projection_config={"img_size": 64, "n": 5},
    )
    _batch(
        project,
        sim,
        projection_mode="grid",
        projection_config=GRID["config"],
        n_successful=0,
    )

    found = latest_finished_batches([sim.id], algorithm="granulated_2012", **GRID)

    assert found == {sim.id: newest}


def test_another_config_or_algorithm_does_not_count(
    project: Project, sim: Simulation
) -> None:
    _batch(
        project,
        sim,
        projection_mode="grid",
        projection_config={"img_size": 128, "az_step": 360.0, "el_step": 360.0},
    )
    _batch(
        project,
        sim,
        algorithm="voxel_2018",
        projection_mode="grid",
        projection_config=GRID["config"],
    )
    _batch(
        project,
        sim,
        origin="external",
        projection_mode="grid",
        projection_config=GRID["config"],
    )

    assert latest_finished_batches([sim.id], algorithm="granulated_2012", **GRID) == {}


def test_a_batch_without_stored_config_counts_when_the_algorithm_matches(
    project: Project, sim: Simulation
) -> None:
    legacy = _batch(project, sim)  # made before #512: no stored config

    assert latest_finished_batches([sim.id], algorithm="granulated_2012", **GRID) == {
        sim.id: legacy
    }
    assert latest_finished_batches([sim.id], algorithm="voxel_2018", **GRID) == {}


def test_without_a_config_the_latest_finished_batch_of_any_config_is_chosen(
    project: Project, sim: Simulation
) -> None:
    _batch(project, sim, projection_mode="grid", projection_config=GRID["config"])
    newest = _batch(
        project,
        sim,
        algorithm="voxel_2018",
        projection_mode="fibonacci",
        projection_config={"img_size": 64, "n": 5},
    )

    assert latest_finished_batches([sim.id]) == {sim.id: newest}


def test_medians_are_taken_over_the_successful_projections(
    project: Project, sim: Simulation
) -> None:
    batch = _batch(project, sim, median_df=1.75)
    _image(batch, 0, 1.7, 1.1)
    _image(batch, 1, 1.8, 1.5)
    _image(batch, 2, 1.9, 1.3)
    _image(batch, 3, None, 9.0)  # a failed projection carries no kf

    assert batch_medians(batch) == (1.75, 1.3)
