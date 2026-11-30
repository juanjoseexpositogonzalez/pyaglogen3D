"""Study-level cancel for async box-counting runs (#379).

The only revoke path in the API was simulation-level: the study's durable
``box_counting_task_id`` was never passed to any revoke, so a user's only
recourses against an in-flight study run were waiting out the phase lease or
superseding it with different parameters. These witnesses pin the contract:

- a live claim (``pending``/``dispatched``/``running``) is cancelled: matching
  tombstone on task id + live state, the admission releases the study
  immediately, and the retired task id is revoked after commit;
- no live claim is a 409 state, not an error;
- ownership keeps the viewset's existing generic semantics;
- the single-authority design is preserved: no result-backend read
  participates in the cancel decision.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import patch

import pytest
from django.test import TestCase as DjangoTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy

#: The cancel defers its revoke to ``transaction.on_commit``, which a plain
#: (non-transactional) test never fires on its own — the same pattern the
#: async suite uses (``test_box_counting_async.py``).
_capture_on_commit = DjangoTestCase.captureOnCommitCallbacks


def _make_user() -> User:
    return User.objects.create_user(
        email=f"t379-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_project(user: User) -> Project:
    return Project.objects.create(
        name=f"p379-{uuid.uuid4().hex[:8]}",
        owner=user,
    )


def _make_study(project: Project) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name=f"study-{uuid.uuid4().hex[:8]}",
        base_algorithm="tunable_cc",
        base_parameters={"n_particles": 100, "target_df": 1.8, "target_kf": 1.3},
        parameter_grid={"n_particles": [100]},
        include_box_counting=True,
    )


def _claim(
    study: ParametricStudy,
    *,
    task_id: str = "task-cancel-1",
    state: str = "dispatched",
    reserved_at: Any = None,
) -> None:
    """Stamp a durable claim the way T18's publisher/worker write them."""
    from django.utils import timezone

    study.box_counting_task_id = task_id
    study.box_counting_task_state = state
    study.box_counting_task_payload = {
        "points_per_sphere": 100,
        "precision": 18,
        "windowed": False,
        "force": False,
    }
    study.box_counting_task_reserved_at = (
        reserved_at if reserved_at is not None else timezone.now()
    )
    study.save(
        update_fields=[
            "box_counting_task_id",
            "box_counting_task_state",
            "box_counting_task_payload",
            "box_counting_task_reserved_at",
        ]
    )


def _cancel_url(study: ParametricStudy) -> str:
    return reverse(
        "project-studies-bc-cancel",
        kwargs={"project_pk": study.project_id, "pk": study.id},
    )


def _status_url(study: ParametricStudy, task_id: str) -> str:
    return reverse(
        "project-studies-bc-job-status",
        kwargs={"project_pk": study.project_id, "pk": study.id, "task_id": task_id},
    )


