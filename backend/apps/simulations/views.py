"""Simulation views."""

import csv
import io
import json
import logging
import time
import uuid
import zipfile
from typing import Any, Literal, cast

import numpy as np
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import IsProjectOwnerOrShared

from .expansion_preview import cast_numeric_params
from .models import ParametricStudy, Simulation, SimulationStatus
from .serializers import (
    BatchProjectionExportRequestSerializer,
    ParametricStudySerializer,
    SimulationDetailSerializer,
    SimulationListSerializer,
    SimulationSerializer,
)
from .services.mat_parser import MatParseError, parse_mat_geometry
from .services.params import (
    PARAM_KEY_DIAMETER,
    PARAM_KEY_SCALE_NM,
    get_primary_particle_diameter_nm,
    get_scale_factor_nm,
)
from .services.projection import (
    create_projection_filename,
    render_projection_png,
    render_projection_svg,
)
from .services.projections import build_projection_zip
from .sintering_shape import FLAT_KEYS
from .tasks import (
    compute_import_metrics_task,
    dispatch_simulation_task,
    run_simulation_task,
)
from .utils import CSVParseError, parse_csv_geometry

# Rejection message for .dat uploads — spec R7 scenario "`.dat` upload". The
# view returns this verbatim so the frontend can display it as-is. If you
# change one word here, update the corresponding scenario in
# openspec/changes/import-aggregate/specs/import-aggregate-contract.md (R7).
_DAT_REJECTION_MESSAGE = (
    "The .dat format from Box-Counter contains tessellated surface "
    "points, not per-particle coordinates. To import an aggregate, "
    "use CSV (.csv) or MATLAB (.mat) with per-particle "
    "(x, y, z, radius) data."
)


def _resolve_import_format(original_filename: str, explicit_format: str | None) -> str:
    """Determine the importer to dispatch to.

    Priority:

    1. An explicit ``format`` field from the payload (``"csv"``, ``"mat"``,
       or ``"dat"``) wins — the frontend sets this from its own file-type
       detection, and we trust it over a potentially-stripped filename.
    2. Otherwise, fall back to the filename extension.
    3. Default: ``"csv"`` (preserves pre-change behaviour for clients that
       don't send either hint).
    """
    if explicit_format:
        return explicit_format.lower().strip().lstrip(".")
    if original_filename:
        lower = original_filename.lower()
        if lower.endswith(".mat"):
            return "mat"
        if lower.endswith(".dat"):
            return "dat"
        if lower.endswith(".csv"):
            return "csv"
    return "csv"


logger = logging.getLogger(__name__)


# --- CSV export locale helpers (hoisted to apps.core.services.csv_locale) ----

from apps.core.services.csv_locale import (
    get_user_csv_locale as _get_user_csv_locale,
)
from apps.core.services.csv_locale import (
    write_localized_row as _write_localized_row,
)

# --- Shared projection rendering --------------------------------------------


def _render_projection_bytes(
    projection_result: Any,
    img_format: str = "png",
    img_size: int | None = None,
):
    """Render a single ``PyProjectionResult`` into PNG bytes or SVG string.

    Shared by legacy (``projection_batch``), new sync mode, and the Celery
    async task. Wrapping the matplotlib call here funnels every rendering
    path through the same ``plt.close(fig)`` cleanup done inside
    ``render_projection_png`` / ``render_projection_svg`` — avoiding the
    figure-leak design risk called out in design.md Component 5.

    ``projection_result`` is any object with ``.x``, ``.y``, ``.radii``,
    and ``.bounds`` attributes (both the PyO3 ``PyProjectionResult`` and
    test fakes qualify).

    Returns ``bytes`` for PNG, ``str`` for SVG (both accepted by
    ``zipfile.ZipFile.writestr``). Grid / Fibonacci modes always call with
    ``img_format="png"`` — only legacy preserves SVG backcompat.

    ``img_size`` (PNG only) forces an exact pixel dimension for the output.
    SVG is vector and ignores it. Legacy callers pass ``None`` to preserve
    the pre-change dpi=150 behavior byte-for-byte (R3).
    """
    bounds = (
        projection_result.bounds[0],
        projection_result.bounds[1],
        projection_result.bounds[2],
        projection_result.bounds[3],
    )
    if img_format == "svg":
        return render_projection_svg(
            projection_result.x,
            projection_result.y,
            projection_result.radii,
            bounds,
        )
    return render_projection_png(
        projection_result.x,
        projection_result.y,
        projection_result.radii,
        bounds,
        img_size=img_size,
    )


def _stamp_scale_metadata(
    parameters: dict,
    simulation: Simulation,
    coords: np.ndarray,
    radii: np.ndarray,
    img_size: int,
) -> None:
    """Mutate ``parameters`` in-place to add pixel-to-physical scale fields.

    Adds two keys consumed by downstream box-counting tools (e.g. FRAKTAL):

    - ``pixels_per_100nm`` (float | None): how many pixels correspond to
      100 nm in the rendered PNGs. ``None`` when the aggregate is empty
      or the engine→nm conversion is degenerate.
    - ``scale_factor_nm`` (float): the engine→nm multiplier used for Rg
      display across the app, as resolved by ``get_scale_factor_nm`` —
      ``scale_nm`` when the parameters carry it (an import already in nm),
      otherwise ``primary_particle_diameter_nm / 2``.

    Scale is constant per aggregate (NOT per direction) because we use
    the 3D bounding-box extent + particle-radius margin as the reference
    span. This over-estimates the span for direction-dependent 2D
    bounding boxes, so the reported ``pixels_per_100nm`` is a
    conservative lower bound on the true scale for any given view — safe
    for box-counting (box sizes mapped into nm will be slightly coarser
    than reality, never finer). The alternative (per-direction scale) is
    rejected by spec: the user wants ONE scale at the ZIP root.

    Must be called BEFORE Celery dispatch so the async path honors the
    stamped value without re-deriving it.
    """
    scale_factor_nm = get_scale_factor_nm(simulation.parameters)
    parameters["scale_factor_nm"] = float(scale_factor_nm)

    pixels_per_100nm: float | None
    if len(coords) > 0:
        # Axis-aligned 3D bounding box span + particle-radius margin on
        # each side. The renderer pads 2D extents by 2% per side, so
        # multiply by 1.04 to match the displayed canvas span.
        max_extent_engine = float(
            max(
                coords[:, 0].max() - coords[:, 0].min(),
                coords[:, 1].max() - coords[:, 1].min(),
                coords[:, 2].max() - coords[:, 2].min(),
            )
            + 2.0 * float(np.max(radii))
        )
        span_engine = max_extent_engine * 1.04
        span_nm = span_engine * scale_factor_nm
        pixels_per_100nm = 100.0 * float(img_size) / span_nm if span_nm > 0 else None
    else:
        pixels_per_100nm = None

    parameters["pixels_per_100nm"] = pixels_per_100nm


def _resolve_grid_request(
    data: Any, img_size: int
) -> tuple[list[tuple[float, float]], int, dict[str, Any]] | str:
    """Resolve the directions of a ``mode="grid"`` export request (#497).

    The grid comes either by point count (``n_az``/``n_el``: R1,
    ``n_az*(n_el-2)+2`` directions, poles deduplicated) or by angle step
    (``az_step``/``el_step``: the same sweep the batch export and the
    projection analyses use, poles not deduplicated). Mixing both forms is
    rejected.

    Returns ``(directions, n_requested, parameters)`` when the request is
    valid, or the 400 error message otherwise.
    """
    import aglogen_core

    from apps.simulations.services.projection import (
        _compute_directions,
        parse_points_grid,
    )

    has_points = "n_az" in data or "n_el" in data
    has_steps = "az_step" in data or "el_step" in data
    if has_points and has_steps:
        return (
            "mode=grid accepts either 'n_az'/'n_el' or "
            "'az_step'/'el_step', not both"
        )
    if has_steps:
        az_step_raw = data.get("az_step")
        el_step_raw = data.get("el_step")
        if az_step_raw is None or el_step_raw is None:
            return "mode=grid requires 'az_step' and 'el_step'"
        try:
            az_step = float(az_step_raw)
            el_step = float(el_step_raw)
        except (TypeError, ValueError):
            return "az_step and el_step must be numeric"
        if not (1.0 <= az_step <= 360.0) or not (1.0 <= el_step <= 360.0):
            return "az_step and el_step must be in [1, 360]"
        directions = _compute_directions(
            "grid", {"az_step": az_step, "el_step": el_step}
        )
        return (
            directions,
            len(directions),
            {"az_step": az_step, "el_step": el_step, "img_size": img_size},
        )

    n_az_raw = data.get("n_az")
    n_el_raw = data.get("n_el")
    if n_az_raw is None or n_el_raw is None:
        return "mode=grid requires 'n_az' and 'n_el'"
    pair, err = parse_points_grid({"n_az": n_az_raw, "n_el": n_el_raw})
    if err is not None or pair is None:
        return err or "Invalid grid config"
    n_az, n_el = pair
    return (
        aglogen_core.generate_direction_grid(n_az, n_el),
        n_az * (n_el - 2) + 2,
        {"n_az": n_az, "n_el": n_el, "img_size": img_size},
    )


