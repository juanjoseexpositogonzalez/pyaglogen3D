"""#460 — primary size distribution in nm: conversion + worker audit (S3).

Contract (owner, issue #460):
- S1: polydisperse creation offers ONLY real size distributions in nm.
- S3: the result reports what was INTRODUCED (the nm distribution) and
  what the simulation GENERATED (realized values).
- D1: the engine is dimensionless; nm↔engine conversion lives at the
  worker boundary, relative to the distribution's center (μ→1.0).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from apps.simulations.services.params import (
    primary_size_center_nm,
    primary_size_nm_to_engine,
)

if TYPE_CHECKING:
    from apps.simulations.serializers import SimulationSerializer


class TestPrimarySizeCenterNm:
    """center_nm is the single conversion reference (D1)."""

    def test_normal_center_is_mean(self) -> None:
        assert (
            primary_size_center_nm({"mode": "normal", "mean": 20.0, "std": 5.0}) == 20.0
        )

    def test_uniform_center_is_midpoint(self) -> None:
        assert (
            primary_size_center_nm({"mode": "uniform", "min": 15.0, "max": 25.0})
            == 20.0
        )

    def test_fixed_center_is_value(self) -> None:
        assert primary_size_center_nm({"mode": "fixed", "value": 25.0}) == 25.0

    def test_none_or_legacy_is_none(self) -> None:
        assert primary_size_center_nm(None) is None
        assert primary_size_center_nm({}) is None


class TestPrimarySizeNmToEngine:
    """nm → engine units, relative to the center (μ→1.0, σ→σ/μ)."""

    def test_fixed_maps_to_one(self) -> None:
        assert primary_size_nm_to_engine({"mode": "fixed", "value": 25.0}) == {
            "mode": "fixed",
            "value": 1.0,
        }

    def test_normal_relative(self) -> None:
        # N(20nm, 5nm): engine mean 1.0, std 5/20 = 0.25
        assert primary_size_nm_to_engine(
            {"mode": "normal", "mean": 20.0, "std": 5.0}
        ) == {
            "mode": "normal",
            "mean": 1.0,
            "std": 0.25,
        }

    def test_uniform_relative(self) -> None:
        # U[15, 25]nm: engine [15/20, 25/20] = [0.75, 1.25]
        assert primary_size_nm_to_engine(
            {"mode": "uniform", "min": 15.0, "max": 25.0}
        ) == {
            "mode": "uniform",
            "min": 0.75,
            "max": 1.25,
        }

    def test_none_is_none(self) -> None:
        assert primary_size_nm_to_engine(None) is None

    def test_invalid_mode_refused(self) -> None:
        with pytest.raises(ValueError, match="mode"):
            primary_size_nm_to_engine({"mode": "exponential", "mean": 20.0})

    def test_non_positive_center_refused(self) -> None:
        # A center of 0 (e.g. mean=0) cannot serve as conversion reference.
        with pytest.raises(ValueError, match="positive"):
            primary_size_nm_to_engine({"mode": "normal", "mean": 0.0, "std": 5.0})

    def test_normal_nan_std_refused(self) -> None:
        # NaN passes a raw `std < 0` check (NaN compares False to everything);
        # the boundary must refuse it, not the engine at worker time (#460
        # pre-review finding 2).
        with pytest.raises(ValueError):
            primary_size_nm_to_engine(
                {"mode": "normal", "mean": 30.0, "std": float("nan")}
            )

    def test_normal_bool_std_refused(self) -> None:
        # isinstance(True, int) is True: a raw check admits `true` from JSON
        # as std=1.0. Same refusal class as NaN.
        with pytest.raises(ValueError):
            primary_size_nm_to_engine({"mode": "normal", "mean": 30.0, "std": True})

    def test_normal_sigma_beyond_one_third_refused(self) -> None:
        # The engine truncates Normal samples to [mu-3*sigma, mu+3*sigma];
        # 3*sigma >= mu reaches zero and non-positive radii become possible.
        # The boundary must refuse it BEFORE the worker runs (#460 T4
        # exploration finding — engine validate hardened in the same task).
        with pytest.raises(ValueError):
            primary_size_nm_to_engine(
                {"mode": "normal", "mean": 30.0, "std": 10.0}
            )

    def test_normal_sigma_just_inside_one_third_accepted(self) -> None:
        spec = primary_size_nm_to_engine(
            {"mode": "normal", "mean": 30.0, "std": 9.9}
        )
        assert spec is not None
        assert spec["std"] == pytest.approx(9.9 / 30.0)

    def test_binding_refuses_support_crossing_zero(self) -> None:
        # End-to-end through the wheel: parse_primary_size calls the
        # engine's validate(), so 3*std >= mean is refused at the binding
        # boundary as a ValueError (the #292 class: never a Rust panic).
        # Pins the chain the backend boundary mirrors in Python above.
        import aglogen_core

        with pytest.raises(ValueError, match="3\\*std"):
            aglogen_core.run_dla(
                n_particles=50,
                seed=42,
                primary_size={"mode": "normal", "mean": 1.0, "std": 0.4},
            )

    def test_normal_zero_std_is_monodisperse_edge(self) -> None:
        # sigma=0 is the degenerate (monodisperse) edge of Normal — valid.
        spec = primary_size_nm_to_engine({"mode": "normal", "mean": 30.0, "std": 0})
        assert spec is not None
        assert spec["std"] == 0.0

    def test_empty_uniform_range_refused(self) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            primary_size_nm_to_engine({"mode": "uniform", "min": 25.0, "max": 15.0})


class TestWorkerDistributionAudit:
    """S3 end-to-end: the worker passes the engine spec and writes the audit.

    Runs the REAL worker path with a small DLA simulation (fast algorithm)
    and the REAL engine wheel — the audit is measured, not mocked.
    """

    @pytest.mark.django_db
    def test_dla_with_primary_size_nm_reports_audit(self) -> None:
        from apps.accounts.models import User
        from apps.projects.models import Project
        from apps.simulations.models import Simulation, SimulationStatus
        from apps.simulations.tasks import run_simulation_task

        user = User.objects.create_user(
            email=f"ps-{id(self)}@test.com",
            password="x",  # noqa: S106
        )
        project = Project.objects.create(name=f"p-{id(self)}", owner=user)
        sim = Simulation.objects.create(
            project=project,
            algorithm="dla",
            seed=42,
            parameters={
                "n_particles": 60,
                "lattice_size": 80,
                "primary_size": {"mode": "normal", "mean": 20.0, "std": 5.0},
            },
        )
        result = run_simulation_task(str(sim.id))
        assert result["status"] == "completed", result

        sim.refresh_from_db()
        assert sim.status == SimulationStatus.COMPLETED
        assert sim.metrics is not None
        audit = sim.metrics.get("distribution_audit")
        assert audit is not None, (
            "S3: the audit must be present when primary_size is set"
        )

        ps = audit["primary_size"]
        # input: EXACTLY what was introduced (nm), verbatim
        assert ps["input_nm"] == {"mode": "normal", "mean": 20.0, "std": 5.0}
        assert ps["center_nm"] == 20.0
        # realized: per-primary diameters in nm — vary (real polydispersity, S4)
        # and stay within the truncated-normal band [μ-3σ, μ+3σ]
        realized = ps["realized_nm"]
        assert realized is not None
        assert realized["min"] < realized["max"], "per-primary variation expected"
        assert realized["min"] >= 20.0 - 3.0 * 5.0 - 1e-6
        assert realized["max"] <= 20.0 + 3.0 * 5.0 + 1e-6
        assert abs(realized["mean"] - 20.0) < 2.0

    @pytest.mark.django_db
    def test_legacy_run_without_primary_size_has_no_audit(self) -> None:
        from apps.accounts.models import User
        from apps.projects.models import Project
        from apps.simulations.models import Simulation
        from apps.simulations.tasks import run_simulation_task

        user = User.objects.create_user(
            email=f"pl-{id(self)}@test.com",
            password="x",  # noqa: S106
        )
        project = Project.objects.create(name=f"p2-{id(self)}", owner=user)
        sim = Simulation.objects.create(
            project=project,
            algorithm="dla",
            seed=42,
            parameters={"n_particles": 60, "lattice_size": 80},
        )
        result = run_simulation_task(str(sim.id))
        assert result["status"] == "completed", result

        sim.refresh_from_db()
        # Legacy path: no audit key (nothing was introduced by distribution).
        assert sim.metrics is not None
        assert "distribution_audit" not in sim.metrics


def _jd_models() -> tuple[Any, Any, Any, Any, Any]:
    """The file's convention: DB-touching tests import inside the test."""
    from apps.accounts.models import User
    from apps.projects.models import Project
    from apps.simulations.models import Simulation
    from apps.simulations.serializers import SimulationSerializer
    from apps.simulations.tasks import run_simulation_task

    return User, Project, Simulation, SimulationSerializer, run_simulation_task


