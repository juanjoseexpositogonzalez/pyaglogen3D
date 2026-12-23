"""#486 — on-demand PH₀ + Ahlfors estimators for one simulation.

Contract (issue #486, D1–D7): a synchronous endpoint over the stored
geometry — Phase 0 measured both estimators at ≤0.01 s, so there is no job
to poll. It computes each estimator independently, exposes the four
parameters that govern the refusals (D6), and reports a refusal as a
refusal: the engine's own message, never a hole and never a zero (D4).

The refusals are not edge cases here. Phase 0 measured that with the
defaults — the ones §7 was validated with — PH₀ needs ≳200 primaries and
Ahlfors ≳300, so on a 100–150 particle run, which is the everyday size in
this project, the honest answer is "no measurement, and here is why".
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import numpy as np
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.projects.models import Project
from apps.simulations.models import Simulation, SimulationStatus


def _make_user() -> User:
    return User.objects.create_user(
        email=f"est-{uuid.uuid4()}@example.com", password="irrelevant"
    )


def _authed(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _geometry_bytes(coords: np.ndarray) -> bytes:
    """The engine NPZ layout: x, y, z, radius per row."""
    radii = np.ones((coords.shape[0], 1), dtype=np.float64)
    buf = io.BytesIO()
    np.save(buf, np.concatenate([coords, radii], axis=1))
    return buf.getvalue()


def _cube(n: int, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.random((n, 3)) * 10.0


@pytest.fixture
def user(db: Any) -> User:
    return _make_user()


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name=f"proj-{uuid.uuid4()}", owner=user)


def _simulation(project: Project, coords: np.ndarray) -> Simulation:
    return Simulation.objects.create(
        project=project,
        algorithm="dla",
        parameters={"n_particles": int(coords.shape[0])},
        seed=1,
        status=SimulationStatus.COMPLETED,
        is_batch=True,
        geometry=_geometry_bytes(coords),
    )


def _url(project: Project, sim: Simulation) -> str:
    return reverse(
        "project-simulations-fractal-estimators",
        kwargs={"project_pk": str(project.id), "pk": str(sim.id)},
    )


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


def test_requires_authentication(project: Project) -> None:
    sim = _simulation(project, _cube(600))
    resp = APIClient().post(_url(project, sim), {}, format="json")
    assert resp.status_code in (401, 403)


def test_foreign_project_is_refused(user: User, project: Project) -> None:
    """The viewset already answers 403 here; this pins that, not a new rule."""
    sim = _simulation(project, _cube(600))
    resp = _authed(_make_user()).post(_url(project, sim), {}, format="json")
    assert resp.status_code in (403, 404)


def test_simulation_without_geometry_returns_400(
    user: User, project: Project
) -> None:
    sim = _simulation(project, _cube(600))
    sim.geometry = None
    sim.save(update_fields=["geometry"])
    resp = _authed(user).post(_url(project, sim), {}, format="json")
    assert resp.status_code == 400
    assert "geometry" in resp.data["detail"].lower()


def test_not_completed_simulation_returns_400(user: User, project: Project) -> None:
    sim = _simulation(project, _cube(600))
    sim.status = SimulationStatus.FAILED
    sim.save(update_fields=["status"])
    resp = _authed(user).post(_url(project, sim), {}, format="json")
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# D1/D3 — the measurement
# ---------------------------------------------------------------------------


def test_measures_both_estimators_on_a_large_enough_cloud(
    user: User, project: Project
) -> None:
    # 3000 points in the same box: dense enough that the 10th-neighbour
    # radius sits well inside r_max/2, which is what Ahlfors needs to find a
    # scale range with the §7 defaults.
    sim = _simulation(project, _cube(3000))
    resp = _authed(user).post(_url(project, sim), {}, format="json")

    assert resp.status_code == 200
    ph0 = resp.data["ph0"]
    ahlfors = resp.data["ahlfors"]

    assert ph0["measured"] is True
    assert ph0["dimension"] > 0
    assert "dimension_stderr" in ph0 and "r2" in ph0
    assert isinstance(ph0["warnings"], list)

    assert ahlfors["measured"] is True
    # regularity_ratio is the number that decides whether to trust PH₀, so it
    # travels with the rest rather than being computed in the client.
    assert ahlfors["regularity_ratio"] > 0
    for key in ("Q", "slope_mean", "slope_std", "c", "C"):
        assert key in ahlfors


def test_reports_the_parameters_it_used(user: User, project: Project) -> None:
    sim = _simulation(project, _cube(600))
    resp = _authed(user).post(_url(project, sim), {}, format="json")

    assert resp.data["parameters"] == {
        "m_min": 30,
        "max_fraction": 0.2,
        "min_count": 10,
        "r_max_factor": 0.5,
    }
    # The UI shows the §7 warning only when something was moved (D7).
    assert resp.data["defaults"] is True


# ---------------------------------------------------------------------------
# D4 — honest refusals
# ---------------------------------------------------------------------------


def test_a_small_cloud_is_a_refusal_with_the_engine_reason_not_a_hole(
    user: User, project: Project
) -> None:
    """Phase 0: with the defaults PH₀ needs ≳200 primaries. 120 is a refusal."""
    sim = _simulation(project, _cube(120))
    resp = _authed(user).post(_url(project, sim), {}, format="json")

    assert resp.status_code == 200, "a refusal is an answer, not a server error"
    ph0 = resp.data["ph0"]
    assert ph0["measured"] is False
    assert ph0["dimension"] is None, "never a zero, never a fabricated value"
    assert ph0["error"], "the engine's own sentence must reach the reader"
    assert "m values" in ph0["error"]


def test_one_estimator_refusing_does_not_silence_the_other(
    user: User, project: Project
) -> None:
    # A flat sheet: PH₀ still measures it, Ahlfors finds no scale range.
    rng = np.random.default_rng(11)
    coords = rng.random((600, 3)) * 10.0
    coords[:, 2] = 0.0
    sim = _simulation(project, coords)

    resp = _authed(user).post(_url(project, sim), {}, format="json")
    assert resp.status_code == 200
    assert resp.data["ph0"]["measured"] is True
    assert "measured" in resp.data["ahlfors"]


# ---------------------------------------------------------------------------
# D6/D7 — the exposed parameters
# ---------------------------------------------------------------------------


def test_lowering_m_min_lets_a_small_cloud_measure(
    user: User, project: Project
) -> None:
    """The whole point of exposing the parameters (owner's decision, option 2)."""
    sim = _simulation(project, _cube(120))

    refused = _authed(user).post(_url(project, sim), {}, format="json")
    assert refused.data["ph0"]["measured"] is False

    measured = _authed(user).post(
        _url(project, sim), {"m_min": 10}, format="json"
    )
    assert measured.data["ph0"]["measured"] is True
    assert measured.data["parameters"]["m_min"] == 10
    # D7: the caller moved off the §7 defaults and the answer says so.
    assert measured.data["defaults"] is False


def test_refuses_parameters_outside_their_bounds(
    user: User, project: Project
) -> None:
    sim = _simulation(project, _cube(600))
    for body in (
        {"m_min": 0},
        {"m_min": 10_000},
        {"max_fraction": 0},
        {"max_fraction": 1.5},
        {"min_count": 0},
        {"r_max_factor": 0},
        {"m_min": "thirty"},
    ):
        resp = _authed(user).post(_url(project, sim), body, format="json")
        assert resp.status_code == 400, f"{body} should be refused"
