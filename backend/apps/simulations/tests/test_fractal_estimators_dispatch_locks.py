"""Real PostgreSQL lock witnesses for the deferred fractal-estimators claim (#511).

`select_for_update()` has no effect on SQLite, so the API tests cannot fail
from a lost row lock. These run genuine concurrent threads, each with its
own PostgreSQL connection, and prove: (1) two simultaneous runs cannot both
take the claim; (2) a worker claim and a cancel cannot both win; (3) a
duplicate delivery of one task id executes once. They skip on SQLite; run
with `DJANGO_SETTINGS_MODULE=config.settings.test_postgres`.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from celery.exceptions import Ignore
from django.db import connection
from django.utils import timezone

from apps.projects.models import Project
from apps.simulations import tasks, views
from apps.simulations.models import ParametricStudy
from apps.simulations.tasks import BC_ASYNC_THRESHOLD, run_fractal_estimators_async

from .test_box_counting_async import _authed_client, _make_sim, _make_study, _make_user
from .test_box_counting_dispatch_locks import _run_concurrently

if (
    os.environ.get("REQUIRE_PG_LOCK_WITNESSES") == "1"
    and connection.vendor != "postgresql"
):
    raise RuntimeError(
        "REQUIRE_PG_LOCK_WITNESSES=1 but DATABASES['default'] uses "
        f"{connection.vendor!r}; these witnesses need real PostgreSQL row locks."
    )

pytestmark = [
    pytest.mark.pg_lock_witness,
    pytest.mark.skipif(
        connection.vendor != "postgresql",
        reason="select_for_update() has no effect on SQLite",
    ),
    pytest.mark.django_db(transaction=True),
]


@contextmanager
def _stall_claim_commit(seconds: float = 0.3) -> Iterator[None]:
    """Hold the row lock a little longer as a locked claim write commits, so
    a concurrent competitor must really block on the lock."""
    original_save = ParametricStudy.save

    def delayed_save(self: ParametricStudy, *args: Any, **kwargs: Any) -> Any:
        update_fields = kwargs.get("update_fields")
        if update_fields and "fractal_estimators_task_state" in update_fields:
            time.sleep(seconds)
        return original_save(self, *args, **kwargs)

    with patch.object(ParametricStudy, "save", delayed_save):
        yield


def _study_over_threshold() -> ParametricStudy:
    user = _make_user(511)
    project = Project.objects.create(name="FE locks", owner=user)
    study = _make_study(project)
    for _ in range(BC_ASYNC_THRESHOLD + 1):
        _make_sim(project, study)
    return study


def _run_url(study: ParametricStudy) -> str:
    return f"/api/v1/projects/{study.project_id}/studies/{study.id}/run-fractal-estimators/"


def test_two_simultaneous_runs_take_one_claim() -> None:
    study = _study_over_threshold()
    owner = study.project.owner
    assert owner is not None

    def _post() -> int:
        response = _authed_client(owner).post(
            _run_url(study), {"estimators": ["sandbox"]}, format="json"
        )
        return int(response.status_code)

    with patch.object(tasks.run_fractal_estimators_async, "apply_async") as publish, _stall_claim_commit():
        results, errors = _run_concurrently([("a", _post), ("b", _post)])

    assert errors == [None, None]
    assert sorted(results) == [202, 409]
    publish.assert_called_once()
    study.refresh_from_db()
    assert study.fractal_estimators_task_state == "dispatched"


def _dispatched(study: ParametricStudy, task_id: str) -> None:
    ParametricStudy.objects.filter(pk=study.pk).update(
        fractal_estimators_task_id=task_id,
        fractal_estimators_task_state="dispatched",
        fractal_estimators_task_payload={"estimators": ["sandbox"], "force": False, "total": 31},
        fractal_estimators_task_reserved_at=timezone.now(),
    )


def _invoke_worker(study: ParametricStudy, task_id: str) -> str:
    run_fractal_estimators_async.push_request(id=task_id)
    try:
        with patch.object(run_fractal_estimators_async, "update_state"), patch.object(
            tasks, "run_fractal_estimators_for_study", return_value={"total": 0}
        ):
            run_fractal_estimators_async.run(str(study.id), ["sandbox"], False)
        return "ran"
    except Ignore:
        return "ignored"
    finally:
        run_fractal_estimators_async.pop_request()


def test_a_worker_claim_and_a_cancel_cannot_both_win() -> None:
    study = _study_over_threshold()
    _dispatched(study, "fe-race")
    owner = study.project.owner
    assert owner is not None

    def _cancel() -> int:
        response = _authed_client(owner).post(
            f"/api/v1/projects/{study.project_id}/studies/{study.id}/run-fractal-estimators/cancel/"
        )
        return int(response.status_code)

    with patch.object(views, "AsyncResult", return_value=MagicMock()), _stall_claim_commit():
        results, errors = _run_concurrently(
            [("worker", lambda: _invoke_worker(study, "fe-race")), ("cancel", _cancel)]
        )

    assert errors == [None, None]
    study.refresh_from_db()
    # Either the cancel retired the claim first and the worker ignored the
    # delivery, or the worker claimed it first and finished; the cancel then
    # either saw it running (200, tombstone wins) or already finished (409).
    if results[0] == "ignored":
        assert results[1] == 200 and study.fractal_estimators_task_state == "cancelled"
    else:
        assert results[0] == "ran"
        assert (results[1], study.fractal_estimators_task_state) in (
            (200, "cancelled"),
            (409, "finished"),
        )


def test_a_duplicate_delivery_runs_once() -> None:
    study = _study_over_threshold()
    _dispatched(study, "fe-dup")

    with _stall_claim_commit():
        results, errors = _run_concurrently(
            [
                ("first", lambda: _invoke_worker(study, "fe-dup")),
                ("second", lambda: _invoke_worker(study, "fe-dup")),
            ]
        )

    assert errors == [None, None]
    assert sorted(results) == ["ignored", "ran"]
