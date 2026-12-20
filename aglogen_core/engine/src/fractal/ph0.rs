//! Persistent-homology dimension of degree 0 (PH₀) (#467).
//!
//! For a finite sample `x = {x₁, …, x_m}`, the degree-0 persistence functional
//! is
//!
//! ```text
//! E⁰_α(x) = Σ_{(b,d) ∈ PH₀(x)} (d − b)^α
//! ```
//!
//! In the Čech/Rips filtration the finite PH₀ bars are exactly the edges of the
//! Euclidean minimum spanning tree (EMST), so `E⁰_α(x) = Σ_{e ∈ EMST(x)} |e|^α`.
//! For samples of a *d*-Ahlfors-regular measure, `E⁰_α ~ m^{(d−α)/d}`; fitting
//! `log E` against `log m` gives a slope `b`, and
//!
//! ```text
//! D_PH0 = α / (1 − b)
//! ```
//!
//! **Saturation rule (mandatory)**: the monomer centers are ~2a apart (a = the
//! monomer radius). Using all of them makes every MST edge ≈ 2a and measures
//! the monomer instead of the aggregate (a synthetic fractal with D = 1.771
//! reads 2.12 near m ≈ N and 1.86 with m ≪ N). The estimator therefore samples
//! random subsets of `m ≪ N` centers (`max_fraction = 0.2` by default) and
//! warns when `max_fraction > 0.3` or `N < 500`.
//!
//! References: Schweinhart, *Persistent homology and the upper box dimension*
//! (arXiv:1802.00533); Schweinhart, *Fractal dimension and the persistent
//! homology of random geometric complexes* (arXiv:1808.02196); Jaquette &
//! Schweinhart, *Fractal dimension estimation with persistent homology*
//! (arXiv:1907.11182); Adams et al., *A fractal dimension for measures via
//! persistent homology* (arXiv:1808.01079).
//!
//! Implementation note (option A of #467): the EMST is computed with Prim's
//! algorithm on the complete graph in O(m²) — the MST of the complete graph
//! *is* the EMST, so no Delaunay triangulation (and no new crate) is needed,
//! and degenerate inputs (coplanar/collinear) need no special path.

use rand::seq::index::sample as rand_sample;
use rand::Rng;
use rand::SeedableRng;
use rand_pcg::Pcg64;

/// Result of the PH₀ dimension estimator (`ph0_dimension`).
#[derive(Debug, Clone)]
pub struct Ph0DimensionResult {
    /// `D_PH0 = α / (1 − b)`.
    pub dimension: f64,
    /// `σ_D = α · σ_b / (1 − b)²`, with `σ_b` the standard error of the slope.
    pub dimension_stderr: f64,
    /// Slope `b` of `log E` against `log m`.
    pub slope: f64,
    /// Intercept of that fit.
    pub intercept: f64,
    /// Coefficient of determination of the fit.
    pub r2: f64,
    /// The α used in `E⁰_α`.
    pub alpha: f64,
    /// Sub-sample sizes used.
    pub m_values: Vec<usize>,
    /// `log` of the mean `E⁰_α` per `m`.
    pub log_e_mean: Vec<f64>,
    /// Dispersion of `log E⁰_α` across replicates, per `m`.
    pub log_e_std: Vec<f64>,
    /// Total number of (unique) points.
    pub n_points: usize,
    /// Replicates per `m`.
    pub n_reps: usize,
    /// Non-fatal advice (saturation / α ≥ D).
    pub warnings: Vec<String>,
}

/// Sum of `|e|^alpha` over the edges of the Euclidean minimum spanning tree of
/// the subsample `idx` (Prim on the complete graph, O(m²)).
fn emst_weight_sum(points: &[[f64; 3]], idx: &[usize], alpha: f64) -> f64 {
    let m = idx.len();
    if m < 2 {
        return 0.0;
    }
    let mut in_tree = vec![false; m];
    let mut best = vec![f64::INFINITY; m];
    best[0] = 0.0;
    let mut total = 0.0;
    for _ in 0..m {
        let mut u = usize::MAX;
        let mut bu = f64::INFINITY;
        for i in 0..m {
            if !in_tree[i] && best[i] < bu {
                bu = best[i];
                u = i;
            }
        }
        in_tree[u] = true;
        if bu.is_finite() {
            total += bu.powf(alpha);
        }
        let pu = points[idx[u]];
        for v in 0..m {
            if !in_tree[v] {
                let pv = points[idx[v]];
                let d =
                    ((pu[0] - pv[0]).powi(2) + (pu[1] - pv[1]).powi(2) + (pu[2] - pv[2]).powi(2))
                        .sqrt();
                if d < best[v] {
                    best[v] = d;
                }
            }
        }
    }
    total
}

