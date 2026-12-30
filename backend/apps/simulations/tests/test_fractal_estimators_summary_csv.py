"""#511: stored fractal estimators in the study's fractal-analysis summary and CSV.

A key or column appears only when some completed simulation of the study
stores that estimator, so a study without estimators answers exactly as
before. No estimator is singled out as the "right" one.
"""

from __future__ import annotations

import csv
import io
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation

pytestmark = pytest.mark.django_db


def _ph0(dimension: float, stderr: float = 0.01) -> dict[str, Any]:
    return {"measured": True, "dimension": dimension, "dimension_stderr": stderr, "r2": 0.99}


def _ahlfors(q: float, ratio: float) -> dict[str, Any]:
    return {"measured": True, "Q": q, "regularity_ratio": ratio}


def _scalar(dimension: float) -> dict[str, Any]:
    return {"measured": True, "dimension": dimension, "stderr": 0.02, "r2": 0.98}


_REFUSED = {"measured": False, "error": "not enough centres"}


@pytest.fixture
def user() -> User:
    return User.objects.create_user(email="fe-summary@example.com", password="x")


@pytest.fixture
def client(user: User) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def study(user: User) -> ParametricStudy:
    project = Project.objects.create(name="FE summary", owner=user)
    return ParametricStudy.objects.create(
        project=project,
        name="study",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 100, "target_df": 1.8},
        parameter_grid={"target_df": [1.8, 2.2]},
    )


def _sim(study: ParametricStudy, df: float, blocks: dict[str, Any] | None = None) -> Simulation:
    metrics: dict[str, Any] = {"fractal_dimension": df, "radius_of_gyration": 1.0}
    if blocks is not None:
        metrics["fractal_estimators"] = blocks
    sim = Simulation.objects.create(
        project=study.project,
        name=f"sim-{df}",
        algorithm="tunable_cc",
        parameters={"n_particles": 100, "target_df": df},
        seed=1,
        status="completed",
        metrics=metrics,
    )
    study.simulations.add(sim)
    return sim


def _summary(client: APIClient, study: ParametricStudy) -> dict[str, Any]:
    url = reverse(
        "project-studies-fractal-analysis",
        kwargs={"project_pk": study.project_id, "pk": study.id},
    )
    response = client.get(url)
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def _csv(client: APIClient, study: ParametricStudy) -> list[list[str]]:
    url = reverse(
        "project-studies-export",
        kwargs={"project_pk": study.project_id, "pk": study.id},
    )
    response = client.get(url)
    assert response.status_code == 200
    return list(csv.reader(io.StringIO(response.content.decode())))


# ── Summary (S7) ───────────────────────────────────────────────────────


def test_a_study_without_estimators_keeps_its_three_summary_keys(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8)

    body = _summary(client, study)

    assert list(body["configs"][0]["estimators"]) == ["rg", "bc_legacy", "bc_windowed"]


def test_the_summary_adds_every_stored_estimator_with_its_stats(
    client: APIClient, study: ParametricStudy
) -> None:
    blocks = {
        "ph0": _ph0(1.7),
        "ahlfors": _ahlfors(1.75, 1.4),
        "sandbox": _scalar(1.65),
        "correlation": _scalar(1.6),
        "lacunarity": {"measured": True, "lacunarity_mean": 0.3},
    }
    _sim(study, 1.8, blocks)
    _sim(study, 1.8, {**blocks, "ph0": _ph0(1.9)})

    estimators = _summary(client, study)["configs"][0]["estimators"]

    assert list(estimators) == [
        "rg",
        "bc_legacy",
        "bc_windowed",
        "ph0",
        "ahlfors_Q",
        "ahlfors_regularity_ratio",
        "correlation",
        "sandbox",
        "lacunarity_mean",
    ]
    assert estimators["ph0"]["values"] == [1.7, 1.9] and estimators["ph0"]["n"] == 2
    assert estimators["ph0"]["median"] == pytest.approx(1.8)
    assert estimators["ahlfors_Q"]["values"] == [1.75, 1.75]
    assert estimators["ahlfors_regularity_ratio"]["values"] == [1.4, 1.4]
    assert estimators["lacunarity_mean"]["values"] == [0.3, 0.3]
    assert estimators["ph0"]["errors"] == 0


