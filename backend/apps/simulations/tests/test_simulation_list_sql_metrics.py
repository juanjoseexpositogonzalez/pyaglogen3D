"""The LIST path extracts the metrics scalars in SQL, not in the worker (#400).

#398 shrank the wire (scalar projection) and deferred ``geometry``, but the
worker still SELECTed and deserialized the whole ``metrics`` JSON per row
before the serializer projected it down to three scalars — for a page of 20
completed big-N runs, hundreds of MB of JSON decode per request.

These tests pin the mechanism the fix installs:

- the page SELECT carries the scalar extraction as SQL (annotation aliases
  derived from ``SimulationListSerializer.LIST_METRIC_SCALARS``) and never
  selects the bare ``metrics`` column;
- no deferred ``metrics`` lazy-load fires while the page is serialized (the
  serializer reads the annotations, never the blob);
- the payload semantics are the projection tests' job
  (``test_simulation_list_metrics_projection.py``), which run against this
  same SQL path unchanged;
- a measured comparison (time and tracemalloc peak) of the old full-decode
  path against the SQL-side path on a page of big-N blobs.
"""

from __future__ import annotations

import json
import re
import time
import tracemalloc
import uuid
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation
from apps.simulations.serializers import SimulationListSerializer
from apps.simulations.views import SimulationViewSet