/// Ordinary least squares of `y` against `x`: `(slope, intercept, r2, slope_stderr)`.
fn ols(x: &[f64], y: &[f64]) -> (f64, f64, f64, f64) {
    let k = x.len() as f64;
    let mx = x.iter().sum::<f64>() / k;
    let my = y.iter().sum::<f64>() / k;
    let sxx: f64 = x.iter().map(|v| (v - mx).powi(2)).sum();
    let syy: f64 = y.iter().map(|v| (v - my).powi(2)).sum();
    let sxy: f64 = x.iter().zip(y).map(|(a, b)| (a - mx) * (b - my)).sum();
    let slope = if sxx > 0.0 { sxy / sxx } else { 0.0 };
    let intercept = my - slope * mx;
    let r2 = if syy > 0.0 && sxx > 0.0 {
        (sxy * sxy) / (sxx * syy)
    } else {
        0.0
    };
    let sse: f64 = x
        .iter()
        .zip(y)
        .map(|(a, b)| (b - (intercept + slope * a)).powi(2))
        .sum();
    let dof = (x.len() as f64 - 2.0).max(1.0);
    let stderr = if sxx > 0.0 {
        (sse / dof / sxx).sqrt()
    } else {
        0.0
    };
    (slope, intercept, r2, stderr)
}

/// Remove exact duplicate points (order preserved, first occurrence kept).
///
/// JD467-A-011: sort-based O(N log N). The old linear rescan was O(N²) —
/// ~1.25e9 triple comparisons at N=50k — and dominated the estimator at
/// the top of the size range the saturation rule is meant for. Coordinates
/// are validated finite upstream, so the lexicographic order is a total
/// order and exact-equal points are adjacent after the stable sort; the
/// later input index of each adjacent equal pair is the duplicate.
fn dedupe(points: &[[f64; 3]]) -> Vec<[f64; 3]> {
    let mut order: Vec<usize> = (0..points.len()).collect();
    order.sort_by(|&a, &b| {
        let (p, q) = (&points[a], &points[b]);
        p[0].partial_cmp(&q[0])
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| p[1].partial_cmp(&q[1]).unwrap_or(std::cmp::Ordering::Equal))
            .then_with(|| p[2].partial_cmp(&q[2]).unwrap_or(std::cmp::Ordering::Equal))
    });
    let mut is_dup = vec![false; points.len()];
    for w in order.windows(2) {
        let (p, q) = (&points[w[0]], &points[w[1]]);
        if p[0] == q[0] && p[1] == q[1] && p[2] == q[2] {
            is_dup[w[1]] = true;
        }
    }
    points
        .iter()
        .enumerate()
        .filter(|(i, _)| !is_dup[*i])
        .map(|(_, p)| *p)
        .collect()
}

/// Squared-distance arithmetic (dx² + dy² + dz² in f64) overflows when the
/// coordinate span exceeds ~1e153; the estimator is scale-free, so the
/// caller can always rescale. This guard turns what used to be a Prim
/// panic (unreachable node -> usize::MAX index) into a readable refusal.
fn reject_oversized_span(prefix: &str, points: &[[f64; 3]]) -> Result<(), String> {
    const MAX_SPAN: f64 = 1.0e153;
    let mut min = [f64::INFINITY; 3];
    let mut max = [f64::NEG_INFINITY; 3];
    for p in points {
        for a in 0..3 {
            min[a] = min[a].min(p[a]);
            max[a] = max[a].max(p[a]);
        }
    }
    for a in 0..3 {
        if max[a] - min[a] > MAX_SPAN {
            return Err(format!(
                "{prefix}: the point set spans more than 1e153 on one axis — squared distances                  would overflow f64; rescale the cloud (the estimator is scale-free)"
            ));
        }
    }
    Ok(())
}

