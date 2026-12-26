#!/usr/bin/env python3
"""Merge the #493 §3 recomputation passes into the deliverable CSV.

Four passes, one per engine (see ``validation_493_recalc.py``):

* ``dec10``   - 8f66ec6, the engine that computed the 242 external batches.
* ``dec14``   - 650e047, after #433 A1/A2 (full Df sweep + per-image
  calibration), before #450/#449/#451.
* ``dec18``   - 83305fa, after #451, before the #467/#334 estimators.
* ``antes``   - 341bbe6, current develop WITHOUT the Ckf fix.
* ``despues`` - fcc4be5, current develop WITH the fix.

Four consecutive differences, so every engine change in the window is
attributed by measurement instead of adjudication:

* ``dec10 -> dec14``   = #433 A1/A2.
* ``dec14 -> dec18``   = #450/#449/#451.
* ``dec18 -> antes``   = #467/#334/#333 estimators (measured: zero effect).
* ``antes -> despues`` = the Ckf fix alone: same engine, one line apart.

Reproduction is **derived per row**, never asserted: ``reproduce_guardado``
compares each stored value against the pass whose engine computed it.

Usage: validation_493_merge_recalc.py <out.csv> [dir_with_recalc_v2_*.csv]
"""

from __future__ import annotations

import csv
import statistics as stats
import sys
from collections import Counter, defaultdict
from pathlib import Path

# The pliego's bands. 500 belongs to 125-500, per "125-500 y >500".
BANDS: tuple[tuple[str, float, float], ...] = (
    ("<50", 0.0, 50.0),
    ("50-125", 50.0, 125.0),
    ("125-500", 125.0, 500.0),
    (">500", 500.0, float("inf")),
)
PASSES = ("dec10", "dec14", "dec18", "antes", "despues")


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
    for name, low, high in BANDS:
        if low <= npo <= high if name == "125-500" else low <= npo < high:
            return name
    return "sin npo"


def _load(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["img_id"]: row for row in csv.DictReader(handle)}


def _check_population(passes: dict[str, dict[str, dict[str, str]]]) -> list[str]:
    """Fail loudly when the passes do not cover the same images.

    A batch created or deleted between passes would silently change the
    population, which is exactly the selection bias §3 must exclude.
    """
    problems: list[str] = []
    reference = set(passes["dec10"])
    for label in PASSES[1:]:
        current = set(passes[label])
        if current != reference:
            problems.append(
                f"{label}: {len(current - reference)} filas de más, "
                f"{len(reference - current)} de menos respecto a dec10"
            )
    digests = {label: {row["motor_sha256"] for row in rows.values()}
               for label, rows in passes.items()}
    for label, shas in digests.items():
        if len(shas) != 1:
            # Includes the empty pass: report it instead of raising
            # StopIteration on the next(iter(...)) below.
            problems.append(
                f"{label}: {len(shas)} motores distintos en un pase "
                f"({len(passes[label])} filas)"
            )
    if problems:
        return problems
    flat = [next(iter(shas)) for shas in digests.values()]
    if len(set(flat)) != len(flat):
        problems.append(f"dos pases comparten motor: {digests}")
    return problems


