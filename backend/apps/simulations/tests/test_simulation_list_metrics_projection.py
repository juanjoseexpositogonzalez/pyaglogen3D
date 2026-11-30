"""LIST endpoint ships scalar metrics only (#397).

The list serializer used to serialize the whole ``metrics`` JSONField, whose
``rg_evolution``, ``coordination.per_particle`` and ``merge_trace`` members
grow with O(N). A page of 20 completed big-N runs could reach hundreds of MB
of JSON, and the frontend's synchronous ``res.json()`` blocked the main
thread for the whole parse — the back-navigation tab freeze (#397).

These tests pin the contract the fix installs:

- the LIST payload's ``metrics`` carries only the scalar readings the project
  page renders (``fractal_dimension``, ``radius_of_gyration``) and none of
  the O(N) structures;
- the DETAIL payload keeps returning the full ``metrics`` untouched, because
  the scaling plot, the box-counting card and the tables all read it there.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation

# The O(N) members that must never ride the LIST payload (#397). The frozen
# set is what a completed run writes today; a new O(N) member added to the
# metrics blob is a new contract decision, not an automatic list field.
LIST_FORBIDDEN_METRIC_KEYS = (
    "rg_evolution",
    "rg_evolution_n",
    "merge_trace",
    "coordination",
)

# The scalars the documented list schema publishes (docs/API_SCHEMAS.md,
# "List Simulations": Df, kf and Rg). The list keeps exactly these — the
# assertion below is an allowlist, so a key that grows here or in the
# serializer must be a deliberate contract change, not drift.
LIST_SCALAR_METRIC_KEYS = ("fractal_dimension", "prefactor", "radius_of_gyration")


def _make_user() -> User:
    return User.objects.create_user(
        email=f"t397-{uuid.uuid4()}@example.com",
        password="irrelevant",
    )


def _make_project(user: User) -> Project:
    return Project.objects.create(
        name=f"p397-{uuid.uuid4().hex[:8]}",
        owner=user,
    )


def _completed_metrics() -> dict[str, Any]:
    """One completed run's metrics blob, with every O(N) member populated.

    The values are small — a single point, a single particle, a single merge
    — because the contract under test is *which keys* ride the payload, not
    how big they are. Size is the symptom; membership is the rule.
    """
    return {
        "fractal_dimension": 1.83,
        "fractal_dimension_std": 0.02,
        "prefactor": 1.42,
        "radius_of_gyration": 45.6,
        "porosity": 0.91,
        "coordination": {
            "mean": 2.2,
            "std": 1.1,
            "per_particle": [
                {
                    "particle_id": 0,
                    "n_contacts": 2,
                    "contact_neighbors": [1, 2],
                }
            ],
            "distribution": {1: 0, 2: 1},
            "threshold_strategy": "overlap",
            "tolerance": 0.1,
        },
        "rg_evolution": [1.0, 1.4],
        "rg_evolution_n": [1, 2],
        "merge_trace": [
            {
                "step": 0,
                "n1": 1,
                "n2": 1,
                "required_distance": 12.0,
                "actual_distance": 12.1,
                "rg_after": 1.4,
                "rg_target": 1.4,
                "method": "tunable",
            }
        ],
        "anisotropy": 1.5,
        "asphericity": 3.2,
        "acylindricity": 1.1,
        "principal_moments": [1.0, 2.0, 3.0],
        "principal_axes": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    }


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


def _list_url(project_id: uuid.UUID) -> str:
    return reverse("project-simulations-list", kwargs={"project_pk": project_id})


def _detail_url(project_id: uuid.UUID, sim_id: uuid.UUID) -> str:
    return reverse(
        "project-simulations-detail",
        kwargs={"project_pk": project_id, "pk": sim_id},
    )


@pytest.mark.django_db
class TestSimulationListMetricsProjection:
    def test_list_metrics_carries_only_scalar_subset(self) -> None:
        """The LIST payload's metrics keep exactly the scalars the documented
        list schema publishes and none of the O(N) structures that froze the
        tab (#397). The key set is asserted by equality, not membership, so a
        new key riding the list must be a deliberate contract change."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "completed", _completed_metrics())

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] is not None
        assert set(row["metrics"]) == set(LIST_SCALAR_METRIC_KEYS)
        assert row["metrics"]["fractal_dimension"] == pytest.approx(1.83)
        assert row["metrics"]["prefactor"] == pytest.approx(1.42)
        assert row["metrics"]["radius_of_gyration"] == pytest.approx(45.6)
        for key in LIST_FORBIDDEN_METRIC_KEYS:
            assert key not in row["metrics"], (
                f"LIST metrics must not carry O(N) member '{key}' (#397)"
            )

    def test_list_metrics_is_none_when_unmeasured(self) -> None:
        """A running row has no metrics on the wire; the project page relies
        on that falsiness to skip the Df/Rg summary."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "running", None)

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] is None

    def test_list_metrics_keeps_explicit_json_null_readings(self) -> None:
        """A JSON-null reading is a present key with a null value, not an
        absent one. The engine's import path writes exactly this shape
        (tasks.py: ``fractal_dimension: None`` alongside zeroed scalars),
        and #398 shipped it with the null riding the payload. The SQL-side
        extraction (#400) must keep that wire shape: key presence decides
        membership, never the value's nullness."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(
            project,
            "completed",
            {
                "fractal_dimension": None,
                "prefactor": 0.0,
                "radius_of_gyration": 0.0,
            },
        )

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] == {
            "fractal_dimension": None,
            "prefactor": 0.0,
            "radius_of_gyration": 0.0,
        }

    def test_list_metrics_null_only_reading_stays_a_reading(self) -> None:
        """A row whose only scalar is an explicit null is still a reading:
        the dict {fractal_dimension: null} is truthy, so the page's metrics
        guard does not treat it as unmeasured. Same rule the in-Python
        projection of #398 already enforced."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "completed", {"fractal_dimension": None})

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] == {"fractal_dimension": None}

    def test_list_metrics_is_none_for_non_mapping_blob(self) -> None:
        """A non-mapping stored value (a JSON list written by an external
        tool — the exact case ``_as_mapping`` exists for) reads as null, not
        as an error or a truthy leak."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "completed", [1, 2, 3])  # type: ignore[arg-type]

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] is None

    def test_list_metrics_is_none_for_empty_blob(self) -> None:
        """An empty dict is not a reading: it must read as null so the page's
        ``sim.metrics`` guard stays honest instead of rendering undefined."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "completed", {})

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] is None

    def test_list_metrics_is_none_when_blob_holds_no_scalars(self) -> None:
        """A blob holding none of the list scalars reads as null: an empty
        projection is truthy and would pass the page's guard only to render
        undefined numbers."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(project, "completed", {"anisotropy": 1.5})

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"] is None

    def test_detail_metrics_still_full(self) -> None:
        """retrieve keeps returning the whole metrics blob — the scaling
        plot, box-counting and tables read the O(N) members there."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        sim = _make_simulation(project, "completed", _completed_metrics())

        response = client.get(_detail_url(project.id, sim.id))

        assert response.status_code == 200
        metrics = response.json()["metrics"]
        assert metrics["rg_evolution"] == [1.0, 1.4]
        assert metrics["rg_evolution_n"] == [1, 2]
        assert metrics["merge_trace"][0]["step"] == 0
        assert metrics["coordination"]["per_particle"][0]["n_contacts"] == 2
        assert metrics["fractal_dimension"] == pytest.approx(1.83)

    def test_legacy_rows_with_scalar_only_metrics_keep_working(self) -> None:
        """Older rows (or hand-written metrics) may hold any subset; the
        projection keeps the scalars that are present and omits the rest,
        never assuming a full blob."""
        user = _make_user()
        client = APIClient()
        client.force_authenticate(user=user)
        project = _make_project(user)
        _make_simulation(
            project,
            "completed",
            {"fractal_dimension": 2.1, "radius_of_gyration": 30.0},
        )

        response = client.get(_list_url(project.id))

        assert response.status_code == 200
        row = response.json()["results"][0]
        assert row["metrics"]["fractal_dimension"] == pytest.approx(2.1)
        assert row["metrics"]["radius_of_gyration"] == pytest.approx(30.0)
        assert "prefactor" not in row["metrics"]
