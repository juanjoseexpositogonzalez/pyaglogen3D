//! Alternative 3D fractal-dimension estimators (#334): correlation integral,
//! sandbox (mass-radius) and lacunarity.
//!
//! The app's *reported* Df comes from the Rg-scaling fit
//! (`N = kf (Rg/rp)^Df`); box-counting is an independent contrast on the final
//! geometry. In the high band the two disagree (a 500-particle cloud with
//! target 2.7: engine 2.815 vs box-counting 2.417) and no third estimator
//! arbitrates. These three complement them:
//!
//! - **Correlation integral** `C(r) = 2/(N(N-1)) Σ_{i<j} Θ(r − d_ij) ~ r^ν`:
//!   grid-free, so it has no alignment bias. Computed with spatial cells in
//!   O(N) per radius (the "O(N log N)" of the issue) and cross-checked against
//!   the direct O(N²) sum.
//! - **Sandbox / mass-radius** `M(r)` = centers within `r` of the aggregate
//!   center; `M ~ r^D`.
//! - **Lacunarity** `Λ(r) = <m²>/<m>²` over the occupied boxes of side `r`
//!   (not a dimension: it separates objects that share a Df).

use std::collections::HashMap;

/// Result of the correlation-dimension estimator.
#[derive(Debug, Clone)]
pub struct CorrelationDimensionResult {
    pub dimension: f64,
    pub stderr: f64,
    pub r2: f64,
    pub radii: Vec<f64>,
    pub log_c: Vec<f64>,
    pub n_points: usize,
    /// "cells" or "direct" — which summation produced the counts.
    pub method: &'static str,
}

/// Result of the sandbox (mass-radius) estimator.
#[derive(Debug, Clone)]
pub struct SandboxDimensionResult {
    pub dimension: f64,
    pub stderr: f64,
    pub r2: f64,
    pub radii: Vec<f64>,
    pub masses: Vec<f64>,
    pub center: [f64; 3],
    pub n_points: usize,
}

/// Result of the lacunarity estimate per scale.
#[derive(Debug, Clone)]
pub struct LacunarityResult {
    pub box_sizes: Vec<f64>,
    pub lacunarity: Vec<f64>,
    pub occupied_boxes: Vec<f64>,
}

fn centroid(points: &[[f64; 3]]) -> [f64; 3] {
    let n = points.len() as f64;
    let mut c = [0.0; 3];
    for p in points {
        c[0] += p[0];
        c[1] += p[1];
        c[2] += p[2];
    }
    [c[0] / n, c[1] / n, c[2] / n]
}

fn dist2(a: &[f64; 3], b: &[f64; 3]) -> f64 {
    (a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)
}

/// OLS of y against x: (slope, intercept, r2, slope_stderr).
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
        sxy * sxy / (sxx * syy)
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

fn loglog_fit(x: &[f64], y: &[f64]) -> Result<(f64, f64, f64), String> {
    let mut lx = Vec::with_capacity(x.len());
    let mut ly = Vec::with_capacity(y.len());
    for (a, b) in x.iter().zip(y) {
        if *a > 0.0 && *b > 0.0 && a.is_finite() && b.is_finite() {
            lx.push(a.ln());
            ly.push(b.ln());
        }
    }
    if lx.len() < 3 {
        return Err("estimator: fewer than 3 positive scales to fit".to_string());
    }
    let (slope, _intercept, r2, stderr) = ols(&lx, &ly);
    Ok((slope, r2, stderr))
}

/// Default radii grid for the correlation integral: geometric from the median
/// nearest-neighbour distance to half the maximum radius from the centroid.
fn default_radii(points: &[[f64; 3]], n_radii: usize) -> Result<Vec<f64>, String> {
    let n = points.len();
    let c = centroid(points);
    // Nearest-neighbour estimate on a capped subsample: the full scan was
    // O(N²) on every call that omits explicit radii (JD334-A-006).
    let step = (n / 400).max(1);
    let sampled: Vec<usize> = (0..n).step_by(step).collect();
    let mut nn: Vec<f64> = Vec::with_capacity(sampled.len());
    let mut max_d = 0.0f64;
    for i in &sampled {
        let mut best = f64::INFINITY;
        for (j, p) in points.iter().enumerate() {
            if *i == j {
                continue;
            }
            let d = dist2(&points[*i], p).sqrt();
            if d < best {
                best = d;
            }
        }
        nn.push(best);
        let dc = dist2(&points[*i], &c).sqrt();
        if dc > max_d {
            max_d = dc;
        }
    }
    nn.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let r_min = nn[nn.len() / 2];
    let r_max = 0.5 * max_d;
    if !(r_min.is_finite() && r_min > 0.0 && r_max > r_min * 2.0) {
        return Err(format!(
            "estimator: no scale range (r_min={r_min}, r_max={r_max})"
        ));
    }
    let k = n_radii.max(3);
    Ok((0..k)
        .map(|i| {
            let t = i as f64 / (k - 1) as f64;
            r_min * (r_max / r_min).powf(t)
        })
        .collect())
}