def main() -> int:
    out_path = Path(sys.argv[1])
    src = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/tmp")
    passes = {label: _load(src / f"recalc_v2_{label}.csv") for label in PASSES}

    problems = _check_population(passes)
    if problems:
        for line in problems:
            print(f"POBLACIÓN INCONSISTENTE: {line}", file=sys.stderr)
        return 1
    print(f"población: {len(passes['dec10'])} filas en los {len(PASSES)} pases, "
          f"motores {[next(iter({r['motor_sha256'] for r in p.values()})) for p in passes.values()]}")

    fields = [
        "img_id", "batch_id", "project_id", "origin", "variante",
        "calibration_source", "autocalibrate_source", "filename",
        "px_per_100nm", "dpo_used", "delta_dpo_px",
        "df_guardado", "kf_guardado", "npo_guardado", "jf_guardado_na",
        "estado_guardado",
        "df_dec10", "kf_dec10", "npo_dec10", "jf_dec10", "quality_dec10",
        "df_dec14", "kf_dec14", "npo_dec14", "jf_dec14", "quality_dec14",
        "df_dec18", "kf_dec18", "npo_dec18", "jf_dec18", "quality_dec18",
        "df_antes", "kf_antes", "npo_antes", "jf_antes", "quality_antes",
        "failure_antes", "estado_antes",
        "df_despues", "kf_despues", "npo_despues", "jf_despues",
        "quality_despues", "failure_despues", "estado_despues", "error_despues",
        "reproduce_guardado", "motor_que_reproduce", "motor_sha_que_reproduce",
        "ddf_ckf", "dkf_ckf", "ddf_433", "ddf_450_449_451", "ddf_467_334",
        "ddf_total", "dkf_total", "tramo_npo", "transicion_ckf",
        "motivo_transicion",
    ]

    rows: list[dict[str, str]] = []
    for img_id, base in passes["dec10"].items():
        d14, d18 = passes["dec14"][img_id], passes["dec18"][img_id]
        a, d = passes["antes"][img_id], passes["despues"][img_id]
        variante = base["variante"]
        df_g, kf_g = _f(base["df_guardado"]), _f(base["kf_guardado"])
        df_10, kf_10 = _f(base["df_dec10"]), _f(base["kf_dec10"])
        df_14, df_18 = _f(d14["df_dec14"]), _f(d18["df_dec18"])
        df_a, kf_a = _f(a["df_antes"]), _f(a["kf_antes"])
        df_d, kf_d = _f(d["df_despues"]), _f(d["kf_despues"])

        # Which pass used the engine that computed this row in production.
        if variante == "presentation":
            ref_df, ref_kf = df_10, kf_10
            ref_label, ref_sha = "8f66ec6 (10-dic)", base["motor_sha256"]
        else:
            ref_df, ref_kf = df_a, kf_a
            ref_label, ref_sha = "341bbe6 (develop sin fix)", a["motor_sha256"]

        # Derived, not asserted: compare stored against that engine's output.
        if df_g is None and ref_df is None:
            reproduce = "sí (ambos sin Df)"
        elif df_g is None or ref_df is None:
            reproduce = "NO (estado distinto)"
        elif abs(df_g - ref_df) < 1e-9 and (
            kf_g is None or ref_kf is None or abs(kf_g - ref_kf) < 1e-9
        ):
            reproduce = "sí (valor idéntico)"
        else:
            reproduce = "NO (valor distinto)"

        estado_a = "con Df" if df_a is not None else "sin Df"
        estado_d = "con Df" if df_d is not None else "sin Df"
        if estado_a == estado_d:
            transicion = "sin cambio" if estado_a == "con Df" else "sigue sin Df"
        elif estado_d == "con Df":
            transicion = "pasa a converger"
        else:
            transicion = "deja de converger"
        motivo = d["failure_despues"] or d["error_despues"] or (
            a["failure_antes"] if estado_a == "sin Df" else ""
        )

        # Band by a npo that exists even when production did not converge.
        npo_for_band = _f(a["npo_antes"])
        if npo_for_band is None:
            npo_for_band = _f(base["npo_guardado"])

        rows.append({
            "img_id": img_id, "batch_id": base["batch_id"],
            "project_id": base["project_id"], "origin": base["origin"],
            "variante": variante,
            "calibration_source": base["calibration_source"],
            "autocalibrate_source": base["autocalibrate_source"],
            "filename": base["filename"], "px_per_100nm": base["px_per_100nm"],
            "dpo_used": base["dpo_used"],
            # The .m's `delta` is dpo in pixels: dpo_nm * px_per_100nm / 100.
            "delta_dpo_px": f"{float(base['dpo_used']) * float(base['px_per_100nm']) / 100.0:.6f}",
            "df_guardado": base["df_guardado"], "kf_guardado": base["kf_guardado"],
            "npo_guardado": base["npo_guardado"],
            # Production never stored the residual; stated, not faked.
            "jf_guardado_na": "no persistido",
            "estado_guardado": "con Df" if df_g is not None else "sin Df",
            "df_dec10": base["df_dec10"], "kf_dec10": base["kf_dec10"],
            "npo_dec10": base["npo_dec10"], "jf_dec10": base["jf_dec10"],
            "quality_dec10": base["quality_dec10"],
            "df_dec14": d14["df_dec14"], "kf_dec14": d14["kf_dec14"],
            "npo_dec14": d14["npo_dec14"], "jf_dec14": d14["jf_dec14"],
            "quality_dec14": d14["quality_dec14"],
            "df_dec18": d18["df_dec18"], "kf_dec18": d18["kf_dec18"],
            "npo_dec18": d18["npo_dec18"], "jf_dec18": d18["jf_dec18"],
            "quality_dec18": d18["quality_dec18"],
            "df_antes": a["df_antes"], "kf_antes": a["kf_antes"],
            "npo_antes": a["npo_antes"], "jf_antes": a["jf_antes"],
            "quality_antes": a["quality_antes"], "failure_antes": a["failure_antes"],
            "estado_antes": estado_a,
            "df_despues": d["df_despues"], "kf_despues": d["kf_despues"],
            "npo_despues": d["npo_despues"], "jf_despues": d["jf_despues"],
            "quality_despues": d["quality_despues"],
            "failure_despues": d["failure_despues"], "estado_despues": estado_d,
            "error_despues": d["error_despues"],
            "reproduce_guardado": reproduce, "motor_que_reproduce": ref_label,
            "motor_sha_que_reproduce": ref_sha,
            "ddf_ckf": _delta(df_d, df_a),
            "dkf_ckf": _delta(kf_d, kf_a),
            "ddf_433": _delta(df_14, df_10),
            "ddf_450_449_451": _delta(df_18, df_14),
            "ddf_467_334": _delta(df_a, df_18),
            "ddf_total": _delta(df_d, df_g),
            "dkf_total": _delta(kf_d, kf_g),
            "tramo_npo": _band(npo_for_band),
            "transicion_ckf": transicion, "motivo_transicion": motivo,
        })

    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    _report(rows)
    print(f"\n{len(rows)} filas -> {out_path}")
    return 0


