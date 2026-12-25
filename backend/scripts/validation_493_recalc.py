#!/usr/bin/env python3
"""#493 §3 — recalcula los análisis FRAKTAL guardados con un wheel dado.

Se ejecuta DOS veces: una con el wheel anterior al fix (341bbe6) y otra con
el de develop ya corregido (fcc4be5). La primera no es un trámite: si no
reproduce los df/kf que están guardados en producción, el "después" no
significa nada y hay que entender por qué antes de seguir.

Uso:  python recalc_493.py <etiqueta> <csv_salida>
"""
from __future__ import annotations

import csv
import io as _io
import os
import sys
import time

import aglogen_core
import numpy as np
import psycopg2
from PIL import Image as _Image

# Credenciales del Postgres LOCAL de desarrollo (docker-compose). Se leen del
# entorno para no fijar una contraseña en el repositorio.
DSN = os.environ.get(
    "VALIDATION_493_DSN",
    "host=localhost port=5433 dbname=pyaglogen3d user=pyaglogen3d",
)


def main() -> int:
    label, out_path = sys.argv[1], sys.argv[2]
    conn = psycopg2.connect(DSN)
    cur = conn.cursor(name="imgs")  # server-side: 437 MB no caben cómodos en RAM
    cur.itersize = 50
    # Consulta literal, sin interpolación ni entrada externa: no hay parámetros
    # que vincular. Se escribe en la propia llamada para que sea evidente.
    cur.execute(
        """
        SELECT i.id, b.id AS batch_id, b.project_id, b.origin,
               b.calibration_source, i.index, i.filename,
               i.analysis_input_variant,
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
        "img_id", "batch_id", "project_id", "origin", "calibration_source",
        "indice", "filename", "variante", "px_per_100nm", "dpo_used",
        "df_guardado", "kf_guardado", "npo_guardado", "rg_guardado",
        "quality_guardado", "failure_reason_guardado", "df_estimate_guardado",
        "npo_corrected_guardado",
        f"df_{label}", f"kf_{label}", f"npo_{label}", f"rg_{label}",
        f"quality_{label}", f"error_{label}",
    ]
    n = 0
    t0 = time.time()
    with open(out_path, "w", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(fields)
        for row in cur:
            (img_id, batch_id, project_id, origin, calib, index, filename,
             variant, px, dpo, df_db, kf_db, npo_db, rg_db, quality_db,
             reason_db, dfest_db, npocorr_db, png, png_sci) = row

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
                df_new, kf_new = r.get("fractal_dimension"), r.get("prefactor")
                npo_new, rg_new = r.get("n_particles_counted"), r.get("rg_nm")
                quality_new, err_new = r.get("quality"), r.get("error") or ""
            except Exception as exc:  # noqa: BLE001 — una imagen rota no para el lote
                df_new = kf_new = npo_new = rg_new = None
                quality_new, err_new = "exception", str(exc)[:200]

            w.writerow([
                img_id, batch_id, project_id, origin, calib, index, filename,
                variant, px, dpo, df_db, kf_db, npo_db, rg_db, quality_db,
                reason_db or "", dfest_db, npocorr_db,
                df_new, kf_new, npo_new, rg_new, quality_new, err_new,
            ])
            n += 1
            if n % 250 == 0:
                print(f"  {n} imágenes ({time.time() - t0:.0f}s)", flush=True)

    cur.close()
    conn.close()
    print(f"{label}: {n} filas -> {out_path} en {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
