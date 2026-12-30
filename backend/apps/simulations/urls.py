"""Simulation URLs."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    ParametricStudyViewSet,
    SimulationViewSet,
    projections_download_view,
    projections_status_view,
)

# Main router for direct simulation access (e.g., geometry download)
router = DefaultRouter()
router.register("simulations", SimulationViewSet, basename="simulation")

urlpatterns = [
    path("", include(router.urls)),
    # Nested project routes for simulations
    path(
        "projects/<uuid:project_pk>/simulations/",
        SimulationViewSet.as_view({"get": "list", "post": "create"}),
        name="project-simulations-list",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/",
        SimulationViewSet.as_view(
            {
                "get": "retrieve",
                "put": "update",
                "patch": "partial_update",
                "delete": "destroy",
            }
        ),
        name="project-simulations-detail",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/geometry/",
        SimulationViewSet.as_view({"get": "geometry"}),
        name="project-simulations-geometry",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/fractal-estimators/",
        SimulationViewSet.as_view({"post": "fractal_estimators"}),
        name="project-simulations-fractal-estimators",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/projection/",
        SimulationViewSet.as_view({"post": "projection"}),
        name="project-simulations-projection",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/projection/batch/",
        SimulationViewSet.as_view({"post": "projection_batch"}),
        name="project-simulations-projection-batch",
    ),
    # Nested project routes for parametric studies
    path(
        "projects/<uuid:project_pk>/studies/",
        ParametricStudyViewSet.as_view({"get": "list", "post": "create"}),
        name="project-studies-list",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/",
        ParametricStudyViewSet.as_view(
            {
                "get": "retrieve",
                "put": "update",
                "patch": "partial_update",
                "delete": "destroy",
            }
        ),
        name="project-studies-detail",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/results/",
        ParametricStudyViewSet.as_view({"get": "results"}),
        name="project-studies-results",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/export/",
        ParametricStudyViewSet.as_view({"get": "export_csv"}),
        name="project-studies-export",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-box-counting/",
        ParametricStudyViewSet.as_view({"post": "run_box_counting"}),
        name="project-studies-run-box-counting",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-box-counting/cancel/",
        ParametricStudyViewSet.as_view({"post": "cancel_box_counting"}),
        name="project-studies-bc-cancel",
    ),
    # #511: the static `status/` and `cancel/` segments carry no task id.
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-fractal-estimators/",
        ParametricStudyViewSet.as_view({"post": "run_fractal_estimators"}),
        name="project-studies-run-fractal-estimators",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-fractal-estimators/status/",
        ParametricStudyViewSet.as_view({"get": "fractal_estimators_job_status"}),
        name="project-studies-fe-status",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-fractal-estimators/cancel/",
        ParametricStudyViewSet.as_view({"post": "cancel_fractal_estimators"}),
        name="project-studies-fe-cancel",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/run-box-counting/<str:task_id>/",
        ParametricStudyViewSet.as_view({"get": "box_counting_job_status"}),
        name="project-studies-bc-job-status",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/fractal-analysis/",
        ParametricStudyViewSet.as_view({"get": "fractal_analysis_summary"}),
        name="project-studies-fractal-analysis",
    ),
    path(
        "projects/<uuid:project_pk>/studies/<uuid:pk>/export-projections/",
        ParametricStudyViewSet.as_view({"post": "export_projections"}),
        name="project-studies-export-projections",
    ),
    # Individual simulation export and neighbor graph (new endpoints)
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/export/",
        SimulationViewSet.as_view({"get": "export_csv"}),
        name="project-simulations-export",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/neighbor-graph/",
        SimulationViewSet.as_view({"get": "neighbor_graph"}),
        name="project-simulations-neighbor-graph",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/cancel/",
        SimulationViewSet.as_view({"post": "cancel"}),
        name="project-simulations-cancel",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/box-counting/",
        SimulationViewSet.as_view({"get": "box_counting"}),
        name="project-simulations-box-counting",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/<uuid:pk>/optical/",
        SimulationViewSet.as_view({"post": "optical"}),
        name="project-simulations-optical",
    ),
    path(
        "projects/<uuid:project_pk>/simulations/delete-all/",
        SimulationViewSet.as_view({"delete": "delete_all"}),
        name="project-simulations-delete-all",
    ),
    # Async projection job status + download (R6)
    path(
        "projections-status/<str:job_id>/",
        projections_status_view,
        name="projections-status",
    ),
    path(
        "projections-status/<str:job_id>/download/",
        projections_download_view,
        name="projections-download",
    ),
]