def _report(rows: list[dict[str, str]]) -> None:
    """Print the figures the resumen quotes, so prose cannot drift from data."""
    repro = Counter(r["reproduce_guardado"] for r in rows)
    print("\n=== REPRODUCCIÓN (derivada fila a fila) ===")
    for key, count in sorted(repro.items()):
        print(f"  {key}: {count}")
    con_valor = [r for r in rows if r["estado_guardado"] == "con Df"]
    ok_valor = sum(1 for r in con_valor if r["reproduce_guardado"] == "sí (valor idéntico)")
    print(f"  valores guardados reproducidos: {ok_valor}/{len(con_valor)}")
    print(f"  estados reproducidos: {sum(repro[k] for k in repro if k.startswith('sí'))}/{len(rows)}")

    print("\n=== EFECTO AISLADO DE Ckf ===")
    dd = [_f(r["ddf_ckf"]) for r in rows if _f(r["ddf_ckf"]) is not None]
    dk = [_f(r["dkf_ckf"]) for r in rows if _f(r["dkf_ckf"]) is not None]
    for name, values in (("ddf", dd), ("dkf", dk)):
        vals = sorted(v for v in values if v is not None)
        print(f"  {name}: n={len(vals)} media {stats.mean(vals):+.4f} "
              f"mediana {stats.median(vals):+.4f} p5 {vals[len(vals)//20]:+.4f} "
              f"p95 {vals[19*len(vals)//20]:+.4f} |max| {max(abs(v) for v in vals):.4f}")

    print("\n=== ATRIBUCIÓN POR MOTOR (medida, no adjudicada) ===")
    for col, label in (("ddf_433", "#433 A1/A2 (dec10->dec14)"),
                       ("ddf_450_449_451", "#450/#449/#451 (dec14->dec18)"),
                       ("ddf_467_334", "#467/#334/#333 (dec18->antes)"),
                       ("ddf_ckf", "Ckf (antes->despues)")):
        clean = sorted(
            value for value in (_f(r[col]) for r in rows) if value is not None
        )
        changed = sum(1 for v in clean if abs(v) > 1e-9)
        print(f"  {label}: n={len(clean)} cambian {changed} "
              f"mediana {stats.median(clean):+.4f}")

    print("\n=== DERIVA TOTAL (lo que vería la persona al redesplegar) ===")
    total = sorted(
        value for value in (_f(r["ddf_total"]) for r in rows) if value is not None
    )
    print(f"  comparables {len(total)} media {stats.mean(total):+.4f} "
          f"mediana {stats.median(total):+.4f} p5 {total[len(total)//20]:+.4f} "
          f"p95 {total[19*len(total)//20]:+.4f}")
    gana = [r for r in rows
            if r["estado_guardado"] == "sin Df" and r["estado_despues"] == "con Df"]
    pierde = [r for r in rows
              if r["estado_guardado"] == "con Df" and r["estado_despues"] == "sin Df"]
    print(f"  ganan Df {len(gana)} | pierden Df {len(pierde)} "
          f"| neto {len(gana) - len(pierde):+d}")

    print("\n=== TRANSICIONES ===")
    for key, count in sorted(Counter(r["transicion_ckf"] for r in rows).items()):
        print(f"  {key}: {count}")
    sin_df = [r for r in rows if r["estado_despues"] == "sin Df"]
    print(f"  siguen sin Df tras el fix: {len(sin_df)}")
    motivos = Counter(r["motivo_transicion"] or "(sin motivo)" for r in sin_df)
    for key, count in motivos.most_common(6):
        print(f"      {key}: {count}")

    print("\n=== TRAMOS DE npo (bandeados con npo recalculado) ===")
    por = defaultdict(list)
    for row in rows:
        value = _f(row["ddf_ckf"])
        if value is not None:
            por[row["tramo_npo"]].append(value)
    for name, *_ in BANDS:
        if name in por:
            vals = por[name]
            print(f"  {name:9} n={len(vals):5} media {stats.mean(vals):+.4f} "
                  f"mediana {stats.median(vals):+.4f}")
    if "sin npo" in por:
        print(f"  sin npo   n={len(por['sin npo'])}")

    lotes = defaultdict(list)
    for row in rows:
        value = _f(row["ddf_ckf"])
        lotes[row["batch_id"]].append(abs(value) if value is not None else None)
    comparables = {k: [v for v in vals if v is not None] for k, vals in lotes.items()}
    con_comp = {k: v for k, v in comparables.items() if v}
    intactos = sum(1 for v in con_comp.values() if max(v) < 1e-9)
    print(f"\n=== LOTES === total {len(lotes)} | con imagen comparable {len(con_comp)} "
          f"| sin ninguna comparable {len(lotes) - len(con_comp)} | intactos {intactos}")


if __name__ == "__main__":
    raise SystemExit(main())
