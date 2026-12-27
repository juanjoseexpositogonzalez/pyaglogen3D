"""Tests for #456 — direct simulation FRAKTAL analysis (server-side projections).

Covers R1 (endpoint validation + 202), R2/R3 (render + one batch per
simulation with origin/sim_id), R4 (partial failure isolation) and R5
(caps: 50 sims, 2000 images).
"""

from __future__ import annotations

import io
import uuid
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.fractal_analysis.models import FraktalBatch, FraktalBatchImage
from apps.fractal_analysis.services.simulation_projections import (
    render_simulation_projections,
)
from apps.fractal_analysis.tasks_analyze_simulations import analyze_simulations_task
from apps.projects.models import Project
from apps.simulations.models import ParametricStudy, Simulation, SimulationStatus

# One view per simulation: az 0 only, el -90 only -> 1 direction.
ONE_VIEW = {"az_step": 360.0, "el_step": 360.0, "img_size": 64}


def _make_user() -> User:
    return User.objects.create_user(
        email=f"as-{uuid.uuid4()}@example.com", password="irrelevant"
    )


def _authed(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _geometry_bytes(n: int = 6) -> bytes:
    """Tiny cluster (n particles, radius 1.0) in the engine NPZ layout."""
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
def study(project: Project) -> ParametricStudy:
    return ParametricStudy.objects.create(
        project=project,
        name="S456",
        base_algorithm="dla",
        base_parameters={"n_particles": 6},
        parameter_grid={"n_particles": [6]},
    )


@pytest.fixture
def sims(project: Project, study: ParametricStudy) -> list[Simulation]:
    out = []
    for i in range(2):
        sim = Simulation.objects.create(
            project=project,
            algorithm="dla",
            parameters={"n_particles": 6, "primary_particle_diameter_nm": 25.0},
            seed=i,
            status=SimulationStatus.COMPLETED,
            is_batch=True,
            geometry=_geometry_bytes(),
        )
        study.simulations.add(sim)
        out.append(sim)
    return out


def _url(project: Project, study: ParametricStudy) -> str:
    return reverse(
        "project-fraktal-analyze-simulations",
        kwargs={"project_pk": str(project.id), "study_pk": str(study.id)},
    )


# ---------------------------------------------------------------------------
# R1 — endpoint validation
# ---------------------------------------------------------------------------


def test_requires_authentication(
    project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    resp = APIClient().post(
        _url(project, study),
        {"simulation_ids": [str(sims[0].id)], "mode": "grid", "config": ONE_VIEW},
        format="json",
    )
    assert resp.status_code in (401, 403)


def test_rejects_empty_simulation_ids(
    user: User, project: Project, study: ParametricStudy
) -> None:
    resp = _authed(user).post(
        _url(project, study), {"simulation_ids": [], "mode": "grid"}, format="json"
    )
    assert resp.status_code == 400
    assert "non-empty" in resp.data["detail"]


def test_rejects_foreign_simulation(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    other_study = ParametricStudy.objects.create(
        project=project,
        name="Other",
        base_algorithm="dla",
        base_parameters={},
        parameter_grid={},
    )
    resp = _authed(user).post(
        _url(project, other_study),
        {"simulation_ids": [str(sims[0].id)], "mode": "grid", "config": ONE_VIEW},
        format="json",
    )
    assert resp.status_code == 400
    assert "do not belong" in resp.data["detail"]


def test_rejects_non_completed_simulation(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    Simulation.objects.filter(id=sims[1].id).update(status=SimulationStatus.RUNNING)
    resp = _authed(user).post(
        _url(project, study),
        {"simulation_ids": [str(sims[1].id)], "mode": "grid", "config": ONE_VIEW},
        format="json",
    )
    assert resp.status_code == 400
    assert "not completed" in resp.data["detail"]


def test_rejects_invalid_mode(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {"simulation_ids": [str(sims[0].id)], "mode": "spherical"},
        format="json",
    )
    assert resp.status_code == 400
    assert "Invalid mode" in resp.data["detail"]


def test_rejects_invalid_config(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "fibonacci",
            "config": {"n": 0},
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "n must be" in resp.data["detail"]


def test_rejects_tiny_grid_step(user: User, project: Project, study: ParametricStudy, sims: list[Simulation]) -> None:
    """A sub-degree step cannot hang the worker before the cap (JD-A-002)."""
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "grid",
            "config": {"az_step": 0.0001, "el_step": 30},
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "az_step" in resp.data["detail"]


def test_rejects_more_than_50_simulations(
    user: User, project: Project, study: ParametricStudy
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {"simulation_ids": [str(uuid.uuid4()) for _ in range(51)], "mode": "grid"},
        format="json",
    )
    assert resp.status_code == 400
    assert "Maximum 50" in resp.data["detail"]


def test_rejects_over_2000_total_images(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    # grid az_step=10 (36) x el_step=10 (19) = 684 views/sim; 3 sims > 2000.
    sim3 = Simulation.objects.create(
        project=project,
        algorithm="dla",
        parameters={"n_particles": 6},
        seed=3,
        status=SimulationStatus.COMPLETED,
        geometry=_geometry_bytes(),
    )
    study.simulations.add(sim3)
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(s.id) for s in [*sims, sim3]],
            "mode": "grid",
            "config": {"az_step": 10, "el_step": 10},
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "Too many projections" in resp.data["detail"]


def test_enqueues_task_and_returns_202(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    client = _authed(user)
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations.analyze_simulations_task.delay"
    ) as delay:
        delay.return_value.id = "job-456"
        resp = client.post(
            _url(project, study),
            {
                "simulation_ids": [str(sims[0].id), str(sims[1].id)],
                "mode": "fibonacci",
                "config": {"n": 4, "img_size": 64},
                "algorithm": "voxel_2018",
            },
            format="json",
        )
    assert resp.status_code == 202
    assert resp.data == {
        "job_id": "job-456",
        "status": "queued",
        "total_sims": 2,
        "total_images": 8,
    }
    delay.assert_called_once_with(
        study_id=str(study.id),
        simulation_ids=[str(sims[0].id), str(sims[1].id)],
        mode="fibonacci",
        config={"img_size": 64, "n": 4},
        algorithm="voxel_2018",
        project_id=str(project.id),
        user_id=str(user.id),
    )


def test_deduplicates_simulation_ids(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations.analyze_simulations_task.delay"
    ) as delay:
        delay.return_value.id = "job-dup"
        resp = _authed(user).post(
            _url(project, study),
            {
                "simulation_ids": [str(sims[0].id), str(sims[0].id)],
                "mode": "grid",
                "config": ONE_VIEW,
            },
            format="json",
        )
    assert resp.status_code == 202
    assert resp.data["total_sims"] == 1
    assert delay.call_args.kwargs["simulation_ids"] == [str(sims[0].id)]


def test_default_grid_config_is_filled_in(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations.analyze_simulations_task.delay"
    ) as delay:
        delay.return_value.id = "job-default"
        resp = _authed(user).post(
            _url(project, study),
            {"simulation_ids": [str(sims[0].id)], "mode": "grid"},
            format="json",
        )
    assert resp.status_code == 202
    # 12 azimuths x 7 elevations = 84 views.
    assert resp.data["total_images"] == 84
    assert delay.call_args.kwargs["config"] == {
        "img_size": 512,
        "az_step": 30.0,
        "el_step": 30.0,
    }



def test_grid_by_points_is_counted_with_deduplicated_poles(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    """#497: grid by number of points follows R1 (n_az*(n_el-2)+2)."""
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations.analyze_simulations_task.delay"
    ) as delay:
        delay.return_value.id = "job-points"
        resp = _authed(user).post(
            _url(project, study),
            {
                "simulation_ids": [str(sims[0].id)],
                "mode": "grid",
                "config": {"n_az": 10, "n_el": 5},
            },
            format="json",
        )
    assert resp.status_code == 202
    assert resp.data["total_images"] == 32  # 10 * (5 - 2) + 2
    assert delay.call_args.kwargs["config"] == {
        "img_size": 512,
        "n_az": 10,
        "n_el": 5,
    }


@pytest.mark.parametrize(
    ("config", "missing"),
    [({"n_az": 5}, "n_el"), ({"n_el": 5}, "n_az")],
)
def test_grid_points_partial_pair_rejected(
    user: User,
    project: Project,
    study: ParametricStudy,
    sims: list[Simulation],
    config: dict[str, int],
    missing: str,
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "grid",
            "config": config,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert missing in resp.data["detail"]


@pytest.mark.parametrize(
    ("config", "field"),
    [({"n_az": 0, "n_el": 5}, "n_az"), ({"n_az": 5, "n_el": 1}, "n_el")],
)
def test_grid_points_below_minimum_rejected(
    user: User,
    project: Project,
    study: ParametricStudy,
    sims: list[Simulation],
    config: dict[str, int],
    field: str,
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "grid",
            "config": config,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert field in resp.data["detail"]


def test_grid_rejects_mixed_points_and_steps(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "grid",
            "config": {
                "n_az": 5,
                "n_el": 3,
                "az_step": 30,
                "el_step": 30,
            },
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "either" in resp.data["detail"]


# ---------------------------------------------------------------------------
# R2 / R3 / R4 — task behaviour
# ---------------------------------------------------------------------------


def test_render_scales_match_the_shared_rule(sims: list[Simulation]) -> None:
    """The render's per-image scales come from the single shared function."""
    from apps.simulations.services.params import get_scale_factor_nm
    from apps.simulations.services.projections import (
        compute_per_direction_scales as shared_scales,
    )

    sim = sims[0]
    proj = render_simulation_projections(sim, "grid", ONE_VIEW)
    raw = sim.geometry
    assert isinstance(raw, bytes)
    arr = np.load(io.BytesIO(raw))
    shared = shared_scales(
        list(proj.directions),
        np.asarray(arr[:, :3], dtype=float),
        np.asarray(arr[:, 3], dtype=float),
        64,
        get_scale_factor_nm(sim.parameters),
    )
    assert proj.per_image_scales == pytest.approx(shared)
    assert proj.per_image_scales[0] > 0.0


def test_view_count_matches_compute_directions() -> None:
    from apps.fractal_analysis.views_analyze_simulations import _view_count
    from apps.simulations.services.projection import _compute_directions

    for mode, config in (
        ("grid", {"n_az": 10, "n_el": 5}),
        ("grid", {"n_az": 4, "n_el": 7}),
        ("grid", {"n_az": 1, "n_el": 2}),
        ("grid", {"az_step": 30.0, "el_step": 30.0}),
        ("grid", {"az_step": 70.0, "el_step": 45.0}),
        ("grid", {"az_step": 360.0, "el_step": 360.0}),
        # Adversarial float steps (JD2-B-001 / JD2-A-001): float accumulation
        # in _compute_directions adds rings the ceil/floor mirror undercounts.
        ("grid", {"az_step": 360.0 / 13.0, "el_step": 1.25}),
        ("grid", {"az_step": 4.0, "el_step": 8.181818181818182}),
        ("grid", {"az_step": 8.181818181818182, "el_step": 90.0 / 76.0}),
        ("fibonacci", {"n": 7}),
    ):
        assert _view_count(mode, config) == len(_compute_directions(mode, config))


def test_render_simulation_projections_requires_geometry(
    sims: list[Simulation],
) -> None:
    sim = sims[0]
    Simulation.objects.filter(id=sim.id).update(geometry=None)
    sim.refresh_from_db()
    with pytest.raises(ValueError):
        render_simulation_projections(sim, "grid", ONE_VIEW)


def test_task_reports_progress_reaching_one(user: User, project: Project, study: ParametricStudy, sims: list[Simulation]) -> None:
    """R4 / contract stage: progress reaches 1.0 with stage 'analyzing'."""
    seen: list[dict[str, Any]] = []

    def _record(**kwargs: Any) -> None:
        seen.append(kwargs.get("meta", {}))

    orig_update = analyze_simulations_task.update_state  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]
    analyze_simulations_task.update_state = _record  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]
    analyze_simulations_task.push_request(  # pyright: ignore[reportFunctionMemberAccess]
        id="job-progress"
    )
    try:
        analyze_simulations_task.run(  # pyright: ignore[reportFunctionMemberAccess]
            study_id=str(study.id),
            simulation_ids=[str(sims[0].id), str(sims[1].id)],
            mode="grid",
            config=ONE_VIEW,
            algorithm="granulated_2012",
            project_id=str(project.id),
            user_id=str(user.id),
        )
    finally:
        analyze_simulations_task.pop_request()  # pyright: ignore[reportFunctionMemberAccess]
        analyze_simulations_task.update_state = orig_update  # pyright: ignore[reportFunctionMemberAccess, reportAttributeAccessIssue]

    assert seen, "no progress states emitted"
    assert {m["stage"] for m in seen} == {"analyzing"}
    assert [m["progress"] for m in seen] == [0.0, 0.5, 1.0]
    assert [m["current"] for m in seen] == [0, 1, 2]


def test_status_view_forwards_simulation_outcome(user: User, project: Project) -> None:
    """The polling endpoint forwards batches/failed_sims (JD-A-004)."""
    from apps.fractal_analysis import views as fa_views

    fake_result = type(
        "R",
        (),
        {
            "state": "SUCCESS",
            "result": {
                "batches": [{"sim_id": "s1", "batch_id": "b1", "n_images": 4}],
                "failed_sims": [{"sim_id": "s2", "error": "boom"}],
                "total_sims": 2,
                "successful_sims": 1,
            },
        },
    )()
    with patch.object(fa_views, "AsyncResult", return_value=fake_result):
        resp = _authed(user).get("/api/v1/fraktal-status/job-456/")
    assert resp.status_code == 200
    assert resp.data["status"] == "done"
    assert resp.data["batches"] == [{"sim_id": "s1", "batch_id": "b1", "n_images": 4}]
    assert resp.data["failed_sims"] == [{"sim_id": "s2", "error": "boom"}]
    assert resp.data["total_sims"] == 2 and resp.data["successful_sims"] == 1


def test_broker_outage_over_inline_limit_returns_503(user: User, project: Project, study: ParametricStudy, sims: list[Simulation]) -> None:
    """Above the zip-path inline limit the broker outage is a retryable 503."""
    from kombu.exceptions import OperationalError

    client = _authed(user)
    with patch(
        "apps.fractal_analysis.tasks_analyze_simulations."
        "analyze_simulations_task.delay",
        side_effect=OperationalError("broker down"),
    ):
        resp = client.post(
            _url(project, study),
            {
                "simulation_ids": [str(sims[0].id)],
                # fibonacci n=50 -> 50 images, above the 30-image inline limit
                "mode": "fibonacci",
                "config": {"n": 50},
            },
            format="json",
        )
    assert resp.status_code == 503
    assert "queue unavailable" in resp.data["detail"].lower()
    assert FraktalBatch.objects.filter(project=project).count() == 0


def test_task_creates_one_batch_per_simulation(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    result = analyze_simulations_task.run(  # pyright: ignore[reportFunctionMemberAccess]
        study_id=str(study.id),
        simulation_ids=[str(sims[0].id), str(sims[1].id)],
        mode="grid",
        config=ONE_VIEW,
        algorithm="granulated_2012",
        project_id=str(project.id),
        user_id=str(user.id),
    )
    assert result["successful_sims"] == 2
    assert result["failed_sims"] == []
    assert [b["sim_id"] for b in result["batches"]] == [
        str(sims[0].id),
        str(sims[1].id),
    ]
    for sim, entry in zip(sims, result["batches"], strict=True):
        batch = FraktalBatch.objects.get(id=entry["batch_id"])
        assert batch.project_id == project.id
        assert batch.origin == "simulation"
        assert str(batch.sim_id) == str(sim.id)
        assert batch.n_images == 1
        assert batch.calibration_source == "manual"  # R-DELTA-E3
        assert batch.autocalibrate_source in (None, "manual")
        img = FraktalBatchImage.objects.get(batch=batch)
        assert img.pixels_per_100nm is not None and img.pixels_per_100nm > 0.0
        assert img.azimuth == 0.0 and img.elevation == -90.0
        assert img.dpo_used == pytest.approx(25.0)  # sim dpo, not the 50 default
        assert img.analysis_input_variant == "scientific"


def test_task_isolates_a_failing_simulation(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    Simulation.objects.filter(id=sims[1].id).update(geometry=b"not-an-npz")
    result = analyze_simulations_task.run(  # pyright: ignore[reportFunctionMemberAccess]
        study_id=str(study.id),
        simulation_ids=[str(sims[0].id), str(sims[1].id)],
        mode="grid",
        config=ONE_VIEW,
        algorithm="granulated_2012",
        project_id=str(project.id),
        user_id=str(user.id),
    )
    assert result["successful_sims"] == 1
    assert [f["sim_id"] for f in result["failed_sims"]] == [str(sims[1].id)]
    assert FraktalBatch.objects.filter(project=project).count() == 1


def test_grid_points_directions_match_the_engine_generator() -> None:
    """#497: the points form produces exactly the R1 engine grid."""
    import aglogen_core

    from apps.simulations.services.projection import _compute_directions

    for n_az, n_el in ((10, 5), (6, 3), (4, 7), (1, 2)):
        expected = [
            (float(a), float(e))
            for a, e in aglogen_core.generate_direction_grid(n_az, n_el)
        ]
        got = _compute_directions("grid", {"n_az": n_az, "n_el": n_el})
        assert got == expected, (n_az, n_el)


@pytest.mark.parametrize(
    ("config", "field"),
    [({"n_az": 361, "n_el": 5}, "n_az"), ({"n_az": 10, "n_el": 182}, "n_el")],
)
def test_grid_points_rejects_above_the_name_collision_caps(
    user: User,
    project: Project,
    study: ParametricStudy,
    sims: list[Simulation],
    config: dict[str, int],
    field: str,
) -> None:
    """#497 JD: finer grids than 1° collide on integer-degree filenames."""
    resp = _authed(user).post(
        _url(project, study),
        {
            "simulation_ids": [str(sims[0].id)],
            "mode": "grid",
            "config": config,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert field in resp.data["detail"]


def test_grid_points_rejects_fractional_and_string_values(
    user: User, project: Project, study: ParametricStudy, sims: list[Simulation]
) -> None:
    for bad in ({"n_az": 10.6, "n_el": 5}, {"n_az": "10", "n_el": 5}, {"n_az": 10, "n_el": 1.5}):
        resp = _authed(user).post(
            _url(project, study),
            {
                "simulation_ids": [str(sims[0].id)],
                "mode": "grid",
                "config": bad,
            },
            format="json",
        )
        assert resp.status_code == 400, bad
        assert "integers" in resp.data["detail"], resp.data


def test_grid_points_cap_values_via_parse_config() -> None:
    from apps.simulations.services.projection import parse_points_grid

    ok, err = parse_points_grid({"n_az": 360, "n_el": 181})
    assert err is None and ok == (360, 181)
    _, err = parse_points_grid({"n_az": 361, "n_el": 5})
    assert err is not None and "n_az" in err
    _, err = parse_points_grid({"n_az": 10, "n_el": 182})
    assert err is not None and "n_el" in err


def test_legacy_extra_point_keys_do_not_switch_the_sweep() -> None:
    """JD497-A-002/B-002: n_az/n_el in a legacy config are ignored."""
    from apps.simulations.services.projection import _compute_directions

    legacy = _compute_directions(
        "legacy",
        {"az_step": 30.0, "el_step": 30.0, "n_az": 10, "n_el": 5},
    )
    plain = _compute_directions("legacy", {"az_step": 30.0, "el_step": 30.0})
    assert legacy == plain
    assert len(legacy) == 84
