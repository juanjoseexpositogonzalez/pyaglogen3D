#!/usr/bin/env python3
"""#493 §3 — recalcula los análisis FRAKTAL guardados con un wheel dado.

Se ejecuta una vez por motor. El pase que reproduce lo guardado no es un
trámite: si no reproduce los df/kf que están en producción, el "después" no
significa nada y hay que entender por qué antes de seguir.

Motores usados en el §3 (ver `recalculo_resumen.md`):

* ``dec10``   — 8f66ec6, el que calculó los 242 lotes externos (9-10 dic).
* ``dec14``   — 650e047, tras #433 A1/A2 (barrido completo + calibración por
  imagen) y antes de #450/#449/#451. Sirve para atribuir, no para suponer.
* ``antes``   — 341bbe6, develop SIN el fix de Ckf.
* ``despues`` — fcc4be5, develop CON el fix.

Uso:  validation_493_recalc.py <etiqueta> <csv_salida> [dsn]

El wheel en uso se graba en el CSV (ruta y sha256) para que el mapeo
etiqueta→motor no dependa de este docstring.
"""

from __future__ import annotations

import csv
import hashlib
import io as _io
import os
import sys
import time
from pathlib import Path

import aglogen_core
import numpy as np
import psycopg2
from PIL import Image as _Image

# Credenciales del Postgres LOCAL de desarrollo (docker-compose). Se leen del
# entorno para no fijar una contraseña en el repositorio.
DEFAULT_DSN = os.environ.get(
    "VALIDATION_493_DSN",
    "host=localhost port=5433 dbname=pyaglogen3d user=pyaglogen3d",
)


def _engine_fingerprint() -> tuple[str, str]:
    """Return the compiled extension path and its sha256.

    A label is a promise; this is evidence. Two passes that claim different
    engines must show different digests.

    Hash the compiled module, never ``aglogen_core.__file__``: that is a
    131-byte ``__init__.py`` stub which is byte-identical across every build,
    so hashing it reports four different engines as the same one.
    """
    package_init = Path(aglogen_core.__file__)
    compiled = sorted(package_init.parent.glob("*.so"))
    if not compiled:
        raise RuntimeError(f"no compiled extension next to {package_init}")
    digest = hashlib.sha256(compiled[0].read_bytes()).hexdigest()[:16]
    return str(compiled[0]), digest


def main() -> int:
    label, out_path = sys.argv[1], sys.argv[2]
    dsn = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_DSN
    engine_path, engine_sha = _engine_fingerprint()
    print(f"[{label}] motor: {engine_path} sha256:{engine_sha}", flush=True)

    conn = psycopg2.connect(dsn)
    cur = conn.cursor(name="imgs")  # server-side: 437 MB no caben en RAM
    cur.itersize = 50
    # Consulta literal, sin interpolación ni entrada externa: no hay parámetros
    # que vincular. Se escribe en la propia llamada para que sea evidente.
    cur.execute(
        """
        SELECT i.id, b.id AS batch_id, b.project_id, b.origin,
               b.calibration_source, b.autocalibrate_source, i.index,
               i.filename, i.analysis_input_variant,
               COALESCE(i.pixels_per_100nm, b.pixels_per_100nm) AS px,
               i.dpo_used,
               i.fractal_dimension, i.prefactor, i.n_particles_counted,
               i.rg_nm, i.quality, i.failure_reason, i.df_estimate,
               i.npo_corrected, i.image_png, i.png_scientific_bytes
        FROM fraktal_batch_images i
        JOIN fraktal_batches b ON b.id = i.batch_id
        WHERE b.algorithm = 'granulated_2012'
        ORDER BY b.created_at, i.index
        """
    )

    fields = [
        "img_id",
        "batch_id",
        "project_id",
        "origin",
        "calibration_source",
        "autocalibrate_source",
        "indice",
        "filename",
        "variante",
        "px_per_100nm",
        "dpo_used",
        "df_guardado",
        "kf_guardado",
        "npo_guardado",
        "rg_guardado",
        "quality_guardado",
        "failure_reason_guardado",
        "df_estimate_guardado",
        "npo_corrected_guardado",
        "motor_label",
        "motor_sha256",
        f"df_{label}",
        f"kf_{label}",
        f"npo_{label}",
        f"rg_{label}",
        f"jf_{label}",
        f"iter_{label}",
        f"dfest_{label}",
        f"npocorr_{label}",
        f"quality_{label}",
        f"failure_{label}",
        f"error_{label}",
    ]
    n = 0
    t0 = time.time()
    with open(out_path, "w", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(fields)
        for row in cur:
            (
                img_id, batch_id, project_id, origin, calib, autocalib, index,
                filename, variant, px, dpo, df_db, kf_db, npo_db, rg_db,
                quality_db, reason_db, dfest_db, npocorr_db, png, png_sci,
            ) = row

            # La variante decide qué bytes ve el motor, igual que en la app.
            raw = bytes(png_sci) if (variant == "scientific" and png_sci) else bytes(png)
            # Igual que la app: PNG -> array gris uint8 antes de entrar al motor.
            image = np.array(_Image.open(_io.BytesIO(raw)).convert("L"), dtype=np.uint8)

            try:
                res = aglogen_core.analyze_fraktal_batch_per_image_scale(
                    [image], [float(px)], False, float(dpo), "granulated_2012",
                    input_variants=[variant],
                )
                r = res["results"][0]
                new = [
                    r.get("fractal_dimension"), r.get("prefactor"),
                    r.get("n_particles_counted"), r.get("rg_nm"),
                    r.get("bisection_residual"), r.get("bisection_iterations"),
                    r.get("df_estimate"), r.get("npo_corrected"),
                    r.get("quality"), r.get("failure_reason"),
                    r.get("error") or "",
                ]
            except Exception as exc:  # noqa: BLE001 — una imagen rota no para el lote
                new = [None] * 8 + ["exception", "", str(exc)[:200]]

            w.writerow([
                img_id, batch_id, project_id, origin, calib, autocalib or "",
                index, filename, variant, px, dpo, df_db, kf_db, npo_db, rg_db,
                quality_db, reason_db or "", dfest_db, npocorr_db,
                label, engine_sha, *new,
            ])
            n += 1
            if n % 1000 == 0:
                print(f"  {n} imágenes ({time.time() - t0:.0f}s)", flush=True)

    cur.close()
    conn.close()
    print(f"{label}: {n} filas -> {out_path} en {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
