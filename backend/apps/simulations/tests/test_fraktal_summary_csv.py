"""#512 T4: FRAKTAL medians in the study's fractal-analysis summary and CSV (S5).

`fraktal_df` / `fraktal_kf` and the `Fraktal_Df` / `Fraktal_kf` columns come
from the latest finished simulation batch of each simulation, for the
study's `fraktal_config` when it has one. They appear only when some
completed simulation has such a batch, as #511's estimators do.
"""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation
from apps.simulations.tests.test_fractal_estimators_summary_csv import (
    _csv,
    _sim,
    _summary,
)

pytestmark = pytest.mark.django_db

CONFIG = {"img_size": 64, "az_step": 360.0, "el_step": 360.0}


@pytest.fixture
def user() -> User:
    return User.objects.create_user(email="fk-summary@example.com", password="x")


@pytest.fixture
def client(user: User) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def study(user: User) -> ParametricStudy:
    project = Project.objects.create(name="FK summary", owner=user)
    return ParametricStudy.objects.create(
        project=project,
        name="study",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 100, "target_df": 1.8},
        parameter_grid={"target_df": [1.8, 2.2]},
        fraktal_config={"algorithm": "granulated_2012", "mode": "grid", "config": CONFIG},
    )


def _batch(
    sim: Simulation, dfs: list[float], kfs: list[float | None], **kw: Any
) -> FraktalBatch:
    fields: dict[str, Any] = {
        "project": sim.project,
        "algorithm": "granulated_2012",
        "calibration_source": "manual",
        "pixels_per_100nm": 1.0,
        "dpo_used": 50.0,
        "sim_id": sim.id,
        "origin": "simulation",
        "n_images": len(dfs),
        "n_successful": len(dfs),
        "median_df": sorted(dfs)[len(dfs) // 2] if dfs else None,
        "projection_mode": "grid",
        "projection_config": CONFIG,
    }
    fields.update(kw)
    batch = FraktalBatch.objects.create(**fields)
    for i, (df, kf) in enumerate(zip(dfs, kfs, strict=True)):
        FraktalBatchImage.objects.create(
            batch=batch,
            index=i,
            filename=f"p{i}.png",
            fractal_dimension=df,
            prefactor=kf,
            dpo_used=50.0,
            image_png=b"",
        )
    return batch


def test_a_study_without_fraktal_keeps_its_summary_and_csv(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8)

    body = _summary(client, study)
    assert set(body["configs"][0]["estimators"]) == {"rg", "bc_legacy", "bc_windowed"}
    header = _csv(client, study)[0]
    assert "Fraktal_Df" not in header and "Fraktal_kf" not in header


def test_the_summary_adds_fraktal_medians_per_config(
    client: APIClient, study: ParametricStudy
) -> None:
    a, b, c = _sim(study, 1.8), _sim(study, 1.8), _sim(study, 2.2)
    _batch(a, [1.7, 1.8, 1.9], [1.1, 1.3, 1.5])
    _batch(b, [1.6], [1.0])
    _ = c  # no batch: counts nowhere

    configs = {
        cfg["config"]["target_df"]: cfg["estimators"]
        for cfg in _summary(client, study)["configs"]
    }

    assert sorted(configs[1.8]["fraktal_df"]["values"]) == [1.6, 1.8]
    assert sorted(configs[1.8]["fraktal_kf"]["values"]) == [1.0, 1.3]
    assert configs[2.2]["fraktal_df"]["values"] == []


def test_the_latest_batch_for_the_study_config_is_used(
    client: APIClient, study: ParametricStudy
) -> None:
    study.fraktal_config = {
        "algorithm": "granulated_2012",
        "mode": "grid",
        "config": CONFIG,
    }
    study.save(update_fields=["fraktal_config"])
    sim = _sim(study, 1.8)
    _batch(sim, [1.5], [1.0])
    _batch(sim, [1.9], [1.4])  # newest, same config
    _batch(sim, [2.5], [3.0], algorithm="voxel_2018")  # newest overall, other config

    est = _summary(client, study)["configs"][0]["estimators"]

    assert est["fraktal_df"]["values"] == [1.9]
    assert est["fraktal_kf"]["values"] == [1.4]


def test_a_batch_without_any_kf_is_an_error_for_kf(
    client: APIClient, study: ParametricStudy
) -> None:
    _batch(_sim(study, 1.8), [1.8], [None])

    est = _summary(client, study)["configs"][0]["estimators"]

    assert est["fraktal_df"]["values"] == [1.8]
    assert est["fraktal_kf"]["values"] == [] and est["fraktal_kf"]["errors"] == 1


def test_the_csv_adds_fraktal_columns_before_partial(
    client: APIClient, study: ParametricStudy
) -> None:
    _batch(_sim(study, 1.8), [1.7, 1.8, 1.9], [1.1, 1.3, 1.5])
    _sim(study, 2.2)  # no batch: empty cells

    rows = _csv(client, study)
    header = rows[0]

    assert header[-3:] == ["Fraktal_Df", "Fraktal_kf", "Partial"]
    cells = {
        row[header.index("Fraktal_Df")]: row[header.index("Fraktal_kf")]
        for row in rows[1:]
    }
    assert cells == {"1.8000": "1.3000", "": ""}


def test_a_study_without_fraktal_config_shows_no_fraktal(
    client: APIClient, study: ParametricStudy
) -> None:
    # #512 JD: without a study config, batches of other configurations
    # (e.g. a manual #472 analysis) are never mixed into the study.
    study.fraktal_config = None
    study.save(update_fields=["fraktal_config"])
    _batch(_sim(study, 1.8), [1.8], [1.3])

    assert "fraktal_df" not in _summary(client, study)["configs"][0]["estimators"]
    assert "Fraktal_Df" not in _csv(client, study)[0]
