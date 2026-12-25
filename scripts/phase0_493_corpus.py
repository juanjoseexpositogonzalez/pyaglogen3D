#!/usr/bin/env python3
"""#493 validation: cached #433 D1 corpus (242 agglomerates x 31 views).

The TFM conditions of #433's D1 corpus (`phase0_d1_failure_taxonomy.py`,
seed 20261212) are reproduced verbatim, but the (expensive) projection
rendering happens ONCE into a cache directory:

    build    generates the 242 clusters, renders the 31 views of each
             through the app's matplotlib path and stores one PNG per case
             plus `cases.jsonl` (id, np0, delta, target_df, target_kf, az,
             el, px_per_100nm, npix, path). The random draws happen in the
             original loop order in the parent, so the corpus is the same
             regardless of how many workers render.
    analyze  runs the app's per-image dpo calibration (4 candidates, best
             |npo - npo_visual| alignment) over every cached image with the
             aglogen_core build on PYTHONPATH, and writes one JSONL row per
             case (status, status_message, npo, npo_visual, df, kf, rg,
             dpo_used).

Usage (from backend/ with aglogen_core importable):
    python scripts/phase0_493_corpus.py build --out /tmp/corpus_493 --jobs 8
    python scripts/phase0_493_corpus.py analyze --cache /tmp/corpus_493 \
        --label develop --out /tmp/corpus_493/analysis_develop.jsonl --jobs 8
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import random
import sys
from pathlib import Path

# --- #433 D1 corpus conditions (verbatim) ---------------------------------
SIZES = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 125, 150, 175, 200,
         300, 400, 500, 600, 700, 800, 900, 1000]
PER_SIZE = 11
TARGET_DFS = [1.5, 1.6, 1.7, 1.8, 1.9, 2.0, 2.1, 2.2, 2.3, 2.4, 2.5]
KF_MEAN, KF_STD = 1.3, 0.2
DP0 = 25.0
DELTA = 1.0
SEED = 20261212

VIEWS = []
for _az in range(0, 151, 30):
    for _el in range(0, 151, 30):
        if _az == 90 and _el > 0:
            break
        VIEWS.append((_az, _el))
assert len(VIEWS) == 31

PIXEL_MIN, PIXEL_MAX = 10, 240
NPO_LIMIT = 5
ESCALA = 100.0
IMG_SIZE = 512

PX_PER_100NM_BY_SIZE = {
    10: (815, 1080, 1359), 20: (483, 696, 882), 30: (286, 537, 860),
    40: (248, 471, 694), 50: (266, 424, 577), 60: (218, 421, 477),
    70: (224, 381, 492), 80: (211, 329, 472), 90: (208, 350, 412),
    100: (174, 335, 462), 125: (103, 272, 380), 150: (182, 218, 392),
    175: (113, 243, 323), 200: (74, 235, 285), 300: (77, 176, 272),
    400: (60, 128, 286), 500: (80, 121, 254), 600: (50, 125, 209),
    700: (63, 114, 272), 800: (56, 92, 272), 900: (49, 134, 212),
    1000: (38, 139, 262),
}


def _render_task(task):
    """Worker: render the 31 views of one cluster into PNG files."""
    import aglogen_core
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from apps.simulations.services.projection import render_projection_png

    cid, np0, target_df, kf, coords, radii, views, out_dir = task
    coordinates = np.asarray(coords, dtype=float)[:, :3]
    radii_a = np.asarray(radii, dtype=float)
    written = 0
    for idx, (az, el, px_per_100) in enumerate(views):
        proj = aglogen_core.project_to_2d(
            coordinates=coordinates, radii=radii_a,
            azimuth=float(az), elevation=float(el),
        )
        bounds = (float(proj.bounds[0]), float(proj.bounds[1]),
                  float(proj.bounds[2]), float(proj.bounds[3]))
        png = render_projection_png(
            x=list(proj.x), y=list(proj.y), radii=list(proj.radii),
            bounds=bounds, img_size=IMG_SIZE,
        )
        name = f"{cid}_v{idx:02d}.png"
        (out_dir / name).write_bytes(png)
        written += 1
    return cid, written


def cmd_build(args) -> int:
    import aglogen_core

    out = Path(args.out)
    img_dir = out / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    cases_path = out / "cases.jsonl"
    tasks = []
    cases = []
    clusters = 0
    for size in SIZES:
        for i in range(PER_SIZE):
            target_df = TARGET_DFS[(clusters + i) % len(TARGET_DFS)]
            kf = max(0.2, rng.gauss(KF_MEAN, KF_STD))
            seed = rng.randrange(1, 2**31)
            gen = aglogen_core.run_tunable_cc(
                size, target_df=target_df, target_kf=kf,
                sintering_coeff=DELTA, sintering_type="fixed", seed=seed,
            )
            cid = f"c{clusters:03d}_n{size}_df{target_df:.1f}"
            clusters += 1
            lo, _med, hi = PX_PER_100NM_BY_SIZE[size]
            views = []
            for idx, (az, el) in enumerate(VIEWS):
                px_per_100 = rng.uniform(lo, hi)
                npix = px_per_100 * ESCALA / 100.0
                views.append((az, el, px_per_100))
                cases.append({
                    "id": f"{cid}_v{idx:02d}",
                    "cluster_id": cid,
                    "np0": size,
                    "delta": DELTA,
                    "target_df": target_df,
                    "target_kf": kf,
                    "az": az,
                    "el": el,
                    "px_per_100nm": round(px_per_100, 1),
                    "npix": round(npix, 6),
                    "path": f"images/{cid}_v{idx:02d}.png",
                })
            tasks.append((cid, size, target_df, kf, gen.coordinates,
                          gen.radii, views, img_dir))
            if len(tasks) >= args.jobs * 2:
                with mp.get_context("spawn").Pool(args.jobs) as pool:
                    for done, n in pool.imap_unordered(_render_task, tasks):
                        print(f"[render] {done} {n} views", flush=True)
                tasks = []

    if tasks:
        with mp.get_context("spawn").Pool(args.jobs) as pool:
            for done, n in pool.imap_unordered(_render_task, tasks):
                print(f"[render] {done} {n} views", flush=True)

    with cases_path.open("w") as fh:
        for case in cases:
            fh.write(json.dumps(case) + "\n")
    print(f"cases: {len(cases)} ({clusters} clusters x {len(VIEWS)} views)")
    return 0


def _analyze_case(case, cache_dir, initial_dpo, only):
    import aglogen_core
    import numpy as np
    from PIL import Image

    if only is not None and case["id"] not in only:
        return None
    img = np.array(Image.open(cache_dir / case["path"]).convert("L"), dtype=np.uint8)
    best, best_align, dpo_used = None, math.inf, None
    for factor in (1.0, 0.7, 1.4, 0.5):
        d = initial_dpo * factor
        try:
            r = aglogen_core.fraktal_granulated_2012(
                image=img, npix=case["npix"], dpo=d, delta=DELTA,
                correction_3d=True, pixel_min=PIXEL_MIN, pixel_max=PIXEL_MAX,
                npo_limit=NPO_LIMIT, escala=ESCALA,
            )
        except Exception as exc:  # noqa: BLE001
            continue
        if r.status == "success" and r.npo_visual > 0 and r.npo > 0:
            align = abs(r.npo - r.npo_visual) / r.npo_visual
            if align < best_align:
                best, best_align, dpo_used = r, align, d
        elif best is None:
            best, dpo_used = r, d

    if best is None:
        return {**case, "status": "error", "status_message": "no-attempt",
                "npo": 0, "npo_visual": 0, "df": 0.0, "kf": 0.0, "rg": 0.0,
                "dpo_used": None}
    return {**case, "status": best.status,
            "status_message": (best.status_message or "")[:200],
            "npo": int(best.npo), "npo_visual": int(best.npo_visual),
            "df": float(best.df), "kf": float(best.kf), "rg": float(best.rg),
            "dpo_used": dpo_used}


def _batch_task(task):
    """Worker: run one cluster's 31 views through the batch path (#433 A1)."""
    import aglogen_core
    import numpy as np
    from PIL import Image

    cid, cases, cache_dir = task
    imgs = [np.array(Image.open(cache_dir / c["path"]).convert("L"), dtype=np.uint8)
            for c in cases]
    scales = [float(c["px_per_100nm"]) for c in cases]
    out = aglogen_core.analyze_fraktal_batch_per_image_scale(
        images=imgs, pixels_per_100nm=scales, autocalibrate_dpo=True,
        dpo_hint=DP0, algorithm="granulated_2012",
    )
    rows = []
    for case, r in zip(cases, out["results"], strict=True):
        ok = r["error"] is None
        rows.append({
            **case,
            "status": "success" if ok else (r["quality"] or "failed"),
            "status_message": (r["error"] or "")[:200],
            "failure_reason": r["failure_reason"],
            "quality": r["quality"],
            "df": float(r["fractal_dimension"] or 0.0),
            "kf": float(r["prefactor"] or 0.0),
            "npo": int(r["n_particles_counted"] or 0),
            "npo_visual": int(r["n_particles_counted"] or 0),
            "rg": float(r["rg_nm"] or 0.0),
            "dpo_used": float(r["dpo_used"]) if r["dpo_used"] is not None else None,
        })
    return rows