/// PH₀ dimension estimator (see the module docs).
///
/// `seed: Some(s)` makes the sampling reproducible; `None` draws from entropy.
#[allow(clippy::too_many_arguments)]
pub fn ph0_dimension(
    points: &[[f64; 3]],
    alpha: f64,
    m_values: Option<&[usize]>,
    n_m: usize,
    m_min: usize,
    max_fraction: f64,
    n_reps: usize,
    seed: Option<u64>,
) -> Result<Ph0DimensionResult, String> {
    if !alpha.is_finite() || alpha <= 0.0 {
        return Err("ph0: alpha must be positive and finite".to_string());
    }
    if points.len() < 50 {
        return Err(format!(
            "ph0: at least 50 points are required (got {})",
            points.len()
        ));
    }
    if points
        .iter()
        .any(|p| !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite())
    {
        return Err("ph0: all coordinates must be finite".to_string());
    }
    reject_oversized_span("ph0", points)?;
    if !(max_fraction > 0.0 && max_fraction <= 1.0) {
        return Err("ph0: max_fraction must be in (0, 1]".to_string());
    }
    if n_reps < 2 {
        return Err("ph0: n_reps must be >= 2".to_string());
    }

    let pts = dedupe(points);
    let n = pts.len();
    let mut warnings: Vec<String> = Vec::new();
    if max_fraction > 0.3 {
        warnings.push(format!(
            "ph0: max_fraction={max_fraction} > 0.3 — the estimator saturates at the monomer scale (MST edges ~2a) and may measure the monomer, not the aggregate"
        ));
    }
    if n < 500 {
        warnings.push(format!(
            "ph0: N={n} < 500 — short range of scales, bias expected"
        ));
    }

    let ms: Vec<usize> = match m_values {
        Some(v) => {
            let mut v = v.to_vec();
            v.sort_unstable();
            v.dedup();
            // JD467-B-006: explicit m_values near N run exactly the
            // saturated monomer-scale regime the rule warns about — the
            // warning fires for them too, not only for max_fraction.
            if let Some(&m_top) = v.last() {
                if (m_top as f64) > 0.3 * n as f64 {
                    warnings.push(format!(
                        "ph0: m_values top out at {m_top} > 0.3*N={n} — the estimator saturates at the monomer scale (MST edges ~2a) and may measure the monomer, not the aggregate"
                    ));
                }
            }
            v
        }
        None => {
            let m_max = ((max_fraction * n as f64).floor() as usize).max(m_min);
            if m_min < 3 || m_max < 4 || m_max > n {
                return Err(format!(
                    "ph0: cluster too small for a scale range (N={n}, m_min={m_min}, m_max={m_max})"
                ));
            }
            let n_m = n_m.max(2);
            let mut v: Vec<usize> = Vec::new();
            for i in 0..n_m {
                let t = i as f64 / (n_m - 1) as f64;
                let m = if n_m == 1 {
                    m_max
                } else {
                    (m_min as f64 * (m_max as f64 / m_min as f64).powf(t))
                        .round()
                        .max(m_min as f64) as usize
                };
                let m = m.min(m_max);
                if !v.contains(&m) {
                    v.push(m);
                }
            }
            v.sort_unstable();
            v
        }
    };
    if ms.len() < 4 {
        return Err(format!(
            "ph0: fewer than 4 distinct m values between m_min and max_fraction*N — the cluster is too small for the PH₀ estimator (N={n}, m_values={:?})",
            ms
        ));
    }
    if ms.iter().any(|&m| m < 3 || m > n) {
        return Err("ph0: every m value must satisfy 3 <= m <= N".to_string());
    }

    let mut rng: Pcg64 = match seed {
        Some(s) => Pcg64::seed_from_u64(s),
        None => {
            let s: u64 = rand::thread_rng().gen();
            Pcg64::seed_from_u64(s)
        }
    };

    let mut log_e_mean = Vec::with_capacity(ms.len());
    let mut log_e_std = Vec::with_capacity(ms.len());
    let mut log_m = Vec::with_capacity(ms.len());
    for &m in &ms {
        let mut logs = Vec::with_capacity(n_reps);
        for _ in 0..n_reps {
            let idx = rand_sample(&mut rng, n, m).into_vec();
            let e = emst_weight_sum(&pts, &idx, alpha);
            if e > 0.0 {
                logs.push(e.ln());
            }
        }
        if logs.is_empty() {
            return Err(format!("ph0: E vanished for every replicate of m={m}"));
        }
        let k = logs.len() as f64;
        let mean_log = logs.iter().sum::<f64>() / k;
        // Mean of E (not mean of log) per the spec, then take the log.
        let mean_e = logs.iter().map(|l| l.exp()).sum::<f64>() / k;
        let var = logs.iter().map(|l| (l - mean_log).powi(2)).sum::<f64>() / (k - 1.0).max(1.0);
        log_e_mean.push(mean_e.ln());
        log_e_std.push(var.sqrt());
        log_m.push((m as f64).ln());
    }

    let (slope, intercept, r2, slope_stderr) = ols(&log_m, &log_e_mean);
    // JD467-A-010: `slope >= 1.0` is false for NaN — an overflowed E
    // (huge alpha) must refuse, not return a NaN dimension as a
    // measurement.
    if !slope.is_finite() {
        return Err(format!(
            "ph0: the log E regression produced a non-finite slope ({slope}) — alpha={alpha} overflows the edge energies; lower it"
        ));
    }
    if slope >= 1.0 {
        return Err(format!(
            "ph0: slope b={slope} >= 1 — no scaling (D_PH0 undefined); α must be below the dimension and m must stay in the scaling range"
        ));
    }
    let dimension = alpha / (1.0 - slope);
    let dimension_stderr = alpha * slope_stderr / (1.0 - slope).powi(2);
    if alpha >= dimension {
        warnings.push(format!(
            "ph0: α={alpha} >= D={dimension:.3} — α must stay below the dimension; the estimate is unreliable"
        ));
    }

    Ok(Ph0DimensionResult {
        dimension,
        dimension_stderr,
        slope,
        intercept,
        r2,
        alpha,
        m_values: ms,
        log_e_mean,
        log_e_std,
        n_points: n,
        n_reps,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 3D Cantor dust: at every level each cube splits into 3×3×3 sub-cubes and
    /// `k` of them are kept at random. `D = log(k)/log(3)`.
    fn cantor_dust(seed: u64, k: usize, levels: usize) -> Vec<[f64; 3]> {
        let mut rng = Pcg64::seed_from_u64(seed);
        let mut cells: Vec<([f64; 3], f64)> = vec![([0.5, 0.5, 0.5], 1.0)];
        for _ in 0..levels {
            let mut next: Vec<([f64; 3], f64)> = Vec::with_capacity(cells.len() * k);
            for (c, side) in &cells {
                let child = side / 3.0;
                let mut chosen: Vec<usize> = rand_sample(&mut rng, 27, k).into_vec();
                chosen.sort_unstable();
                for idx in chosen {
                    let ix = (idx / 9) as i64 - 1;
                    let iy = ((idx / 3) % 3) as i64 - 1;
                    let iz = (idx % 3) as i64 - 1;
                    next.push((
                        [
                            c[0] + ix as f64 * child,
                            c[1] + iy as f64 * child,
                            c[2] + iz as f64 * child,
                        ],
                        child,
                    ));
                }
            }
            cells = next;
        }
        cells.into_iter().map(|(c, _)| c).collect()
    }

    fn uniform_cube(seed: u64, n: usize) -> Vec<[f64; 3]> {
        let mut rng = Pcg64::seed_from_u64(seed);
        (0..n)
            .map(|_| [rng.gen::<f64>(), rng.gen::<f64>(), rng.gen::<f64>()])
            .collect()
    }

    fn line_with_noise(n: usize, noise: f64) -> Vec<[f64; 3]> {
        let mut rng = Pcg64::seed_from_u64(7);
        (0..n)
            .map(|i| {
                let t = i as f64 / (n as f64 - 1.0);
                [t, t * 0.5, t * 0.25 + (rng.gen::<f64>() - 0.5) * noise]
            })
            .collect()
    }

    #[test]
    fn ph0_cantor_fractal_matches_reference() {
        let pts = cantor_dust(2024, 7, 5);
        assert_eq!(pts.len(), 16_807);
        let r = ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, Some(11)).unwrap();
        let d_ref = 7f64.ln() / 3f64.ln(); // 1.7712
        assert!(
            (r.dimension - d_ref).abs() < 0.15,
            "D_PH0={} vs ref {d_ref}",
            r.dimension
        );
        assert!(r.dimension_stderr > 0.0);
        assert!(r.r2 > 0.9, "r2={}", r.r2);
    }

    #[test]
    fn ph0_uniform_volume_reads_three() {
        let pts = uniform_cube(5, 5000);
        let r = ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, Some(3)).unwrap();
        assert!(
            (r.dimension - 3.0).abs() < 0.2,
            "D_PH0={} vs 3",
            r.dimension
        );
    }

    #[test]
    fn ph0_line_reads_one() {
        let pts = line_with_noise(2000, 1e-9);
        let r = ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, Some(2)).unwrap();
        assert!(
            (r.dimension - 1.0).abs() < 0.1,
            "D_PH0={} vs 1",
            r.dimension
        );
    }

    #[test]
    fn ph0_saturation_warns_with_large_max_fraction() {
        let pts = cantor_dust(2024, 7, 4);
        let r = ph0_dimension(&pts, 1.0, None, 7, 30, 0.95, 5, Some(1)).unwrap();
        assert!(
            r.warnings.iter().any(|w| w.contains("max_fraction")),
            "expected saturation warning, got {:?}",
            r.warnings
        );
    }

    /// JD467-A-011: the sort-based dedupe keeps the FIRST occurrence and
    /// the original input order (a naive sort-and-chop would reorder).
    #[test]
    fn ph0_dedupe_preserves_input_order() {
        let pts = vec![
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [2.0, 2.0, 2.0],
        ];
        let d = dedupe(&pts);
        assert_eq!(d, vec![[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [2.0, 2.0, 2.0]]);
    }

    /// JD467-A-009/B-007: the documented refusals need witnesses.
    #[test]
    fn ph0_refuses_bad_alpha_reps_and_fraction() {
        let pts = uniform_cube(5, 600);
        // alpha <= 0
        let e = super::ph0_dimension(&pts, 0.0, None, 7, 30, 0.2, 10, None);
        assert!(e.is_err() && e.unwrap_err().contains("alpha"));
        // non-finite alpha
        let e = super::ph0_dimension(&pts, f64::NAN, None, 7, 30, 0.2, 10, None);
        assert!(e.is_err() && e.unwrap_err().contains("alpha"));
        // n_reps < 2
        let e = super::ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 1, None);
        assert!(e.is_err() && e.unwrap_err().contains("n_reps"));
        // max_fraction outside (0, 1]
        let e = super::ph0_dimension(&pts, 1.0, None, 7, 30, 1.5, 10, None);
        assert!(e.is_err() && e.unwrap_err().contains("max_fraction"));
        let e = super::ph0_dimension(&pts, 1.0, None, 7, 30, 0.0, 10, None);
        assert!(e.is_err() && e.unwrap_err().contains("max_fraction"));
    }

    /// JD467-A-009: the N < 500 warning fires on a short cloud.
    #[test]
    fn ph0_warns_on_short_cloud() {
        let pts = uniform_cube(5, 300);
        let r = super::ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, None)
            .expect("300 points still measure");
        assert!(
            r.warnings.iter().any(|w| w.contains("< 500")),
            "expected the short-range warning, got {:?}",
            r.warnings
        );
    }

    /// JD467-B-006: explicit m_values near N run the saturated monomer
    /// regime — the saturation warning must fire for them too.
    #[test]
    fn ph0_warns_when_explicit_m_values_saturate() {
        let pts = uniform_cube(5, 600);
        let r = super::ph0_dimension(
            &pts,
            1.0,
            Some(&[30, 100, 200, 400, 590]),
            7,
            30,
            0.2, // unused for explicit m_values — the warning keyed on them
            10,
            None,
        )
        .expect("explicit m_values should still measure");
        assert!(
            r.warnings.iter().any(|w| w.contains("saturat")),
            "expected a saturation warning for m near N, got {:?}",
            r.warnings
        );
    }

    /// JD467-A-010: a NaN slope (E overflow) must be a readable refusal,
    /// not a NaN dimension returned as a measurement. The cube is scaled
    /// ×10 so MST edges exceed 1 and |e|^alpha overflows to +inf (in a
    /// unit cube the energies underflow to 0 and the separate
    /// E-vanished refusal fires first).
    #[test]
    fn ph0_refuses_overflowed_energy() {
        let pts: Vec<[f64; 3]> = uniform_cube(5, 600)
            .into_iter()
            .map(|p| [p[0] * 10.0, p[1] * 10.0, p[2] * 10.0])
            .collect();
        let e = super::ph0_dimension(&pts, 1e6, None, 7, 30, 0.2, 10, None);
        let msg = e
            .err()
            .expect("overflowed alpha must not be returned as NaN");
        assert!(msg.contains("non-finite slope"), "was: {msg}");
    }

    /// JD4672-A-003: the `slope >= 1.0` ("no scaling", b >= 1) refusal is
    /// the rule the §7 evidence depends on — it needs a witness. A ray of
    /// geometric gaps (x_j = 2^j) makes the MST dominated by the largest
    /// bridged gap: log E grows ~linearly in m, OLS slope ~1.3 >= 1, and
    /// the call must refuse with the "no scaling" message.
    #[test]
    fn ph0_refuses_superlinear_energy_growth() {
        let pts: Vec<[f64; 3]> = (0..481).map(|j| [2.0f64.powi(j), 0.0, 0.0]).collect();
        let e = super::ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, Some(42));
        let msg = e.err().expect("superlinear E growth must refuse");
        assert!(msg.contains("no scaling"), "was: {msg}");
    }

    /// Coordinates whose SQUARED distances overflow f64 (|x| > ~1e154)
    /// must refuse with a readable error. Before the guard this panicked
    /// inside Prim (unreachable nodes -> usize::MAX index) instead of
    /// returning an Err.
    #[test]
    fn ph0_refuses_huge_coordinates() {
        let pts: Vec<[f64; 3]> = (0..600).map(|j| [2.0f64.powi(j), 0.0, 0.0]).collect();
        let e = super::ph0_dimension(&pts, 1.0, None, 7, 30, 0.2, 10, Some(42));
        let msg = e
            .err()
            .expect("huge coordinates must be refused, not panic");
        assert!(msg.contains("rescale"), "was: {msg}");
    }

    #[test]
    fn ph0_reproducible_with_same_seed() {
        let pts = cantor_dust(9, 7, 3);
        let a = ph0_dimension(&pts, 1.0, None, 5, 20, 0.2, 4, Some(42)).unwrap();
        let b = ph0_dimension(&pts, 1.0, None, 5, 20, 0.2, 4, Some(42)).unwrap();
        assert_eq!(a.dimension, b.dimension);
        assert_eq!(a.log_e_mean, b.log_e_mean);
        assert_eq!(a.m_values, b.m_values);
    }

    #[test]
    fn ph0_rejects_invalid_inputs() {
        let small: Vec<[f64; 3]> = (0..10).map(|i| [i as f64, 0.0, 0.0]).collect();
        assert!(ph0_dimension(&small, 1.0, None, 7, 30, 0.2, 2, Some(1)).is_err());
        let mut nan_pts = uniform_cube(1, 60);
        nan_pts[3][1] = f64::NAN;
        assert!(ph0_dimension(&nan_pts, 1.0, None, 5, 20, 0.2, 2, Some(1)).is_err());
        let pts = uniform_cube(1, 100);
        // fewer than 4 distinct m values
        assert!(ph0_dimension(&pts, 1.0, None, 3, 90, 0.2, 2, Some(1)).is_err());
    }
}