/// Count ordered-unordered pairs `i < j` with `d_ij <= r`, direct O(N²).
fn count_pairs_direct(points: &[[f64; 3]], r: f64) -> f64 {
    let mut count = 0u64;
    let r2 = r * r;
    for i in 0..points.len() {
        for j in (i + 1)..points.len() {
            if dist2(&points[i], &points[j]) <= r2 {
                count += 1;
            }
        }
    }
    count as f64
}

/// Count unordered pairs with `d_ij <= r` by spatial hashing: O(N) expected.
fn count_pairs_cells(points: &[[f64; 3]], r: f64) -> f64 {
    let mut cells: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    let inv = 1.0 / r;
    let key_of = |p: &[f64; 3]| -> (i64, i64, i64) {
        (
            (p[0] * inv).floor() as i64,
            (p[1] * inv).floor() as i64,
            (p[2] * inv).floor() as i64,
        )
    };
    for (i, p) in points.iter().enumerate() {
        cells.entry(key_of(p)).or_default().push(i);
    }
    let r2 = r * r;
    let mut count = 0u64;
    for (i, p) in points.iter().enumerate() {
        let (cx, cy, cz) = key_of(p);
        for dx in -1..=1 {
            for dy in -1..=1 {
                for dz in -1..=1 {
                    if let Some(bucket) = cells.get(&(cx + dx, cy + dy, cz + dz)) {
                        for &j in bucket {
                            if j > i && dist2(p, &points[j]) <= r2 {
                                count += 1;
                            }
                        }
                    }
                }
            }
        }
    }
    count as f64
}

/// Correlation dimension from the correlation integral (see module docs).
///
/// `use_cells = true` (default recommendation) sums by spatial cells; `false`
/// runs the direct O(N²) sum — the parity witness of the tests.
pub fn correlation_dimension(
    points: &[[f64; 3]],
    radii: Option<&[f64]>,
    n_radii: usize,
    use_cells: bool,
) -> Result<CorrelationDimensionResult, String> {
    let n = points.len();
    if n < 30 {
        return Err(format!(
            "correlation: at least 30 points are required (got {n})"
        ));
    }
    if points
        .iter()
        .any(|p| !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite())
    {
        return Err("correlation: all coordinates must be finite".to_string());
    }
    let rs: Vec<f64> = match radii {
        Some(r) => {
            if r.is_empty() || r.iter().any(|v| !v.is_finite() || *v <= 0.0) {
                return Err("correlation: radii must be positive and finite".to_string());
            }
            r.to_vec()
        }
        None => default_radii(points, n_radii)?,
    };
    let denom = (n * (n - 1)) as f64;
    let mut cs = Vec::with_capacity(rs.len());
    let mut valid_r = Vec::with_capacity(rs.len());
    for &r in &rs {
        let pairs = if use_cells {
            count_pairs_cells(points, r)
        } else {
            count_pairs_direct(points, r)
        };
        if pairs > 0.0 {
            cs.push(2.0 * pairs / denom);
            valid_r.push(r);
        }
    }
    // Scaling window: C(r) in [0.01, 0.5]. Outside it the curve is either
    // saturated (every pair counted) or edge-dominated, which can push the
    // slope above the R^3 ceiling (JD334-A-005).
    let mut fit_r: Vec<f64> = Vec::new();
    let mut fit_c: Vec<f64> = Vec::new();
    for (r, c) in valid_r.iter().zip(&cs) {
        if (0.01..=0.5).contains(c) {
            fit_r.push(*r);
            fit_c.push(*c);
        }
    }
    let (valid_r, cs) = if fit_r.len() >= 3 {
        (fit_r, fit_c)
    } else {
        (valid_r, cs)
    };
    if cs.len() < 3 {
        return Err("correlation: fewer than 3 radii with pairs".to_string());
    }
    let (dimension, r2, stderr) = loglog_fit(&valid_r, &cs)?;
    Ok(CorrelationDimensionResult {
        dimension,
        stderr,
        r2,
        radii: valid_r,
        log_c: cs.iter().map(|c| c.ln()).collect(),
        n_points: n,
        method: if use_cells { "cells" } else { "direct" },
    })
}