def cmd_analyze_batch(args) -> int:
    """Batch route (analyze_fraktal_batch_per_image_scale, autocalibrate
    dpo per image): the route the 691 failures of #433 came from."""
    cache_dir = Path(args.cache)
    cases = [json.loads(line) for line in
             (cache_dir / "cases.jsonl").read_text().splitlines()]
    only = None
    if args.only:
        only = set(Path(args.only).read_text().split())
    groups: dict[str, list] = {}
    for c in cases:
        if only is not None and c["id"] not in only:
            continue
        groups.setdefault(c["cluster_id"], []).append(c)
    tasks = [(cid, grp, cache_dir) for cid, grp in groups.items()]
    rows = []
    with mp.get_context("spawn").Pool(args.jobs) as pool:
        for i, chunk in enumerate(pool.imap_unordered(_batch_task, tasks, chunksize=1)):
            rows.extend(chunk)
            if (i + 1) % 20 == 0:
                print(f"[batch {args.label}] {i + 1}/{len(tasks)} clusters", flush=True)
    order = {c["id"]: i for i, c in enumerate(cases)}
    rows.sort(key=lambda r: order[r["id"]])
    out_path = Path(args.out)
    with out_path.open("w") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    ok = sum(1 for r in rows if r["status"] == "success")
    print(f"[batch {args.label}] wrote {out_path} rows={len(rows)} success={ok}")
    return 0


