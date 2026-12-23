"""Tests for the known-Df progressive curve endpoint (#333)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User


def _user() -> User:
    return User.objects.create_user(
        email=f"kf-{uuid.uuid4()}@example.com", password="irrelevant"
    )


def _project(user: User) -> Any:
    from apps.projects.models import Project

    return Project.objects.create(name=f"p-{uuid.uuid4()}", owner=user)


def _client(user: User) -> APIClient:
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _url(project: Any) -> str:
    return reverse(
        "project-fraktal-known-figures-progressive",
        kwargs={"project_pk": str(project.id)},
    )


@pytest.fixture
def user(db: Any) -> User:
    return _user()


def test_requires_authentication(user: User) -> None:
    project = _project(user)
    resp = APIClient().get(_url(project))
    assert resp.status_code in (401, 403)


def test_returns_the_issue_convergence_table(user: User) -> None:
    project = _project(user)
    resp = _client(user).get(_url(project) + "?max_level=5")
    assert resp.status_code == 200, resp.data
    body = resp.data
    assert body["figure"] == "sierpinski_carpet"
    assert body["theoretical_df"] == pytest.approx(1.892789260714372, abs=1e-9)
    pts = body["points"]
    assert [p["level"] for p in pts] == [1, 2, 3, 4, 5]
    table = [1.7967, 1.6955, 1.7758, 1.7984, 1.8523]
    for p, want in zip(pts, table, strict=True):
        assert p["measured_df"] == pytest.approx(want, abs=0.01)
        # the theoretical Df sits beside the measured one and the difference
        # is shown as an error, never hidden
        assert p["theoretical_df"] == pytest.approx(1.892789260714372, abs=1e-9)
        assert p["error"] == pytest.approx(p["measured_df"] - p["theoretical_df"], abs=1e-12)
        assert p["r_squared"] > 0.0


def test_rejects_invalid_max_level(user: User) -> None:
    project = _project(user)
    c = _client(user)
    for bad in ("0", "8", "abc"):
        resp = c.get(_url(project) + f"?max_level={bad}")
        assert resp.status_code == 400, (bad, resp.data)


def test_triangle_figure_and_unknown_figure(user: User) -> None:
    project = _project(user)
    c = _client(user)
    tri = c.get(_url(project) + "?figure=sierpinski_triangle&max_level=6")
    assert tri.status_code == 200, tri.data
    assert tri.data["figure"] == "sierpinski_triangle"
    assert tri.data["theoretical_df"] == pytest.approx(1.584962500721156, abs=1e-9)
    assert [p["level"] for p in tri.data["points"]] == [1, 2, 3, 4, 5, 6]
    assert tri.data["points"][0]["measured_df"] == pytest.approx(1.5850, abs=0.01)
    # triangle is capped at 6 layers
    capped = c.get(_url(project) + "?figure=sierpinski_triangle&max_level=7")
    assert capped.status_code == 400
    unknown = c.get(_url(project) + "?figure=nope&max_level=3")
    assert unknown.status_code == 400


def test_unknown_or_foreign_project_404(user: User) -> None:
    other = _user()
    project = _project(other)
    resp = _client(user).get(_url(project))
    assert resp.status_code == 404
