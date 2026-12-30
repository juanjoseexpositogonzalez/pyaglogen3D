# #523 Phase 0 — FRAKTAL (MATLAB) vs pyAgloGen3D, measured before locking

Date: 2026-12-30. Branch `feat/523-fraktal-parity`. Task T1 of
`odd/tasks/523-fraktal-parity.md`.

There is no MATLAB or Octave on this machine. Every MATLAB value here comes
from the text of `matlab_reference/fraktal/*.m`, transcribed by hand into the
diagnostic. The transcription of the kf prefactor (`buscafractal2012.m:11-34`)
agrees with the engine's pinned values to 0 (check A0). The engine side is
called only through its public API. No engine source was changed.

Two limits of that transcription. First, `fminbnd` (the fallback at
`buscafractal2012.m:80-97`) is replaced by a golden-section stand-in (TolX
1e-4), so every number that depends on the fallback (the 179 / 21 split below)
depends on that stand-in, not on MATLAB's own `fminbnd`. Second, the MATLAB
side of D1–D4 does not transcribe the geometry of `dimfrac2012.m:14-32`: it
takes Rg₂D and Ap from the engine's own `calculate_geometry` / `color_segment`.

## Files

| File | Content |
| --- | --- |
| `aglogen_core/engine/examples/diagnostics/fraktal_matlab_parity_phase0.rs` | The diagnostic |
| `phase0_output.txt` | Full output of the run (deterministic: two runs were byte-identical) |
| `phase0_cases.csv` | Mini-corpus results, one row per case (992 rows) |

Reproduce:

```bash
cd aglogen_core && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 \
  cargo run --release -p aglogen-engine --example fraktal_matlab_parity_phase0
```

## Inputs

- **A, B**: closed-form formulas, no images.
- **C**: `docs/validation/493/recalculo_fraktal_2012.csv`. This file holds the
  production images recalculated with the current engine (`df_despues`).
  7922 rows; 7311 have a Df.
- **D**: a deterministic mini-corpus built in Rust. The MATLAB solver in D1–D4
  receives Rg₂D and Ap measured by the engine on each image, so D1 validates
  the solver (`buscafractal2012.m` + the outer loop of `dimfrac2012.m`), not
  geometry or segmentation parity. It has 8 sizes
  (np0 = 10, 30, 50, 100, 200, 300, 500, 1000) × 4 target Df (1.5, 1.8, 2.1,
  2.4) × the 31 views of the #493 corpus, so 992 cases. The clusters come from
  tunable CC (kf = 1.3, monodisperse). Each case is rendered at 512 px like
  `render_projection_png`: grey 76 face, black 1 px edge, white background, no
  anti-aliasing. Calibration uses the true primary size, dpo = 25 nm. The
  analysis uses δ = 1.10 and the fixed 10–240 segmentation.
  The #493 corpus itself is not in the repo (its rendering is Python and
  matplotlib), so D is a stand-in. It is not that corpus.

## Results

### A. Formulas