def cmd_analyze(args) -> int:
    cache_dir = Path(args.cache)
    cases = [json.loads(line) for line in
             (cache_dir / "cases.jsonl").read_text().splitlines()]
    only = None
    if args.only:
        only = set(Path(args.only).read_text().split())
    jobs = args.jobs
    rows = []
    with mp.get_context("spawn").Pool(jobs) as pool:
        args_list = [(c, cache_dir, DP0, only) for c in cases]
        for i, row in enumerate(pool.starmap(_analyze_case, args_list, chunksize=8)):
            if row is not None:
                rows.append(row)
            if (i + 1) % 500 == 0:
                print(f"[analyze {args.label}] {i + 1}/{len(cases)}", flush=True)
    out_path = Path(args.out)
    with out_path.open("w") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    ok = sum(1 for r in rows if r["status"] == "success")
    print(f"[{args.label}] wrote {out_path} rows={len(rows)} success={ok}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--jobs", type=int, default=6)
    b.add_argument("--seed", type=int, default=SEED)
    b.set_defaults(func=cmd_build)
    a = sub.add_parser("analyze")
    a.add_argument("--cache", required=True)
    a.add_argument("--label", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--only", default=None,
                   help="file with one case id per line; default: all cases")
    a.add_argument("--jobs", type=int, default=6)
    a.set_defaults(func=cmd_analyze)
    ab = sub.add_parser("analyze-batch")
    ab.add_argument("--cache", required=True)
    ab.add_argument("--label", required=True)
    ab.add_argument("--out", required=True)
    ab.add_argument("--only", default=None)
    ab.add_argument("--jobs", type=int, default=6)
    ab.set_defaults(func=cmd_analyze_batch)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
