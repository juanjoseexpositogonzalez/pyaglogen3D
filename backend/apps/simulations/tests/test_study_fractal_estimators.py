"""#510 — `ParametricStudy.fractal_estimators` accepted / rejected (S1).

The computation at simulate time is covered further down once it exists.
"""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy
from apps.simulations.serializers import ParametricStudySerializer

# ── Serializer (S1) ────────────────────────────────────────────────────


def _payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "Estimators",
        "base_algorithm": "tunable_cc",
        "base_parameters": {"n_particles": 100, "target_df": 1.8, "target_kf": 1.3},
        "parameter_grid": {"n_particles": [100]},
        "seeds_per_combination": 1,
    }
    data.update(overrides)
    return data


def _validated(data: dict[str, Any]) -> dict[str, Any]:
    serializer = ParametricStudySerializer(data=data)
    serializer.is_valid(raise_exception=True)
    validated: dict[str, Any] = serializer.validated_data
    return validated


def test_accepts_every_estimator() -> None:
    names = ["ph0", "ahlfors", "sandbox", "correlation", "lacunarity"]
    assert _validated(_payload(fractal_estimators=names))["fractal_estimators"] == names


def test_accepts_an_empty_list() -> None:
    assert _validated(_payload(fractal_estimators=[]))["fractal_estimators"] == []


@pytest.mark.parametrize(
    ("value", "named"),
    [
        (["ph0", "minkowski"], "minkowski"),
        (["sandbox", "sandbox"], "sandbox"),
        ("ph0", "list"),
    ],
    ids=["unknown-name", "duplicate", "not-a-list"],
)
def test_rejects_and_names_the_offending_value(value: Any, named: str) -> None:
    with pytest.raises(ValidationError) as exc:
        _validated(_payload(fractal_estimators=value))
    message = str(exc.value.detail["fractal_estimators"])
    assert named in message


@pytest.mark.django_db
def test_absent_field_creates_a_study_without_estimators() -> None:
    user = User.objects.create_user(email="fe-absent@example.com", password="x")
    project = Project.objects.create(name="FE", owner=user)
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        f"/api/v1/projects/{project.id}/studies/", _payload(), format="json"
    )

    assert response.status_code == 201, response.data
    assert response.data["fractal_estimators"] == []
    assert ParametricStudy.objects.get(id=response.data["id"]).fractal_estimators == []


@pytest.mark.django_db
def test_an_unknown_name_is_a_400_through_the_api() -> None:
    user = User.objects.create_user(email="fe-400@example.com", password="x")
    project = Project.objects.create(name="FE", owner=user)
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        f"/api/v1/projects/{project.id}/studies/",
        _payload(fractal_estimators=["minkowski"]),
        format="json",
    )

    assert response.status_code == 400
    assert "minkowski" in str(response.data["fractal_estimators"])
    assert not ParametricStudy.objects.exists()