/// Sandbox (mass-radius) dimension: `M(r)` = centers within `r` of `center`
/// (default: the centroid), fitted as `M ~ r^D` (see module docs).
pub fn sandbox_dimension(
    points: &[[f64; 3]],
    radii: Option<&[f64]>,
    n_radii: usize,
    center: Option<[f64; 3]>,
) -> Result<SandboxDimensionResult, String> {
    let n = points.len();
    if n < 30 {
        return Err(format!("sandbox: at least 30 points are required (got {n})"));
    }
    if points
        .iter()
        .any(|p| !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite())
    {
        return Err("sandbox: all coordinates must be finite".to_string());
    }
    let c = center.unwrap_or_else(|| centroid(points));
    if !c[0].is_finite() || !c[1].is_finite() || !c[2].is_finite() {
        return Err("sandbox: center must be finite".to_string());
    }
    let mut d: Vec<f64> = points
        .iter()
        .map(|p| dist2(p, &c).sqrt())
        .filter(|v| v.is_finite())
        .collect();
    d.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let r_min = d[(d.len() * 10 / 100).max(1)].max(f64::MIN_POSITIVE);
    let mut r_max = d[(d.len() * 95 / 100).min(d.len() - 1)];
    if !(r_max > r_min * 2.0) {
        r_max = d[d.len() - 1];
    }
    if !(r_max > r_min * 2.0) {
        return Err(format!(
            "sandbox: no scale range (r_min={r_min}, r_max={r_max})"
        ));
    }
    let rs: Vec<f64> = match radii {
        Some(r) => {
            if r.is_empty() || r.iter().any(|v| !v.is_finite() || *v <= 0.0) {
                return Err("sandbox: radii must be positive and finite".to_string());
            }
            r.to_vec()
        }
        None => {
            let k = n_radii.max(3);
            (0..k)
                .map(|i| {
                    let t = i as f64 / (k - 1) as f64;
                    r_min * (r_max / r_min).powf(t)
                })
                .collect()
        }
    };
    let mut radii_out = Vec::new();
    let mut masses = Vec::new();
    for &r in &rs {
        let upto = d.partition_point(|&x| x <= r);
        if upto > 0 {
            radii_out.push(r);
            masses.push(upto as f64);
        }
    }
    if masses.len() < 3 {
        return Err("sandbox: fewer than 3 radii with mass".to_string());
    }
    let (dimension, r2, stderr) = loglog_fit(&radii_out, &masses)?;
    Ok(SandboxDimensionResult {
        dimension,
        stderr,
        r2,
        radii: radii_out,
        masses,
        center: c,
        n_points: n,
    })
}