class TestJdRoundOneBackend:
    """JD460 round 1: boundary shape, algorithm scope, audit truthfulness."""

    # A-005 / B-004: a non-dict primary_size is a readable 400, not a
    # silent legacy run.
    @pytest.mark.parametrize("bad", ["25", 42, [], True, {}])
    def test_non_dict_primary_size_refused_at_boundary(self, bad: Any) -> None:
        with pytest.raises(ValueError):
            primary_size_nm_to_engine(bad)

    @pytest.mark.django_db
    def test_non_dict_primary_size_rejected_by_serializer(self) -> None:
        User, Project, _, SimulationSerializer, _ = _jd_models()
        user = User.objects.create_user(email="jd1a@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        s = SimulationSerializer(
            data={
                "project": str(project.id),
                "algorithm": "dla",
                "parameters": {"n_particles": 50, "primary_size": "25"},
            }
        )
        assert not s.is_valid()
        assert "primary_size" in str(s.errors["parameters"])

    # A-002 / B-002: primary_size on an algorithm that does not sample
    # per-primary sizes is a readable 400 — fracval's size mechanism is
    # its lognormal geometric_std, and an audit describing a distribution
    # the engine never saw would violate PS.1/PS.3.
    @pytest.mark.django_db
    def test_primary_size_on_fracval_rejected_by_serializer(self) -> None:
        User, Project, _, SimulationSerializer, _ = _jd_models()
        user = User.objects.create_user(email="jd1b@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        s = SimulationSerializer(
            data={
                "project": str(project.id),
                "algorithm": "fracval",
                "parameters": {
                    "n_particles": 50,
                    "primary_size": {"mode": "fixed", "value": 25.0},
                },
            }
        )
        assert not s.is_valid()
        assert "primary_size" in str(s.errors["parameters"])
        assert "fracval" in str(s.errors["parameters"])

    @pytest.mark.django_db
    def test_fracval_run_with_primary_size_has_no_audit(self) -> None:
        # Defense in depth: even if a row carries the key, the worker
        # must not write an audit for an algorithm that never received
        # the distribution.
        User, Project, Simulation, _, run_simulation_task = _jd_models()
        user = User.objects.create_user(email="jd1c@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        sim = Simulation.objects.create(
            project=project,
            algorithm="fracval",
            seed=42,
            parameters={
                "n_particles": 50,
                "geometric_mean": 1.0,
                "geometric_std": 1.2,
                "primary_size": {"mode": "normal", "mean": 30.0, "std": 5.0},
            },
        )
        run_simulation_task(str(sim.id))
        sim.refresh_from_db()
        assert sim.status == "completed", sim.error_message
        assert "distribution_audit" not in (sim.metrics or {})

    # A-007 / B-005: S3's introduced-vs-generated pairing for kf — the
    # audit must carry the realized target_kf, not only the input spec.
    @pytest.mark.django_db
    def test_tunable_cc_audit_reports_realized_kf(self) -> None:
        User, Project, Simulation, _, run_simulation_task = _jd_models()
        user = User.objects.create_user(email="jd1d@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        sim = Simulation.objects.create(
            project=project,
            algorithm="tunable_cc",
            seed=42,
            parameters={
                "n_particles": 60,
                "target_df": 1.8,
                "target_kf": 1.3,
                "target_kf_distribution": {"mode": "uniform", "min": 1.2, "max": 1.5},
                "primary_size": {"mode": "normal", "mean": 30.0, "std": 5.0},
            },
        )
        run_simulation_task(str(sim.id))
        sim.refresh_from_db()
        assert sim.status == "completed", sim.error_message
        audit = (sim.metrics or {}).get("distribution_audit", {})
        kf = audit.get("target_kf")
        assert kf is not None, "audit must report the sampled kf parameter"
        assert 1.2 <= kf["realized"] <= 1.5
        assert kf["input"]["mode"] == "uniform"

    # JD4602-A-004: a PATCH carrying the key without `algorithm` reads the
    # instance's algorithm instead of answering a nonsense 400.
    @pytest.mark.django_db
    def test_patch_without_algorithm_uses_instance_algorithm(self) -> None:
        User, Project, Simulation, SimulationSerializer, _ = _jd_models()
        user = User.objects.create_user(email="jd2a@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        sim = Simulation.objects.create(
            project=project,
            algorithm="dla",
            seed=42,
            parameters={"n_particles": 50},
        )
        s = SimulationSerializer(
            instance=sim,
            data={"parameters": {"primary_size": {"mode": "fixed", "value": 25.0}}},
            partial=True,
        )
        # The instance's algorithm accepts the key — valid.
        assert s.is_valid(), s.errors

        sim_fracval = Simulation.objects.create(
            project=project,
            algorithm="fracval",
            seed=42,
            parameters={"n_particles": 50},
        )
        s2 = SimulationSerializer(
            instance=sim_fracval,
            data={"parameters": {"primary_size": {"mode": "fixed", "value": 25.0}}},
            partial=True,
        )
        assert not s2.is_valid()
        msg = str(s2.errors["parameters"])
        assert "geometric_std" in msg

    # JD4602-A-006: the 400 names the refused algorithm's own mechanism.
    @pytest.mark.django_db
    def test_box_rfa_refusal_names_no_per_primary_sizes(self) -> None:
        User, Project, _, SimulationSerializer, _ = _jd_models()
        user = User.objects.create_user(email="jd2b@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        s = SimulationSerializer(
            data={
                "project": str(project.id),
                "algorithm": "box_rfa",
                "parameters": {
                    "primary_size": {"mode": "fixed", "value": 25.0},
                },
            }
        )
        assert not s.is_valid()
        msg = str(s.errors["parameters"])
        assert "carries no per-primary size distribution" in msg
        assert "geometric_std" not in msg

    # A-008: single 'primary_size:' prefix in the 400 body.
    @pytest.mark.django_db
    def test_serializer_error_has_single_prefix(self) -> None:
        User, Project, _, SimulationSerializer, _ = _jd_models()
        user = User.objects.create_user(email="jd1e@test.com", password="x")
        project = Project.objects.create(name="P", owner=user)
        s = SimulationSerializer(
            data={
                "project": str(project.id),
                "algorithm": "dla",
                "parameters": {
                    "n_particles": 50,
                    "primary_size": {"mode": "normal", "mean": 30.0, "std": 10.0},
                },
            }
        )
        assert not s.is_valid()
        msg = str(s.errors["parameters"])
        assert "primary_size:" in msg
        assert "primary_size: primary_size:" not in msg


class TestSerializerPrimarySizeValidation:
    """S1 boundary: an invalid primary_size in parameters is a 400 with a
    readable message, not a worker failure at run time."""

    def _make(self, parameters: dict[str, Any]) -> SimulationSerializer:
        from apps.simulations.serializers import SimulationSerializer

        return SimulationSerializer(
            data={
                "project": "00000000-0000-0000-0000-000000000001",
                "algorithm": "dla",
                "parameters": parameters,
            }
        )

    def test_invalid_mode_rejected(self) -> None:
        s = self._make(
            {"n_particles": 60, "primary_size": {"mode": "exponential", "mean": 20.0}}
        )
        assert not s.is_valid()
        assert "primary_size" in str(s.errors["parameters"])

    def test_non_positive_center_rejected(self) -> None:
        s = self._make(
            {
                "n_particles": 60,
                "primary_size": {"mode": "normal", "mean": 0.0, "std": 5.0},
            }
        )
        assert not s.is_valid()

    def test_valid_normal_accepted(self) -> None:
        s = self._make(
            {
                "n_particles": 60,
                "primary_size": {"mode": "normal", "mean": 20.0, "std": 5.0},
            }
        )
        assert s.is_valid()
        # The primary_size validation must NOT be the reason it fails.
