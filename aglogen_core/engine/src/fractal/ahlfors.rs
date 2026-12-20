//! Ahlfors-regularity diagnostic of an agglomerate (#467).
//!
//! A measure μ is *Q-Ahlfors regular* in a range of scales `[r_min, r_max]`
//! when there are constants `0 < c ≤ C` such that
//!
//! ```text
//! c · r^Q ≤ μ(B(x, r)) ≤ C · r^Q   for every x in the support and r ∈ [r_min, r_max].
//! ```
//!
//! For an agglomerate μ is the counting measure on the monomer centers:
//! `N(x, r)` = number of centers within distance `r` of `x`, **excluding `x`
//! itself**. This is a local generalisation of the mass-radius analysis: the
//! same law is demanded from *every* monomer, not only from the center of
//! mass. The result answers two questions: (a) the exponent Q and how much it
//! varies between monomers; (b) how far apart c and C are — i.e. whether the
//! aggregate is homogeneous or has dense and dilute regions. It is also the
//! hypothesis under which Schweinhart's theorem guarantees that D_PH0 equals
//! the Hausdorff dimension, so it tells whether to trust `ph0_dimension`.
//!
//! Measured checks (spec §3.4): in a uniform cube the interior slope mean is
//! 3.03; without excluding the point itself and with radii where N ≈ 1 it read
//! 2.54 — hence the `min_count` floor and the self-exclusion are mandatory.
//!
//! References: Schweinhart (arXiv:1802.00533, arXiv:1808.02196); Jaquette &
//! Schweinhart (arXiv:1907.11182); Adams et al. (arXiv:1808.01079); David &
//! Semmes, *Singular integrals and rectifiable sets in Rⁿ*, Astérisque 193
//! (1991) — definition of Ahlfors-David regularity.

use rand::seq::index::sample as rand_sample;
use rand::Rng;
use rand::SeedableRng;
use rand_pcg::Pcg64;

/// Result of the Ahlfors-regularity diagnostic (`ahlfors_regularity`).
#[derive(Debug, Clone)]
pub struct AhlforsResult {
    /// Global exponent: fit of `log(median_x N(x, r))` against `log r`.
    pub q: f64,
    /// Per-center slopes (only centers with every N(x, r) > 0).
    pub local_slopes: Vec<f64>,
    /// Mean of the local slopes.
    pub slope_mean: f64,
    /// Standard deviation of the local slopes.
    pub slope_std: f64,
    /// 5th percentile of the local slopes.
    pub slope_p05: f64,
    /// 95th percentile of the local slopes.
    pub slope_p95: f64,
    /// Lower constant (5th percentile of the normalised `ρ = N / r^D`).
    pub c: f64,
    /// Upper constant (95th percentile of the normalised `ρ`).
    pub big_c: f64,
    /// `C / c`.
    pub regularity_ratio: f64,
    /// `max / min` of the normalised `ρ`, unclipped.
    pub regularity_ratio_minmax: f64,
    /// The radii used.
    pub radii: Vec<f64>,
    /// Number of centers analysed.
    pub n_centers: usize,
    /// Centers dropped from the local fit (some N(x, r) was 0).
    pub n_centers_dropped: usize,
    /// Non-fatal advice (e.g. not enough interior centers).
    pub warnings: Vec<String>,
}

/// Linear-interpolated percentile of an ascending-sorted slice (numpy-style).
fn percentile(sorted: &[f64], p: f64) -> f64 {
    if sorted.is_empty() {
        return f64::NAN;
    }
    if sorted.len() == 1 {
        return sorted[0];
    }
    let pos = p * (sorted.len() - 1) as f64;
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    let frac = pos - lo as f64;
    sorted[lo] + (sorted[hi] - sorted[lo]) * frac
}

/// OLS slope only (`log y` against `log x`), `None` when any value is not > 0.
fn loglog_slope(x: &[f64], y: &[f64]) -> Option<f64> {
    if x.len() < 2 || x.iter().zip(y).any(|(a, b)| *a <= 0.0 || *b <= 0.0) {
        return None;
    }
    let k = x.len() as f64;
    let lx: Vec<f64> = x.iter().map(|v| v.ln()).collect();
    let ly: Vec<f64> = y.iter().map(|v| v.ln()).collect();
    let mx = lx.iter().sum::<f64>() / k;
    let my = ly.iter().sum::<f64>() / k;
    let sxx: f64 = lx.iter().map(|v| (v - mx).powi(2)).sum();
    if sxx <= 0.0 {
        return None;
    }
    let sxy: f64 = lx.iter().zip(&ly).map(|(a, b)| (a - mx) * (b - my)).sum();
    Some(sxy / sxx)
}

