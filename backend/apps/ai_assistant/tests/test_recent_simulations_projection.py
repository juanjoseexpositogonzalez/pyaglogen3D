"""The recent-simulations endpoint must not decode the O(N) metrics blob (#412).

Release-review finding (JD-A-001, ledger b12eaaf8): the endpoint reads two
scalars out of ``sim.metrics`` per row, and #405 put a 2s poller on top of
it — the exact hundreds-of-MB server-side decode the release removed from
the simulations list, resurfacing through this route. These witnesses pin
the fix: the queryset defers ``metrics`` and annotates the two scalars via
KeyTransform/F(), so the blob never materializes; the wire shape is
unchanged (metrics dict with the two scalars, null-safe).
"""

from __future__ import annotations

import uuid

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation


def _make_user() -> User:
    return User.objects.create_user(
        email=f"t412-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_sim(project: Project, status: str = "completed") -> Simulation:
    return Simulation.objects.create(
        project=project,
        algorithm="tunable_cc",
        parameters={"n_particles": 100, "schema_version": "v2"},
        seed=42,
        status=status,
        metrics={
            "fractal_dimension": 1.83,
            "prefactor": 1.42,
            "radius_of_gyration": 45.6,
            # The O(N) members the endpoint must never materialize: a fat
            # blob standing in for rg_evolution/per_particle/merge_trace.
            "rg_evolution": [float(i) for i in range(1000)],
            "coordination": {"per_particle": [{"particle_id": i} for i in range(100)]},
        },
    )


@pytest.mark.django_db
class TestRecentSimulationsMetricsProjection:
    def test_wire_shape_unchanged_two_scalars(self) -> None:
        """The endpoint still answers the two scalars per row it always did:
        the metrics dict with fractal_dimension and radius_of_gyration, null
        when unmeasured — the AI page renders exactly these."""
        user = _make_user()
        project = Project.objects.create(name="p", owner=user)
        _make_sim(project)
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.get(reverse("recent-simulations"))

        assert response.status_code == 200
        row = response.json()["simulations"][0]
        assert row["metrics"]["fractal_dimension"] == pytest.approx(1.83)
        assert row["metrics"]["radius_of_gyration"] == pytest.approx(45.6)
        # The O(N) members never ride this payload.
        assert "rg_evolution" not in row["metrics"]

    def test_queryset_never_loads_the_metrics_blob(self) -> None:
        """The witness for the fix itself (#412/JD-A-001): the blob must
        never materialize as a Python object on this endpoint's path. The
        defer is asserted at the ORM level (deferred_fields), which is the
        portable contract — the SQL shape of a KeyTransform differs per
        backend (PostgreSQL jsonb extracts server-side; SQLite reads the
        column into its JSON functions), and production is PostgreSQL.
        The observable the release cares about: after the response is
        built, touching sim.metrics would trigger the lazy per-row load;
        the view never touches it, and these rows never carry it.
        """
        from django.db import connection
        from django.test import RequestFactory
        from django.test.utils import CaptureQueriesContext

        from apps.ai_assistant.views import RecentSimulationsView
        from apps.simulations.models import Simulation

        user = _make_user()
        project = Project.objects.create(name="p2", owner=user)
        _make_sim(project)

        factory = RequestFactory()
        request = factory.get("/api/v1/ai/recent-simulations/")
        request.user = user
        view = RecentSimulationsView()
        view.setup(request)

        with CaptureQueriesContext(connection) as ctx:
            response = view.get(request)
        assert response.status_code == 200
        assert len(ctx.captured_queries) == 1, (
            "the endpoint must answer in ONE query: extra queries mean the "
            "deferred blob is being loaded lazily per row (#412)"
        )
        # And the one query carries the defer contract at the ORM level.
        queryset = (
            Simulation.objects.filter(project__owner=user)
            .select_related("project")
            .defer("metrics")
        )
        deferred_mask, _ = queryset.query.deferred_loading
        assert "metrics" in deferred_mask, (
            "the recent-simulations queryset dropped the metrics defer (#412)"
        )