def _make_user() -> User:
    return User.objects.create_user(
        email=f"t400-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_project(user: User) -> Project:
    return Project.objects.create(
        name=f"p400-{uuid.uuid4().hex[:8]}",
        owner=user,
    )


def _make_simulation(
    project: Project, status: str, metrics: dict[str, Any] | None
) -> Simulation:
    return Simulation.objects.create(
        project=project,
        algorithm="tunable_cc",
        parameters={"n_particles": 1000, "schema_version": "v2"},
        seed=12345,
        status=status,
        metrics=metrics,
    )


def _completed_metrics(particles: int = 5) -> dict[str, Any]:
    """A completed run's blob with every O(N) member populated."""
    return {
        "fractal_dimension": 1.83,
        "prefactor": 1.42,
        "radius_of_gyration": 45.6,
        "rg_evolution": [[float(i), 1.0 + i * 0.001] for i in range(particles)],
        "coordination": {
            "mean": 2.2,
            "per_particle": [
                {"particle_id": i, "neighbors": i % 6} for i in range(particles)
            ],
        },
        "merge_trace": [{"step": i, "n_clusters": particles - i} for i in range(3)],
    }


def _auth_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


# The alias Django gives an annotated ``KeyTransform``: the SQL-side
# extraction of one list scalar. One per member of
# ``SimulationListSerializer.LIST_METRIC_SCALARS``.
EXPECTED_SQL_ALIASES = tuple(
    f'AS "list_{name}"' for name in SimulationListSerializer.LIST_METRIC_SCALARS
)

# A deferred-field refresh of ``metrics``: Django reloads the pk plus the
# deferred column only — never the whole row. This is the per-row query a
# serializer that touched ``obj.metrics`` on the deferred queryset would
# fire (its column list starts with the pk, so a prefix match on the
# metrics column alone can never see it).
DEFERRED_METRICS_REFRESH = re.compile(
    r'SELECT\s+"simulations"\."id"\s*,\s*"simulations"\."metrics"\s+FROM'
)


# A bare (non-extracted) selection of the metrics column as a SELECT-list
# item, as Django renders it. The SQL-side extraction also mentions the
# column, but always inside an extraction function — where it is preceded
# by "(" rather than by a list separator — so the leading context is the
# discriminator between a full load and an extraction.
BARE_METRICS_COLUMN = re.compile(
    r'(?:SELECT\s+|,\s+)"simulations"\."metrics"\s*(?:,|FROM)'
)


@pytest.mark.django_db
class TestListExtractsScalarsInSql:
    def test_page_select_carries_the_extraction_aliases(self) -> None:
        user = _make_user()
        project = _make_project(user)
        _make_simulation(project, "completed", _completed_metrics())

        with CaptureQueriesContext(connection) as ctx:
            resp = _auth_client(user).get(
                reverse("project-simulations-list", kwargs={"project_pk": project.pk})
            )
        assert resp.status_code == 200

        page_selects = [
            q["sql"] for q in ctx.captured_queries if 'FROM "simulations"' in q["sql"]
        ]
        # The page query exists and is the annotated one.
        assert page_selects, "no simulations SELECT was issued for the list"
        for alias in EXPECTED_SQL_ALIASES:
            assert any(alias in sql for sql in page_selects), (
                f"SQL-side extraction {alias} missing from the page SELECT"
            )

    def test_page_select_never_selects_the_bare_metrics_column(self) -> None:
        user = _make_user()
        project = _make_project(user)
        _make_simulation(project, "completed", _completed_metrics())

        with CaptureQueriesContext(connection) as ctx:
            resp = _auth_client(user).get(
                reverse("project-simulations-list", kwargs={"project_pk": project.pk})
            )
        assert resp.status_code == 200

        for q in ctx.captured_queries:
            assert not BARE_METRICS_COLUMN.search(q["sql"]), (
                f"full metrics column selected: {q['sql']}"
            )

    def test_no_metrics_lazy_load_while_serializing_the_page(self) -> None:
        """A deferred ``metrics`` that the serializer still read would fire
        one lazy-load query per row; the page must serialize without any."""
        user = _make_user()
        project = _make_project(user)
        for _ in range(5):
            _make_simulation(project, "completed", _completed_metrics())

        with CaptureQueriesContext(connection) as ctx:
            resp = _auth_client(user).get(
                reverse("project-simulations-list", kwargs={"project_pk": project.pk})
            )
        assert resp.status_code == 200
        assert len(resp.json()["results"]) == 5

        lazy_loads = [
            q["sql"]
            for q in ctx.captured_queries
            if DEFERRED_METRICS_REFRESH.search(q["sql"])
        ]
        assert not lazy_loads, f"metrics lazy-loaded per row: {lazy_loads[:1]}"


@pytest.mark.django_db
class TestSerializerFallbackProjection:
    """Rows that reach ``SimulationListSerializer`` without the list
    annotations keep the in-Python projection (#400): any construction
    site other than the list view — admin tooling, other serializers,
    tests — holds a plain instance whose ``metrics`` is already loaded.
    """

    def test_unannotated_instance_projects_in_python(self) -> None:
        user = _make_user()
        project = _make_project(user)
        sim = _make_simulation(
            project,
            "completed",
            {
                "fractal_dimension": None,
                "prefactor": 1.42,
                "radius_of_gyration": 45.6,
                "rg_evolution": [[0.0, 1.0]],
            },
        )

        plain = Simulation.objects.get(pk=sim.pk)
        data = SimulationListSerializer(plain).data

        assert data["metrics"] == {
            "fractal_dimension": None,
            "prefactor": 1.42,
            "radius_of_gyration": 45.6,
        }


@pytest.mark.django_db
class TestSqlSideExtractionMeasured:
    """The acceptance evidence (#400): the SQL-side path must not pay the
    big-N JSON decode the old full-load path paid, on the same rows.

    The old path is reconstructed exactly as it was on develop: the plain
    list queryset (metrics fully loaded) plus the in-Python projection.
    The new path is the viewset's own list queryset and serializer.
    """

    ROWS = 8
    PARTICLES = 10_000

    def test_sql_side_path_skips_the_big_n_decode(self) -> None:
        user = _make_user()
        project = _make_project(user)
        blob = _completed_metrics(particles=self.PARTICLES)
        for _ in range(self.ROWS):
            _make_simulation(project, "completed", blob)

        # --- old path: what the worker paid before #400 ---
        queryset_old = (
            Simulation.objects.filter(project=project, is_batch=False)
            .defer("geometry")
            .order_by("id")
        )
        tracemalloc.start()
        t0 = time.perf_counter()
        rows_old = list(queryset_old)
        old_payload = [
            {
                key: row.metrics[key]
                for key in SimulationListSerializer.LIST_METRIC_SCALARS
                if row.metrics and key in row.metrics
            }
            or None
            for row in rows_old
        ]
        old_seconds = time.perf_counter() - t0
        _, old_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert old_payload[0] is not None  # the fixture measured something real
        assert len(old_payload) == self.ROWS

        # --- new path: the viewset's own list queryset + serializer ---
        view = SimulationViewSet()
        view.action = "list"
        view.kwargs = {"project_pk": str(project.pk)}
        tracemalloc.start()
        t1 = time.perf_counter()
        # DRF's ``get_queryset`` carries no annotations (strict mode):
        # the call is safe — the view only needs ``action``/``kwargs`` set.
        queryset_new = view.get_queryset().order_by("id")  # type: ignore[no-untyped-call]
        new_payload = [
            SimulationListSerializer(row).data["metrics"] for row in queryset_new
        ]
        new_seconds = time.perf_counter() - t1
        _, new_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert len(new_payload) == self.ROWS

        # Same readings, same order, same shape.
        assert new_payload == old_payload

        # The evidence: the SQL-side path pays a fraction of the old path's
        # decode. The floor on the old peak is relative to the fixture's
        # JSON bytes — the old path must at least materialize every row's
        # decoded structures — so an allocator or Python-version shift
        # moves the floor with the fixture instead of failing the suite.
        blob_json_bytes = len(json.dumps(blob).encode())
        assert old_peak > blob_json_bytes * self.ROWS, (
            f"fixture too small to measure: old peak {old_peak / 1e6:.1f} MB, "
            f"JSON bytes {blob_json_bytes * self.ROWS / 1e6:.1f} MB"
        )
        assert new_peak < old_peak / 4, (
            "SQL-side path did not skip the big-N decode: "
            f"old {old_peak / 1e6:.1f} MB in {old_seconds * 1000:.0f} ms, "
            f"new {new_peak / 1e6:.1f} MB in {new_seconds * 1000:.0f} ms"
        )