/// Ahlfors-regularity diagnostic (see the module docs).
#[allow(clippy::too_many_arguments)]
pub fn ahlfors_regularity(
    points: &[[f64; 3]],
    radii: Option<&[f64]>,
    n_radii: usize,
    min_count: usize,
    r_max_factor: f64,
    interior_only: bool,
    n_centers: Option<usize>,
    d: Option<f64>,
    seed: Option<u64>,
) -> Result<AhlforsResult, String> {
    let n = points.len();
    if n < 30 {
        return Err(format!(
            "ahlfors: at least 30 points are required (got {n})"
        ));
    }
    if points
        .iter()
        .any(|p| !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite())
    {
        return Err("ahlfors: all coordinates must be finite".to_string());
    }
    {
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
                return Err(
                    "ahlfors: the point set spans more than 1e153 on one axis — squared \
                     distances would overflow f64; rescale the cloud (the estimator is scale-free)"
                        .to_string(),
                );
            }
        }
    }
    if min_count == 0 || min_count >= n {
        return Err(format!(
            "ahlfors: min_count must be in 1..N (got {min_count}, N={n})"
        ));
    }
    if !(r_max_factor > 0.0 && r_max_factor.is_finite()) {
        return Err("ahlfors: r_max_factor must be positive".to_string());
    }
    // JD467-A-006/B-004: a 2-point log-log fit has no scale
    // discrimination — refuse instead of returning a degenerate slope.
    if n_radii < 3 {
        return Err(format!(
            "ahlfors: n_radii must be >= 3 for a scale range (got {n_radii})"
        ));
    }
    if let Some(r) = radii {
        if r.len() < 3 {
            return Err(format!(
                "ahlfors: explicit radii must carry >= 3 values for a scale range (got {})",
                r.len()
            ));
        }
    }

    // 1. Radius of gyration of the centers (about the center of mass).
    let mut cm = [0.0f64; 3];
    for p in points {
        cm[0] += p[0];
        cm[1] += p[1];
        cm[2] += p[2];
    }
    cm[0] /= n as f64;
    cm[1] /= n as f64;
    cm[2] /= n as f64;
    let mut rg2 = 0.0f64;
    let mut r_max_dist = 0.0f64;
    for p in points {
        let d2 = (p[0] - cm[0]).powi(2) + (p[1] - cm[1]).powi(2) + (p[2] - cm[2]).powi(2);
        rg2 += d2;
        let dist = d2.sqrt();
        if dist > r_max_dist {
            r_max_dist = dist;
        }
    }
    let rg = (rg2 / n as f64).sqrt();
    if rg <= 0.0 {
        return Err("ahlfors: degenerate cloud (Rg = 0)".to_string());
    }
    let r_max_default = r_max_factor * rg;
    // JD467-A-007: the interior guarantee must hold for the radii the
    // measurement will actually use — when the caller supplies explicit
    // radii, the boundary test uses their maximum, not r_max_default.
    let r_max_effective = match radii {
        Some(r) if !r.is_empty() => {
            let m = r
                .iter()
                .filter(|v| v.is_finite() && **v > 0.0)
                .fold(f64::NEG_INFINITY, |a, &b| a.max(b));
            if m.is_finite() {
                m
            } else {
                r_max_default
            }
        }
        _ => r_max_default,
    };

    // 2. Candidate centers.
    let mut warnings: Vec<String> = Vec::new();
    let mut candidates: Vec<usize> = (0..n).collect();
    if interior_only {
        let inside: Vec<usize> = (0..n)
            .filter(|&i| {
                let p = points[i];
                let dist =
                    ((p[0] - cm[0]).powi(2) + (p[1] - cm[1]).powi(2) + (p[2] - cm[2]).powi(2))
                        .sqrt();
                dist + r_max_effective <= r_max_dist
            })
            .collect();
        if inside.len() >= 30 {
            candidates = inside;
        } else {
            warnings.push(format!(
                "ahlfors: only {} interior centers — relaxing to all centers",
                inside.len()
            ));
        }
    }
    let mut rng: Pcg64 = match seed {
        Some(s) => Pcg64::seed_from_u64(s),
        None => Pcg64::seed_from_u64(rand::thread_rng().gen()),
    };
    if let Some(k) = n_centers {
        if k >= candidates.len() {
            // use them all
        } else {
            candidates = rand_sample(&mut rng, candidates.len(), k)
                .into_vec()
                .into_iter()
                .map(|i| *candidates.get(i).unwrap_or(&i))
                .collect();
        }
    }
    let n_c = candidates.len();

    // Distances from each candidate center to every point (self kept at 0 and
    // subtracted at count time).
    let mut dists: Vec<Vec<f64>> = Vec::with_capacity(n_c);
    for &ci in &candidates {
        let pc = points[ci];
        let mut v: Vec<f64> = points
            .iter()
            .map(|p| {
                ((p[0] - pc[0]).powi(2) + (p[1] - pc[1]).powi(2) + (p[2] - pc[2]).powi(2)).sqrt()
            })
            .collect();
        v.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        dists.push(v);
    }

    // 3. Radii grid.
    let radii_vec: Vec<f64> = match radii {
        Some(r) => {
            if r.is_empty() || r.iter().any(|v| !v.is_finite() || *v <= 0.0) {
                return Err("ahlfors: radii must be positive and finite".to_string());
            }
            let mut v = r.to_vec();
            v.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            v
        }
        None => {
            // r_min: the smallest r whose MEDIAN N(x, r) >= min_count. With
            // counts as a function of r, that is the median over centers of the
            // min_count-th nearest-neighbour distance.
            let mut kth: Vec<f64> = dists
                .iter()
                .map(|v| {
                    // index 0 is the center itself; the min_count-th neighbour
                    // excluding self sits at index `min_count`.
                    *v.get(min_count).unwrap_or(v.last().unwrap_or(&f64::NAN))
                })
                .collect();
            kth.retain(|x| x.is_finite());
            if kth.is_empty() {
                return Err("ahlfors: no nearest-neighbour distances".to_string());
            }
            kth.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            let r_min = percentile(&kth, 0.5);
            let r_max = r_max_default;
            if r_min >= r_max / 2.0 {
                return Err(format!(
                    "ahlfors: no scale range (r_min={r_min} >= r_max/2={})",
                    r_max / 2.0
                ));
            }
            let n_r = n_radii.max(2);
            (0..n_r)
                .map(|i| {
                    let t = i as f64 / (n_r - 1) as f64;
                    r_min * (r_max / r_min).powf(t)
                })
                .collect()
        }
    };

    // 4. Counts N(x, r) per center (self excluded).
    let mut counts: Vec<Vec<f64>> = Vec::with_capacity(n_c);
    for v in &dists {
        let mut row = Vec::with_capacity(radii_vec.len());
        for &r in &radii_vec {
            let upto = v.partition_point(|&d| d <= r);
            // -1 excludes the center itself (distance 0).
            row.push((upto as f64 - 1.0).max(0.0));
        }
        counts.push(row);
    }

    // 5. Local slopes.
    let mut local_slopes: Vec<f64> = Vec::with_capacity(n_c);
    let mut n_dropped = 0usize;
    for row in &counts {
        match loglog_slope(&radii_vec, row) {
            Some(s) => local_slopes.push(s),
            None => n_dropped += 1,
        }
    }
    if local_slopes.is_empty() {
        return Err("ahlfors: every center has a zero count at some radius".to_string());
    }
    let k = local_slopes.len() as f64;
    let slope_mean = local_slopes.iter().sum::<f64>() / k;
    let slope_std = (local_slopes
        .iter()
        .map(|s| (s - slope_mean).powi(2))
        .sum::<f64>()
        / (k - 1.0).max(1.0))
    .sqrt();
    let mut sorted_slopes = local_slopes.clone();
    sorted_slopes.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let slope_p05 = percentile(&sorted_slopes, 0.05);
    let slope_p95 = percentile(&sorted_slopes, 0.95);

    // 6. Global Q: fit log(median_x N(x, r)) against log r.
    let mut median_counts: Vec<f64> = Vec::with_capacity(radii_vec.len());
    for j in 0..radii_vec.len() {
        let mut col: Vec<f64> = counts.iter().map(|row| row[j]).collect();
        col.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        median_counts.push(percentile(&col, 0.5));
    }
    let q = loglog_slope(&radii_vec, &median_counts).ok_or_else(|| {
        "ahlfors: median count is zero at some radius — no scaling range".to_string()
    })?;

    // 7. Constants: ρ = N / r^D, normalised by its median.
    let exponent = d.unwrap_or(q);
    let mut rho: Vec<f64> = Vec::with_capacity(n_c * radii_vec.len());
    for row in &counts {
        for (j, &r) in radii_vec.iter().enumerate() {
            let val = row[j] / r.powf(exponent);
            // JD467-A-013: a zero count is the STRONGEST violation of the
            // c·r^Q lower bound — dropping it would bias c/C optimistically.
            // Keep it (rho = 0); only non-finite values are excluded.
            if val.is_finite() {
                rho.push(val);
            }
        }
    }
    if rho.is_empty() {
        return Err("ahlfors: no finite ρ values".to_string());
    }
    let mut rho_sorted = rho.clone();
    rho_sorted.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let rho_median = percentile(&rho_sorted, 0.5);
    let norm: Vec<f64> = rho.iter().map(|v| v / rho_median).collect();
    let mut norm_sorted = norm.clone();
    norm_sorted.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let c = percentile(&norm_sorted, 0.05);
    let big_c = percentile(&norm_sorted, 0.95);
    let min_v = *norm_sorted.first().unwrap_or(&f64::NAN);
    let max_v = *norm_sorted.last().unwrap_or(&f64::NAN);
    let regularity_ratio = if c > 0.0 { big_c / c } else { f64::INFINITY };
    let regularity_ratio_minmax = if min_v > 0.0 {
        max_v / min_v
    } else {
        f64::INFINITY
    };

    Ok(AhlforsResult {
        q,
        local_slopes,
        slope_mean,
        slope_std,
        slope_p05,
        slope_p95,
        c,
        big_c,
        regularity_ratio,
        regularity_ratio_minmax,
        radii: radii_vec,
        n_centers: n_c,
        n_centers_dropped: n_dropped,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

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

    #[test]
    fn ahlfors_cantor_slope_matches_reference() {
        let pts = cantor_dust(2024, 7, 5);
        let r = ahlfors_regularity(&pts, None, 8, 10, 0.5, true, Some(500), None, Some(7)).unwrap();
        let d_ref = 7f64.ln() / 3f64.ln();
        assert!(
            (r.slope_mean - d_ref).abs() < 0.15,
            "slope_mean={} vs {d_ref}",
            r.slope_mean
        );
        assert!(r.regularity_ratio >= 1.0);
        assert!(r.regularity_ratio_minmax >= r.regularity_ratio);
        assert!(r.c <= r.big_c);
    }

    #[test]
    fn ahlfors_uniform_volume_reads_three() {
        let pts = uniform_cube(3, 5000);
        let r = ahlfors_regularity(&pts, None, 8, 10, 0.5, true, Some(500), None, Some(1)).unwrap();
        assert!(
            (r.slope_mean - 3.0).abs() < 0.15,
            "slope_mean={} vs 3",
            r.slope_mean
        );
        assert!((r.q - 3.0).abs() < 0.2, "Q={} vs 3", r.q);
    }

    #[test]
    fn ahlfors_no_range_errors_for_tiny_cluster() {
        let pts: Vec<[f64; 3]> = (0..20).map(|i| [i as f64 * 0.1, 0.0, 0.0]).collect();
        let e = ahlfors_regularity(&pts, None, 8, 10, 0.5, true, None, None, Some(1));
        assert!(e.is_err());
        // even with 30 points the range can be empty (chain: r_min >= r_max/2)
        let chain: Vec<[f64; 3]> = (0..30).map(|i| [i as f64 * 0.1, 0.0, 0.0]).collect();
        let e = ahlfors_regularity(&chain, None, 8, 10, 0.5, false, None, None, Some(1));
        // real witness: the chain MUST refuse (it has no scale range) —
        // a `|| is_finite` tautology here once masked a deleted refusal
        let msg = e.expect_err("a dense chain must refuse for lack of scale range");
        assert!(msg.contains("no scale range"), "was: {msg}");
    }

    /// JD467-A-006/B-004: n_radii < 3 is refused — a 2-point log-log fit
    /// has no scale discrimination and must not be returned as a slope.
    #[test]
    fn ahlfors_refuses_two_radii() {
        let pts = uniform_cube(7, 500);
        let err = super::ahlfors_regularity(&pts, None, 2, 10, 0.5, true, None, None, Some(7));
        assert!(err.is_err());
        assert!(err.unwrap_err().contains("n_radii"));
    }

    /// JD467-A-008: the no-scale-range refusal must be a real is_err with
    /// the message naming the range — the old witness was a tautology.
    #[test]
    fn ahlfors_no_range_is_a_real_refusal() {
        // A tight compact blob: every center's r_min lands beyond r_max/2.
        let mut pts = Vec::new();
        for i in 0..60 {
            let a = i as f64 * 0.001;
            pts.push([a, a * 0.5, a * 0.25]);
        }
        let err = super::ahlfors_regularity(&pts, None, 8, 10, 0.5, true, None, None, Some(7));
        let msg = err
            .err()
            .expect("a compact blob with no scale range must be refused");
        assert!(msg.contains("no scale range"), "message was: {msg}");
    }

    /// JD467-A-013: zero counts are part of the measurement — a (x, r)
    /// pair with N=0 is the strongest violation of the c·r^Q lower bound
    /// and must not be silently dropped from c/C.
    #[test]
    fn ahlfors_zero_counts_enter_the_constants() {
        // A dense core plus far outliers: the outliers' counts are zero at
        // every radius of the core's scale range, so ~6% of the rho pool
        // is zeros — more than the 5% the c percentile needs. With zeros
        // kept, c == 0 and the ratio is honestly infinite; the old
        // `val > 0` filter silently discarded them and reported a
        // finite, optimistic ratio.
        let mut pts: Vec<[f64; 3]> = (0..300)
            .map(|i| {
                let mut rng = Pcg64::seed_from_u64(21 + i as u64);
                [
                    rng.gen::<f64>() * 0.1,
                    rng.gen::<f64>() * 0.1,
                    rng.gen::<f64>() * 0.1,
                ]
            })
            .collect();
        for i in 0..20 {
            let a = i as f64 * 0.314;
            pts.push([1.0 + a.cos(), a.sin(), a.cos() * a.sin()]);
        }
        let r = super::ahlfors_regularity(&pts, None, 8, 10, 0.5, false, None, None, Some(9))
            .expect("core+outliers should measure");
        assert_eq!(
            r.c, 0.0,
            "c (p5 of rho) must include the zero-count outliers"
        );
        assert!(
            r.regularity_ratio.is_infinite(),
            "c=0 makes the honest ratio infinite, got {}",
            r.regularity_ratio
        );
    }

    /// JD467-B-007: self-exclusion — N(x, r) never counts the center
    /// itself (the '-1' at count time). Sharp witness: 60 points on a
    /// line with spacing 1.0 and every radius below the nearest-neighbour
    /// distance. With self excluded every count is 0 and the call must
    /// refuse; if the '-1' were dropped, counts would be 1 everywhere and
    /// a degenerate slope-0 'measurement' would succeed.
    #[test]
    fn ahlfors_counts_exclude_the_center_itself() {
        let pts: Vec<[f64; 3]> = (0..60).map(|i| [i as f64, 0.0, 0.0]).collect();
        let err = super::ahlfors_regularity(
            &pts,
            Some(&[0.2, 0.3, 0.4, 0.5, 0.6]),
            5,
            10,
            0.5,
            false,
            None,
            None,
            Some(7),
        );
        let msg = err.err().expect("all-zero counts must refuse");
        assert!(msg.contains("zero count"), "was: {msg}");
    }

    /// Coordinates whose SQUARED distances overflow f64 (|x| > ~1e154)
    /// must refuse with a readable error, not panic in the distance matrix.
    #[test]
    fn ahlfors_refuses_huge_coordinates() {
        let pts: Vec<[f64; 3]> = (0..600).map(|j| [2.0f64.powi(j), 0.0, 0.0]).collect();
        let e = super::ahlfors_regularity(&pts, None, 8, 10, 0.5, true, None, None, Some(7));
        let msg = e
            .err()
            .expect("huge coordinates must be refused, not panic");
        assert!(msg.contains("rescale"), "was: {msg}");
    }

    /// JD4672 (B-011 remainder): every documented parameter refusal needs
    /// an asserting witness — N < 30, min_count out of 1..N and
    /// r_max_factor <= 0 were only reachable by accident.
    #[test]
    fn ahlfors_refuses_bad_params() {
        let pts = uniform_cube(3, 400);
        // N < 30
        let e = super::ahlfors_regularity(&pts[..29], None, 8, 10, 0.5, true, None, None, Some(1));
        assert!(e.is_err() && e.unwrap_err().contains("at least 30"));
        // min_count = 0
        let e = super::ahlfors_regularity(&pts, None, 8, 0, 0.5, true, None, None, Some(2));
        assert!(e.is_err() && e.unwrap_err().contains("min_count"));
        // r_max_factor <= 0
        let e = super::ahlfors_regularity(&pts, None, 8, 10, 0.0, true, None, None, Some(3));
        assert!(e.is_err() && e.unwrap_err().contains("r_max_factor"));
    }

    #[test]
    fn ahlfors_reproducible_with_same_seed() {
        let pts = uniform_cube(4, 2000);
        let a =
            ahlfors_regularity(&pts, None, 8, 10, 0.5, true, Some(100), None, Some(11)).unwrap();
        let b =
            ahlfors_regularity(&pts, None, 8, 10, 0.5, true, Some(100), None, Some(11)).unwrap();
        assert_eq!(a.slope_mean, b.slope_mean);
        assert_eq!(a.q, b.q);
        assert_eq!(a.radii, b.radii);
    }
}
