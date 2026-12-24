#!/usr/bin/env python3
"""#334 §7 — comparative 3D dimension diagnostic: Rg-scaling (the app's Df),
box-counting 3D, correlation dimension, sandbox (mass-radius) and lacunarity
as an arbiter, on real agglomerates.

Grid: target Df in {1.6, 1.8, 2.0, 2.2, 2.5} x N in {256, 1024, 4096} x 10
(tunable_cc, kf = 1.3, fixed seeds). Also the known-Df 3D figures (Menger,
Cantor 3D, cube, plane, line) measured by the same estimators.

Usage (needs the built aglogen_core module):
    PYTHONPATH=<wheel site> python scripts/validate_334_estimators.py --out /tmp/val334
"""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

import aglogen_core
import numpy as np

TARGET_DFS = [1.6, 1.8, 2.0, 2.2, 2.5]
NS = [256, 1024, 4096]
REPS = 10
KF = 1.3


def _safe(fn, *args, default=math.nan):
    try:
        return fn(*args)
    except ValueError:
        return default


def _estimators(coords) -> dict:
    """The four non-Rg estimators, guarded: a ValueError is a NaN, never an
    abort of the whole diagnostic (JD334-A-009/B-003)."""
    bc = _safe(lambda: aglogen_core.box_counting_3d(coords, 18).dimension)
    corr = _safe(lambda: aglogen_core.correlation_dimension(coords)["dimension"])
    sand = _safe(lambda: aglogen_core.sandbox_dimension(coords)["dimension"])
    lac = _safe(lambda: max(aglogen_core.lacunarity(coords)["lacunarity"]))
    return {
        "box_counting_3d": bc,
        "correlation_df": corr,
        "sandbox_df": sand,
        "lacunarity_max": lac,
    }


def run(out: Path, quick: bool = False) -> None:
    out.mkdir(parents=True, exist_ok=True)
    dfs = TARGET_DFS[:2] if quick else TARGET_DFS
    ns = [NS[0]] if quick else NS
    reps = 2 if quick else REPS
    rows = []
    for df in dfs:
        for n in ns:
            for rep in range(reps):
                seed = 1000 + int(round(df * 10)) * 100 + rep
                sim = aglogen_core.run_tunable_cc(
                    n_particles=n, target_df=df, target_kf=KF, seed=seed
                )
                coords = np.asarray(sim.coordinates, dtype=float)[:, :3]
                rows.append(
                    {
                        "figure": "agglomerate",
                        "target_df": df,
                        "n": n,
                        "n_points": int(len(coords)),
                        "rep": rep,
                        "seed": seed,
                        "rg_scaling_df": sim.fractal_dimension,
                        **_estimators(coords),
                    }
                )

    # Known-Df 3D figures, measured by the same estimators (issue S4 /
    # JD334-A-004): Menger ln20/ln3, Cantor 3D ln8/ln3, cube 3, plane 2, line 1.
    def _cube(n: int) -> np.ndarray:
        g = np.meshgrid(*[np.arange(n) + 0.5] * 3, indexing="ij")
        return np.stack([a.ravel() for a in g], axis=1)

    def _plane(n: int) -> np.ndarray:
        g = np.meshgrid(np.arange(n) + 0.5, np.arange(n) + 0.5, indexing="ij")
        return np.stack([g[0].ravel(), g[1].ravel(), np.full(n * n, 0.5)], axis=1)

    def _line(n: int) -> np.ndarray:
        return np.stack([np.arange(n) + 0.5, np.full(n, 0.5), np.full(n, 0.5)], axis=1)

    known = [
        (
            "menger_L2",
            aglogen_core.known_figure_points(2),
            20**2,
            math.log(20) / math.log(3),
        ),
        (
            "cantor3d_L2",
            aglogen_core.known_figure_cantor_points(2),
            8**2,
            math.log(8) / math.log(3),
        ),
        ("cube_6", _cube(6), 216, 3.0),
        ("plane_15", _plane(15), 225, 2.0),
        ("line_200", _line(200), 200, 1.0),
    ]
    for name, pts, theory in (
        (k[0], np.asarray(k[1], dtype=float)[:, :3], k[3]) for k in known
    ):
        rows.append(
            {
                "figure": name,
                "target_df": theory,
                "n": len(pts),
                "n_points": int(len(pts)),
                "rep": 0,
                "seed": 0,
                "rg_scaling_df": math.nan,
                **_estimators(pts),
            }
        )
    csv_path = out / "validation.csv"
    with csv_path.open("w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        methods = [
            ("rg_scaling_df", "Rg-scaling (app)"),
            ("box_counting_3d", "box counting 3D"),
            ("correlation_df", "correlation ∫"),
            ("sandbox_df", "sandbox (mass-radius)"),
        ]
        fig, axes = plt.subplots(1, len(methods), figsize=(20, 4.5), sharey=True)
        for ax, (key, label) in zip(axes, methods, strict=True):
            for n in sorted({r["n"] for r in rows}):
                xs, ys, es = [], [], []
                for df in sorted({r["target_df"] for r in rows}):
                    vals = [
                        r[key] for r in rows if r["n"] == n and r["target_df"] == df
                    ]
                    vals = [
                        v
                        for v in vals
                        if isinstance(v, (int, float)) and not math.isnan(v)
                    ]
                    if vals:
                        xs.append(df)
                        ys.append(float(np.mean(vals)))
                        es.append(float(np.std(vals)))
                ax.errorbar(xs, ys, yerr=es, marker="o", capsize=3, label=f"N={n}")
            ax.plot([1.4, 2.6], [1.4, 2.6], "k--", lw=0.8, alpha=0.5)
            ax.set_title(label)
            ax.set_xlabel("target Df")
            ax.grid(alpha=0.3)
        axes[0].set_ylabel("estimated dimension")
        axes[-1].legend()
        fig.tight_layout()
        fig.savefig(out / "validation.png", dpi=130)
    except Exception as exc:  # pragma: no cover
        print("figure skipped:", exc)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    run(Path(args.out), quick=args.quick)
    print("done ->", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
