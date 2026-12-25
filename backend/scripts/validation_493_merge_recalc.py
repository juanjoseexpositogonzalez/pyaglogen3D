"""Merge the three #493 recomputation passes into the §3 deliverable CSV.

Inputs are produced by ``validation_493_recalc.py`` run under three engines:

* ``dec10``   - engine as of 8f66ec6 (2026-12-10), the one that computed the
  242 external batches in production. Reproduces them exactly (7502/7502).
* ``antes``   - current develop WITHOUT the Ckf fix (341bbe6). Reproduces the
  5 simulation batches exactly (420/420).
* ``despues`` - current develop WITH the Ckf fix (fcc4be5).

The ``antes -> despues`` pair isolates the Ckf fix: same engine, one line of
difference. ``guardado -> despues`` is the total drift a redeploy would show,
which also carries #449/#450/#451 and must not be attributed to Ckf.
"""

from __future__ import annotations

import csv
import sys

BANDS = ((0, 50), (50, 125), (125, 500), (500, 10**9))


def _f(value: str | None) -> float | None:
    if value is None or value in ("", "None"):
        return None
    return float(value)


def _delta(new: float | None, old: float | None) -> str:
    """Signed difference, or empty when either side did not converge."""
    if new is None or old is None:
        return ""
    return f"{new - old:.10f}"


def _band(npo: float | None) -> str:
    if npo is None:
        return "sin npo"
    for lo, hi in BANDS:
        if lo <= npo < hi:
            return f"{lo}-{hi}" if hi < 10**9 else f">={lo}"
    return "sin npo"


def _load(path: str) -> dict[str, dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["img_id"]: row for row in csv.DictReader(handle)}


def main() -> int:
    dec10 = _load("/tmp/recalc_dec10.csv")
    antes = _load("/tmp/recalc_antes.csv")
    despues = _load("/tmp/recalc_despues.csv")
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/recalculo_fraktal_2012.csv"

    fields = [
        "img_id", "batch_id", "project_id", "origin", "variante", "filename",
        "px_per_100nm", "dpo_used", "npo_guardado", "tramo_npo",
        "df_guardado", "kf_guardado", "df_antes", "kf_antes",
        "df_despues", "kf_despues",
        "ddf_ckf", "dkf_ckf", "ddf_total", "dkf_total",
        "estado_guardado", "estado_despues", "motor_que_reproduce_lo_guardado",
    ]
    rows = []
    for img_id, base in dec10.items():
        a, d = antes[img_id], despues[img_id]
        variante = base["variante"]
        # Which engine reproduced the stored value for this row (verified):
        reproductor = "8f66ec6 (10-dic)" if variante == "presentation" else "341bbe6 (develop sin fix)"
        df_g, kf_g = _f(base["df_guardado"]), _f(base["kf_guardado"])
        df_a, kf_a = _f(a["df_antes"]), _f(a["kf_antes"])
        df_d, kf_d = _f(d["df_despues"]), _f(d["kf_despues"])
        npo = _f(base["npo_guardado"])
        rows.append({
            "img_id": img_id, "batch_id": base["batch_id"],
            "project_id": base["project_id"], "origin": base["origin"],
            "variante": variante, "filename": base["filename"],
            "px_per_100nm": base["px_per_100nm"], "dpo_used": base["dpo_used"],
            "npo_guardado": base["npo_guardado"], "tramo_npo": _band(npo),
            "df_guardado": base["df_guardado"], "kf_guardado": base["kf_guardado"],
            "df_antes": a["df_antes"], "kf_antes": a["kf_antes"],
            "df_despues": d["df_despues"], "kf_despues": d["kf_despues"],
            "ddf_ckf": _delta(df_d, df_a),
            "dkf_ckf": _delta(kf_d, kf_a),
            "ddf_total": _delta(df_d, df_g),
            "dkf_total": _delta(kf_d, kf_g),
            "estado_guardado": "con Df" if df_g is not None else "sin Df",
            "estado_despues": "con Df" if df_d is not None else "sin Df",
            "motor_que_reproduce_lo_guardado": reproductor,
        })

    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} filas -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