| Item | MATLAB (`.m` line) | Engine | Measured gap |
| --- | --- | --- | --- |
| Rg correction, granulated (D4) | `Rg + (2.165-19.315(δ-1))·1e-5·Rg^(2.928+5.414(δ-1))` (`dimfrac2012.m:40`) | `Rg·√1.5` (`image_processing.rs`, #451) | Depends on Rg₂D and δ. See the table below |
| Rg correction, voxel and non-granulated (D6) | `Rg + 2.165e-5·Rg^2.928` (`dimfrac2012.m:44`, `:48`) | `apply_3d_correction_voxel` | 0 over Rg₂D = 1..1000 nm |
| `m` table, 6 branches × δ ∈ {1, 1.1, 1.15} (D5) | `dimfrac2012.m:38-62` | `calculate_m_exponent`; voxel `m_exponent` default 1.0 | 0 in all 18 cases |
| npo limit (D14) | `npo2>=5`, not rounded (`dimfrac2012.m:102`, `:180`) | `round(npo)<5` | They differ for npo in [4.5, 5) |

Granulated correction (A1). The engine factor is a constant 1.224745.

| Rg₂D (nm) | Engine | MATLAB δ=1 | δ=1.05 | δ=1.10 | δ=1.15 |
| --- | --- | --- | --- | --- | --- |
| 50 | 61.24 | 52.04 (×1.041) | 53.26 (×1.065) | 51.83 (×1.037) | 33.44 (×0.669) |
| 100 | 122.47 | 115.54 (×1.155) | 129.94 (×1.299) | 120.28 (×1.203) | −121.24 |
| 121 | 148.19 | 148.16 (×1.224) | 176.10 (×1.455) | 160.29 (×1.325) | −330.32 |
| 200 | 244.95 | 318.27 (×1.591) | 474.93 (×2.375) | 424.64 (×2.123) | −2756.25 |
| 400 | 489.90 | 1300.10 (×3.250) | 2924.17 (×7.310) | 2888.13 (×7.220) | −39102.44 |

Thresholds in closed form (A2), with `A = (2.165-19.315(δ-1))·1e-5` and
`B = 2.928+5.414(δ-1)`:

| δ | Rg₂D where MATLAB = √1.5 | Rg₂D where factor > 2 | Rg₂D where Rg₃D ≤ 0 |
| --- | --- | --- | --- |
| 1.00 | 121.09 | 262.64 | never |
| 1.05 | 87.77 | 173.05 | never |
| 1.10 | 104.25 | 190.81 | never |
| 1.12 | never | never | 180.40 |
| 1.15 | never | never | 74.84 |
| 2/√3 | never | never | 68.95 |

The coefficient is zero at δ = 1.112089. The seven §6.2 pins recompute to
52.041936, 148.155229, 318.269763, 129.943994, 120.280884, 33.443174 and
−121.237825. All seven match the spec.

### B. The pre-cut floor (S9)

This scan applies the pre-cut from `docs/validation/493/precut_restaurado.patch`
to npo = 5..2000, 5000, 1e4, 1e5 and 1e6, and to δ = 1, 1.05, 1.10, 1.15 and
2/√3. **The floor is always 1.1000**. The constant floor follows from the patch's
loop structure; the real evidence is that the smallest kf on [1, 3] is 1.4586
(npo = 9, δ = 1), so the downward scan never stops early.
**`buscafractal2012.m` has no pre-cut.** Its line 6 sweeps `dfmat=1:0.05:3`
from Df = 1 and keeps the first sign change. The pre-cut was added on the port
side; MATLAB never had it.

### C. Production images below the floor

Of the 7311 production images with a Df, **20 have Df < 1.10**. All 20 are
`presentation` images, all are `converged`, and the lowest Df is 1.0074. Three
of them have Df < 1.05. `buscafractal2012.m:6` sweeps from 1.0 with no pre-cut, so
MATLAB should bracket those roots. This is an extrapolation from reading line 6
and from the engine's results on those images; it was not measured, because the
MATLAB side was not run on the production images (only their Df from the engine
is available). The pre-cut would turn all 20 into failures.

### D. Mini-corpus (992 cases, δ = 1.10)

| Comparison | Both succeed | Status differs | max \|ΔDf\| | mean \|ΔDf\| | max \|Δkf\| |
| --- | --- | --- | --- | --- | --- |
| D1 Engine native vs MATLAB solver transcription (same Rg₂D and Ap), correction off | 992 | 0 | 1.221e-5 | 1.083e-6 | 5.253e-6 |
| D2 MATLAB started at npo = 1e6 vs at npo = 50 | 992 | 0 | 1.221e-5 | 1.120e-6 | 5.253e-6 |
| D3 MATLAB full sweep vs pre-cut floor 1.10 | 992 | 0 | 8.9e-16 | 7.2e-17 | 1.0e-7 |
| D4 Engine correction on (√1.5) vs MATLAB correction on (`:40`) | 844 | 148 | 0.605 | 0.211 | 0.186 |
| D5 Engine fixed 10–240 vs engine Otsu (synthetic render, see conclusion 6) | 992 | 0 | 0 | 0 | 0 |

D3 explained. Df is identical to 8.9e-16 but kf differs by up to 1.0e-7. The
bisection in `buscafractal2012.m` quantizes Df, so both sweeps end on the same
Df. The first outer-loop call differs, though (at npo = 1e6 the root is below
1.10, so the pre-cut lands elsewhere), and the iteration reaches the same Df
along a different path. The npo it carries differs by up to 5.4e-8 relative,
and kf = kf(Df, npo) inherits that. In the worst case (np0 = 10, Df 1.5,
az 0, el 30) the call count is 5 in both and the Df is the same to the last
digit. The output file lists it. This is not a comparison bug.

Other counts (out of 992 cases):

- MATLAB with correction off, δ = 1.10: 992 successes (`-`).
- MATLAB with correction on, δ = 1.10: 844 successes and 148
  `Df fuera rango`. The engine succeeds in all 148 of those cases. Every
  failure has a MATLAB correction factor ≥ 2.19. The factor goes above 2 in
  278 cases.
- MATLAB with correction on, δ = 1.15: 668 `Rg<=0` (Rg₂D ≥ 74.84 nm), 179
  `No hay convergencia`, 21 `Df fuera rango` and only 124 successes. At
  δ = 1.10 the 148 failures are all `Df fuera rango` and none is
  `No hay convergencia`. The 179 / 21 split depends on the golden-section
  stand-in for `fminbnd` (see the top of this file).
- MATLAB's outer loop never reached `contaux = 50`. No case had npo in
  [4.5, 5).

## Conclusions

1. **Formulas.** The voxel and non-granulated Rg correction and the `m` table
   are already identical to MATLAB (gap 0). The only formula divergence is the
   granulated Rg correction (D4). It is large: |ΔDf| averages 0.21 and reaches
   0.61. It also changes outcomes: 148 of 992 cases fail in MATLAB at
   δ = 1.10, and at δ = 1.15 most cases cannot be computed at all. The
   `matlab_compat` mode reproduces this only if it carries its own function.
2. **§2.6 warning thresholds are confirmed.** The coefficient turns negative at
   δ = 1.112089. Rg₃D ≤ 0 starts at Rg₂D = 74.84 nm for δ = 1.15. Every
   MATLAB failure at δ = 1.10 is in the factor > 2 region (≥ 2.19).
3. **With the correction off, the two codes agree to 1.2e-5 in Df.** The start
   point alone produces a gap of the same maximum: D2 (MATLAB at npo = 1e6 vs
   MATLAB at npo = 50) has max |ΔDf| = 1.221e-5, equal to D1's. The means are
   not equal (1.083e-6 in D1, 1.120e-6 in D2), and D2 compares MATLAB with
   itself at two starts, not with the engine's multi-start, so it does not
   prove the whole D1 gap is the start point. The 1e-4 tolerance follows from
   the iteration's stop criterion (`incr = 1e-4`, `dimfrac2012.m:12`): both
   outer loops stop at |ΔDf| < 1e-4. The §6.7 tolerance of 1e-9 does not hold
   between `native` (several starts) and `matlab_compat` (npo = 1e6).
4. **The pre-cut is not MATLAB.** Its floor is always 1.10, and it removes 20
   real converged production images. On the mini-corpus it changes nothing,
   because no root falls below 1.10.
5. **The fallback in `buscafractal2012.m` cannot succeed.** Line 92 computes
   `zpc` with `Azp` and `Bzp` swapped compared with line 85. When there is no
   sign change, `fminbnd` runs (lines 87-96). If it lands outside
   (1.001, 2.999), `dfc = 0` and `dimfrac2012.m:69-82` reports `Df fuera rango`.
   Only when it lands at an interior point is `fun_aprox ≠ 0`, and then
   `dimfrac2012.m:100` reports `No hay convergencia`. Either way the fallback
   never gives a result. The run shows both outcomes: at δ = 1.10 the 148
   failures are `Df fuera rango` and none is `No hay convergencia`; at
   δ = 1.15 the split is 179 `No hay convergencia` and 21 `Df fuera rango`.
   That split depends on the golden-section stand-in for `fminbnd`.
6. **Segmentation (D8)** shows no difference (D5) on this synthetic render, which
   has only three grey levels. That is a limit of the render; it does not
   show that D8 is equivalent. Anti-aliased real images need their own check.

## Open decisions for the persona

- **S9 vs the `.m`:** S9 asks for «la de `buscafractal2012.m` con el corte
  previo, piso ≈ 1,10». The `.m` has no pre-cut (B), and the pre-cut would
  lose 20 production images (C). Should `matlab_compat` use the `.m` sweep
  from 1.0, which is the parity choice, or the pre-cut as S9 says?
- **§6.7 tolerance:** the measured gap is 1.2e-5, not 1e-9 (D1, D2). The test
  could compare at 1e-4, the outer-loop tolerance. Or it could give `native`
  the same single start as `matlab_compat`.
- **Fallback (`buscafractal2012.m:92`):** should `matlab_compat` reproduce the
  swapped `zpc`, as the spec rule «tal cual» implies, so that every no-bracket
  case fails (with `No hay convergencia` or `Df fuera rango`, depending on
  where `fminbnd` lands)?