class SimulationViewSet(viewsets.ModelViewSet):
    """ViewSet for Simulation CRUD operations."""

    queryset = Simulation.objects.select_related("project")
    permission_classes = [IsAuthenticated, IsProjectOwnerOrShared]

    def get_serializer_class(self):
        """Return appropriate serializer based on action.

        The list ships scalar metrics only (#397): the full ``metrics`` blob
        carries O(N) members (``rg_evolution``, ``coordination.per_particle``,
        ``merge_trace``) whose JSON for a page of 20 big-N runs reached
        hundreds of MB and froze the tab on the frontend's synchronous parse.
        Everything else — including ``retrieve``, where the scaling plot and
        the tables read the O(N) members — keeps the full-blob serializers.
        """
        if self.action == "list":
            return SimulationListSerializer
        if self.action == "retrieve":
            return SimulationDetailSerializer
        return SimulationSerializer

    def get_queryset(self):
        """Filter simulations by project if project_id in URL.

        Excludes batch simulations from the list view only.
        Detail views can still access batch simulations.

        The list also defers the ``geometry`` BinaryField (N×4 float64 —
        megabytes per big-N row): the list serializer never reads it, and
        loading 20 of them per page cost the worker the same memory the
        wire fix removed (#397). Deferred fields lazy-load on first access,
        so any code path that does touch ``geometry`` still works — it just
        pays its own query.

        The list also extracts its metrics scalars in the database (#400):
        one public ``F("metrics__<name>")`` annotation per member of
        ``SimulationListSerializer.LIST_METRIC_SCALARS`` (the jsonb ``->``
        operator on PostgreSQL, ``JSON_EXTRACT`` on SQLite — Django compiles
        the same public lookup on both), plus an ``Exists`` over
        ``metrics__has_key`` per scalar so the serializer can tell a
        JSON-null reading (key present, value null — what the engine's
        import path writes) from an absent one. The ``metrics`` column
        itself is deferred. Before this, the worker SELECTed and
        deserialized the whole O(N) blob per row only for the serializer to
        project it down to three scalars — the same hundreds-of-MB decode
        per page the wire fix removed, just moved server-side. The
        ``has_key`` semantics differ subtly per backend: on PostgreSQL
        ``?`` matches object keys, array elements, and string substrings,
        so a contrived non-mapping blob (e.g. a JSON array holding the
        literal scalar name) reads as present there, while SQLite's
        ``json_type`` guard matches objects only. No engine, admin, or
        AI-tool path writes such a blob — the projection tests pin the
        shapes real writers produce — and a mapping gate would need a
        vendor-specific ``typeof`` check this path does not justify.
        """
        queryset = super().get_queryset()
        project_id = self.kwargs.get("project_pk")
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        if self.action == "list":
            queryset = queryset.defer("geometry").defer("metrics").annotate(
                **{
                    f"list_{name}": F(f"metrics__{name}")
                    for name in SimulationListSerializer.LIST_METRIC_SCALARS
                },
                **{
                    f"list_{name}_present": Exists(
                        Simulation.objects.filter(
                            pk=OuterRef("pk"), **{"metrics__has_key": name}
                        )
                    )
                    for name in SimulationListSerializer.LIST_METRIC_SCALARS
                },
            )
        # Only exclude batch simulations from list view, not detail/other actions
        if self.action == "list":
            queryset = queryset.filter(is_batch=False)
        return queryset

    def _process_import_payload(
        self,
        csv_data: str,
        extra_parameters: dict,
        *,
        fmt: str = "csv",
        original_filename: str = "",
    ) -> tuple[np.ndarray, dict]:
        """Decode + parse + stamp helper for geometry imports.

        Centralizes the import pipeline so both the CSV and MATLAB ``.mat``
        branches of ``perform_create`` go through a single entry point. The
        ``fmt`` argument chooses the parser:

        - ``"csv"`` → :func:`parse_csv_geometry` over UTF-8 text.
        - ``"mat"`` → :func:`parse_mat_geometry` over raw bytes.

        ``.dat`` is NOT handled here — it's rejected earlier in
        :meth:`create` before base64 decoding runs (T10).

        Args:
            csv_data: Base64-encoded payload. For CSV it decodes to UTF-8
                text; for ``.mat`` it decodes to arbitrary binary bytes.
            extra_parameters: The serializer's ``validated_data["parameters"]``
                dict (may already contain user-supplied keys). A *copy* is
                returned with the import stamps injected.
            fmt: Source format. Must be ``"csv"`` or ``"mat"``; anything else
                is routed as CSV for backwards compatibility.
            original_filename: Filename from the request payload (optional).

        Returns:
            A tuple ``(geometry_array, stamped_parameters)`` where
            ``geometry_array`` is an ``(N, 4)`` float64 array and
            ``stamped_parameters`` contains the five keys required by the
            v2 import contract (R3): ``primary_particle_diameter_nm``,
            ``source``, ``original_filename``, ``original_format``,
            ``import_metadata``. The serializer stamps
            ``parameters_schema_version`` on top of these.
        """
        import base64

        from rest_framework import serializers as drf_serializers

        # Step 1: base64 → raw bytes. Base64 syntax is already validated by
        # the serializer (see ``validate_csv_data``); a failure here would be
        # a programmer error, but we still raise 400 instead of 500 to keep
        # the HTTP contract honest.
        try:
            raw_bytes = base64.b64decode(csv_data)
        except Exception as exc:
            raise drf_serializers.ValidationError(
                {"csv_data": f"Failed to decode payload: {exc}"}
            )

        # Step 2: dispatch on format. The parser owns all shape/content
        # validation. Each parser raises a format-specific error that we
        # translate to DRF 400 so bad content is a client error, not 500.
        import_metadata: dict[str, Any]
        if fmt == "mat":
            try:
                geometry_array, import_metadata = parse_mat_geometry(raw_bytes)
            except MatParseError as exc:
                raise drf_serializers.ValidationError({"csv_data": str(exc)})
            n_particles = int(geometry_array.shape[0])
            radii = geometry_array[:, 3]
            radius_min = float(radii.min())
            radius_max = float(radii.max())
            source_stamp = "mat_import"
        else:
            # CSV path — the parser now accepts raw bytes directly and owns
            # the UTF-8 decode + metadata strip + locale sniff. Any failure
            # is surfaced as a 400 via CSVParseError.
            try:
                (
                    geometry_array,
                    n_particles,
                    radius_min,
                    radius_max,
                    import_metadata,
                ) = parse_csv_geometry(raw_bytes)
            except CSVParseError as exc:
                raise drf_serializers.ValidationError({"csv_data": str(exc)})
            source_stamp = "csv_import"

        # Step 3: stamp v2 import-contract parameters (R3). The serializer's
        # create() adds ``parameters_schema_version="v2"`` on top of what we
        # write here. Diameter precedence (CSV only — .mat has no metadata
        # dict in MVP):
        #   1. metadata["primary_particle_diameter_nm"] explicit override
        #   2. metadata["unit"] == "dimensionless" → DEFAULT_DIAMETER_NM
        #   3. fallback: 2 * mean(radius) from the file's native unit
        params = dict(extra_parameters) if extra_parameters else {}
        meta_diameter = (
            import_metadata.get("primary_particle_diameter_nm")
            if isinstance(import_metadata, dict)
            else None
        )
        meta_unit = (
            import_metadata.get("unit") if isinstance(import_metadata, dict) else None
        )
        # The parser stores the author-written unit verbatim (``#unit=NM`` exists
        # in the wild) and defaults to ``"nm"`` when the header omits it, so a
        # CSV without metadata is nm geometry too. ONE normalised value decides
        # BOTH the diameter below and ``scale_nm`` further down: normalising in
        # one place and not the other is how ``#unit=Dimensionless`` would get a
        # mean-radius diameter and no ``scale_nm`` — the #197 bug again, for a
        # file that differs only in capitalisation.
        declared_unit = meta_unit.strip().lower() if isinstance(meta_unit, str) else None
        # JD-A-002: only a supported unit may pass. The parser stores the
        # author-written unit verbatim (``#unit=NM`` exists in the wild) and
        # defaults to ``"nm"`` when the header omits it, so the accepted
        # vocabulary after normalisation is exactly these two values.
        # Anything else — ``um``, ``mm``, ``angstrom`` … — used to fall
        # through the ``dimensionless`` check into the nm path, silently
        # importing a geometry that is orders of magnitude off scale with
        # ``scale_nm=1.0``. Reject it before anything is created.
        if declared_unit is not None and declared_unit not in ("nm", "dimensionless"):
            raise drf_serializers.ValidationError(
                {
                    "csv_data": (
                        f"Unsupported unit '{declared_unit}': "
                        "unit must be nm or dimensionless"
                    )
                }
            )
        if (
            isinstance(meta_diameter, (int, float))
            and not isinstance(meta_diameter, bool)
            and meta_diameter > 0
        ):
            params[PARAM_KEY_DIAMETER] = float(meta_diameter)
        elif declared_unit == "dimensionless":
            # Import a normalized-radius geometry: use the historical default
            # diameter so downstream nm-scaling stays sensible.
            from .services.params import DEFAULT_DIAMETER_NM

            params[PARAM_KEY_DIAMETER] = DEFAULT_DIAMETER_NM
        else:
            mean_radius = float(np.mean(geometry_array[:, 3]))
            params[PARAM_KEY_DIAMETER] = 2.0 * mean_radius

        # #197 (S2): an import whose geometry is already in nm must not be
        # rescaled by its own mean radius. Both shims read ``scale_nm`` first
        # (same priority, same acceptance rule), so the import pins the
        # engine→nm factor at 1.0. The physical diameter above is untouched:
        # the parameters panel keeps telling the real diameter (2 × mean
        # radius), and a dimensionless import keeps the default-diameter path
        # by carrying no ``scale_nm`` at all (S3).
        if fmt == "mat":
            # ``.mat`` has no metadata dict: mat_parser.py documents that all
            # distances share the radius column's physical unit, so the array
            # is never dimensionless — it is already in the file's unit.
            params[PARAM_KEY_SCALE_NM] = 1.0
        elif declared_unit == "dimensionless":
            # Caller-supplied parameters cannot override the import's declared
            # unit: normalized geometry uses the default diameter-derived scale.
            params.pop(PARAM_KEY_SCALE_NM, None)
        else:
            params[PARAM_KEY_SCALE_NM] = 1.0
        params["source"] = source_stamp
        params["original_filename"] = original_filename or ""
        params["original_format"] = fmt if fmt in ("csv", "mat") else "csv"
        params["import_metadata"] = import_metadata
        # Geometry stats preserved for backwards-compat with UI code reading them.
        params["n_particles"] = n_particles
        params["radius_min"] = radius_min
        params["radius_max"] = radius_max

        return geometry_array, params

    def create(self, request: Request, *args, **kwargs) -> Response:
        """Create a simulation, with format-aware pre-dispatch for imports.

        For ``algorithm="imported"`` uploads we inspect the filename (and the
        optional ``format`` field) BEFORE the serializer runs so that:

        - ``.dat`` uploads are rejected immediately with the spec R7 message,
          skipping both base64 decode and UTF-8 check (T10).
        - ``.mat`` uploads reach the MATLAB parser without tripping the
          serializer's CSV-specific UTF-8 validation (the binary payload would
          fail to decode as UTF-8).

        Everything else — CSV imports, regular algorithms — falls through to
        DRF's default :meth:`create` unchanged.
        """
        if request.data.get("algorithm") == "imported":
            # Accept ``original_filename`` and ``format`` at either the top
            # level (legacy scripted clients, ``curl``, tests) or inside the
            # ``parameters`` dict (current frontend — see
            # frontend/src/components/forms/ImportAggregateDialog.tsx).
            # Top-level wins when both are set so external callers that
            # opt-in to the cleaner shape aren't overridden by stray
            # values the UI might leave in ``parameters``.
            params_payload = request.data.get("parameters") or {}
            if not isinstance(params_payload, dict):
                params_payload = {}
            original_filename = request.data.get(
                "original_filename"
            ) or params_payload.get("original_filename", "")
            explicit_format = request.data.get("format") or params_payload.get("format")
            fmt = _resolve_import_format(original_filename, explicit_format)

            if fmt == "dat":
                # T10: spec R7 explicit rejection. Happens BEFORE any parsing
                # (no base64 decode, no UTF-8 check). The message is a
                # verbatim copy of the spec scenario — do not paraphrase.
                return Response(
                    {"detail": _DAT_REJECTION_MESSAGE},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Stash the resolved format so perform_create can route to the
            # right parser without re-sniffing.
            self._import_fmt = fmt

        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        """Create simulation and enqueue task."""
        from django.conf import settings

        project_id = self.kwargs.get("project_pk")
        algorithm = serializer.validated_data.get("algorithm")
        csv_data = self.request.data.get("csv_data")

        # Handle imported algorithm differently
        if algorithm == "imported" and csv_data:
            extra_params = serializer.validated_data.get("parameters", {})
            # Mirror the fallback in create() — accept original_filename from
            # either top level or parameters.* for backwards compat with
            # external clients while supporting the current frontend shape.
            original_filename = self.request.data.get("original_filename") or (
                extra_params.get("original_filename", "")
                if isinstance(extra_params, dict)
                else ""
            )
            fmt = getattr(self, "_import_fmt", "csv")
            geometry_array, params = self._process_import_payload(
                csv_data,
                extra_params,
                fmt=fmt,
                original_filename=original_filename,
            )

            # Serializer.save() merges our stamped params into validated_data
            # BEFORE the model is persisted, and its create() adds the v2
            # schema_version stamp. The import-contract keys therefore land on
            # Simulation.parameters in the initial INSERT, not via a follow-up
            # update — required by R3.
            simulation = serializer.save(project_id=project_id, parameters=params)

            # Store geometry as NumPy binary
            buffer = io.BytesIO()
            np.save(buffer, geometry_array)
            simulation.geometry = buffer.getvalue()
            simulation.save(update_fields=["geometry"])

            # Queue metrics computation task
            try:
                result = compute_import_metrics_task.delay(str(simulation.id))
                simulation.task_id = result.id
                simulation.save(update_fields=["task_id"])
            except Exception as exc:
                if settings.DEBUG:
                    # Run synchronously in development if Celery unavailable
                    compute_import_metrics_task(str(simulation.id))
                else:
                    logger.error(
                        f"Failed to queue import metrics {simulation.id}: {exc}"
                    )
                    simulation.status = SimulationStatus.FAILED
                    simulation.error_message = (
                        "Task broker unavailable. Please try again later."
                    )
                    simulation.completed_at = timezone.now()
                    simulation.save(
                        update_fields=["status", "error_message", "completed_at"]
                    )

            return

        # Regular simulation flow
        simulation = serializer.save(project_id=project_id)

        # Try Celery, fall back to sync execution in development
        try:
            result = dispatch_simulation_task(
                run_simulation_task, simulation.id, simulation.algorithm
            )
            # Store task ID for cancellation
            simulation.task_id = result.id
            simulation.save(update_fields=["task_id"])
        except Exception as exc:
            if settings.DEBUG:
                # Run synchronously in development if Celery unavailable
                run_simulation_task(str(simulation.id))
            else:
                logger.error(f"Failed to queue simulation {simulation.id}: {exc}")
                simulation.status = SimulationStatus.FAILED
                simulation.error_message = (
                    "Task broker unavailable. Please try again later."
                )
                simulation.completed_at = timezone.now()
                simulation.save(
                    update_fields=["status", "error_message", "completed_at"]
                )

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        """Delete a simulation."""
        simulation = self.get_object()

        # If running, cancel the task first
        if simulation.status in [SimulationStatus.QUEUED, SimulationStatus.RUNNING]:
            self._cancel_task(simulation)

        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk=None, **kwargs) -> Response:
        """Cancel a running or queued simulation."""
        simulation = self.get_object()

        if simulation.status not in [SimulationStatus.QUEUED, SimulationStatus.RUNNING]:
            return Response(
                {
                    "error": f"Cannot cancel simulation with status '{simulation.status}'"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        self._cancel_task(simulation)

        # Update simulation status
        simulation.status = SimulationStatus.CANCELLED
        simulation.completed_at = timezone.now()
        simulation.error_message = "Cancelled by user"
        simulation.save(update_fields=["status", "completed_at", "error_message"])

        logger.info(f"Simulation {simulation.id} cancelled by user")

        return Response({"status": "cancelled", "simulation_id": str(simulation.id)})

    def _cancel_task(self, simulation: Simulation) -> None:
        """Revoke the Celery task if it exists."""
        if simulation.task_id:
            try:
                from celery.result import AsyncResult

                result = AsyncResult(simulation.task_id)
                result.revoke(terminate=True)
                logger.info(f"Revoked Celery task {simulation.task_id}")
            except Exception as e:
                logger.warning(f"Failed to revoke task {simulation.task_id}: {e}")

    @action(detail=False, methods=["delete"], url_path="delete-all")
    def delete_all(self, request: Request, **kwargs) -> Response:
        """Delete all simulations in the project (excluding batch simulations)."""
        project_id = self.kwargs.get("project_pk")
        if not project_id:
            return Response(
                {"error": "Project ID required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Get all non-batch simulations for this project
        simulations = Simulation.objects.filter(project_id=project_id, is_batch=False)

        # Cancel any running tasks first
        for sim in simulations.filter(
            status__in=[SimulationStatus.QUEUED, SimulationStatus.RUNNING]
        ):
            self._cancel_task(sim)

        count = simulations.count()
        simulations.delete()

        logger.info(f"Deleted {count} simulations from project {project_id}")
        return Response({"deleted": count, "message": f"Deleted {count} simulations"})

    @action(detail=True, methods=["get"])
    def geometry(self, request: Request, pk=None, **kwargs) -> HttpResponse:
        """Download geometry as binary NumPy array."""
        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        response = HttpResponse(
            simulation.geometry,
            content_type="application/octet-stream",
        )
        response["Content-Disposition"] = f'attachment; filename="{simulation.id}.npy"'
        return response

    @action(  # type: ignore[untyped-decorator]
        detail=True, methods=["post"]
    )
    def fractal_estimators(self, request: Request, pk=None, **kwargs) -> Response:
        """#486: PH₀ + Ahlfors over the stored geometry, on demand.

        Synchronous by measurement, not by hope: Phase 0 timed both at
        ≤0.01 s on this repository's sizes. A refusal from either estimator
        is a 200 carrying the engine's own reason (D4) — only a bad request
        or an unusable simulation is a 4xx.
        """
        from apps.simulations.services.fractal_estimators import (
            ParameterError,
            compute_estimators,
            geometry_centers,
            parse_parameters,
        )

        simulation = self.get_object()
        if simulation.status != SimulationStatus.COMPLETED:
            return Response(
                {"detail": "Simulation is not completed"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if simulation.geometry is None:
            return Response(
                {"detail": "Simulation has no geometry"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            parameters = parse_parameters(request.data)
        except ParameterError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        centers = geometry_centers(simulation.geometry)
        payload = compute_estimators(centers, parameters, seed=42)
        return Response(payload, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"])
    def projection(self, request: Request, pk=None, **kwargs) -> HttpResponse:
        """Generate a 2D projection of the agglomerate.

        POST body:
        {
            "azimuth": 45.0,      // degrees (default: 0, range: 0-360)
            "elevation": 30.0,   // degrees (default: 0, range: -90 to 90)
            "format": "png"      // "png" or "svg" (default: "png")
        }
        """
        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Parse and validate parameters (Issue #7, #9, #10 fixes)
        try:
            azimuth = float(request.data.get("azimuth", 0.0))
            elevation = float(request.data.get("elevation", 0.0))
        except (ValueError, TypeError) as e:
            return Response(
                {"error": f"Invalid numeric parameter: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate angle ranges (Issue #9)
        if not (0 <= azimuth <= 360):
            return Response(
                {"error": "Azimuth must be between 0 and 360 degrees"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (-90 <= elevation <= 90):
            return Response(
                {"error": "Elevation must be between -90 and 90 degrees"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate format strictly (Issue #10)
        img_format = request.data.get("format", "png")
        if not isinstance(img_format, str):
            return Response(
                {"error": "Format must be a string"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        img_format = img_format.lower().strip()

        if img_format not in ("png", "svg"):
            return Response(
                {"error": "Format must be 'png' or 'svg'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Load geometry
        coords, radii = self._load_geometry(simulation)

        # Project using Rust
        import aglogen_core

        proj = aglogen_core.project_to_2d(coords, radii, azimuth, elevation)

        # Render image
        bounds = (proj.bounds[0], proj.bounds[1], proj.bounds[2], proj.bounds[3])

        if img_format == "png":
            image_data = render_projection_png(proj.x, proj.y, proj.radii, bounds)
            content_type = "image/png"
        else:
            image_data = render_projection_svg(proj.x, proj.y, proj.radii, bounds)
            content_type = "image/svg+xml"

        # The branch above already decided: "svg" renders SVG and anything else
        # renders PNG. The filename takes that same decision, so the extension
        # and the bytes cannot disagree (#307).
        decided_format: Literal["png", "svg"] = (
            "svg" if img_format == "svg" else "png"
        )
        filename = create_projection_filename(
            str(simulation.id)[:8], azimuth, elevation, decided_format
        )

        response = HttpResponse(image_data, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    @action(detail=True, methods=["post"], url_path="projection/batch")
    def projection_batch(self, request: Request, pk=None, **kwargs) -> HttpResponse:
        """Generate batch 2D projections as a ZIP file.

        Dispatches by ``mode``:
        - ``mode`` omitted or ``"legacy"`` → existing legacy sweep (R3
          backcompat — byte-for-byte identical to the pre-change endpoint).
        - ``mode="grid"`` → either ``n_az, n_el`` (generates
          ``n_az*(n_el-2)+2`` projections, R1, poles deduplicated) or
          ``az_step, el_step`` (the angle-step sweep, #497).
        - ``mode="fibonacci"`` → requires ``n``; generates exactly N
          projections on a golden-angle lattice (R2).

        Sync/async boundary (R6): ``N ≤ 200`` returns the ZIP synchronously
        (HTTP 200, ``application/zip``). ``N > 200`` enqueues a Celery job
        and returns HTTP 202 with ``{"job_id": ...}``; the client polls
        ``/api/v1/projections-status/{job_id}/`` for status and download URL.
        """
        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        mode_raw = request.data.get("mode")
        # Empty-string → legacy (same as omitted). Lowercase for tolerance.
        mode = (
            (mode_raw or "legacy").lower().strip()
            if isinstance(mode_raw, str)
            else "legacy"
        )

        if mode == "legacy":
            return self._export_projections_legacy(request, simulation)
        if mode == "grid":
            return self._export_projections_modern(request, simulation, mode="grid")
        if mode == "fibonacci":
            return self._export_projections_modern(
                request, simulation, mode="fibonacci"
            )

        return Response(
            {
                "detail": (
                    f"Unknown mode {mode_raw!r}. "
                    "Must be one of: 'grid', 'fibonacci', 'legacy'."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------------------
    # Legacy export path (pre-change behavior — R3 byte-for-byte backcompat)
    # ------------------------------------------------------------------

    def _export_projections_legacy(
        self, request: Request, simulation: Simulation
    ) -> HttpResponse:
        """Unchanged legacy sweep path.

        Preserved verbatim from the pre-mode endpoint so external consumers
        that omit ``mode`` (or pass ``mode=legacy``) get identical ZIPs to
        what they got before this change landed. Do NOT modify filenames,
        add metadata.json, or change order here — see R3.

        Note on error envelope: the existing 400s below use ``{"error": ...}``
        (not ``{"detail": ...}``). The broad-exception catch at the bottom
        MUST preserve that envelope shape for R3 byte-for-byte backcompat —
        downstream 500s are converted into 400s using the same ``"error"``
        key, not DRF's default ``"detail"``.
        """
        # Parse and validate parameters (Issue #8, #9, #10 fixes)
        try:
            az_start = float(request.data.get("azimuth_start", 0.0))
            az_end = float(request.data.get("azimuth_end", 150.0))
            az_step = float(request.data.get("azimuth_step", 30.0))
            el_start = float(request.data.get("elevation_start", 0.0))
            el_end = float(request.data.get("elevation_end", 150.0))
            el_step = float(request.data.get("elevation_step", 30.0))
        except (ValueError, TypeError) as e:
            return Response(
                {"error": f"Invalid numeric parameter: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate angle ranges (Issue #9)
        if not (0 <= az_start <= 360) or not (0 <= az_end <= 360):
            return Response(
                {"error": "Azimuth values must be between 0 and 360 degrees"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (-90 <= el_start <= 90) or not (-90 <= el_end <= 90):
            return Response(
                {"error": "Elevation values must be between -90 and 90 degrees"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate format strictly (Issue #10)
        img_format = request.data.get("format", "png")
        if not isinstance(img_format, str):
            return Response(
                {"error": "Format must be a string"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        img_format = img_format.lower().strip()

        if img_format not in ("png", "svg"):
            return Response(
                {"error": "Format must be 'png' or 'svg'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if az_step <= 0 or el_step <= 0:
            return Response(
                {"error": "Step values must be positive"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Post-validation work (geometry load + Rust project_batch + ZIP
        # assembly) wrapped so any downstream failure surfaces as 400 with
        # the legacy ``{"error": ...}`` envelope (R3 byte-for-byte
        # backcompat). Without this, an unexpected exception would leak as
        # a 500 with no context in the response body.
        try:
            # Load geometry
            coords, radii = self._load_geometry(simulation)

            # Generate batch projections using Rust
            import aglogen_core

            projections = aglogen_core.project_batch(
                coords,
                radii,
                azimuth_start=az_start,
                azimuth_end=az_end,
                azimuth_step=az_step,
                elevation_start=el_start,
                elevation_end=el_end,
                elevation_step=el_step,
            )

            # Collect legacy filename + direction pairs so the metadata.json
            # emitted at the end of the ZIP references them verbatim (R4
            # preserved — legacy filename shape unchanged). build_metadata_json
            # emits its own canonical filenames via build_projection_filename,
            # so we override them after the fact for the legacy branch.
            legacy_filenames: list[str] = []
            legacy_directions: list[tuple[float, float]] = []
            first_png_size: tuple[int, int] | None = None

            # Create ZIP file with all projections
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                for proj in projections:
                    image_data = _render_projection_bytes(proj, img_format)
                    decided_format: Literal["png", "svg"] = (
                        "svg" if img_format == "svg" else "png"
                    )
                    filename = create_projection_filename(
                        str(simulation.id)[:8], proj.azimuth,
                        proj.elevation, decided_format
                    )
                    zf.writestr(filename, image_data)
                    legacy_filenames.append(filename)
                    legacy_directions.append(
                        (float(proj.azimuth), float(proj.elevation))
                    )

                    # Measure the first PNG so we can derive the actual
                    # rendered pixel size for legacy scale computation.
                    # Legacy PNGs use bbox_inches='tight' (no fixed img_size),
                    # so we must measure output dimensions.
                    if first_png_size is None and img_format == "png":
                        try:
                            from PIL import Image as _PILImage

                            with _PILImage.open(io.BytesIO(image_data)) as _probe:
                                first_png_size = _probe.size  # (w, h)
                        except Exception:  # noqa: BLE001 — metadata is best-effort
                            first_png_size = None

                # Additive per R3 evolution: legacy ZIPs now also carry a
                # metadata.json so FRAKTAL batch analysis can auto-calibrate
                # against them (parity with grid/fibonacci modes). The PNG
                # layer is byte-for-byte unchanged — only this extra file
                # is added.
                from .services.projections import build_metadata_json

                parameters: dict[str, Any] = {
                    "azimuth_start": az_start,
                    "azimuth_end": az_end,
                    "azimuth_step": az_step,
                    "elevation_start": el_start,
                    "elevation_end": el_end,
                    "elevation_step": el_step,
                    "format": img_format,
                }

                # Compute pixels_per_100nm from 2D projected bboxes.
                # Legacy mode stamps ONLY the global (max) scale — no
                # per-direction fields (conscious spec deferral).
                scale_factor_nm = get_scale_factor_nm(simulation.parameters)
                parameters["scale_factor_nm"] = float(scale_factor_nm)

                if first_png_size is not None and len(projections) > 0:
                    # Use min(width, height) as the effective img_size
                    # (legacy renderer preserves aspect ratio via tight bbox).
                    legacy_img_size = int(min(first_png_size))

                    # Compute per-direction scale from 2D projected bounds.
                    # proj.bounds = (min_x, max_x, min_y, max_y) — these ARE
                    # the 2D bbox from the Rust projection.
                    max_scale = 0.0
                    for proj in projections:
                        b = proj.bounds  # (min_x, max_x, min_y, max_y)
                        bbox_w = b[1] - b[0]  # max_x - min_x
                        bbox_h = b[3] - b[2]  # max_y - min_y
                        span_engine = max(bbox_w, bbox_h) * 1.04
                        span_nm = span_engine * scale_factor_nm
                        if span_nm > 0:
                            pix = 100.0 * float(legacy_img_size) / span_nm
                            max_scale = max(max_scale, pix)

                    parameters["pixels_per_100nm"] = (
                        max_scale if max_scale > 0 else None
                    )
                else:
                    parameters["pixels_per_100nm"] = None

                metadata = build_metadata_json(
                    mode="legacy",
                    n_requested=len(legacy_directions),
                    directions=legacy_directions,
                    parameters=parameters,
                )
                # Override the canonical ``proj_###_Az###_El±###`` filenames
                # inside ``directions[]`` with the legacy filenames we
                # actually wrote to the ZIP, so consumers can correlate
                # metadata entries to PNG files without guesswork.
                for entry, legacy_name in zip(metadata["directions"], legacy_filenames):
                    entry["filename"] = legacy_name

                import json as _json

                zf.writestr("metadata.json", _json.dumps(metadata, indent=2))

            zip_buffer.seek(0)
            response = HttpResponse(zip_buffer.read(), content_type="application/zip")
            response["Content-Disposition"] = (
                f'attachment; filename="{simulation.id}_projections.zip"'
            )
            return response
        except Exception as exc:
            logger.exception(
                "Legacy projection export failed for simulation %s", simulation.id
            )
            return Response(
                {"error": f"Legacy projection export failed: {exc!s}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # ------------------------------------------------------------------
    # Grid / Fibonacci export path (new modes — R1, R2, R5, R6)
    # ------------------------------------------------------------------

    def _export_projections_modern(
        self, request: Request, simulation: Simulation, *, mode: str
    ) -> HttpResponse:
        """Grid / Fibonacci export — either sync ZIP or async Celery dispatch."""
        import aglogen_core

        # --- Image size (optional knob, default 512) ---
        try:
            img_size = int(request.data.get("img_size", 512))
        except (TypeError, ValueError):
            return Response(
                {"detail": "img_size must be an integer"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if img_size < 64 or img_size > 4096:
            return Response(
                {"detail": "img_size must be between 64 and 4096"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --- Resolve directions per mode ---
        if mode == "grid":
            grid = _resolve_grid_request(request.data, img_size)
            if isinstance(grid, str):
                return Response({"detail": grid}, status=status.HTTP_400_BAD_REQUEST)
            directions, n_requested, parameters = grid
        else:  # fibonacci
            n = request.data.get("n")
            if n is None:
                return Response(
                    {"detail": "mode=fibonacci requires 'n'"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                n = int(n)
            except (TypeError, ValueError):
                return Response(
                    {"detail": "n must be an integer"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if n < 1:
                return Response(
                    {"detail": "n must be >= 1"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if n > 10000:
                return Response(
                    {"detail": "n must be <= 10000"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            directions = aglogen_core.generate_direction_fibonacci(n)
            n_requested = n
            parameters = {"n": n, "img_size": img_size}

        # --- Sync/async dispatch (R6): inclusive 200 on sync side ---
        # Wrap the render/queue path (post-validation) in a broad handler so
        # any downstream failure (Rust project_directions, matplotlib, ZIP
        # assembly, Celery broker) surfaces as a 400 with the exception
        # message instead of a 500 that loses context. Validation-stage
        # errors above stay as specific 400s.
        try:
            # Load geometry ONCE here so both sync and async paths can use
            # it without re-loading. Scale is computed PER-DIRECTION from
            # the 2D projected bbox (not the 3D AABB).
            coords, radii = self._load_geometry(simulation)

            # Stamp scale_factor_nm into parameters (constant per aggregate).
            scale_factor_nm = get_scale_factor_nm(simulation.parameters)
            parameters["scale_factor_nm"] = float(scale_factor_nm)

            if len(directions) <= 200:
                zip_bytes = self._render_and_zip_sync(
                    simulation,
                    directions,
                    mode,
                    n_requested,
                    parameters,
                    coords=coords,
                    radii=radii,
                    img_size=img_size,
                    scale_factor_nm=scale_factor_nm,
                )
                response = HttpResponse(zip_bytes, content_type="application/zip")
                response["Content-Disposition"] = (
                    f'attachment; filename="{simulation.id}_projections.zip"'
                )
                return response

            # Async path — enqueue Celery task
            from .tasks import build_projections_zip_task

            task = build_projections_zip_task.delay(
                str(simulation.id),
                mode,
                n_requested,
                list(directions),
                parameters,
            )
            return Response(
                {"job_id": task.id, "status": "queued"},
                status=status.HTTP_202_ACCEPTED,
            )
        except Exception as exc:
            logger.exception(
                "Projection export failed for simulation %s (mode=%s)",
                simulation.id,
                mode,
            )
            return Response(
                {"detail": f"Projection export failed: {exc!s}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    def _render_and_zip_sync(
        self,
        simulation: Simulation,
        directions: list,
        mode: str,
        n_requested: int,
        parameters: dict,
        *,
        coords: np.ndarray | None = None,
        radii: np.ndarray | None = None,
        img_size: int = 512,
        scale_factor_nm: float | None = None,
    ) -> bytes:
        """Sync path: dual-render PNGs + per-direction scale, assemble ZIP.

        Uses ``render_projection_dual_png`` for each direction so the sync
        path (N ≤ 200) has full parity with the async Celery path:
        - Both presentation and scientific PNGs per direction
        - Per-direction ``pixels_per_100nm`` from 2D projected bbox
        - Global ``pixels_per_100nm`` = max(per-direction values)
        """
        from .services.projection import render_projection_dual_png

        if coords is None or radii is None:
            coords, radii = self._load_geometry(simulation)

        if scale_factor_nm is None:
            scale_factor_nm = get_scale_factor_nm(simulation.parameters)

        # directions may be a Rust-owned sequence — normalize to plain tuples
        directions_py = [(float(a), float(e)) for (a, e) in directions]

        pres_list: list[bytes] = []
        sci_list: list[bytes] = []
        per_direction_scale: list[float] = []

        for az, el in directions_py:
            pres, sci, bbox_w, bbox_h = render_projection_dual_png(
                positions=coords,
                radii=radii,
                azimuth=az,
                elevation=el,
                img_size=img_size,
            )
            pres_list.append(pres)
            sci_list.append(sci)

            # Per-direction scale from 2D bbox (same formula as async path)
            span_engine = max(bbox_w, bbox_h) * 1.04
            span_nm = span_engine * scale_factor_nm
            pix = 100.0 * float(img_size) / span_nm if span_nm > 0 else 0.0
            per_direction_scale.append(pix)

        return build_projection_zip(
            directions_py,
            pres_list,
            mode,
            n_requested,
            parameters,
            scientific_bytes_list=sci_list,
            per_direction_scale=per_direction_scale,
        )

    def _load_geometry(self, simulation: Simulation) -> tuple[np.ndarray, np.ndarray]:
        """Load geometry from simulation and return coordinates and radii."""
        buf = io.BytesIO(simulation.geometry)
        geometry_array = np.load(buf)
        # Use ascontiguousarray to ensure C-contiguous memory layout for Rust/PyO3
        coords = np.ascontiguousarray(geometry_array[:, :3])
        radii = np.ascontiguousarray(geometry_array[:, 3])
        return coords, radii

    @action(detail=True, methods=["get"], url_path="export")
    def export_csv(self, request: Request, pk=None, **kwargs) -> HttpResponse:
        """Export agglomerate properties and particle data as CSV.

        Returns a CSV file with:
        - Agglomerate properties (Df, kf, Rg, porosity, shape analysis, etc.)
        - Per-particle data (coordinates, radius, coordination, distance from CDG)
        """
        simulation = self.get_object()

        if simulation.geometry is None or simulation.metrics is None:
            return Response(
                {"error": "Simulation data not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Load geometry
        coords, radii = self._load_geometry(simulation)
        n_particles = len(coords)

        # Calculate centers
        center_of_gravity = coords.mean(axis=0)
        geom_min = coords.min(axis=0)
        geom_max = coords.max(axis=0)
        geometrical_center = (geom_min + geom_max) / 2

        # Calculate distances from center of gravity
        distances_from_cdg = np.linalg.norm(
            coords - center_of_gravity, axis=2 if coords.ndim > 2 else 1
        )
        distance_order = np.argsort(distances_from_cdg) + 1  # 1-based ranking

        # Calculate per-particle coordination numbers
        coordination_numbers = self._calculate_coordination_numbers(coords, radii)

        # Create CSV with user-preferred delimiter + decimal (T15). Anonymous
        # or test-bypass callers fall through to US defaults (",", ".").
        decimal, delimiter = _get_user_csv_locale(request)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=delimiter)

        def wrow(row: list[Any]) -> None:
            """Row-writer closure that applies decimal localization once."""
            _write_localized_row(writer, row, decimal)

        # Scale factor for Rg: engine emits a dimensionless value; every read
        # boundary multiplies by diameter/2 to display in nm. The shim handles
        # both v1 (primary_particle_radius_nm) and v2 (primary_particle_diameter_nm).
        # The same scale converts per-particle engine radii to nm for the new
        # ``Radius (nm)`` row and the ``radius_nm`` particle column (T15).
        rg_scale_nm = get_scale_factor_nm(simulation.parameters)
        rg_nm = simulation.metrics.get("radius_of_gyration", 0) * rg_scale_nm

        # Section 1: Agglomerate Properties
        wrow(["# AGGLOMERATE PROPERTIES"])
        wrow(["Property", "Value", "Unit"])
        wrow(["Simulation ID", str(simulation.id), ""])
        wrow(["Algorithm", simulation.algorithm, ""])
        wrow(["Number of Particles", n_particles, ""])
        wrow(
            [
                "Fractal Dimension (Df)",
                f"{simulation.metrics.get('fractal_dimension', 0):.4f}",
                "",
            ]
        )
        wrow(
            [
                "Df Std. Dev.",
                f"{simulation.metrics.get('fractal_dimension_std', 0):.4f}",
                "",
            ]
        )
        wrow(["Prefactor (kf)", f"{simulation.metrics.get('prefactor', 0):.4f}", ""])
        wrow(
            [
                "Radius of Gyration (Rg)",
                f"{rg_nm:.4f}",
                "nm",
            ]
        )
        wrow(["Porosity", f"{simulation.metrics.get('porosity', 0):.4f}", ""])
        wrow(
            [
                "Coordination Mean",
                f"{simulation.metrics.get('coordination', {}).get('mean', 0):.4f}",
                "",
            ]
        )
        wrow(
            [
                "Coordination Std. Dev.",
                f"{simulation.metrics.get('coordination', {}).get('std', 0):.4f}",
                "",
            ]
        )
        wrow([])

        # Shape Analysis
        wrow(["# SHAPE ANALYSIS (Inertia Tensor)"])
        wrow(["Property", "Value", "Unit"])
        wrow(
            [
                "Anisotropy (Imax/Imin)",
                f"{simulation.metrics.get('anisotropy', 0):.4f}",
                "",
            ]
        )
        wrow(["Asphericity", f"{simulation.metrics.get('asphericity', 0):.6f}", ""])
        wrow(["Acylindricity", f"{simulation.metrics.get('acylindricity', 0):.6f}", ""])
        moments = simulation.metrics.get("principal_moments", [0, 0, 0])
        wrow(["Principal Moment I1 (min)", f"{moments[0]:.4f}", ""])
        wrow(["Principal Moment I2", f"{moments[1]:.4f}", ""])
        wrow(["Principal Moment I3 (max)", f"{moments[2]:.4f}", ""])
        wrow([])

        # Centers
        wrow(["# GEOMETRIC CENTERS"])
        wrow(["Property", "X", "Y", "Z"])
        wrow(
            [
                "Center of Gravity",
                f"{center_of_gravity[0]:.6f}",
                f"{center_of_gravity[1]:.6f}",
                f"{center_of_gravity[2]:.6f}",
            ]
        )
        wrow(
            [
                "Geometrical Center",
                f"{geometrical_center[0]:.6f}",
                f"{geometrical_center[1]:.6f}",
                f"{geometrical_center[2]:.6f}",
            ]
        )
        wrow([])

        # Section 2: Particle Data. The new ``radius_nm`` column (T15) is
        # additive — the legacy dimensionless ``Radius`` column stays in
        # place so downstream scripts that parse by index don't break.
        wrow(["# PARTICLE DATA"])
        wrow(
            [
                "Particle #",
                "X",
                "Y",
                "Z",
                "Radius",
                "radius_nm",
                "Coordination #",
                "Distance from CDG",
                "Distance Rank",
            ]
        )

        for i in range(n_particles):
            dist = distances_from_cdg[i]
            rank = (
                np.where(distance_order == i + 1)[0][0] + 1
            )  # Find rank for this particle
            radius_nm_cell = float(radii[i]) * rg_scale_nm
            wrow(
                [
                    i + 1,  # 1-based particle number (depositional order)
                    f"{coords[i, 0]:.6f}",
                    f"{coords[i, 1]:.6f}",
                    f"{coords[i, 2]:.6f}",
                    f"{radii[i]:.6f}",
                    f"{radius_nm_cell:.6f}",
                    coordination_numbers[i],
                    f"{dist:.6f}",
                    rank,
                ]
            )

        # Section 3: Coordination per-particle (from cached metrics)
        wrow([])
        wrow(["# section: coordination_per_particle"])
        wrow(["particle_id", "n_contacts", "contact_neighbors"])

        coord_metrics = simulation.metrics.get("coordination", {})
        per_particle = coord_metrics.get("per_particle", [])
        for p in per_particle:
            neighbors_str = ";".join(str(n) for n in p.get("contact_neighbors", []))
            wrow([p.get("particle_id", ""), p.get("n_contacts", 0), neighbors_str])

        # Section 4: Coordination distribution histogram
        wrow([])
        wrow(["# section: coordination_distribution"])
        wrow(["coordination", "count"])

        distribution = coord_metrics.get("distribution", {})
        for coord_num in sorted(distribution.keys(), key=lambda k: int(k)):
            wrow([coord_num, distribution[coord_num]])

        # Return CSV response
        output.seek(0)
        response = HttpResponse(output.read(), content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{simulation.id}_export.csv"'
        )
        return response

    def _calculate_coordination_numbers(
        self, coords: np.ndarray, radii: np.ndarray, tolerance: float = 0.01
    ) -> np.ndarray:
        """Calculate coordination number (number of touching neighbors) for each particle.

        Two particles are considered neighbors if their surfaces are within `tolerance`
        of touching (distance <= r1 + r2 + tolerance * min_radius).
        """
        n = len(coords)
        coordination = np.zeros(n, dtype=int)

        for i in range(n):
            for j in range(i + 1, n):
                dist = np.linalg.norm(coords[i] - coords[j])
                touch_dist = radii[i] + radii[j]
                # Allow small tolerance for numerical precision
                if dist <= touch_dist * (1 + tolerance):
                    coordination[i] += 1
                    coordination[j] += 1

        return coordination

    def _calculate_adjacency_graph(
        self, coords: np.ndarray, radii: np.ndarray, tolerance: float = 0.01
    ) -> list[list[int]]:
        """Calculate adjacency list for particle neighbor graph.

        Returns a list where each index i contains a list of neighbor indices for particle i.

        Two particles are considered neighbors if they are in contact:
        - Particles touching at r1+r2 (no sintering)
        - Particles overlapping at < r1+r2 (sintered contacts)

        The tolerance parameter (default 1%) adds a small buffer above contact
        distance to account for numerical precision.
        """
        n = len(coords)
        adjacency = [[] for _ in range(n)]

        for i in range(n):
            for j in range(i + 1, n):
                dist = np.linalg.norm(coords[i] - coords[j])
                contact_dist = radii[i] + radii[j]
                # Detect touching or overlapping (sintered) particles
                if dist <= contact_dist * (1 + tolerance):
                    adjacency[i].append(j)
                    adjacency[j].append(i)

        return adjacency

    @action(detail=True, methods=["get"], url_path="neighbor-graph")
    def neighbor_graph(self, request: Request, pk=None, **kwargs) -> Response:
        """Get particle neighbor/adjacency graph.

        Returns the graph structure showing which particles are connected (touching).
        Useful for topological analysis and fingerprinting.

        Performance: uses cached per_particle data from metrics when available
        (stored during run_simulation_task). Falls back to recomputation for
        legacy sims that only have {mean, std}.
        """
        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Load geometry (always needed for coords/radii in node properties)
        coords, radii = self._load_geometry(simulation)
        n_particles = len(coords)

        # ── Cache check: use per_particle from metrics if available ───
        cached_per_particle = (
            simulation.metrics.get("coordination", {}).get("per_particle")
            if simulation.metrics
            else None
        )

        if cached_per_particle:
            # Build adjacency from cached per_particle (cache hit path)
            adjacency = [[] for _ in range(n_particles)]
            for entry in cached_per_particle:
                pid = entry["particle_id"]
                if pid < n_particles:
                    adjacency[pid] = entry.get("contact_neighbors", [])
        else:
            # Fallback: recompute adjacency graph (legacy sim path)
            adjacency = self._calculate_adjacency_graph(coords, radii)

        # Build graph data structure for visualization
        # Nodes: particles with their properties
        # Edges: connections between touching particles
        nodes = []
        edges = []
        edge_set = set()  # To avoid duplicate edges

        # Calculate center of gravity for distance metrics
        center_of_gravity = coords.mean(axis=0)

        for i in range(n_particles):
            dist_from_cdg = float(np.linalg.norm(coords[i] - center_of_gravity))
            nodes.append(
                {
                    "id": i + 1,  # 1-based ID (depositional order)
                    "x": float(coords[i, 0]),
                    "y": float(coords[i, 1]),
                    "z": float(coords[i, 2]),
                    "radius": float(radii[i]),
                    "coordination": len(adjacency[i]),
                    "distance_from_cdg": dist_from_cdg,
                }
            )

            # Add edges (avoiding duplicates)
            for j in adjacency[i]:
                edge_key = tuple(sorted([i, j]))
                if edge_key not in edge_set:
                    edge_set.add(edge_key)
                    edges.append(
                        {
                            "source": i + 1,  # 1-based
                            "target": j + 1,  # 1-based
                        }
                    )

        # Calculate graph statistics
        coordination_numbers = [len(adj) for adj in adjacency]
        stats = {
            "n_particles": n_particles,
            "n_edges": len(edges),
            "avg_coordination": float(np.mean(coordination_numbers))
            if coordination_numbers
            else 0,
            "max_coordination": max(coordination_numbers)
            if coordination_numbers
            else 0,
            "min_coordination": min(coordination_numbers)
            if coordination_numbers
            else 0,
            # Graph connectivity metrics
            "is_connected": self._is_graph_connected(adjacency),
        }

        return Response(
            {
                "nodes": nodes,
                "edges": edges,
                "stats": stats,
            }
        )

    def _is_graph_connected(self, adjacency: list[list[int]]) -> bool:
        """Check if the graph is fully connected using BFS."""
        if not adjacency:
            return True

        n = len(adjacency)
        visited = [False] * n
        queue = [0]
        visited[0] = True
        count = 1

        while queue:
            node = queue.pop(0)
            for neighbor in adjacency[node]:
                if not visited[neighbor]:
                    visited[neighbor] = True
                    queue.append(neighbor)
                    count += 1

        return count == n

    @action(detail=True, methods=["get"], url_path="box-counting")
    def box_counting(self, request: Request, pk=None, **kwargs) -> Response:
        """Run 3D box-counting fractal analysis on the agglomerate.

        Uses Morton codes (Z-order curve) for O(N log N) complexity.

        Query params:
        - points_per_sphere: int (default: 100) - surface points per particle
        - precision: int (default: 18) - bits per dimension (max: 21)
        - windowed: only the literal "true" engages the windowed estimator
          (R8); absent or any other value keeps the legacy estimator and omits
          the windowed block while publishing additive `fit_window`,
          `window_source`, and `effective_levels` audit fields.

        Returns fractal dimension estimate with statistics and log-log data.
        With windowed=true the flat dict additionally gains
        "box_counting_windowed" with the R2 13-key schema.
        """
        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Parse parameters
        try:
            points_per_sphere = int(request.query_params.get("points_per_sphere", 100))
            precision = int(request.query_params.get("precision", 18))
        except (ValueError, TypeError) as e:
            return Response(
                {"error": f"Invalid parameter: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate ranges
        if not (10 <= points_per_sphere <= 1000):
            return Response(
                {"error": "points_per_sphere must be between 10 and 1000"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (8 <= precision <= 21):
            return Response(
                {"error": "precision must be between 8 and 21"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Load geometry
        coords, radii = self._load_geometry(simulation)

        # Run box-counting analysis
        import aglogen_core

        result = aglogen_core.box_counting_agglomerate(
            coords,
            radii,
            points_per_sphere=points_per_sphere,
            precision=precision,
        )

        payload = {
            "dimension": result.dimension,
            "r_squared": result.r_squared,
            "std_error": result.std_error,
            "confidence_interval": list(result.confidence_interval),
            "log_scales": result.log_scales.tolist(),
            "log_values": result.log_values.tolist(),
            "residuals": result.residuals.tolist(),
            "linear_region_start": result.linear_region_start,
            # Maps effective fit-window indices onto the possibly truncated
            # log arrays: offset = effective_levels - len(log_scales).
            "effective_levels": result.effective_levels,
            "execution_time_ms": result.execution_time_ms,
            # Same None guard as the persisted producer in tasks.py: the window
            # is None whenever the fit had fewer than three effective levels, which
            # is the COMMON case. Without this, list(None) raises and the direct
            # endpoint returns no analysis at all instead of fit_window: null.
            "fit_window": (
                list(result.fit_window) if result.fit_window is not None else None
            ),
            "window_source": result.window_source,
            "parameters": {
                "points_per_sphere": points_per_sphere,
                "precision": precision,
                "n_particles": len(coords),
            },
        }

        # R8: opt-in windowed analysis. ONLY the literal "true" engages it;
        # absent (or any other value) keeps the response byte-identical to
        # pre-change (R8.1).
        if request.query_params.get("windowed") == "true":
            from .tasks import run_windowed_bc

            payload["box_counting_windowed"] = run_windowed_bc(
                coords,
                radii,
                points_per_sphere,
                precision,
                result.effective_levels,
                {"points_per_sphere": points_per_sphere, "precision": precision},
            )

        return Response(payload)

    @action(detail=True, methods=["post"], url_path="optical")
    def optical(self, request: Request, pk=None, **kwargs) -> Response:
        """Calculate optical properties using T-Matrix or DDA method.

        POST body:
        {
            "method": "tmatrix" or "dda",
            "wavelength": 550.0,           // nm (default: 550)
            "refractive_index_n": 1.95,    // real part (default: 1.95 for soot)
            "refractive_index_k": 0.79,    // imaginary part (default: 0.79 for soot)
            "medium_index": 1.0,           // surrounding medium (default: 1.0 for air)
            // DDA-specific:
            "dipoles_per_wavelength": 10.0 // (default: 10)
        }
        """
        import aglogen_core

        simulation = self.get_object()

        if simulation.geometry is None:
            return Response(
                {"error": "Geometry not available"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Parse parameters
        method = request.data.get("method", "tmatrix").lower()
        if method not in ("tmatrix", "dda"):
            return Response(
                {"error": "Method must be 'tmatrix' or 'dda'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            wavelength = float(request.data.get("wavelength", 550.0))
            refractive_index_n = float(request.data.get("refractive_index_n", 1.95))
            refractive_index_k = float(request.data.get("refractive_index_k", 0.79))
            medium_index = float(request.data.get("medium_index", 1.0))
            dipoles_per_wavelength = float(
                request.data.get("dipoles_per_wavelength", 10.0)
            )
        except (ValueError, TypeError) as e:
            return Response(
                {"error": f"Invalid numeric parameter: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate ranges
        if not (100 <= wavelength <= 2000):
            return Response(
                {"error": "Wavelength must be between 100 and 2000 nm"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (1.0 <= refractive_index_n <= 4.0):
            return Response(
                {"error": "Refractive index (n) must be between 1.0 and 4.0"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not (0.0 <= refractive_index_k <= 5.0):
            return Response(
                {"error": "Refractive index (k) must be between 0.0 and 5.0"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Load geometry
        coords, radii = self._load_geometry(simulation)

        # Flatten coordinates for the API (expects 1D array)
        coords_flat = coords.flatten()

        logger.info(
            f"Running {method.upper()} optical calculation for simulation {simulation.id} "
            f"with {len(radii)} particles at λ={wavelength}nm"
        )

        try:
            if method == "tmatrix":
                result = aglogen_core.run_tmatrix(
                    coordinates=coords_flat,
                    radii=radii,
                    wavelength=wavelength,
                    refractive_index_n=refractive_index_n,
                    refractive_index_k=refractive_index_k,
                    medium_index=medium_index,
                    orientation_averaging=False,
                    n_angles=181,
                )
            else:  # DDA
                result = aglogen_core.run_dda(
                    coordinates=coords_flat,
                    radii=radii,
                    wavelength=wavelength,
                    refractive_index_n=refractive_index_n,
                    refractive_index_k=refractive_index_k,
                    medium_index=medium_index,
                    dipoles_per_wavelength=dipoles_per_wavelength,
                )

            # Build response
            optical_results = {
                "method": method,
                "wavelength": wavelength,
                "refractive_index": {"n": refractive_index_n, "k": refractive_index_k},
                "medium_index": medium_index,
                "c_ext": float(result.c_ext),
                "c_sca": float(result.c_sca),
                "c_abs": float(result.c_abs),
                "q_ext": float(result.q_ext),
                "q_sca": float(result.q_sca),
                "q_abs": float(result.q_abs),
                "asymmetry_g": float(result.asymmetry_g),
                "single_scatter_albedo": float(result.single_scatter_albedo),
            }

            # Store in simulation metrics
            metrics = simulation.metrics or {}
            metrics["optical"] = optical_results
            simulation.metrics = metrics
            simulation.save(update_fields=["metrics"])

            logger.info(
                f"Optical calculation for {simulation.id} completed: "
                f"Cext={result.c_ext:.4e}, Csca={result.c_sca:.4e}"
            )

            return Response(optical_results)

        except Exception as e:
            logger.error(f"Optical calculation failed: {e}")
            return Response(
                {"error": f"Optical calculation failed: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ParametricStudyViewSet(viewsets.ModelViewSet):
    """ViewSet for ParametricStudy CRUD operations."""

    queryset = ParametricStudy.objects.select_related("project").prefetch_related(
        "simulations"
    )
    serializer_class = ParametricStudySerializer
    permission_classes = [IsAuthenticated, IsProjectOwnerOrShared]

    def get_queryset(self):
        """Filter studies by project if project_id in URL."""
        queryset = super().get_queryset()
        project_id = self.kwargs.get("project_pk")
        if project_id:
            queryset = queryset.filter(project_id=project_id)
        return queryset

    def perform_create(self, serializer):
        """Create study and generate all simulations from parameter grid.

        Handles:
        - Regular grid combinations
        - Limiting cases (range boundaries + theoretical extremes)
        - Sintering configuration (fixed/uniform/normal distributions)
        - Sintering extremes when limiting cases enabled
        """
        import itertools
        import random

        from .utils import (
            apply_sintering_config,
            complete_distribution_aliases,
            generate_limiting_cases,
            generate_simulation_name,
            generate_sintering_extreme_cases,
            set_distribution_parameter,
        )

        project_id = self.kwargs.get("project_pk")
        study = serializer.save(project_id=project_id, status=SimulationStatus.RUNNING)

        # Generate parameter combinations from grid
        param_names = list(study.parameter_grid.keys())
        param_values = [study.parameter_grid[name] for name in param_names]

        # Create all combinations
        combinations = list(itertools.product(*param_values))

        # Numeric parameters the engine reads as numbers. The map lives in
        # expansion_preview, so the child the preview validates and the child
        # stored here cannot disagree (#115, point 2).

        simulations_created = []

        def create_simulation(
            params: dict,
            case_type: str = "grid",
            case_label: str = "",
            *,
            guarded_cast: bool = True,
            study_sintering: bool = True,
        ) -> None:
            """Create a single simulation with all configurations applied.

            The grid, the limiting cases and the range boundaries all come
            through here with their combination. The sintering extremes differ in
            exactly two ways and are the reason for the two flags: they define
            their own settings, so the study's config is not applied
            (`study_sintering=False`), and their block has never skipped dicts
            before the numeric cast (`guarded_cast=False`).

            `study_sintering` is pinned: forgetting it makes the extremes inherit
            the study's config and several tests say so. `guarded_cast` is not,
            and cannot be: the pre-write preview refuses a dict under a numeric
            key before this runs, so no payload reaches the unguarded branch. It
            stays because `expansion_preview` still casts those children
            unguarded, and the two sides are meant to describe the same work -
            deleting it here would leave the mirror claiming a difference that
            only one side makes. A reader who finds it unexamined should read
            this paragraph rather than assume coverage.

            Handles:
            - seed_type: popped from params → set as model field (fix #634)
            - sintering_config: grid-level overrides study-level per combo
            - Distribution configs (kf_distribution, particle_radius_config):
              pass through as-is for engine sampling
            """
            sim_params = dict(params)

            # --- seed_type: pop from params → model kwarg (fix #634) ---
            seed_type_val = sim_params.pop(
                "seed_type",
                study.base_parameters.get("seed_type", "monomers"),
            )

            # #115, point 8: R3's precedence lets a config dict win over a flat
            # sweep, and this name is built from the combination. Capture what
            # the combination asked for before the config writes over it.
            swept_flats = {
                key: value for key, value in sim_params.items() if key in FLAT_KEYS
            }

            # --- sintering: grid-level overrides study-level ---
            # Popped either way. The pop is unobservable today - the generator
            # already removes the key (utils.py) - so this is defence in depth,
            # not a behaviour: it keeps a stray `sintering_config` out of the
            # child's parameters if that generator ever stops.
            combo_sintering = sim_params.pop("sintering_config", None)
            if study_sintering:
                if combo_sintering is not None:
                    sim_params = apply_sintering_config(sim_params, combo_sintering)
                else:
                    sim_params = apply_sintering_config(
                        sim_params, study.sintering_config
                    )

            # Cast the numeric parameters (guard: skip dicts on the paths whose
            # block always did; the extremes block never did).
            cast_numeric_params(sim_params, guarded=guarded_cast)

            # #115, point 8: the config may have written over a swept value.
            # The name must not promise what the child does not run with, so it
            # carries both the asked-for value and the effective one.
            if case_label:
                for key, before in swept_flats.items():
                    after = sim_params.get(key)
                    if after is not None and after != before:
                        case_label = case_label.replace(
                            f"{key}={before}", f"{key}={before} -> {after}"
                        )

            # R13.10: a parity key declared anywhere reaches the engine under
            # the name the worker reads, and the grid key stays for the views.
            sim_params = complete_distribution_aliases(sim_params)

            for seed_idx in range(study.seeds_per_combination):
                seed = random.randint(0, 2**31 - 1)

                # Generate name including case type info
                suffix = f"({case_type}: {case_label})" if case_label else ""
                auto_name = generate_simulation_name(
                    study.base_algorithm, suffix=suffix
                )

                sim = Simulation.objects.create(
                    project_id=project_id,
                    algorithm=study.base_algorithm,
                    parameters=sim_params,
                    seed=seed,
                    name=auto_name,
                    status=SimulationStatus.QUEUED,
                    is_batch=True,
                    seed_type=seed_type_val,
                )
                simulations_created.append(sim)
                study.simulations.add(sim)

        # 1. Regular grid combinations
        for combo in combinations:
            params = dict(study.base_parameters)
            for i, name in enumerate(param_names):
                set_distribution_parameter(
                    params, name, combo[i], declared=param_names
                )
            combo_str = ", ".join(
                f"{name}={combo[i]}" for i, name in enumerate(param_names)
            )
            create_simulation(params, "grid", combo_str)

        # 2. Limiting cases (if enabled)
        if study.include_limiting_cases:
            limiting_cases = generate_limiting_cases(
                study.base_parameters,
                study.parameter_grid,
                study.base_algorithm,
                study.limiting_cases_config,
            )

            for case_type, description, params in limiting_cases:
                create_simulation(params, case_type, description)

            # 3. Sintering extremes (if limiting cases AND sintering enabled)
            if study.sintering_config:
                sintering_cases = generate_sintering_extreme_cases(
                    study.base_parameters
                )
                for case_type, description, params in sintering_cases:
                    # The extremes define their own sintering, so the study's
                    # config is not applied, and their block has never skipped
                    # dicts before the cast. Everything else - the seed_type
                    # field, the cast, the aliases, the name, the row - is the
                    # same work the grid does, and now it is the same code
                    # (#115, point 7).
                    create_simulation(
                        params,
                        case_type,
                        description,
                        guarded_cast=False,
                        study_sintering=False,
                    )

        # Dispatch only once every child exists and is linked. The study settles
        # when its last child finishes, and dispatching per child let the first
        # one finish while the endpoint was still creating siblings: a study
        # was closed with one of three children created (measured, #152).
        for sim in simulations_created:
            try:
                result = dispatch_simulation_task(
                    run_simulation_task, sim.id, sim.algorithm
                )
                sim.task_id = result.id
                sim.save(update_fields=["task_id"])
            except Exception as e:
                logger.warning(f"Failed to queue simulation {sim.id}: {e}")

        logger.info(
            f"Created parametric study {study.id} with {len(simulations_created)} simulations"
        )

    def perform_destroy(self, instance):
        """Delete study and all associated simulations."""
        # Delete all simulations associated with this study
        simulations = instance.simulations.all()
        count = simulations.count()
        simulations.delete()
        logger.info(
            f"Deleted parametric study {instance.id} and {count} associated simulations"
        )
        instance.delete()

    @action(detail=True, methods=["get"])
    def results(self, request: Request, pk=None, **kwargs) -> Response:
        """Get aggregated results table for study."""
        study = self.get_object()
        simulations = study.simulations.all().order_by("created_at")

        results = []
        for sim in simulations:
            result_data = {
                "simulation_id": str(sim.id),
                "status": sim.status,
                "parameters": sim.parameters,
                "seed": sim.seed,
                "execution_time_ms": sim.execution_time_ms,
                "partial": bool((sim.metrics or {}).get("budget_exhausted", False)),
            }
            if sim.metrics:
                result_data.update(
                    {
                        "fractal_dimension": sim.metrics.get("fractal_dimension"),
                        "fractal_dimension_std": sim.metrics.get(
                            "fractal_dimension_std"
                        ),
                        "prefactor": sim.metrics.get("prefactor"),
                        "radius_of_gyration": sim.metrics.get("radius_of_gyration"),
                        "porosity": sim.metrics.get("porosity"),
                        "coordination_mean": sim.metrics.get("coordination", {}).get(
                            "mean"
                        ),
                        "coordination_std": sim.metrics.get("coordination", {}).get(
                            "std"
                        ),
                        "anisotropy": sim.metrics.get("anisotropy"),
                        "asphericity": sim.metrics.get("asphericity"),
                        "acylindricity": sim.metrics.get("acylindricity"),
                        "box_counting": sim.metrics.get("box_counting"),
                        "box_counting_windowed": sim.metrics.get(
                            "box_counting_windowed"
                        ),
                    }
                )
                # R4: delta only when the windowed block exists AND carries a
                # usable dimension (status ok). No rg_df alias — the Rg-evolution
                # Df is already returned above as fractal_dimension.
                windowed_block = sim.metrics.get("box_counting_windowed")
                legacy_block = sim.metrics.get("box_counting")
                if (
                    windowed_block
                    and windowed_block.get("status") == "ok"
                    and windowed_block.get("dimension") is not None
                    and legacy_block
                    and legacy_block.get("dimension") is not None
                ):
                    result_data["bc_delta"] = float(
                        windowed_block["dimension"]
                    ) - float(legacy_block["dimension"])
            results.append(result_data)

        # Calculate study status based on simulations
        total = study.simulations.count()
        completed = study.simulations.filter(status="completed").count()
        failed = study.simulations.filter(status="failed").count()
        running = study.simulations.filter(status__in=["queued", "running"]).count()
        partial = sum(result["partial"] for result in results)

        return Response(
            {
                "study_id": str(study.id),
                "name": study.name,
                "description": study.description,
                "base_algorithm": study.base_algorithm,
                "base_parameters": study.base_parameters,
                "parameter_grid": study.parameter_grid,
                # The study now settles authoritatively (#152); reporting the
                # computed guess here made two endpoints disagree about the
                # same study (measured: field "failed", this "completed").
                "status": study.status,
                "progress": {
                    "total": total,
                    "completed": completed,
                    "failed": failed,
                    "running": running,
                    "partial": partial,
                },
                "results": results,
            }
        )

    @staticmethod
    def _compute_coord_mode(metrics: dict) -> int:
        """Compute coordination mode from distribution (smallest if multimodal)."""
        distribution = metrics.get("coordination", {}).get("distribution", {})
        if not distribution:
            return 0
        max_count = max(distribution.values())
        if max_count == 0:
            return 0
        modes = [int(k) for k, v in distribution.items() if v == max_count]
        return min(modes)  # R6 contract: smallest of modes

    @staticmethod
    def _compute_coord_max(metrics: dict) -> int:
        """Compute maximum coordination number from distribution."""
        distribution = metrics.get("coordination", {}).get("distribution", {})
        if not distribution:
            return 0
        # Find highest coordination with count > 0
        nonzero = [int(k) for k, v in distribution.items() if v > 0]
        return max(nonzero) if nonzero else 0

    @staticmethod
    def _estimator_stats(
        values: list[float],
        *,
        insufficient_levels: int = 0,
        errors: int = 0,
    ) -> dict:
        """Descriptive stats for one estimator over raw values (R5).

        Quartiles use the same percentile formula as the batch stats helper
        (``fractal_analysis/services/batch.py``: ``np.percentile(arr, 25/75)``).
        NO backend bucketing — the histogram is computed CLIENT-side with
        sturgesBuckets. Refusals/errors are excluded from ``n`` and from all
        stats and counted in their separate counters (0 for rg/bc_legacy).
        """
        if values:
            arr = np.array(values, dtype=np.float64)
            stats = {
                "n": len(values),
                "mean": float(np.mean(arr)),
                "median": float(np.median(arr)),
                "q1": float(np.percentile(arr, 25)),
                "q3": float(np.percentile(arr, 75)),
                "min": float(np.min(arr)),
                "max": float(np.max(arr)),
                "values": values,
            }
        else:
            stats = {
                "n": 0,
                "mean": None,
                "median": None,
                "q1": None,
                "q3": None,
                "min": None,
                "max": None,
                "values": [],
            }
        stats["insufficient_levels"] = insufficient_levels
        stats["errors"] = errors
        return stats

    @action(detail=True, methods=["get"], url_path="fractal-analysis")
    def fractal_analysis_summary(self, request: Request, pk=None, **kwargs) -> Response:
        """Per-config estimator distributions for the study (R5).

        Returns ``{study_id, configs: [{config, estimators}]}`` where
        ``config`` is the sim's parameters dict (keys from
        ``study.parameter_grid.keys()``, values from ``sim.parameters``), and
        ``estimators`` carries raw value arrays + stats for ``rg`` (reads
        ``metrics[fractal_dimension]``), ``bc_legacy`` and ``bc_windowed``.
        """
        study = self.get_object()
        simulations = study.simulations.filter(status="completed").order_by(
            "created_at"
        )
        param_keys = list(study.parameter_grid.keys())

        # Group by config (first-seen order preserved)
        groups: dict[str, dict] = {}
        for sim in simulations:
            config = {key: sim.parameters.get(key) for key in param_keys}
            group_key = json.dumps(config, sort_keys=True, default=str)
            groups.setdefault(group_key, {"config": config, "sims": []})["sims"].append(
                sim
            )

        # #511: a stored-estimator key appears in every config as soon as
        # one completed simulation of the study stores that estimator.
        stored_fe = _stored_fractal_estimators(group["sims"] for group in groups.values())
        fe_keys = [entry for entry in _FE_SUMMARY_KEYS if entry[1] in stored_fe]
        # #512: FRAKTAL medians, same appearance rule.
        fraktal = _fraktal_medians(study, simulations)

        configs = []
        for group in groups.values():
            rg_values: list[float] = []
            bc_legacy_values: list[float] = []
            bc_windowed_values: list[float] = []
            insufficient_levels = 0
            errors = 0
            for sim in group["sims"]:
                metrics = sim.metrics or {}

                rg = metrics.get("fractal_dimension")
                if rg is not None:
                    rg_values.append(float(rg))

                legacy = metrics.get("box_counting") or {}
                if legacy.get("dimension") is not None:
                    bc_legacy_values.append(float(legacy["dimension"]))

                windowed = metrics.get("box_counting_windowed")
                if windowed:
                    win_status = windowed.get("status")
                    if win_status == "ok" and windowed.get("dimension") is not None:
                        bc_windowed_values.append(float(windowed["dimension"]))
                    elif win_status == "insufficient_levels":
                        insufficient_levels += 1
                    elif win_status == "error":
                        errors += 1

            fe_stats: dict[str, Any] = {}
            for key, estimator, field in fe_keys:
                fe_values: list[float] = []
                fe_errors = 0
                for sim in group["sims"]:
                    block = ((sim.metrics or {}).get("fractal_estimators") or {}).get(estimator)
                    if not block:
                        continue
                    value = _fe_value(block, field)
                    if value is None:
                        fe_errors += 1
                    else:
                        fe_values.append(value)
                fe_stats[key] = self._estimator_stats(fe_values, errors=fe_errors)
            if fraktal:
                for key, position in (("fraktal_df", 0), ("fraktal_kf", 1)):
                    fk_values: list[float] = []
                    fk_errors = 0
                    for sim in group["sims"]:
                        medians = fraktal.get(sim.id)
                        if medians is None:
                            continue
                        value = medians[position]
                        if value is None:
                            fk_errors += 1
                        else:
                            fk_values.append(float(value))
                    fe_stats[key] = self._estimator_stats(fk_values, errors=fk_errors)

            partial_simulation_ids = [
                str(sim.id)
                for sim in group["sims"]
                if bool((sim.metrics or {}).get("budget_exhausted", False))
            ]
            configs.append(
                {
                    "config": {
                        **group["config"],
                        "partial_count": len(partial_simulation_ids),
                        "partial_simulation_ids": partial_simulation_ids,
                    },
                    "estimators": {
                        "rg": self._estimator_stats(rg_values),
                        "bc_legacy": self._estimator_stats(bc_legacy_values),
                        "bc_windowed": self._estimator_stats(
                            bc_windowed_values,
                            insufficient_levels=insufficient_levels,
                            errors=errors,
                        ),
                        **fe_stats,
                    },
                }
            )

        return Response(
            {
                "study_id": str(study.id),
                "configs": configs,
            }
        )

    @action(detail=True, methods=["get"], url_path="export")
    def export_csv(self, request: Request, pk=None, **kwargs) -> HttpResponse:
        """Export batch study results as CSV.

        Includes:
        - Base simulation data and metrics
        - Sintering columns if sintering_config is set
        - Box-counting columns if include_box_counting is enabled
        - Coordination columns: Coord_Mode and Coord_Max (appended at end)
        """
        study = self.get_object()
        simulations = study.simulations.filter(status="completed").order_by(
            "created_at"
        )

        # R6 header gate (B5): STUDY-level — any completed row carrying a
        # windowed block turns the BC_Win_* columns on, regardless of the
        # current include_box_counting flag. A legacy-only study stays
        # byte-identical to pre-change.
        has_windowed = any(
            (sim.metrics or {}).get("box_counting_windowed") for sim in simulations
        )
        # #511: one column group per estimator some completed simulation stores.
        stored_fe = _stored_fractal_estimators([simulations])
        fe_columns = [entry for entry in _FE_CSV_COLUMNS if entry[0] in stored_fe]
        # #512: FRAKTAL medians, same appearance rule.
        fraktal = _fraktal_medians(study, simulations)

        # Apply user CSV locale prefs (T16). Anonymous callers and fixtures
        # that don't set profile fields fall through to US defaults.
        decimal, delimiter = _get_user_csv_locale(request)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=delimiter)

        def wrow(row: list[Any]) -> None:
            _write_localized_row(writer, row, decimal)

        # Determine all parameter keys from the grid
        param_keys = list(study.parameter_grid.keys())

        # Build header row. Rg and primary-particle radius are both in nm at
        # the read boundary via the schema-v1/v2 shim; the column names carry
        # the unit so consumers can identify them without a separate Unit
        # column. ``radius_nm`` (T16) is the per-row primary-particle radius
        # (``diameter/2``) — additive, per-sim scaling.
        header = (
            ["Simulation ID", "Name", "Seed"]
            + param_keys
            + [
                "Df",
                "Df_std",
                "kf",
                "Rg_nm",
                "radius_nm",
                "Porosity",
                "Coord_Mean",
                "Coord_Std",
                "Anisotropy",
                "Asphericity",
                "Acylindricity",
                "Execution_ms",
                "Coord_Mode",
                "Coord_Max",
            ]
        )

        # Add sintering columns if configured
        if study.sintering_config:
            header.extend(["Sintering_Type", "Sintering_Coeff"])

        # Add box-counting columns if enabled
        if study.include_box_counting:
            header.extend(["BC_Df", "BC_R2", "BC_StdError", "BC_Time_ms"])

        # Add windowed box-counting columns (R6): gated by a recorded windowed
        # run at study level, NOT by include_box_counting — a study with the
        # flag toggled off after a windowed run keeps its BC_Win_* header.
        if has_windowed:
            header.extend(
                [
                    "BC_Win_Df",
                    "BC_Win_R2",
                    "BC_Win_StdError",
                    "BC_Win_Time_ms",
                    "BC_Win_Delta",
                    "BC_Win_Status",
                ]
            )

        for _estimator, columns in fe_columns:
            header.extend(name for name, _field, _fmt in columns)
        if fraktal:
            header.extend(["Fraktal_Df", "Fraktal_kf"])

        header.append("Partial")
        wrow(header)

        # Data rows
        for sim in simulations:
            if sim.metrics:
                # Per-row nm scaling: shim resolves v1 vs v2 per sim so a
                # mixed-version batch produces correct values throughout.
                rg_scale_nm = get_scale_factor_nm(sim.parameters)
                rg_nm = sim.metrics.get("radius_of_gyration", 0) * rg_scale_nm
                # Physical primary-particle radius is independent from an explicit
                # engine→nm scale (nm imports carry scale_nm=1 with diameter=2r).
                radius_nm = get_primary_particle_diameter_nm(sim.parameters) / 2.0
                row = (
                    [
                        str(sim.id),
                        sim.name or "",
                        sim.seed,
                    ]
                    + [sim.parameters.get(key, "") for key in param_keys]
                    + [
                        f"{sim.metrics.get('fractal_dimension', 0):.4f}",
                        f"{sim.metrics.get('fractal_dimension_std', 0):.4f}",
                        f"{sim.metrics.get('prefactor', 0):.4f}",
                        f"{rg_nm:.4f}",
                        f"{radius_nm:.4f}",
                        f"{sim.metrics.get('porosity', 0):.4f}",
                        f"{sim.metrics.get('coordination', {}).get('mean', 0):.4f}",
                        f"{sim.metrics.get('coordination', {}).get('std', 0):.4f}",
                        f"{sim.metrics.get('anisotropy', 0):.4f}",
                        f"{sim.metrics.get('asphericity', 0):.6f}",
                        f"{sim.metrics.get('acylindricity', 0):.6f}",
                        sim.execution_time_ms or 0,
                        # Coord_Mode: smallest of modes if multimodal (R6 contract)
                        self._compute_coord_mode(sim.metrics),
                        self._compute_coord_max(sim.metrics),
                    ]
                )

                # Add sintering data if configured
                if study.sintering_config:
                    row.extend(
                        [
                            sim.parameters.get("sintering_type", "fixed"),
                            f"{sim.parameters.get('sintering_coeff', 1.0):.3f}",
                        ]
                    )

                # Add box-counting data if enabled
                if study.include_box_counting:
                    bc = sim.metrics.get("box_counting", {})
                    row.extend(
                        [
                            f"{bc.get('dimension', 0):.4f}",
                            f"{bc.get('r_squared', 0):.4f}",
                            f"{bc.get('std_error', 0):.6f}",
                            bc.get("execution_time_ms", 0),
                        ]
                    )

                # Add windowed box-counting data (R6): rows without a windowed
                # block emit empty cells; BC_Win_Delta only when the row's
                # windowed status is ok.
                if has_windowed:
                    windowed_block = sim.metrics.get("box_counting_windowed")
                    if windowed_block:
                        win_status = windowed_block.get("status")
                        win_dimension = windowed_block.get("dimension")
                        win_delta = ""
                        if win_status == "ok" and win_dimension is not None:
                            legacy_block = sim.metrics.get("box_counting") or {}
                            if legacy_block.get("dimension") is not None:
                                win_delta = (
                                    f"{win_dimension - legacy_block['dimension']:.4f}"
                                )
                        row.extend(
                            [
                                f"{win_dimension:.4f}"
                                if win_dimension is not None
                                else "",
                                (
                                    f"{windowed_block['r_squared']:.4f}"
                                    if windowed_block.get("r_squared") is not None
                                    else ""
                                ),
                                (
                                    f"{windowed_block['std_error']:.6f}"
                                    if windowed_block.get("std_error") is not None
                                    else ""
                                ),
                                windowed_block.get("execution_time_ms", 0),
                                win_delta,
                                win_status or "",
                            ]
                        )
                    else:
                        row.extend(["", "", "", "", "", ""])

                stored_blocks = sim.metrics.get("fractal_estimators") or {}
                for estimator, columns in fe_columns:
                    fe_block = stored_blocks.get(estimator) or {}
                    for _name, field, fmt in columns:
                        fe_value = _fe_value(fe_block, field)
                        row.append(format(fe_value, fmt) if fe_value is not None else "")
                if fraktal:
                    medians = fraktal.get(sim.id, (None, None))
                    row.extend(format(v, ".4f") if v is not None else "" for v in medians)

                row.append(
                    str(bool((sim.metrics or {}).get("budget_exhausted", False))).lower()
                )
                wrow(row)

        output.seek(0)
        response = HttpResponse(output.read(), content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{study.id}_results.csv"'
        )
        return response

    @action(detail=True, methods=["post"], url_path="run-box-counting")
    def run_box_counting(self, request: Request, pk=None, **kwargs) -> Response:
        """Run box-counting analysis on all completed simulations in the study.

        This can be used to run box-counting after simulations are complete,
        even if include_box_counting was not enabled initially.

        Request body (optional):
        - points_per_sphere: int (default: 100)
        - precision: int (default: 18)
        - windowed: bool (optional) — overrides the study's persisted flag
          for this run AND is persisted (explicit values win; absence
          preserves — R1.3)
        - force: bool (optional, default False) — re-run sims that already
          hold a legacy block; accepted but NEVER persisted (M5/R2.3)

        Work set ≤ 30 → runs synchronously (full per-sim summary in the
        response, as today); > 30 → 202 with a Celery task id (R3, design D5).
        """
        from rest_framework.exceptions import ValidationError as DRFValidationError

        from .serializers import validate_box_counting_params_dict
        from .tasks import (
            BC_ASYNC_THRESHOLD,
            run_box_counting_async,
            run_box_counting_for_study,
        )

        study = self.get_object()

        body = request.data if isinstance(request.data, dict) else {}

        # `force` is accepted in the body but never persisted (R1/R2.3): pop
        # it before the shared key validation, which enforces the persisted
        # shape {points_per_sphere, precision, windowed} (R1.2). JD-B-001
        # (ledger 1b7fb42e): unlike `windowed` (validated inside the shared
        # dict gate), force must be type-checked here — bool("false") is
        # truthy, so a JSON string "false" would silently force a re-run
        # and overwrite existing blocks, or flip a matching recovery into
        # a supersede, instead of failing like the sibling key does.
        raw_force = body.get("force", False)
        if raw_force is not None and not isinstance(raw_force, bool):
            return Response(
                {"error": "force must be a boolean"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        force = bool(raw_force)
        body_wo_force = {k: v for k, v in body.items() if k != "force"}

        # Get parameters from request
        points_per_sphere = body_wo_force.get("points_per_sphere", 100)
        precision = body_wo_force.get("precision", 18)
        windowed = body_wo_force.get("windowed")

        try:
            points_per_sphere = int(points_per_sphere)
            precision = int(precision)
        except (ValueError, TypeError):
            return Response(
                {"error": "Invalid parameters"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        points_per_sphere_explicit = "points_per_sphere" in body_wo_force
        precision_explicit = "precision" in body_wo_force
        windowed_explicit = windowed is not None
        # `force` is never persisted, but it does change what a run executes,
        # so an explicit value still conflicts with a stored payload.
        force_explicit = "force" in body

        # Shared validation with the study serializer (R1.2): the FULL body
        # (minus `force`) is validated against the persisted shape — unknown
        # keys are rejected naming the offending key; ranges and windowed
        # bool-ness too. Coerced numerics are substituted so string inputs
        # pass the range check.
        try:
            candidate_params = dict(body_wo_force)
            candidate_params["points_per_sphere"] = points_per_sphere
            candidate_params["precision"] = precision
            validate_box_counting_params_dict(candidate_params)
        except DRFValidationError as exc:
            detail = exc.detail
            message = detail[0] if isinstance(detail, list) and detail else detail
            return Response(
                {"error": str(message)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Precedence (R1): request body > study.box_counting_params.windowed
        # > absent. Explicit values win and are persisted; absence preserves
        # the stored flag (B2).
        study_params = (
            study.box_counting_params
            if isinstance(study.box_counting_params, dict)
            else {}
        )
        persisted_params: dict = {
            "points_per_sphere": points_per_sphere,
            "precision": precision,
        }
        if windowed is not None:
            persisted_params["windowed"] = windowed
        elif "windowed" in study_params:
            persisted_params["windowed"] = study_params["windowed"]
        effective_windowed = bool(persisted_params.get("windowed", False))

        # Work set: completed simulations WITH geometry — the same filter as
        # the processing loop (R3, spec-review M8). Geometry-less sims do NOT
        # count toward the sync/async boundary.
        total = study.simulations.filter(
            status="completed",
            geometry__isnull=False,
        ).count()

        reserved_task_id: str | None = None
        dispatch_payload: dict[str, Any] | None = None
        publisher_lease_started_at: Any = None
        recovered_dispatch = False
        previous_include_box_counting = study.include_box_counting
        previous_box_counting_params = study.box_counting_params
        previous_dispatch = (
            study.box_counting_task_id,
            study.box_counting_task_state,
            study.box_counting_task_payload,
            study.box_counting_task_reserved_at,
        )

        with transaction.atomic():
            locked_study = ParametricStudy.objects.select_for_update().get(pk=study.pk)
            if (
                windowed is None
                and isinstance(locked_study.box_counting_params, dict)
                and "windowed" in locked_study.box_counting_params
            ):
                persisted_params["windowed"] = locked_study.box_counting_params[
                    "windowed"
                ]
                effective_windowed = bool(persisted_params["windowed"])

            # T18: the durable row is the sole admission authority. Only its
            # state and `box_counting_task_reserved_at` decide in-flight-ness;
            # no result-backend read participates here (R1), except the one
            # bridging case below for a claim carrying no lease timestamp at
            # all (pre-T18 deploy window, R6).
            durable_task_id = locked_study.box_counting_task_id
            durable_state = locked_study.box_counting_task_state
            stored_payload = locked_study.box_counting_task_payload
            reserved_at = locked_study.box_counting_task_reserved_at
            now = timezone.now()
            # JD-B-001: pristine locked-row snapshot for every rollback
            # below — captured BEFORE any retirement, so a failed
            # reservation or broker publish for the fresh recovery id
            # restores the expired claim itself (retryable recovery with
            # its stored payload), not merely the `cancelled` tombstone.
            previous_include_box_counting = locked_study.include_box_counting
            previous_box_counting_params = locked_study.box_counting_params
            previous_dispatch = (
                locked_study.box_counting_task_id,
                locked_study.box_counting_task_state,
                locked_study.box_counting_task_payload,
                locked_study.box_counting_task_reserved_at,
            )

            if (
                durable_task_id
                and reserved_at is not None
                and durable_state in ("pending", "dispatched", "running")
            ):
                is_running = durable_state == "running"
                # R2 (three phases, each with its own bound — collapsing
                # `pending` into the queued bound is explicitly wrong: it
                # would keep a study blocked for 65 minutes after a
                # publisher crash the 30-second lease resolves in seconds).
                # `pending` means a publisher is reserving and enqueueing
                # right now, which lasts seconds, so it keeps the existing
                # 30-second publisher lease. `dispatched` means the broker
                # accepted the message, which may wait the whole queue, so
                # it expires after the broker's own queue expiry plus grace
                # — Celery discards the message itself by then. `running`
                # expires after the hard runtime plus the same grace —
                # Celery hard-kills the worker by then. All three are
                # derived from the existing settings constants; no
                # composite lease and no result-backend read.
                if durable_state == "pending":
                    lease_seconds = _BC_PENDING_LEASE_SECONDS
                elif is_running:
                    lease_seconds = _BC_RUNNING_LEASE_SECONDS
                else:
                    lease_seconds = _BC_QUEUED_LEASE_SECONDS
                if (now - reserved_at).total_seconds() <= lease_seconds:
                    return _bc_in_flight_response(durable_task_id)

                # Expired. JD-B-001 (product decision, superseding T18
                # R3's same-id reuse): recovery NEVER re-publishes under
                # the original task id. Celery enforces `expires` in the
                # worker main process — `maybe_expire()` adds the expired
                # id to the shared revoked LimitedSet and the strategy
                # drops every later delivery — so after a drained expired
                # original, a same-id republish is silently discarded: the
                # 202 would promise a run nobody executes while the study
                # cycles 409 for the queue lease. An expired claim is
                # therefore always retired below and re-dispatched under a
                # fresh uuid4 id; what differs is only WHICH parameters
                # run. A stored payload that does not conflict with
                # explicitly supplied parameters is recovered (the
                # caller's original intent governs what runs); a running
                # claim is never reused — reusing its id risks a
                # split-brain — and a conflicting claim is superseded by
                # the caller's own parameters (R4).
                can_recover = False
                if (
                    not is_running
                    and isinstance(stored_payload, dict)
                    and all(
                        key in stored_payload
                        for key in (
                            "points_per_sphere",
                            "precision",
                            "windowed",
                            "force",
                        )
                    )
                ):
                    sp_ppsphere = int(stored_payload["points_per_sphere"])
                    sp_precision = int(stored_payload["precision"])
                    sp_windowed = bool(stored_payload["windowed"])
                    sp_force = bool(stored_payload["force"])
                    conflict = (
                        (
                            points_per_sphere_explicit
                            and sp_ppsphere != points_per_sphere
                        )
                        or (precision_explicit and sp_precision != precision)
                        or (windowed_explicit and sp_windowed != windowed)
                        or (force_explicit and sp_force != force)
                    )
                    can_recover = not conflict

                if can_recover:
                    # JD-B-001: the stored payload does not conflict, so
                    # the run's effective parameters are the recovered
                    # ones — the response discloses them, and `recovered`
                    # means "your parameters were recovered and a fresh
                    # run dispatched", never a same-id republish.
                    assert isinstance(stored_payload, dict)
                    recovered_dispatch = True
                    points_per_sphere = int(stored_payload["points_per_sphere"])
                    precision = int(stored_payload["precision"])
                    effective_windowed = bool(stored_payload["windowed"])
                    force = bool(stored_payload["force"])

                # R4/R5 + JD-B-001: retire with a transactional tombstone
                # — every expired claim, recovered or superseded. The
                # matching update wins only if nothing has touched this
                # exact lease since we read it — a concurrent worker claim
                # always refreshes the lease and wins (409). The retired
                # id's result-backend release is best-effort and must
                # never run while this transaction is open, so it is
                # deferred to `transaction.on_commit` and may fail
                # harmlessly: no admission decision depends on it, and the
                # old id may be poisoned worker-side (Celery's `expires`
                # revocation), so its records must never block the fresh
                # dispatch.
                if not _release_bc_db_dispatch(
                    str(study.id),
                    durable_task_id,
                    reserved_at,
                    expected_state=durable_state,
                ):
                    return _bc_in_flight_response(durable_task_id)

                def _release_retired_backend_records(
                    tid: str = durable_task_id,
                ) -> None:
                    _clear_bc_dispatch_reservation(_bc_result_backend(), tid)

                transaction.on_commit(_release_retired_backend_records)
                locked_study.box_counting_task_state = "cancelled"
                locked_study.box_counting_task_reserved_at = None
            elif (
                durable_task_id
                and reserved_at is None
                and durable_state in ("pending", "dispatched", "running")
            ):
                # R6: a durable claim with no lease timestamp at all predates
                # this change's worker (which always stamps one on claim), so
                # it is judged the same way the empty-row bridge below judges
                # a run dispatched before this change: by the legacy marker,
                # bound by the same queue+runtime+grace lifetime and failing
                # closed on an unreadable backend. This guards an existing
                # tracked claim regardless of the new request's size.
                try:
                    marker_task_id = _bc_in_flight_task_id(locked_study)
                except _BCBackendUnavailable:
                    return Response(
                        {"detail": "Unable to verify box-counting run state"},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
                if marker_task_id is not None:
                    return _bc_in_flight_response(marker_task_id)
            elif not durable_task_id and total > BC_ASYNC_THRESHOLD:
                # R6/R7: the durable row is genuinely empty (never dispatched
                # by this change). The sole remaining marker read guards only
                # the same async-sized admission a legacy run could ever have
                # been dispatched under — a synchronous run below the
                # threshold still needs no result backend at all (R7).
                try:
                    marker_task_id = _bc_in_flight_task_id(locked_study)
                except _BCBackendUnavailable:
                    return Response(
                        {"detail": "Unable to verify box-counting run state"},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
                if marker_task_id is not None:
                    return _bc_in_flight_response(marker_task_id)
            # else: `finished`, `cancelled` (supersede/recovery) or
            # `failed` (the worker's own L65 burial tombstone), or an empty
            # row at/under the threshold, never block (R1/R7).

            # JD-B-001: a recovered claim is always re-dispatched
            # asynchronously under a fresh id — the claim being recovered
            # was an async claim — so the 202 can keep disclosing every
            # effective parameter. A brand-new request below the threshold
            # still runs synchronously (R7).
            if recovered_dispatch or total > BC_ASYNC_THRESHOLD:
                reserved_task_id = str(uuid.uuid4())
                dispatch_payload = {
                    "points_per_sphere": points_per_sphere,
                    "precision": precision,
                    "windowed": effective_windowed,
                    "force": force,
                }
                publisher_lease_started_at = timezone.now()
                locked_study.box_counting_task_id = reserved_task_id
                locked_study.box_counting_task_state = "pending"
                locked_study.box_counting_task_payload = dispatch_payload
                locked_study.box_counting_task_reserved_at = (
                    publisher_lease_started_at
                )
            if not recovered_dispatch:
                locked_study.include_box_counting = True
                locked_study.box_counting_params = persisted_params
                update_fields = ["include_box_counting", "box_counting_params"]
                if reserved_task_id is not None:
                    update_fields.extend(
                        [
                            "box_counting_task_id",
                            "box_counting_task_state",
                            "box_counting_task_payload",
                            "box_counting_task_reserved_at",
                        ]
                    )
                locked_study.save(update_fields=update_fields)
            elif reserved_task_id is not None:
                # JD-B-001: a recovery re-dispatch reserves the fresh
                # claim but never rewrites the study's persisted
                # parameters — the recovered payload's values already are
                # the persisted ones.
                locked_study.save(
                    update_fields=[
                        "box_counting_task_id",
                        "box_counting_task_state",
                        "box_counting_task_payload",
                        "box_counting_task_reserved_at",
                    ]
                )

        if reserved_task_id is not None and dispatch_payload is not None:
            result_backend = _bc_result_backend()
            if not _reserve_bc_dispatch(
                result_backend,
                reserved_task_id,
                str(study.id),
                total,
            ):
                _rollback_bc_db_dispatch(
                    str(study.id),
                    reserved_task_id,
                    previous_include_box_counting,
                    previous_box_counting_params,
                    previous_dispatch,
                )
                return Response(
                    {"detail": "Unable to reserve box-counting run"},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            try:
                cast(Any, run_box_counting_async).apply_async(
                    args=(
                        str(study.id),
                        points_per_sphere,
                        precision,
                        effective_windowed,
                        force,
                    ),
                    task_id=reserved_task_id,
                    expires=_BC_QUEUE_MAX_AGE_SECONDS,
                )
            except BaseException:
                if recovered_dispatch:
                    # JD-B-001: on an unambiguous pre-publish failure the
                    # fresh id has no records and no worker can have
                    # claimed it. But `apply_async` raising does NOT prove
                    # the broker never accepted the message — a
                    # connection drop after publish-and-claim races here
                    # too. The rollback matches only this just-written
                    # `pending` row, so when a worker already flipped it
                    # to `running` the update affects zero rows and that
                    # run is live: its records must NOT be terminalized,
                    # or the study would hold an unpollable claim whose
                    # owner records report SUCCESS (audit finding 1).
                    rolled_back = _rollback_bc_db_dispatch(
                        str(study.id),
                        reserved_task_id,
                        previous_include_box_counting,
                        previous_box_counting_params,
                        previous_dispatch,
                    )
                    if rolled_back:
                        _clear_bc_dispatch_reservation(result_backend, reserved_task_id)
                elif _release_bc_db_dispatch(
                    str(study.id), reserved_task_id, publisher_lease_started_at
                ):
                    _clear_bc_dispatch_reservation(result_backend, reserved_task_id)
                raise
            _mark_bc_db_dispatch_published(str(study.id), reserved_task_id)
            if recovered_dispatch:
                # T18 R3 disclosure preserved under the JD-B-001 fresh-id
                # policy: `recovered` means the caller's parameters were
                # recovered and a fresh run dispatched, with the fresh
                # task id disclosed alongside every effective parameter,
                # `force` included.
                return Response(
                    {
                        "task_id": reserved_task_id,
                        "total": total,
                        "recovered": True,
                        "points_per_sphere": points_per_sphere,
                        "precision": precision,
                        "windowed": effective_windowed,
                        "force": force,
                    },
                    status=status.HTTP_202_ACCEPTED,
                )
            return Response(
                {"task_id": reserved_task_id, "total": total},
                status=status.HTTP_202_ACCEPTED,
            )

        results = run_box_counting_for_study(
            str(study.id),
            points_per_sphere,
            precision,
            effective_windowed,
            force,
        )

        return Response(
            {
                "status": "completed",
                "message": f"Box-counting completed: {results['processed']} processed, "
                f"{results['skipped']} skipped (already done), {results['failed']} failed",
                "results": results,
            }
        )

    def box_counting_job_status(self, request: Request, pk=None, **kwargs) -> Response:
        """GET status for an async box-counting run (R3, design D5).

        Maps Celery ``AsyncResult`` state onto the canonical payload
        ``{status: processing|done|failed, progress 0..1, current, total,
        error?}`` (pattern: ``fractal_analysis/views.py`` fraktal_status_view).
        NOT Django cache: LocMemCache is per-process and invisible across the
        Gunicorn workers (spec-review B1/M1).

        Judgment-day fix round A:
        - ``self.get_object()`` runs FIRST (F1/BOLA): the object-permission
          gate (``IsProjectOwnerOrShared``) must reject a cross-project task
          id BEFORE any ``AsyncResult`` metadata is read or echoed.
        - every branch returns the canonical shape (F2); non-terminal Celery
          states (REVOKED/RETRY/...) map to ``failed`` instead of leaking
          verbatim outside the union.
        - a bare ``PENDING`` maps to ``failed`` (JD-B-004): reservation
          stamps PROGRESS meta carrying ``total`` before ``apply_async`` (F2),
          so PENDING can only mean a never-dispatched or expired task id.
        """
        # F1: object-permission gate — must run before touching AsyncResult.
        study = self.get_object()
        task_id = str(kwargs["task_id"])
        if not _bc_task_belongs_to_study(task_id, str(study.id)):
            return Response(
                {"detail": "Not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = AsyncResult(task_id)
        state = result.state
        meta = result.info if isinstance(result.info, dict) else {}

        if state == "PENDING":
            # JD-B-004: Celery reports PENDING for unknown ids too. Dispatch
            # stamps PROGRESS meta right away, so a bare PENDING is a task
            # that was never dispatched (or whose result already expired).
            # Mapping it to `failed` lets the poller terminate instead of
            # spinning on total=0 forever.
            return Response(
                {
                    "status": "failed",
                    "progress": 0.0,
                    "current": 0,
                    "total": 0,
                    "error": "Unknown or never-dispatched task id",
                }
            )
        if state == "PROGRESS":
            return Response(
                {
                    "status": "processing",
                    "progress": float(meta.get("progress", 0.0)),
                    "current": int(meta.get("current", 0)),
                    "total": int(meta.get("total", 0)),
                }
            )
        if state == "SUCCESS":
            data = result.result if isinstance(result.result, dict) else {}
            total = int(data.get("total", 0))
            payload: dict[str, Any] = {
                "status": "done",
                "progress": 1.0,
                "current": total,
                "total": total,
            }
            # JD-B-009: surface the windowed refusal/error counters collected
            # by the run (they live in the task meta as its return value).
            for key in ("windowed_insufficient_levels", "windowed_errors"):
                if key in data:
                    payload[key] = data[key]
            return Response(payload)
        if state == "FAILURE":
            return Response(
                {
                    "status": "failed",
                    "progress": 0.0,
                    "current": int(meta.get("current", 0)),
                    "total": int(meta.get("total", 0)),
                    "error": str(result.info)
                    if result.info is not None
                    else "Unknown error",
                }
            )
        # F2: REVOKED / RETRY / any other state must not leak verbatim
        # outside the union — the frontend poller would spin for 30 minutes
        # with zero feedback. Everything unknown terminates as `failed`.
        return Response(
            {
                "status": "failed",
                "progress": float(meta.get("progress", 0.0)),
                "current": int(meta.get("current", 0)),
                "total": int(meta.get("total", 0)),
                "error": f"Task ended in state {state}",
            }
        )

    @action(  # type: ignore[untyped-decorator]
        detail=True, methods=["post"], url_path="run-box-counting/cancel"
    )
    def cancel_box_counting(
        self,
        request: Request,
        pk: str | None = None,
        **kwargs: Any,
    ) -> Response:
        """Cancel an in-flight async box-counting run for this study (#379).

        The durable row is the sole authority — no result-backend read
        participates in the cancel decision (same constraint as
        admission, R1). Semantics:

        - A live claim (``pending``/``dispatched``/``running``) is retired
          with the same matching-only tombstone the supersede/recovery
          paths use: the UPDATE matches task id + live state + the lease we
          read under the lock, so a concurrent worker claim (which always
          refreshes the lease) wins and the cancel reports the claim still
          in flight instead of clobbering it.
        - The retired task id is revoked AFTER the commit that owns the
          tombstone, best-effort: admission already released the study,
          the worker's claim gate ignores a delivery whose claim was
          retired, and `terminate=True` only for a claim already running
          (a queued delivery is discarded, not signalled).
        - No live claim (``finished``/``cancelled``/``failed`` tombstones,
          or an empty row) is a 409 state, not an error — same shape the
          run endpoint's in-flight answer uses.
        - Ownership keeps the viewset's existing generic semantics via
          `get_object()`; cancel adds no new ownership surface.

        Residual, documented (JD-A-004 of ledger 3d5d3698): the cancel's
        in-flight predicate is deliberately narrower than admission's —
        admission also bridges legacy ``bc-inflight-<study_id>`` marker
        claims (pre-T15 deploy window, rows with no usable lease), and
        those are NOT cancellable here: their marker is usually undatable,
        so a cancel cannot know what to retire. A study in that window
        answers 409 in-flight to a run and 409 nothing-in-flight to a
        cancel; the lease (or an operator) resolves it.
        """
        study = self.get_object()

        with transaction.atomic():
            locked_study = ParametricStudy.objects.select_for_update().get(
                pk=study.pk
            )
            durable_task_id = locked_study.box_counting_task_id
            durable_state = locked_study.box_counting_task_state
            reserved_at = locked_study.box_counting_task_reserved_at

            if not durable_task_id or durable_state not in (
                "pending",
                "dispatched",
                "running",
            ):
                return Response(
                    {
                        "detail": "No box-counting run is in flight for this study"
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            # Matching-only retirement — the same helper the
            # supersede/recovery paths use, so a concurrent winner (a
            # worker claim refreshing the lease) makes this a no-op and
            # the cancel reports the claim still in flight.
            if not _release_bc_db_dispatch(
                str(locked_study.id),
                durable_task_id,
                reserved_at,
                expected_state=durable_state,
            ):
                return _bc_in_flight_response(durable_task_id)

            def _revoke_retired_delivery(
                tid: str = durable_task_id,
                terminate: bool = durable_state == "running",
            ) -> None:
                # Revoke first (best-effort): a running claim gets the
                # terminate signal, a queued one is discarded at the
                # worker's claim gate. Then clear the retired id's
                # result-backend records — the same release the supersede
                # path defers (JD-A-002/JD-B-001 of ledger 3d5d3698):
                # `_reserve_bc_dispatch` stamped a PROGRESS stub for this
                # id, and a stub that survives the cancel would keep the
                # status poller answering `processing` (or `failed`/REVOKED
                # if the revoke landed) for a run the user cancelled. With
                # the records gone, the status read maps the bare PENDING
                # to the terminal `failed` union the poller already stops
                # on. Both steps are best-effort for the same reason as the
                # supersede release: admission already released the study,
                # and no decision depends on them.
                try:
                    result = AsyncResult(tid)
                    result.revoke(terminate=terminate)
                except Exception:  # noqa: BLE001 — revoke is best-effort
                    logger.warning(
                        "box-counting cancel revoke failed for task %s",
                        tid,
                        exc_info=True,
                    )
                try:
                    _clear_bc_dispatch_reservation(_bc_result_backend(), tid)
                except Exception:  # noqa: BLE001 — cleanup is best-effort
                    logger.debug(
                        "box-counting cancel reservation cleanup skipped",
                        exc_info=True,
                    )

            # Registered inside the atomic block and executed after the
            # commit that owns the tombstone — the same deferral shape the
            # supersede path uses for its backend cleanup. Revoke is
            # best-effort: admission already released the study, and the
            # worker's claim gate ignores a delivery whose claim was
            # retired, so the revoke can never block anything.
            transaction.on_commit(_revoke_retired_delivery)

        logger.info(
            "Box-counting run %s cancelled by user for study %s",
            durable_task_id,
            study.id,
        )
        return Response(
            {"status": "cancelled", "task_id": durable_task_id},
            status=status.HTTP_200_OK,
        )

    # ── #511: deferred fractal estimators ──────────────────────────────
    #
    # A lightweight claim of its own (`fractal_estimators_task_*`), never
    # the box-counting one, so both runs can be in flight at once. The row
    # is the only authority: admission and cancel decide under
    # `select_for_update`; a claim past its lease is superseded.

    @action(  # type: ignore[untyped-decorator]
        detail=True, methods=["post"], url_path="run-fractal-estimators"
    )
    def run_fractal_estimators(
        self,
        request: Request,
        pk: str | None = None,
        **kwargs: Any,
    ) -> Response:
        """Compute the study's 3D estimators after the fact (#511).

        Body: `{"estimators": [...], "force": false}`. Names are validated
        as the study field's (#510). A simulation is skipped when every
        asked estimator is already stored, unless `force`. Work set ≤ 30 →
        200 with the summary; > 30 → 202 with a Celery task id.
        """
        from .services.fractal_estimators import (
            ESTIMATOR_NAMES,
            validate_estimator_names,
        )
        from .tasks import (
            BC_ASYNC_THRESHOLD,
            run_fractal_estimators_async,
            run_fractal_estimators_for_study,
        )

        study = self.get_object()
        body = request.data if isinstance(request.data, dict) else {}

        raw_force = body.get("force", False)
        if raw_force is not None and not isinstance(raw_force, bool):
            return Response(
                {"error": "force must be a boolean"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        force = bool(raw_force)
        try:
            names = validate_estimator_names(body.get("estimators", []))
        except ValueError as exc:
            # The shared validator names the study field; this body calls it
            # `estimators`.
            message = str(exc).replace("fractal_estimators must", "estimators must")
            return Response({"error": message}, status=status.HTTP_400_BAD_REQUEST)
        # Storage order, whatever order the request used.
        names = [name for name in ESTIMATOR_NAMES if name in names]
        if not names:
            return Response(
                {"error": "estimators must name at least one fractal estimator"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        total = study.simulations.filter(
            status="completed", geometry__isnull=False
        ).count()
        task_id = ""
        with transaction.atomic():
            locked = ParametricStudy.objects.select_for_update().get(pk=study.pk)
            if _fe_claim_is_live(locked, timezone.now()):
                return Response(
                    {
                        "detail": "A fractal-estimators run is already in flight for this study",
                        "task_id": locked.fractal_estimators_task_id,
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            if total > BC_ASYNC_THRESHOLD:
                task_id = str(uuid.uuid4())
                locked.fractal_estimators_task_id = task_id
                locked.fractal_estimators_task_state = "dispatched"
                locked.fractal_estimators_task_payload = {
                    "estimators": names,
                    "force": force,
                    "total": total,
                }
                locked.fractal_estimators_task_reserved_at = timezone.now()
                locked.save(update_fields=_FE_CLAIM_FIELDS)

        if not task_id:
            results = run_fractal_estimators_for_study(str(study.id), names, force)
            return Response(
                {
                    "status": "completed",
                    "message": f"Fractal estimators completed: {results['processed']} processed, "
                    f"{results['skipped']} skipped (already done), {results['failed']} failed",
                    "results": results,
                }
            )

        try:
            run_fractal_estimators_async.apply_async(
                args=(str(study.id), names, force),
                task_id=task_id,
                expires=_FE_QUEUE_MAX_AGE_SECONDS,
            )
        except Exception:  # noqa: BLE001 - any broker error must release the study
            logger.warning("fractal-estimators dispatch failed", exc_info=True)
            ParametricStudy.objects.filter(
                pk=study.pk,
                fractal_estimators_task_id=task_id,
                fractal_estimators_task_state="dispatched",
            ).update(
                fractal_estimators_task_state="failed",
                fractal_estimators_task_reserved_at=None,
            )
            return Response(
                {"error": "Could not dispatch the fractal-estimators run"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {"task_id": task_id, "total": total},
            status=status.HTTP_202_ACCEPTED,
        )

    @action(  # type: ignore[untyped-decorator]
        detail=True, methods=["get"], url_path="run-fractal-estimators/status"
    )
    def fractal_estimators_job_status(
        self,
        request: Request,
        pk: str | None = None,
        **kwargs: Any,
    ) -> Response:
        """Status of the study's deferred fractal-estimators run (#511).

        Same payload as the box-counting status — `{status, progress,
        current, total, error?}` — plus `task_id`; `status` is one of
        `processing`, `done`, `failed`, `cancelled`. `?task_id=` names the
        run asked about; a run the row no longer names is a 404.
        """
        study = self.get_object()
        task_id = study.fractal_estimators_task_id
        asked = request.query_params.get("task_id")
        if not task_id or (asked and asked != task_id):
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        state = study.fractal_estimators_task_state
        total = int((study.fractal_estimators_task_payload or {}).get("total", 0))
        payload: dict[str, Any] = {
            "task_id": task_id,
            "status": "processing",
            "progress": 0.0,
            "current": 0,
            "total": total,
        }
        result = AsyncResult(task_id)

        if state in _FE_LIVE_STATES and not _fe_claim_is_live(study, timezone.now()):
            payload.update(status="failed", error="The run did not finish within its lease")
        elif state == "running":
            meta = result.info if result.state == "PROGRESS" and isinstance(result.info, dict) else {}
            payload.update(
                progress=float(meta.get("progress", 0.0)),
                current=int(meta.get("current", 0)),
                total=int(meta.get("total", total)),
            )
        elif state == "finished":
            data = result.result if result.state == "SUCCESS" and isinstance(result.result, dict) else {}
            total = int(data.get("total", total))
            payload.update(status="done", progress=1.0, current=total, total=total)
            for key in ("processed", "skipped", "failed"):
                if key in data:
                    payload[key] = data[key]
        elif state == "cancelled":
            payload.update(status="cancelled")
        elif state == "failed":
            error = str(result.info) if result.state == "FAILURE" and result.info else "The run failed"
            payload.update(status="failed", error=error)
        return Response(payload)

    @action(  # type: ignore[untyped-decorator]
        detail=True, methods=["post"], url_path="run-fractal-estimators/cancel"
    )
    def cancel_fractal_estimators(
        self,
        request: Request,
        pk: str | None = None,
        **kwargs: Any,
    ) -> Response:
        """Cancel the study's in-flight fractal-estimators run (#511).

        A live claim is retired as `cancelled` under the row lock; the task
        is revoked after the commit (`terminate` only when it is running).
        The worker's claim gate ignores a retired delivery and its finish
        is fenced on a live state, so the tombstone wins. No live claim is
        a 409.
        """
        study = self.get_object()
        with transaction.atomic():
            locked = ParametricStudy.objects.select_for_update().get(pk=study.pk)
            if not _fe_claim_is_live(locked, timezone.now()):
                return Response(
                    {"detail": "No fractal-estimators run is in flight for this study"},
                    status=status.HTTP_409_CONFLICT,
                )
            task_id = locked.fractal_estimators_task_id
            terminate = locked.fractal_estimators_task_state == "running"
            locked.fractal_estimators_task_state = "cancelled"
            locked.fractal_estimators_task_reserved_at = None
            locked.save(update_fields=_FE_CLAIM_FIELDS)

            def _revoke() -> None:
                try:
                    AsyncResult(task_id).revoke(terminate=terminate)
                except Exception:  # noqa: BLE001 - the tombstone already released the study
                    logger.warning("fractal-estimators revoke failed", exc_info=True)

            transaction.on_commit(_revoke)
        return Response({"status": "cancelled", "task_id": task_id})

    @action(detail=True, methods=["post"], url_path="export-projections")
    def export_projections(self, request: Request, pk=None, **kwargs) -> Response:
        """Batch export projections for multiple simulations in a study.

        POST body:
        {
            "simulation_ids": ["uuid1", "uuid2", ...],
            "mode": "grid" | "fibonacci" | "legacy",
            "config": { mode-specific params }
        }

        Returns 202 with {job_id, status: "queued", total_sims}.
        """
        serializer = BatchProjectionExportRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        sim_ids = [str(uid) for uid in data["simulation_ids"]]
        mode = data["mode"]
        config = data["config"]

        # Validate sim IDs belong to this study
        study = self.get_object()
        study_sim_ids = set(
            str(sid) for sid in study.simulations.values_list("id", flat=True)
        )
        foreign = [sid for sid in sim_ids if sid not in study_sim_ids]
        if foreign:
            return Response(
                {"detail": f"Some simulation_ids do not belong to study {study.id}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Dispatch async task
        from .tasks import build_batch_projections_zip

        task = build_batch_projections_zip.delay(
            study_id=str(study.id),
            simulation_ids=sim_ids,
            mode=mode,
            config=config,
        )

        return Response(
            {
                "job_id": task.id,
                "status": "queued",
                "total_sims": len(sim_ids),
            },
            status=status.HTTP_202_ACCEPTED,
        )


# ============================================================================
# Projection async polling + download (R6)
# ============================================================================

from celery.result import AsyncResult  # noqa: E402
from rest_framework.decorators import api_view, permission_classes  # noqa: E402

# ============================================================================
# Box-counting async run helpers (R3/D5 — judgment-day fix round A)
# ============================================================================

#: Celery result-backend keys; Django's LocMemCache is process-local.
#: `_BC_INFLIGHT_PREFIX` is read ONLY by `_bc_in_flight_task_id` (T18 R6's
#: sole remaining marker read, for the pre-T18 deploy-window bridge) and is
#: never written by a new dispatch; `_BC_OWNER_PREFIX` is the preserved
#: status-ownership record read by `_bc_task_belongs_to_study` (R7).
# #511: how stored estimator blocks surface — summary key → (block, field),
# CSV column → (field, format). Storage order; no estimator is ranked.
_FE_SUMMARY_KEYS: list[tuple[str, str, str]] = [
    ("ph0", "ph0", "dimension"),
    ("ahlfors_Q", "ahlfors", "Q"),
    ("ahlfors_regularity_ratio", "ahlfors", "regularity_ratio"),
    ("correlation", "correlation", "dimension"),
    ("sandbox", "sandbox", "dimension"),
    ("lacunarity_mean", "lacunarity", "lacunarity_mean"),
]
_FE_CSV_COLUMNS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("ph0", [("PH0_Df", "dimension", ".4f"), ("PH0_StdError", "dimension_stderr", ".6f")]),
    ("ahlfors", [("Ahlfors_Q", "Q", ".4f"), ("Ahlfors_Ratio", "regularity_ratio", ".4f")]),
    ("correlation", [("Corr_Df", "dimension", ".4f")]),
    ("sandbox", [("Sandbox_Df", "dimension", ".4f")]),
    ("lacunarity", [("Lacunarity_Mean", "lacunarity_mean", ".4f")]),
]


def _fraktal_medians(study: Any, simulations: Any) -> dict[Any, tuple[float | None, float | None]]:
    """#512: median Df/kf of each simulation's latest finished FRAKTAL batch.

    For the study's ``fraktal_config`` only (a batch made before #512 counts
    on its algorithm): a study without one shows no FRAKTAL, so batches of
    different configurations are never mixed. Simulations without such a
    batch are absent.
    """
    from apps.fractal_analysis.services.simulation_batches import (
        latest_finished_batches,
        medians_by_batch,
    )

    cfg = study.fraktal_config if isinstance(study.fraktal_config, dict) else None
    if not cfg:
        return {}
    ids = [sim.id for sim in simulations]
    found = latest_finished_batches(
        ids, algorithm=cfg["algorithm"], mode=cfg["mode"], config=cfg["config"]
    )
    medians = medians_by_batch(found.values())
    return {sim_id: medians[batch.id] for sim_id, batch in found.items()}


def _stored_fractal_estimators(groups: Any) -> set[str]:
    """Names some simulation of these groups stores a block for."""
    return {
        name
        for sims in groups
        for sim in sims
        for name in ((sim.metrics or {}).get("fractal_estimators") or {})
    }


def _fe_value(block: dict[str, Any], field: str) -> float | None:
    """The block's number, or None for a refusal or a missing value."""
    if not block.get("measured"):
        return None
    value = block.get(field)
    return float(value) if isinstance(value, int | float) else None


_FE_LIVE_STATES = ("dispatched", "running")
_FE_QUEUE_MAX_AGE_SECONDS = 60 * 60
_FE_GRACE_SECONDS = 5 * 60
_FE_CLAIM_FIELDS = [
    "fractal_estimators_task_id",
    "fractal_estimators_task_state",
    "fractal_estimators_task_payload",
    "fractal_estimators_task_reserved_at",
]


def _fe_claim_is_live(study: ParametricStudy, now: Any) -> bool:
    """A `dispatched` or `running` claim inside its lease (#511).

    Queued: the message's own expiry plus a grace; running: the Celery hard
    limit plus a grace. Past it, admission supersedes the claim.
    """
    if study.fractal_estimators_task_state not in _FE_LIVE_STATES:
        return False
    reserved = study.fractal_estimators_task_reserved_at
    if reserved is None:
        return False
    if study.fractal_estimators_task_state == "dispatched":
        lease = _FE_QUEUE_MAX_AGE_SECONDS + _FE_GRACE_SECONDS
    else:
        lease = int(settings.CELERY_TASK_TIME_LIMIT) + _FE_GRACE_SECONDS
    return bool((now - reserved).total_seconds() < lease)


_BC_INFLIGHT_PREFIX = "bc-inflight-"
_BC_OWNER_PREFIX = "bc-owner-"
_BC_QUEUE_MAX_AGE_SECONDS = 60 * 60
_BC_EXECUTION_HARD_LIMIT_SECONDS = int(settings.CELERY_TASK_TIME_LIMIT)
_BC_GRACE_SECONDS = 5 * 60
#: T18 R2 — three phases, three independent bounds (NOT a composite): a
#: `pending` row means a publisher is reserving and enqueueing right now,
#: which lasts seconds, so it keeps the pre-T18 30-second publisher lease.
#: Collapsing `pending` into the queued bound below is explicitly wrong:
#: it would keep a study blocked for 65 minutes after a publisher crash
#: this lease resolves in seconds.
_BC_PENDING_LEASE_SECONDS = 30
#: T18 R2 — a queued claim (`dispatched`) outlives the broker's own queue
#: expiry (Celery itself discards an older message) plus grace.
_BC_QUEUED_LEASE_SECONDS = _BC_QUEUE_MAX_AGE_SECONDS + _BC_GRACE_SECONDS
#: T18 R2 — a `running` claim outlives the hard execution limit (Celery
#: itself hard-kills a worker still running past it) plus the same grace.
#: This replaces the single composite 7,500-second lease, which only
#: existed because a bare marker could not distinguish the two phases.
_BC_RUNNING_LEASE_SECONDS = _BC_EXECUTION_HARD_LIMIT_SECONDS + _BC_GRACE_SECONDS
#: Sole remaining purpose (T18 R6): bound a pre-T18 legacy marker's OWN
#: staleness for the deploy-window bridge. Not a durable-row admission
#: lease — those are the two phase leases above.
_BC_LEGACY_MARKER_STALE_AFTER_SECONDS = (
    _BC_QUEUE_MAX_AGE_SECONDS
    + _BC_EXECUTION_HARD_LIMIT_SECONDS
    + _BC_GRACE_SECONDS
)


class _BCBackendUnavailable(RuntimeError):
    """The cross-process reservation state could not be read safely."""


def _bc_in_flight_response(task_id: str) -> Response:
    return Response(
        {
            "detail": "A box-counting run is already in flight for this study",
            "task_id": task_id,
        },
        status=status.HTTP_409_CONFLICT,
    )


def _bc_result_backend() -> Any:
    from .tasks import run_box_counting_async

    return cast(Any, run_box_counting_async).backend


def _clear_bc_dispatch_reservation(backend: Any, task_id: str) -> None:
    """Best-effort release of a task's status-ownership records. T18
    removed `bc-inflight-<study_id>` as something a new dispatch ever
    writes (R8), so there is nothing study-scoped left to clear here —
    only the preserved per-task progress stub and owner record (R7). A
    failure here is swallowed: no admission decision depends on it (R5).
    """
    for result_id in (f"{_BC_OWNER_PREFIX}{task_id}", task_id):
        try:
            backend.store_result(result_id, None, state="SUCCESS")
        except Exception:  # noqa: BLE001 — cleanup must not hide root failure
            logger.debug("box-counting reservation cleanup skipped", exc_info=True)


def _release_bc_db_dispatch(
    study_id: str,
    task_id: str,
    reserved_at: Any,
    *,
    expected_state: str = "pending",
) -> bool:
    """Matching-only retirement of a claim to a `cancelled` tombstone.
    Matches only the exact lease we read: any legitimate transition
    (a worker claim always refreshes the lease per T18 R2) changes
    `box_counting_task_reserved_at`, so a concurrent winner always makes
    this a no-op instead of clobbering their claim.
    """
    updated = ParametricStudy.objects.filter(
        pk=study_id,
        box_counting_task_id=task_id,
        box_counting_task_state=expected_state,
        box_counting_task_reserved_at=reserved_at,
    ).update(
        box_counting_task_state="cancelled",
        box_counting_task_reserved_at=None,
    )
    return updated == 1


def _rollback_bc_db_dispatch(
    study_id: str,
    task_id: str,
    include_box_counting: bool,
    box_counting_params: Any,
    previous_dispatch: tuple[Any, Any, Any, Any],
) -> bool:
    """Restore the just-written `pending` row to the expired claim the
    atomic block retired. Returns whether the rollback happened: a zero-
    row update means a worker already claimed the task (state flipped to
    `running`), and that run's records must be left untouched."""
    updated = ParametricStudy.objects.filter(
        pk=study_id,
        box_counting_task_id=task_id,
        box_counting_task_state="pending",
    ).update(
        include_box_counting=include_box_counting,
        box_counting_params=box_counting_params,
        box_counting_task_id=previous_dispatch[0],
        box_counting_task_state=previous_dispatch[1],
        box_counting_task_payload=previous_dispatch[2],
        box_counting_task_reserved_at=previous_dispatch[3],
    )
    return updated == 1


def _mark_bc_db_dispatch_published(study_id: str, task_id: str) -> None:
    """T18 R2: stamp `box_counting_task_reserved_at` again when the
    dispatch is marked published, so the dispatched phase is timed from
    its own start rather than inheriting the reservation timestamp. The
    filter matches either queued state (`pending` for a brand-new
    dispatch or a JD-B-001 recovery's fresh claim, `dispatched` if a
    concurrent publish mark already landed) so both paths restart the
    same clock; a worker that has already claimed the task (state
    `running`) always wins and this becomes a harmless no-op.
    """
    ParametricStudy.objects.filter(
        pk=study_id,
        box_counting_task_id=task_id,
        box_counting_task_state__in=["pending", "dispatched"],
    ).update(
        box_counting_task_state="dispatched",
        box_counting_task_reserved_at=timezone.now(),
    )


def _reserve_bc_dispatch(
    backend: Any,
    task_id: str,
    study_id: str,
    total: int,
) -> bool:
    """Stamp the preserved progress/status-ownership records (R7) for a
    brand-new task id before it is handed to the broker. T18 removes
    `bc-inflight-<study_id>` from this write entirely (R8): admission no
    longer needs it. Every dispatch — brand-new or JD-B-001 recovery —
    now uses a fresh task id with no history, so the terminalizing
    cleanup on a failed write is always safe.
    """
    dispatched_at = time.time()
    records = {
        task_id: {
            "current": 0,
            "total": total,
            "progress": 0.0,
            "dispatched_at": dispatched_at,
        },
        f"{_BC_OWNER_PREFIX}{task_id}": {"task_id": task_id, "study_id": study_id},
    }
    try:
        for result_id, payload in records.items():
            backend.store_result(result_id, payload, state="PROGRESS")
    except Exception:  # noqa: BLE001 — never dispatch without full reservation
        logger.warning("box-counting dispatch reservation failed", exc_info=True)
        _clear_bc_dispatch_reservation(backend, task_id)
        return False
    return True


def _bc_task_belongs_to_study(task_id: str, study_id: str) -> bool:
    try:
        owner = AsyncResult(f"{_BC_OWNER_PREFIX}{task_id}")
        meta = owner.info if isinstance(owner.info, dict) else {}
        return (
            owner.state == "PROGRESS"
            and meta.get("task_id") == task_id
            and meta.get("study_id") == study_id
        )
    except Exception:  # noqa: BLE001 — missing ownership fails closed
        logger.debug("box-counting owner lookup failed", exc_info=True)
        return False


def _bc_in_flight_task_id(study: ParametricStudy) -> str | None:
    """Return the id of a legacy box-counting task in flight for study, per
    the T18 R6 deploy-window bridge. This is the sole remaining
    result-backend read that participates in admission, and only reached
    when the durable row carries no usable lease (R6). Fails closed like
    every other reservation read.
    """
    try:
        marker = AsyncResult(f"{_BC_INFLIGHT_PREFIX}{study.id}")
        if marker.state != "PROGRESS":
            return None
        meta = marker.info if isinstance(marker.info, dict) else {}
        task_id = meta.get("task_id")
        if not task_id or meta.get("study_id") != str(study.id):
            return None
        if AsyncResult(str(task_id)).state in ("SUCCESS", "FAILURE", "REVOKED"):
            return None
        # A worker hard death never runs its ``finally`` release. The task
        # expires after the bounded queue age, so it is safe to release an
        # otherwise nonterminal marker after queue + execution + grace.
        # JD-A-002 (ledger 1b7fb42e): production at the deploy base stamps
        # markers WITHOUT ``dispatched_at`` (that field arrived with the
        # T15-era task-id stub), so the bound must still apply to them —
        # a stranded pre-upgrade marker would otherwise block the study
        # with 409 until CELERY_RESULT_EXPIRES (86,400 s) instead of the
        # 3,900 s this bridge promises. A missing timestamp falls back to
        # the marker's own RESULT creation, which production stamps at
        # dispatch; either clock bounds the same deploy window.
        # JD-A-002 (ledger 1b7fb42e): production markers carry no
        # ``dispatched_at``, so a missing timestamp can never prove the
        # marker fresh. The deploy window this bridge guards lasts
        # minutes (worker-before-web); a marker that cannot be dated
        # is far more likely a stranded pre-upgrade marker than a live
        # one, and refusing it forever (409 until CELERY_RESULT_EXPIRES)
        # is worse than releasing it: admission falls through to the
        # durable row, which is the sole authority anyway.
        dispatched_at = meta.get("dispatched_at")
        if not (
            isinstance(dispatched_at, (int, float))
            and time.time() - float(dispatched_at)
            <= _BC_LEGACY_MARKER_STALE_AFTER_SECONDS
        ):
            return None
        return str(task_id)
    except Exception as exc:  # noqa: BLE001 — reservation must fail closed
        logger.warning("box-counting in-flight marker check failed", exc_info=True)
        raise _BCBackendUnavailable from exc


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def projections_status_view(request: Request, job_id: str) -> Response:
    """GET /api/v1/projections-status/{job_id}/

    Polling endpoint for async projection ZIP builds (R6). Maps Celery
    ``AsyncResult`` state transitions onto the contract shape:

    - ``processing`` — job is pending or mid-render. Includes ``progress``
      (0.0..1.0), ``current`` (projections rendered), and ``total`` fields
      so the UI can drive a progress bar.
    - ``done`` — ZIP is ready. Includes ``download_url`` that points at
      :func:`projections_download_view` for the same ``job_id``.
    - ``failed`` — task raised. Includes ``error`` with the exception text.

    Unknown / never-dispatched job IDs surface as ``processing`` (Celery's
    default ``PENDING`` state) rather than 404 — matches Celery semantics
    where "we don't know this ID" is indistinguishable from "just queued".
    """
    result = AsyncResult(job_id)
    state = result.state

    if state == "PENDING":
        return Response(
            {"status": "processing", "progress": 0.0, "current": 0, "total": 0}
        )
    if state == "PROGRESS":
        meta = result.info if isinstance(result.info, dict) else {}
        resp = {
            "status": "processing",
            "progress": float(meta.get("progress", 0.0)),
            "current": int(meta.get("current", 0)),
            "total": int(meta.get("total", 0)),
        }
        # Batch-specific: surface current_sim_id when present (backward compat:
        # single-sim consumers ignore unknown fields)
        if "current_sim_id" in meta:
            resp["current_sim_id"] = meta["current_sim_id"]
        else:
            resp["current_sim_id"] = None
        return Response(resp)
    if state == "SUCCESS":
        data = result.result if isinstance(result.result, dict) else {}
        return Response(
            {
                "status": "done",
                "download_url": data.get("download_url", ""),
            }
        )
    if state == "FAILURE":
        return Response(
            {
                "status": "failed",
                "error": str(result.info)
                if result.info is not None
                else "Unknown error",
            }
        )
    # Retry / revoked / other lesser-known states fall through here.
    return Response({"status": str(state).lower(), "progress": 0.0})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def projections_download_view(request: Request, job_id: str) -> HttpResponse:
    """GET /api/v1/projections-status/{job_id}/download/

    Streams the completed ZIP back to the client. Reads the ZIP path out
    of the Celery task's success payload (same ``AsyncResult.result`` dict
    surfaced by :func:`projections_status_view`) and serves the file with
    ``application/zip``.
    """
    result = AsyncResult(job_id)
    if result.state != "SUCCESS":
        return Response(
            {"detail": f"Job {job_id} is not complete (state={result.state})"},
            status=status.HTTP_404_NOT_FOUND,
        )

    data = result.result if isinstance(result.result, dict) else {}
    zip_path = data.get("zip_path")
    if not zip_path:
        return Response(
            {"detail": "Completed job has no stored ZIP path"},
            status=status.HTTP_404_NOT_FOUND,
        )

    import os

    if not os.path.exists(zip_path):
        return Response(
            {"detail": "ZIP file missing on disk"},
            status=status.HTTP_404_NOT_FOUND,
        )

    with open(zip_path, "rb") as fp:
        zip_bytes = fp.read()

    # Use download_filename from result dict if present (batch export),
    # fall back to projections_{job_id}.zip (single-sim, backward compat)
    filename = data.get("download_filename", f"projections_{job_id}.zip")

    response = HttpResponse(zip_bytes, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
