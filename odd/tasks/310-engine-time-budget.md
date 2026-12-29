# #310 — El engine no tiene presupuesto de tiempo

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#310](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/310)
(`status:approved`). El tope de `max_rotation_attempts` acota el **valor**, no el **tiempo**: medido,
el coste depende de `n` tanto como del número de intentos, y con el techo de hoy (`10_000`) una
corrida con `n = 1000` puede tardar minutos u horas con la fila en `running`.

## Las cuatro preguntas que el contrato deja abiertas (verbatim de la issue)

1. **Presupuesto de tiempo en `run_tunable_cc`** (`deadline_ms`), comprobado dentro del bucle de
   merge: al agotarse, ¿devuelve el agregado actual o error explícito?
2. **Determinismo**: si corta por reloj, dos corridas con la misma semilla dejan de coincidir. Eso
   rompe la reproducibilidad que el repo promete, así que o el corte es por **número de
   operaciones** (determinista) o el resultado parcial **se marca como tal**.
3. **Presupuesto por operaciones** (alternativa determinista): contar merges evaluados, no solo
   intentos de rotación, para que el techo sea comparable entre valores de `n`.
4. **Celery**: `time_limit`/`soft_time_limit` en la tarea es la red de seguridad que existe con o
   sin esto, y hoy **no está configurada**.

**Ninguna de las cuatro está decidida.** Este trabajo empieza por la Fase 0, que es la que permite
decidirlas con números en vez de con opinión: el repositorio ya pagó dos veces por lockear
hipótesis numéricas sin diagnósticos.

## Decisión (lockeada 2026-11-17)

**Presupuesto por operaciones + `time_limit` de Celery.** Las cuatro preguntas quedan resueltas así:

1. **Qué se cuenta**: una sola cuenta de operaciones del bucle —merges evaluados, intentos de
   rotación y reintentos de selección de partícula—, que son los tres niveles anidados que producen
   el coste.
2. **Qué devuelve al cortar**: el **agregado parcial, marcado** con `budget_exhausted: true` y las
   operaciones consumidas. Es defendible **porque el corte es por contador, no por reloj**: con la
   misma semilla se corta en el mismo punto, así que el parcial es reproducible.
3. **Número inicial: 400 000 operaciones.** Sale del presupuesto medido más caro: `n = 1000` con 50
   intentos hace ~50 000 operaciones caras en 15.2 s (~3 300 ops/s), así que 400 000 ≈ **120 s**.
   **A calibrar al implementar el contador**, midiendo ops/s reales: el número es el punto de
   partida, no un dogma.
4. **Celery**: `soft_time_limit = 540 s` y `time_limit = 600 s`, como red para lo que el contador no
   cubre (un merge patológico, una máquina cargada). Hoy no está configurado.

**No se corta por reloj en el engine.** Si el proceso muere, lo corta Celery y la fila falla de
forma explícita.

## Specs

**S4.** *(decidida)* El engine implementa el presupuesto por operaciones con parcial marcado, y el
corte es **determinista**: misma semilla y mismo presupuesto dan el mismo resultado.

**S5.** *(decidida)* La tarea de Celery declara `soft_time_limit` y `time_limit`.

## Tasks

| ID | Qué | Specs | Ruta |
| --- | --- | --- | --- |
| D1 | Diagnóstico de coste: tabla `(n, attempts, semilla) → tiempo`, watchdog y coste por operación | S1, S2 | `aglogen_core/engine/examples/diagnostics/` + `Cargo.toml` |
| D2 | Medir la divergencia del corte por reloj, o declarar por qué no es medible sin implementarlo | S3 | idem |
| T3 | Implementar el presupuesto elegido | S4 | `engine/src/simulation/tunable_cc.rs` |
| T4 | Red de seguridad en Celery | S5 | `backend/` |

**D1 y D2 son diagnóstico puro**: no cambian el engine, ni el comportamiento por defecto.

## Restricciones de partida

- El bucle principal es `while clusters.len() > 1 && iterations < max_iterations`
  (`tunable_cc.rs:1184`) y anida tres niveles: `max_merge_retries`, `max_particle_selection_attempts`
  y `max_rotation_attempts`. Por eso el coste depende de `n`.
- El techo actual de `max_rotation_attempts` es `1..10_000` (#290).
- **No** hay diagnóstico de tiempo previo en `engine/examples/diagnostics/`.

## Log

**L1** (pedido de la persona, verbatim): «sí, arranca 310».

**L2** (estado del contrato): la issue está `status:approved` pero su cuerpo enumera **cuatro
decisiones abiertas**. Aprobar el trabajo no es decidir el corte, así que este documento las deja
explícitas y el trabajo arranca por medirlas.

**L3** (medición previa de la issue, de #290): `n=20/50` intentos → 0.015 s; `n=20/100_000` →
19.2 s; `n=100/50` → 0.108 s; `n=100/5_000` → 6.5 s; `n=100/50_000` → **>60 s (timeout)**.

**L4** (Fase 0, `73174a6`): con watchdog de 30 s, `n=1000` con 10 000 intentos **no termina con
ninguna semilla**, y `n=500/10_000` tampoco. El **coste por merge no es estable en n**: 0.0026 s
(`n=20`) contra 0.0153 (`n=1000`), **5.9×** — por eso un presupuesto por operaciones acota
operaciones, no segundos, y hay que fijarlo para el peor caso. Dos corridas con la misma semilla dan
resultados **idénticos** salvo el campo de tiempo, que es lo que hace del corte por contador el
único que preserva la reproducibilidad.

**L5** (decisión de la persona, verbatim): «310 -> presupuesto por operaciones más time_limit de
Celery. Número exacto...propón uno y empecemos con ese.» Propuesto y aceptado: **400 000
operaciones**, parcial marcado, Celery 540/600 s.
