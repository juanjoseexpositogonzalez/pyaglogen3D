#!/usr/bin/env python3
"""#467 §7 — validation of the PH0 and Ahlfors estimators on real agglomerates.

Grid: target Df in {1.6, 1.8, 2.0, 2.2, 2.5} x N in {256, 1024, 4096} x 10
agglomerates (tunable_cc, kf = 1.3, fixed seeds). Per agglomerate: target Df,
box-counting-3D Df (existing), D_PH0, Ahlfors Q / slope_std / C/c. Writes a CSV
and a figure (D estimate vs target Df, one curve per N).

Usage (needs the built aglogen_core module):
    PYTHONPATH=<wheel site> python scripts/validate_ph0_ahlfors.py --out /tmp/val467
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
                bc = aglogen_core.box_counting_3d(coords, 18)
                try:
                    ph0 = aglogen_core.ph0_dimension(coords, seed=seed)
                    ph0_error = ""
                except ValueError as exc:
                    ph0 = {"dimension": math.nan, "dimension_stderr": math.nan, "r2": math.nan}
                    ph0_error = str(exc)
                try:
                    ah = aglogen_core.ahlfors_regularity(coords, n_centers=500, seed=seed)
                    ah_error = ""
                except ValueError as exc:
                    # small clusters can have no scale range inside the interior
                    ah = {"Q": math.nan, "slope_mean": math.nan, "slope_std": math.nan,
                          "c": math.nan, "C": math.nan, "regularity_ratio": math.nan}
                    ah_error = str(exc)
                rows.append(
                    {
                        "target_df": df,
                        "n": n,
                        "n_placed": int(coords.shape[0]),
                        "rep": rep,
                        "seed": seed,
                        "bc3d_df": bc.dimension,
                        "ph0_df": ph0["dimension"],
                        "ph0_stderr": ph0["dimension_stderr"],
                        "ph0_r2": ph0["r2"],
                        "ahlfors_q": ah["Q"],
                        "ahlfors_slope_mean": ah["slope_mean"],
                        "ahlfors_slope_std": ah["slope_std"],
                        "ahlfors_c": ah["c"],
                        "ahlfors_C": ah["C"],
                        "ahlfors_ratio": ah["regularity_ratio"],
                        "ph0_error": ph0_error,
                        "ahlfors_error": ah_error,
                    }
                )
    csv_path = out / "validation.csv"
    with csv_path.open("w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # Figure: D estimate vs target Df per method, one curve per N.
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 3, figsize=(16, 4.5), sharey=True)
        methods = [
            ("bc3d_df", "box-counting 3D"),
            ("ph0_df", "PH₀ (D_PH0)"),
            ("ahlfors_slope_mean", "Ahlfors slope_mean"),
        ]
        for ax, (key, label) in zip(axes, methods):
            for n in sorted({r["n"] for r in rows}):
                xs, ys, es, ns = [], [], [], []
                for df in sorted({r["target_df"] for r in rows}):
                    vals = [
                        r[key]
                        for r in rows
                        if r["n"] == n
                        and r["target_df"] == df
                        and not (isinstance(r[key], float) and math.isnan(r[key]))
                    ]
                    if vals:
                        xs.append(df)
                        # survivor mean over the MEASURED runs only — a group
                        # with refusals must show its surviving mean and n,
                        # not silently disappear (JD4672-A-005)
                        ys.append(float(np.mean(vals)))
                        es.append(float(np.std(vals)))
                        ns.append(len(vals))
                ax.errorbar(xs, ys, yerr=es, marker="o", capsize=3, label=f"N={n}")
                for x, y, m in zip(xs, ys, ns, strict=True):
                    ax.annotate(
                        f"n={m}", (x, y), fontsize=6, alpha=0.7,
                        xytext=(0, -12), textcoords="offset points",
                    )
            ax.plot([1.5, 2.6], [1.5, 2.6], "k--", lw=0.8, alpha=0.5)
            ax.set_title(label)
            ax.set_xlabel("target Df")
            ax.grid(alpha=0.3)
        axes[0].set_ylabel("estimated dimension")
        axes[-1].legend()
        fig.tight_layout()
        fig.savefig(out / "validation.png", dpi=130)
    except Exception as exc:  # pragma: no cover — plotting is best-effort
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
