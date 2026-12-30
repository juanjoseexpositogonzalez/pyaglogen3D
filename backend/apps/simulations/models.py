"""Simulation models."""

import uuid

from django.db import models


class SimulationAlgorithm(models.TextChoices):
    """Available simulation algorithms."""

    DLA = "dla", "Diffusion-Limited Aggregation"
    CCA = "cca", "Cluster-Cluster Aggregation"
    BALLISTIC = "ballistic", "Ballistic Particle-Cluster"
    BALLISTIC_CC = "ballistic_cc", "Ballistic Cluster-Cluster"
    TUNABLE = "tunable", "Tunable Sticking Probability"
    TUNABLE_CC = "tunable_cc", "Tunable Cluster-Cluster"
    FRACVAL = "fracval", "FracVAL (Polydisperse CC)"
    GCCA = "gcca", "Generalized CCA (Tomchuk)"
    BOX_RFA = "box_rfa", "Box-Counting RFA"
    LIMITING = "limiting", "Limiting Case Geometry"
    IMPORTED = "imported", "Imported Geometry"


class SimulationStatus(models.TextChoices):
    """Simulation execution status."""

    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class Simulation(models.Model):
    """3D particle agglomerate simulation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="simulations",
    )
    name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Optional display name. Auto-generated if not provided.",
    )
    algorithm = models.CharField(
        max_length=20,
        choices=SimulationAlgorithm.choices,
    )
    parameters = models.JSONField(
        help_text="Algorithm-specific parameters (n_particles, sticking_probability, etc.)"
    )
    seed = models.BigIntegerField(help_text="Random seed for reproducibility")
    status = models.CharField(
        max_length=20,
        choices=SimulationStatus.choices,
        default=SimulationStatus.QUEUED,
    )
    # Geometry stored as binary NumPy array (N x 4: x, y, z, radius)
    geometry = models.BinaryField(
        null=True,
        blank=True,
        help_text="NumPy array of particle coordinates and radii",
    )
    metrics = models.JSONField(
        null=True,
        blank=True,
        help_text="Computed metrics: Df, kf, Rg, porosity, coordination, RDF",
    )
    execution_time_ms = models.PositiveIntegerField(null=True, blank=True)
    engine_version = models.CharField(max_length=20, blank=True)
    error_message = models.TextField(blank=True)
    task_id = models.CharField(max_length=50, blank=True, help_text="Celery task ID")
    is_batch = models.BooleanField(
        default=False,
        help_text="True if created as part of a parametric study (batch simulation)",
    )
    seed_type = models.CharField(
        max_length=16,
        default="monomers",
        choices=[
            ("monomers", "Monomers"),
            ("dimers", "Dimers"),
            ("trimers", "Trimers"),
        ],
        verbose_name="Seed type for CC tunable",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "simulations"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "-created_at"]),
            models.Index(fields=["status"]),
            models.Index(fields=["algorithm"]),
        ]

    def __str__(self) -> str:
        if self.name:
            return self.name
        return f"{self.algorithm} - {self.status} ({self.id})"


class ParametricStudy(models.Model):
    """Parametric sweep study containing multiple simulations."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="studies",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    base_algorithm = models.CharField(
        max_length=20,
        choices=SimulationAlgorithm.choices,
    )
    base_parameters = models.JSONField(help_text="Fixed parameters for all simulations")
    parameter_grid = models.JSONField(
        help_text="Parameters to vary: {param_name: [values]}"
    )
    seeds_per_combination = models.PositiveIntegerField(default=1)
    # Limiting cases configuration
    include_limiting_cases = models.BooleanField(
        default=False,
        help_text="Include theoretical extreme parameter combinations",
    )
    limiting_cases_config = models.JSONField(
        null=True,
        blank=True,
        help_text="Configuration: {'include_boundaries': true, 'include_theoretical': true, ...}",
    )
    # Sintering configuration
    sintering_config = models.JSONField(
        null=True,
        blank=True,
        help_text="Sintering params: {'distribution_type': 'fixed'|'uniform'|'normal', ...}",
    )
    # Box-counting configuration
    include_box_counting = models.BooleanField(
        default=False,
        help_text="Run box-counting analysis after each simulation completes",
    )
    box_counting_params = models.JSONField(
        null=True,
        blank=True,
        help_text="Box-counting params: {'points_per_sphere': 100, 'precision': 18}",
    )
    # #510: 3D estimators computed inline after each simulation completes.
    fractal_estimators = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Estimators to compute after each simulation: any of "
            "'ph0', 'ahlfors', 'sandbox', 'correlation', 'lacunarity'"
        ),
    )
    # #512: FRAKTAL queued after each simulation completes.
    fraktal_config = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "FRAKTAL analysis queued after each simulation: "
            "{algorithm, mode, config}, or null for none"
        ),
    )
    box_counting_task_id = models.CharField(
        max_length=255,
        default="",
        blank=True,
        editable=False,
        help_text="Internal durable task id for an async box-counting dispatch",
    )
    box_counting_task_state = models.CharField(
        max_length=20,
        default="",
        blank=True,
        editable=False,
        help_text="Internal async box-counting dispatch state",
    )
    box_counting_task_payload = models.JSONField(
        null=True,
        blank=True,
        editable=False,
        help_text="Internal durable payload for async box-counting recovery",
    )
    box_counting_task_reserved_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
        help_text="Internal publisher lease timestamp for async box-counting",
    )
    # #511: the deferred fractal-estimators run keeps its own claim, so it
    # and a box-counting run can be in flight at once without sharing state.
    fractal_estimators_task_id = models.CharField(
        max_length=255,
        default="",
        blank=True,
        editable=False,
        help_text="Internal task id for a deferred fractal-estimators run",
    )
    fractal_estimators_task_state = models.CharField(
        max_length=20,
        default="",
        blank=True,
        editable=False,
        help_text="Internal deferred fractal-estimators run state",
    )
    fractal_estimators_task_payload = models.JSONField(
        null=True,
        blank=True,
        editable=False,
        help_text="Internal payload of the deferred fractal-estimators run",
    )
    fractal_estimators_task_reserved_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
        help_text="Internal lease timestamp of the deferred fractal-estimators run",
    )
    simulations = models.ManyToManyField(
        Simulation,
        related_name="studies",
        blank=True,
    )
    status = models.CharField(
        max_length=20,
        choices=SimulationStatus.choices,
        default=SimulationStatus.QUEUED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "parametric_studies"
        ordering = ["-created_at"]
        verbose_name_plural = "Parametric studies"

    def __str__(self) -> str:
        return self.name