def _authed_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestBoxCountingCancel:
    def test_cancel_releases_a_dispatched_claim(self) -> None:
        """A live dispatched claim cancels: 200, a `cancelled` tombstone, the
        task id in the body — and the study is released, so a second cancel
        reports no live claim instead of 409-ing the retired one."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-dispatched-1", state="dispatched")

        # The patch must stay active when the capture context executes the
        # deferred callbacks on ITS exit — the patch is the outer context,
        # so the revoke still resolves the mock (the async suite's backend
        # fixture works the same way, from the outside).
        with (
            patch("apps.simulations.views.AsyncResult", create=True) as mock_ar,
            _capture_on_commit(execute=True),
        ):
            response = _authed_client(user).post(_cancel_url(study))

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "cancelled"
        assert body["task_id"] == "task-dispatched-1"
        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"
        assert study.box_counting_task_reserved_at is None
        # The retired id is revoked after the commit that owns the tombstone.
        mock_ar.assert_called_once_with("task-dispatched-1")
        mock_ar.return_value.revoke.assert_called_once_with(terminate=False)

    def test_cancel_releases_a_pending_claim(self) -> None:
        """The publisher-lease phase cancels the same way: the reservation is
        retired before the broker ever sees the message."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-pending-1", state="pending")

        response = _authed_client(user).post(_cancel_url(study))

        assert response.status_code == 200
        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"

    def test_cancel_terminates_a_running_claim(self) -> None:
        """A running claim is cancellable too: the tombstone releases the
        study immediately, and the revoke terminates the worker-side run."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-running-1", state="running")

        with (
            patch("apps.simulations.views.AsyncResult", create=True) as mock_ar,
            _capture_on_commit(execute=True),
        ):
            response = _authed_client(user).post(_cancel_url(study))

        assert response.status_code == 200
        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"
        mock_ar.return_value.revoke.assert_called_once_with(terminate=True)

    def test_cancel_without_a_live_claim_is_a_409_state(self) -> None:
        """A finished claim, a failed tombstone, and an empty row are all
        `no run in flight`: 409 with a body saying so, never a 5xx."""
        user = _make_user()
        project = _make_project(user)
        client = _authed_client(user)

        finished = _make_study(project)
        _claim(finished, task_id="task-done-1", state="finished")
        failed = _make_study(project)
        _claim(failed, task_id="task-failed-1", state="failed")
        empty = _make_study(project)

        for study in (finished, failed, empty):
            response = client.post(_cancel_url(study))
            assert response.status_code == 409
            assert "detail" in response.json()

    def test_cancel_twice_reports_no_live_claim(self) -> None:
        """The tombstone is terminal: cancelling again does not replay the
        revoke, it reports the state the first cancel left."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-once-1", state="dispatched")
        client = _authed_client(user)
        assert client.post(_cancel_url(study)).status_code == 200

        response = client.post(_cancel_url(study))

        assert response.status_code == 409
        assert "detail" in response.json()

    def test_cancel_releases_admission(self) -> None:
        """End-to-end release: after a cancel, a new run-box-counting POST on
        a below-threshold work set executes synchronously — no 409."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-rel-1", state="dispatched")
        client = _authed_client(user)
        assert client.post(_cancel_url(study)).status_code == 200

        # The sync path imports the function from .tasks inside the view,
        # so the seam is the tasks module, not views.
        with patch(
            "apps.simulations.tasks.run_box_counting_for_study",
            return_value={
                "total": 0,
                "processed": 0,
                "skipped": 0,
                "failed": 0,
                "results": [],
            },
        ) as mock_run:
            run_url = reverse(
                "project-studies-run-box-counting",
                kwargs={"project_pk": study.project_id, "pk": study.id},
            )
            response = client.post(run_url, {}, format="json")

        assert response.status_code == 200
        assert mock_run.called
        study.refresh_from_db()
        # The cancelled tombstone is terminal: the synchronous run left no
        # live claim behind, and the retired id keeps its cancelled state —
        # the same shape the supersede path leaves.
        assert study.box_counting_task_state == "cancelled"

    def test_cancel_keeps_existing_ownership_semantics(self) -> None:
        """A caller who does not own the study gets the viewset's existing
        generic refusal — the same 403/404 shape the async suite pins for
        run-box-counting itself; cancel adds no new ownership surface."""
        owner = _make_user()
        project = _make_project(owner)
        study = _make_study(project)
        _claim(study, task_id="task-own-1", state="dispatched")

        stranger = _make_user()
        response = _authed_client(stranger).post(_cancel_url(study))

        assert response.status_code in (403, 404)
        study.refresh_from_db()
        # A refused caller never cancelled anything.
        assert study.box_counting_task_state == "dispatched"

    def test_cancel_losing_the_lease_race_reports_in_flight(self) -> None:
        """The race the matching-only tombstone exists for, exercised through
        the HTTP endpoint (JD-A-003 of ledger 3d5d3698): a worker that
        claimed between the cancel's read and its update always refreshes
        the lease, the matching retirement updates zero rows, and the
        cancel answers the same 409 in-flight shape the run endpoint uses —
        never clobbering a claim it did not read, and never scheduling a
        revoke for a task it did not retire."""
        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-race-1", state="dispatched")

        with (
            patch(
                "apps.simulations.views._release_bc_db_dispatch",
                return_value=False,
            ),
            patch(
                "apps.simulations.views.AsyncResult", create=True
            ) as mock_ar,
            _capture_on_commit(execute=True),
        ):
            response = _authed_client(user).post(_cancel_url(study))

        assert response.status_code == 409
        body = response.json()
        assert body["task_id"] == "task-race-1"
        assert "in flight" in body["detail"]
        # The losing branch schedules nothing: no revoke was issued for a
        # task the cancel did not retire (the capture context would have
        # executed it).
        mock_ar.assert_not_called()
        # And the claim it lost to is intact.
        study.refresh_from_db()
        assert study.box_counting_task_state == "dispatched"
        assert study.box_counting_task_reserved_at is not None

    def test_fenced_success_write_cannot_resurrect_a_cancelled_tombstone(
        self,
    ) -> None:
        """JD-A-001/JD-B-002 (ledger 3d5d3698): a run whose body completes
        after a cancel must not flip the user-visible `cancelled` tombstone
        back to `finished`. The worker's success write
        (`_finish_box_counting_claim`, the seam the task itself calls) is
        fenced on live states — against a cancelled row it is a no-op, and
        the API that answered 200 cancelled keeps reporting a cancelled
        study."""
        from apps.simulations.tasks import _finish_box_counting_claim

        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-fence-1", state="running")
        client = _authed_client(user)
        assert client.post(_cancel_url(study)).status_code == 200
        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"

        # The worker's post-run success write, the real seam the task calls.
        _finish_box_counting_claim(str(study.id), "task-fence-1")

        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"
        assert study.box_counting_task_reserved_at is None

    def test_cancel_clears_retired_records_and_the_status_goes_terminal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """JD-A-002/JD-B-001 (ledger 3d5d3698): without the cleanup, the
        retired id's PROGRESS stub kept the status poller answering
        `processing` forever (or `failed`/REVOKED if the revoke landed) for
        a run the user cancelled. The cancel defers the same best-effort
        release the supersede path uses, so polling the retired id goes
        terminal: the cleared owner record fails the status route's
        ownership check closed → 404 — the contract the frontend slice
        consumes (a 404 after a cancel is the confirmation, not an error
        to retry)."""
        from unittest.mock import MagicMock

        from apps.simulations.tests.test_box_counting_async import (
            _fake_async_result_factory,
        )

        user = _make_user()
        project = _make_project(user)
        study = _make_study(project)
        _claim(study, task_id="task-poll-1", state="dispatched")
        client = _authed_client(user)

        backend = MagicMock()
        monkeypatch.setattr(
            "apps.simulations.views._bc_result_backend", lambda: backend
        )
        monkeypatch.setattr(
            "apps.simulations.views.AsyncResult",
            _fake_async_result_factory({}),
        )

        with _capture_on_commit(execute=True):
            response = client.post(_cancel_url(study))
        assert response.status_code == 200

        # The deferred release cleared both reservation records: the
        # progress stub and the owner record (the same pair the supersede
        # path releases).
        cleared = {
            call.args[0]
            for call in backend.store_result.call_args_list
            if call.kwargs.get("state") == "SUCCESS"
        }
        assert cleared == {"bc-owner-task-poll-1", "task-poll-1"}

        # Polling the retired id goes terminal: the owner record no longer
        # names a live delivery, so the status route's ownership gate
        # fails closed → 404, never `processing`.
        status_response = client.get(_status_url(study, "task-poll-1"))
        assert status_response.status_code == 404
        study.refresh_from_db()
        assert study.box_counting_task_state == "cancelled"