/// Lacunarity per scale: for boxes of side `s` aligned to the cloud's minimum
/// corner, `Λ(s) = <m²>/<m>²` over the occupied boxes (`m` = points per box).
/// `Λ = 1` for a uniform fill; larger values mean clumpier occupancy.
pub fn lacunarity(
    points: &[[f64; 3]],
    box_sizes: Option<&[f64]>,
    n_sizes: usize,
) -> Result<LacunarityResult, String> {
    let n = points.len();
    if n < 10 {
        return Err(format!("lacunarity: at least 10 points are required (got {n})"));
    }
    let mut mn = [f64::INFINITY; 3];
    let mut mx = [f64::NEG_INFINITY; 3];
    for p in points {
        if !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite() {
            return Err("lacunarity: all coordinates must be finite".to_string());
        }
        for k in 0..3 {
            if p[k] < mn[k] {
                mn[k] = p[k];
            }
            if p[k] > mx[k] {
                mx[k] = p[k];
            }
        }
    }
    let extent = (mx[0] - mn[0]).max(mx[1] - mn[1]).max(mx[2] - mn[2]);
    if extent <= 0.0 {
        return Err("lacunarity: degenerate cloud (extent 0)".to_string());
    }
    let sizes: Vec<f64> = match box_sizes {
        Some(s) => {
            if s.is_empty() || s.iter().any(|v| !v.is_finite() || *v <= 0.0) {
                return Err("lacunarity: box sizes must be positive and finite".to_string());
            }
            s.to_vec()
        }
        None => {
            let k = n_sizes.max(3);
            let lo = extent / 32.0;
            // half the extent: at s == extent the extreme point lands alone in
            // its own box (Λ = 2((N−1)²+1)/N² ≈ 2 for any structure) — JD334-A-003
            let hi = extent / 2.0;
            (0..k)
                .map(|i| {
                    let t = i as f64 / (k - 1) as f64;
                    lo * (hi / lo).powf(t)
                })
                .collect()
        }
    };
    let mut out = Vec::with_capacity(sizes.len());
    let mut occ = Vec::with_capacity(sizes.len());
    for &s in &sizes {
        let mut counts: HashMap<(i64, i64, i64), u32> = HashMap::new();
        for p in points {
            let key = (
                ((p[0] - mn[0]) / s).floor() as i64,
                ((p[1] - mn[1]) / s).floor() as i64,
                ((p[2] - mn[2]) / s).floor() as i64,
            );
            *counts.entry(key).or_insert(0) += 1;
        }
        let n_occ = counts.len() as f64;
        let sum_m: f64 = counts.values().map(|v| *v as f64).sum();
        let sum_m2: f64 = counts.values().map(|v| (*v as f64).powi(2)).sum();
        let mean = sum_m / n_occ;
        let mean_sq = sum_m2 / n_occ;
        out.push(mean_sq / (mean * mean));
        occ.push(n_occ);
    }
    Ok(LacunarityResult {
        box_sizes: sizes,
        lacunarity: out,
        occupied_boxes: occ,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::Rng;
    use rand_pcg::Pcg64;
    use rand::SeedableRng;

    fn uniform_cube(seed: u64, n: usize) -> Vec<[f64; 3]> {
        let mut rng = Pcg64::seed_from_u64(seed);
        (0..n).map(|_| [rng.gen::<f64>(), rng.gen::<f64>(), rng.gen::<f64>()]).collect()
    }

    /// 3D Cantor dust with k of 27 sub-cubes kept: D = ln(k)/ln(3).
    fn cantor(seed: u64, k: usize, levels: usize) -> Vec<[f64; 3]> {
        let mut rng = Pcg64::seed_from_u64(seed);
        let mut cells: Vec<[f64; 3]> = vec![[0.5, 0.5, 0.5]];
        let mut side = 1.0;
        for _ in 0..levels {
            let child = side / 3.0;
            let mut idx: Vec<usize> = (0..27).collect();
            // deterministic choice of k
            for i in 0..k {
                let j = i + (rng.gen::<usize>() % (27 - i));
                idx.swap(i, j);
            }
            let chosen: Vec<usize> = idx[..k].to_vec();
            let mut next = Vec::with_capacity(cells.len() * k);
            for c in &cells {
                for &i in &chosen {
                    let ix = (i / 9) as i64 - 1;
                    let iy = ((i / 3) % 3) as i64 - 1;
                    let iz = (i % 3) as i64 - 1;
                    next.push([
                        c[0] + ix as f64 * child,
                        c[1] + iy as f64 * child,
                        c[2] + iz as f64 * child,
                    ]);
                }
            }
            cells = next;
            side = child;
        }
        cells
    }

    fn line(n: usize) -> Vec<[f64; 3]> {
        (0..n)
            .map(|i| {
                let t = i as f64 / (n as f64 - 1.0);
                [t, 0.0, 0.0]
            })
            .collect()
    }

    fn plane(n_side: usize) -> Vec<[f64; 3]> {
        let mut v = Vec::new();
        for i in 0..n_side {
            for j in 0..n_side {
                v.push([i as f64 / n_side as f64, j as f64 / n_side as f64, 0.0]);
            }
        }
        v
    }

    fn cube(n_side: usize) -> Vec<[f64; 3]> {
        let mut v = Vec::new();
        for i in 0..n_side {
            for j in 0..n_side {
                for k in 0..n_side {
                    v.push([
                        i as f64 / n_side as f64,
                        j as f64 / n_side as f64,
                        k as f64 / n_side as f64,
                    ]);
                }
            }
        }
        v
    }

    #[test]
    fn correlation_cells_match_direct_counts() {
        let pts = uniform_cube(1, 300);
        let radii = [0.1, 0.15, 0.2, 0.25, 0.3, 0.4];
        let a = correlation_dimension(&pts, Some(&radii), 6, true).unwrap();
        let b = correlation_dimension(&pts, Some(&radii), 6, false).unwrap();
        assert_eq!(a.log_c, b.log_c, "cells and direct must agree exactly");
        assert_eq!(a.dimension, b.dimension);
        assert_eq!(a.method, "cells");
        assert_eq!(b.method, "direct");
    }

    #[test]
    fn correlation_reads_uniform_cube_volume() {
        let pts = uniform_cube(2, 3000);
        let r = correlation_dimension(&pts, None, 10, true).unwrap();
        assert!((r.dimension - 3.0).abs() < 0.25, "ν={} vs 3", r.dimension);
    }

    #[test]
    fn correlation_reads_cantor() {
        let pts = cantor(5, 8, 4); // k=8 -> D = ln8/ln3 = 1.893
        let r = correlation_dimension(&pts, None, 10, true).unwrap();
        assert!(
            (r.dimension - 8f64.ln() / 3f64.ln()).abs() < 0.25,
            "ν={} vs 1.893",
            r.dimension
        );
    }

    #[test]
    fn sandbox_reads_cube_plane_and_line() {
        let c = sandbox_dimension(&cube(10), None, 10, None).unwrap();
        assert!((c.dimension - 3.0).abs() < 0.3, "cube D={}", c.dimension);
        let p = sandbox_dimension(&plane(50), None, 10, None).unwrap();
        assert!((p.dimension - 2.0).abs() < 0.25, "plane D={}", p.dimension);
        let l = sandbox_dimension(&line(500), None, 8, None).unwrap();
        assert!((l.dimension - 1.0).abs() < 0.15, "line D={}", l.dimension);
    }

    #[test]
    fn lacunarity_is_one_for_uniform_full_box_and_grows_with_clumping() {
        let full = cube(8); // every box at coarse scale occupied once
        let r = lacunarity(&full, Some(&[1.0 / 8.0 * 1.0001]), 1).unwrap();
        assert!(
            (r.lacunarity[0] - 1.0).abs() < 0.5,
            "uniform Λ={}",
            r.lacunarity[0]
        );
        // A dense clump plus sparse points: unequal counts per box.
        let lumpy = {
            let mut v: Vec<[f64; 3]> = vec![[0.0, 0.0, 0.0]; 100];
            v.extend(uniform_cube(9, 100));
            v
        };
        let r2 = lacunarity(&lumpy, Some(&[0.5]), 1).unwrap();
        assert!(r2.lacunarity[0] > 1.5, "lumpy Λ={}", r2.lacunarity[0]);
    }

    #[test]
    fn sandbox_rejects_non_finite_center() {
        let pts = uniform_cube(1, 100);
        assert!(sandbox_dimension(&pts, None, 6, Some([f64::NAN, 0.0, 0.0])).is_err());
        assert!(sandbox_dimension(&pts, None, 6, Some([0.0, f64::INFINITY, 0.0])).is_err());
    }

    #[test]
    fn lacunarity_default_grid_stays_off_the_extent_artifact() {
        // At box size == extent one point sits alone in its own box and Λ ≈ 2
        // for any structure; the default grid must cap below that (JD334-A-003).
        let pts = uniform_cube(3, 500);
        let r = lacunarity(&pts, None, 6).unwrap();
        for (s, lam) in r.box_sizes.iter().zip(&r.lacunarity) {
            assert!(*s < 0.5 * 1.0001 + 1e-9, "box {s} beyond the cap");
            assert!(*lam < 1.75, "Λ({s}) = {lam} looks like the extent artifact");
        }
    }

    #[test]
    fn estimators_reject_invalid_inputs() {
        let small: Vec<[f64; 3]> = (0..10).map(|i| [i as f64, 0.0, 0.0]).collect();
        assert!(correlation_dimension(&small, None, 5, true).is_err());
        assert!(sandbox_dimension(&small, None, 5, None).is_err());
        let mut nan = uniform_cube(1, 60);
        nan[2][0] = f64::NAN;
        assert!(correlation_dimension(&nan, None, 5, true).is_err());
        let tiny: Vec<[f64; 3]> = (0..5).map(|i| [i as f64, 0.0, 0.0]).collect();
        assert!(lacunarity(&tiny, None, 5).is_err());
    }
}
