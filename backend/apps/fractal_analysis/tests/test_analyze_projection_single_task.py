"""Tests for #472 T2 — single-simulation task behaviour (S2/S3/S7).

Covers: the FraktalBatch the task creates (origin="simulation", sim_id,
polydisperse dpo from #460), the per-view progress callback, the
progress states reaching 1.0, and the synchronous fallback contract.
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import numpy as np
import pytest

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch
from apps.fractal_analysis.services.simulation_projections import (
    render_simulation_projections,
)
from apps.fractal_analysis.tasks_analyze_simulations import (
    analyze_projection_single_task,
)
from apps.projects.models import Project
from apps.simulations.models import Simulation, SimulationStatus

# One view: az 0 only, el -90 only -> 1 direction (same trick as #456).
ONE_VIEW = {"az_step": 360.0, "el_step": 360.0, "img_size": 64}
# Two views: az 0/180, el -90 only.
TWO_VIEWS = {"az_step": 180.0, "el_step": 360.0, "img_size": 64}


def _make_user() -> User:
    return User.objects.create_user(
        email=f"apst-{uuid.uuid4()}@example.com", password="irrelevant"
    )


def _geometry_bytes(n: int = 6) -> bytes:
    coords = np.zeros((n, 3), dtype=np.float64)
    for i in range(n):
        coords[i] = [float(i % 3) * 2.0, float(i // 3) * 2.0, 0.5 * (i % 2)]
    radii = np.ones((n, 1), dtype=np.float64)
    buf = io.BytesIO()
    np.save(buf, np.concatenate([coords, radii], axis=1))
    return buf.getvalue()


@pytest.fixture
def user(db: Any) -> User:
    return _make_user()


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(name=f"proj-{uuid.uuid4()}", owner=user)


@pytest.fixture
def sim(project: Project) -> Simulation:
    """A loose polydisperse simulation (#460 params), no study."""
    return Simulation.objects.create(
        project=project,
        algorithm="dla",
        parameters={
            "n_particles": 6,
            "primary_size_algorithm": "lognormal",
            "primary_particle_diameter_nm": 42.0,
        },
        seed=1,
        status=SimulationStatus.COMPLETED,
        is_batch=True,
        geometry=_geometry_bytes(),
    )


# ---------------------------------------------------------------------------
# S3 — per-view progress callback (service, additive)
# ---------------------------------------------------------------------------


def test_render_emits_per_view_progress(sim: Simulation) -> None:
    """The render loop reports (done, total) after each view."""
    seen: list[tuple[int, int]] = []
    render_simulation_projections(
        sim, "grid", TWO_VIEWS, progress_callback=lambda d, t: seen.append((d, t))
    )
    assert seen == [(1, 2), (2, 2)]


def test_render_progress_callback_is_optional(sim: Simulation) -> None:
    """Without the callback the render behaves exactly as before (S3 additive)."""
    result = render_simulation_projections(sim, "grid", TWO_VIEWS)
    assert len(result.filenames) == 2


def test_task_progress_reaches_one(user: User, project: Project, sim: Simulation) -> None:
    """The single-sim task reports PROGRESS with the #456 shape, ending at 1.0."""
    seen: list[dict[str, Any]] = []

    def _record(**kwargs: Any) -> None:
        meta = kwargs.get("meta", {})
        seen.append(meta)
        # JD472-A-002: progress=1.0 claims SUCCESS — the batch must already
        # exist when that state is emitted. The render loop finishes before
        # the analysis phase, so emitting 1.0 at render completion would
        # show 100% in the UI while the FRAKTAL engine still runs.
        if meta.get("progress") == 1.0:
            assert FraktalBatch.objects.filter(sim_id=sim.id).exists(), (
                "progress=1.0 emitted before the batch was created"
            )

    orig_update = analyze_projection_single_task.update_state  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]
    analyze_projection_single_task.update_state = _record  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]
    analyze_projection_single_task.push_request(  # pyright: ignore[reportFunctionMemberAccess]
        id="job-472-progress"
    )
    try:
        result = analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            sim_id=str(sim.id),
            mode="grid",
            config=TWO_VIEWS,
            algorithm="granulated_2012",
            project_id=str(project.id),
            user_id=str(user.id),
        )
    finally:
        analyze_projection_single_task.pop_request()  # pyright: ignore[reportFunctionMemberAccess]
        analyze_projection_single_task.update_state = orig_update  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]

    assert result["successful_sims"] == 1
    assert seen, "no progress states emitted"
    assert all(m.get("stage") == "analyzing" for m in seen)
    # exactly one 1.0 state, and only at the end (after the batch exists)
    assert [m["progress"] for m in seen] == [0.5, 1.0]
    assert seen[-1]["total"] == 2


# ---------------------------------------------------------------------------
# S2/S7 — the FraktalBatch the task creates
# ---------------------------------------------------------------------------


def test_task_creates_batch_with_simulation_origin(
    user: User, project: Project, sim: Simulation
) -> None:
    result = analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
        sim_id=str(sim.id),
        mode="grid",
        config=ONE_VIEW,
        algorithm="granulated_2012",
        project_id=str(project.id),
        user_id=str(user.id),
    )
    batch = FraktalBatch.objects.get(id=result["batches"][0]["batch_id"])
    assert batch.origin == "simulation"
    assert batch.sim_id == sim.id
    assert batch.project == project
    assert batch.n_images == 1


def test_task_carries_polydisperse_dpo(
    user: User, project: Project, sim: Simulation
) -> None:
    """S7: the batch dpo is the #460 distribution center (42 nm here)."""
    result = analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
        sim_id=str(sim.id),
        mode="grid",
        config=ONE_VIEW,
        algorithm="granulated_2012",
        project_id=str(project.id),
        user_id=str(user.id),
    )
    batch = FraktalBatch.objects.get(id=result["batches"][0]["batch_id"])
    # origin=simulation -> autocalibrate OFF (#456 E3.1), the manual hint
    # (the distribution center) is what the batch records.
    assert batch.calibration_source == "manual"
    assert batch.dpo_used == pytest.approx(42.0)


# ---------------------------------------------------------------------------
# S4 defence in depth — the task re-checks the guards
# ---------------------------------------------------------------------------


def test_task_refuses_not_completed_simulation(
    user: User, project: Project, sim: Simulation
) -> None:
    sim.status = SimulationStatus.FAILED
    sim.save(update_fields=["status"])
    with pytest.raises(ValueError, match="not completed"):
        analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            sim_id=str(sim.id),
            mode="grid",
            config=ONE_VIEW,
            algorithm="granulated_2012",
            project_id=str(project.id),
            user_id=str(user.id),
        )


def test_task_refuses_simulation_of_another_project(
    user: User, project: Project, sim: Simulation
) -> None:
    other = Project.objects.create(name="other", owner=user)
    with pytest.raises(ValueError, match="not completed or has no geometry"):
        analyze_projection_single_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            sim_id=str(sim.id),
            mode="grid",
            config=ONE_VIEW,
            algorithm="granulated_2012",
            project_id=str(other.id),
            user_id=str(user.id),
        )
