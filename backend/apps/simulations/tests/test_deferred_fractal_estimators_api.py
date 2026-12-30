"""#511: `run-fractal-estimators/` (its `status/` and `cancel/` come next).

Same execution boundary as `run-box-counting` (≤ 30 synchronous, > 30 a
Celery task) with a claim of its own in `fractal_estimators_task_*`.
"""

from __future__ import annotations

import io
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations import tasks
from apps.simulations.models import ParametricStudy, Simulation

pytestmark = pytest.mark.django_db


def _geometry() -> bytes:
    buf = io.BytesIO()
    np.save(buf, np.array([[1.0 * i, 0.0, 0.0, 0.5] for i in range(3)]))
    return buf.getvalue()


def _fake_compute(centers: Any, names: list[str]) -> dict[str, dict[str, Any]]:
    return {name: {"measured": True, "dimension": 1.5} for name in names}


@pytest.fixture(autouse=True)
def fast_estimators() -> Any:
    with patch.object(tasks, "compute_selected_estimators", side_effect=_fake_compute) as fake:
        yield fake


@pytest.fixture
def user() -> User:
    return User.objects.create_user(email="fe-api@example.com", password="x")


@pytest.fixture
def client(user: User) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def study(user: User) -> ParametricStudy:
    project = Project.objects.create(name="FE API", owner=user)
    return ParametricStudy.objects.create(
        project=project,
        name="study",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 100},
        parameter_grid={"n_particles": [100]},
    )


def _add_sims(study: ParametricStudy, count: int, metrics: dict[str, Any] | None = None) -> None:
    for i in range(count):
        sim = Simulation.objects.create(
            project=study.project,
            name=f"sim-{i}",
            algorithm="dla",
            parameters={"n_particles": 100},
            seed=i,
            status="completed",
            geometry=_geometry(),
            metrics=dict(metrics or {}),
        )
        study.simulations.add(sim)


def _url(study: ParametricStudy, suffix: str = "") -> str:
    name = {
        "": "project-studies-run-fractal-estimators",
    }[suffix]
    return reverse(name, kwargs={"project_pk": study.project_id, "pk": study.id})


def _claim(study: ParametricStudy, task_id: str, state: str, age_s: float = 0) -> None:
    ParametricStudy.objects.filter(pk=study.pk).update(
        fractal_estimators_task_id=task_id,
        fractal_estimators_task_state=state,
        fractal_estimators_task_payload={"estimators": ["sandbox"], "force": False, "total": 31},
        fractal_estimators_task_reserved_at=timezone.now() - timedelta(seconds=age_s),
    )


def _row(study: ParametricStudy) -> tuple[str, str]:
    study.refresh_from_db()
    return study.fractal_estimators_task_id, study.fractal_estimators_task_state


# ── Request validation (S1) ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"estimators": ["fractal"]}, "unknown fractal estimator 'fractal'"),
        ({"estimators": ["ph0", "ph0"]}, "listed twice"),
        ({"estimators": "ph0"}, "estimators must be a list"),
        ({"estimators": []}, "at least one"),
        ({}, "at least one"),
        ({"estimators": ["ph0"], "force": "yes"}, "force must be a boolean"),
    ],
    ids=["unknown", "duplicate", "not-a-list", "empty", "absent", "force"],
)
def test_a_bad_request_is_a_400_and_takes_no_claim(
    client: APIClient, study: ParametricStudy, body: dict[str, Any], fragment: str
) -> None:
    _add_sims(study, 1)

    response = client.post(_url(study), body, format="json")

    assert response.status_code == 400
    assert fragment in response.json()["error"]
    assert "fractal_estimators" not in response.json()["error"]
    assert _row(study) == ("", "")


# ── Synchronous path (S2, S3) ──────────────────────────────────────────


def test_up_to_30_simulations_run_now_and_answer_200(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 30)

    response = client.post(_url(study), {"estimators": ["sandbox"]}, format="json")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["results"]["total"] == 30 and body["results"]["processed"] == 30
    assert _row(study) == ("", "")


def test_the_synchronous_path_skips_what_is_stored_unless_force(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 2, metrics={"fractal_estimators": {"sandbox": {"measured": True}}})

    kept = client.post(_url(study), {"estimators": ["sandbox"]}, format="json").json()
    forced = client.post(
        _url(study), {"estimators": ["sandbox"], "force": True}, format="json"
    ).json()

    assert (kept["results"]["processed"], kept["results"]["skipped"]) == (0, 2)
    assert (forced["results"]["processed"], forced["results"]["skipped"]) == (2, 0)


# ── Asynchronous path (S3, S5) ─────────────────────────────────────────


def test_31_simulations_dispatch_a_task_and_answer_202(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 31)

    with patch.object(tasks.run_fractal_estimators_async, "apply_async") as publish:
        response = client.post(
            _url(study), {"estimators": ["lacunarity", "ph0"], "force": True}, format="json"
        )

    assert response.status_code == 202
    task_id = response.json()["task_id"]
    assert response.json() == {"task_id": task_id, "total": 31}
    publish.assert_called_once()
    kwargs = publish.call_args.kwargs
    # Names travel in storage order, whatever order the request used.
    assert kwargs["args"] == (str(study.id), ["ph0", "lacunarity"], True)
    assert kwargs["task_id"] == task_id
    assert _row(study) == (task_id, "dispatched")
    assert study.fractal_estimators_task_payload == {
        "estimators": ["ph0", "lacunarity"],
        "force": True,
        "total": 31,
    }


def test_a_failed_publish_is_a_503_and_buries_the_claim(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 31)

    with patch.object(
        tasks.run_fractal_estimators_async, "apply_async", side_effect=ConnectionError("broker down")
    ):
        response = client.post(_url(study), {"estimators": ["sandbox"]}, format="json")

    assert response.status_code == 503
    assert _row(study)[1] == "failed"


# ── Coexistence with box counting (S5, S11) ────────────────────────────


def test_a_live_box_counting_claim_does_not_block_the_estimators(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 31)
    ParametricStudy.objects.filter(pk=study.pk).update(
        box_counting_task_id="bc-1",
        box_counting_task_state="running",
        box_counting_task_reserved_at=timezone.now(),
    )

    with patch.object(tasks.run_fractal_estimators_async, "apply_async"):
        response = client.post(_url(study), {"estimators": ["sandbox"]}, format="json")

    assert response.status_code == 202
    study.refresh_from_db()
    assert (study.box_counting_task_id, study.box_counting_task_state) == ("bc-1", "running")


def test_a_live_estimators_claim_does_not_block_box_counting(
    client: APIClient, study: ParametricStudy
) -> None:
    _add_sims(study, 1)
    _claim(study, "fe-1", "running")

    response = client.post(
        reverse(
            "project-studies-run-box-counting",
            kwargs={"project_pk": study.project_id, "pk": study.id},
        ),
        {},
        format="json",
    )

    assert response.status_code == 200
    assert _row(study) == ("fe-1", "running")