def test_a_refusal_counts_as_an_error_not_a_value(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8, {"ph0": _ph0(1.7)})
    _sim(study, 1.8, {"ph0": _REFUSED})

    ph0 = _summary(client, study)["configs"][0]["estimators"]["ph0"]

    assert ph0["values"] == [1.7] and ph0["errors"] == 1


def test_only_the_stored_estimators_appear_and_in_every_config(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8, {"sandbox": _scalar(1.65)})
    _sim(study, 2.2)

    configs = _summary(client, study)["configs"]

    for config in configs:
        assert list(config["estimators"]) == ["rg", "bc_legacy", "bc_windowed", "sandbox"]
    # A config without the block shows the estimator empty, not missing.
    assert configs[1]["estimators"]["sandbox"]["n"] == 0


# ── CSV (S8) ───────────────────────────────────────────────────────────


def test_a_study_without_estimators_keeps_its_csv_header(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8)

    header = _csv(client, study)[0]

    assert not any(col.startswith(("PH0_", "Ahlfors_", "Corr_", "Sandbox_", "Lacunarity_")) for col in header)
    assert header[-1] == "Partial"


def test_the_csv_adds_a_column_per_stored_estimator_before_partial(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(
        study,
        1.8,
        {
            "ph0": _ph0(1.712345, 0.0123456),
            "ahlfors": _ahlfors(1.75, 1.4),
            "sandbox": _scalar(1.65),
            "correlation": _scalar(1.6),
            "lacunarity": {"measured": True, "lacunarity_mean": 0.3},
        },
    )

    rows = _csv(client, study)
    header, row = rows[0], rows[1]
    added = header[header.index("PH0_Df") : -1]

    assert added == [
        "PH0_Df",
        "PH0_StdError",
        "Ahlfors_Q",
        "Ahlfors_Ratio",
        "Corr_Df",
        "Sandbox_Df",
        "Lacunarity_Mean",
    ]
    cells = dict(zip(header, row, strict=True))
    assert cells["PH0_Df"] == "1.7123" and cells["PH0_StdError"] == "0.012346"
    assert cells["Ahlfors_Q"] == "1.7500" and cells["Ahlfors_Ratio"] == "1.4000"
    assert cells["Corr_Df"] == "1.6000" and cells["Sandbox_Df"] == "1.6500"
    assert cells["Lacunarity_Mean"] == "0.3000"
    assert header[-1] == "Partial"


def test_a_refused_or_absent_estimator_is_an_empty_cell(
    client: APIClient, study: ParametricStudy
) -> None:
    _sim(study, 1.8, {"ph0": _ph0(1.7)})
    _sim(study, 2.2, {"ph0": _REFUSED})
    _sim(study, 2.0)

    rows = _csv(client, study)
    header = rows[0]
    assert [c for c in header if c.startswith(("PH0_", "Ahlfors_", "Sandbox_"))] == [
        "PH0_Df",
        "PH0_StdError",
    ]
    values = [dict(zip(header, r, strict=True))["PH0_Df"] for r in rows[1:]]
    assert values == ["1.7000", "", ""]


def test_the_estimator_columns_follow_the_eu_locale(
    client: APIClient, study: ParametricStudy, user: User
) -> None:
    user.csv_decimal_separator = ","
    user.csv_column_delimiter = ";"
    user.save()
    _sim(study, 1.8, {"sandbox": _scalar(1.65)})

    response = client.get(
        reverse("project-studies-export", kwargs={"project_pk": study.project_id, "pk": study.id})
    )
    rows = list(csv.reader(io.StringIO(response.content.decode()), delimiter=";"))

    assert dict(zip(rows[0], rows[1], strict=True))["Sandbox_Df"] == "1,6500"
