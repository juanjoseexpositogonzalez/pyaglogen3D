//! Known-Df figures and progressive-by-layers box counting (#333).
//!
//! Generators for binary images (2D) and point clouds (3D) whose fractal
//! dimension is known analytically, so any estimator can be measured against
//! the truth — and a progressive view shows how the measured Df converges as
//! the figure gains layers (resolution).
//!
//! 2D figures (binary images, row-major `Vec<Vec<bool>>`):
//! - `sierpinski_carpet(level)`: side `3^L`, Df = ln(8)/ln(3) = 1.8928…
//! - `sierpinski_triangle(level)`: side `2^L`, Df = ln(3)/ln(2) = 1.5850…
//!
//! 3D figures (point clouds at voxel centres):
//! - `menger_sponge(level)`: side `3^L`, `20^L` points, Df = ln(20)/ln(3) = 2.7268…
//! - `cantor_dust_3d(level)`: side `3^L`, `8^L` points (8 of 27 sub-cubes),
//!   Df = ln(8)/ln(3) = 1.8928…
//! - `cube_grid(n)` / `plane_grid(n)` / `line_points(n)`: Df 3 / 2 / 1.
//!
//! Measured reference (issue #333, `box_counting(img, 1, side, 12)` on the
//! carpet): L=1 1.7967 (R² 0.889), L=2 1.6955 (0.936), L=3 1.7758 (0.985),
//! L=4 1.7984 (0.994), L=5 1.8523 (0.998) — converging from below.

use super::box_counting::box_counting_internal;

/// Analytic Df of the 2D Sierpiński carpet: ln 8 / ln 3.
pub const DF_SIERPINSKI_CARPET: f64 = 1.892789260714372;
/// Analytic Df of the 2D Sierpiński triangle: ln 3 / ln 2.
pub const DF_SIERPINSKI_TRIANGLE: f64 = 1.584962500721156;
/// Analytic Df of the Menger sponge: ln 20 / ln 3.
pub const DF_MENGER_SPONGE: f64 = 2.726833027860842;
/// Analytic Df of the 3D Cantor dust (8 of 27 sub-cubes): ln 8 / ln 3.
pub const DF_CANTOR_DUST_3D: f64 = 1.892789260714372;
/// Df of a solid cube (3), a plane (2) and a line (1).
pub const DF_CUBE: f64 = 3.0;
pub const DF_PLANE: f64 = 2.0;
pub const DF_LINE: f64 = 1.0;

/// 2D Sierpiński carpet at `level` (side `3^level`); `level >= 1`.
pub fn sierpinski_carpet(level: usize) -> Vec<Vec<bool>> {
    let side = 3usize.pow(level as u32);
    let mut img = vec![vec![true; side]; side];
    for (r, row) in img.iter_mut().enumerate() {
        for (c, cell) in row.iter_mut().enumerate() {
            let (mut rr, mut cc) = (r, c);
            for _ in 0..level {
                if rr % 3 == 1 && cc % 3 == 1 {
                    *cell = false;
                    break;
                }
                rr /= 3;
                cc /= 3;
            }
        }
    }
    img
}

/// 2D Sierpiński triangle (Pascal mod 2) at `level` (side `2^level`); `level >= 1`.
pub fn sierpinski_triangle(level: usize) -> Vec<Vec<bool>> {
    let side = 1usize << level;
    let mut img = vec![vec![false; side]; side];
    for (r, row) in img.iter_mut().enumerate() {
        for (c, cell) in row.iter_mut().enumerate() {
            // Pascal's triangle mod 2: an entry is odd iff (r & c) == c.
            *cell = (r & c) == c;
        }
    }
    img
}

/// Menger sponge at `level` (unit cube [0,1]^3): delegates to the existing
/// generator in `fractal::fractals` (JD333-A-006: no duplicate rule).
pub fn menger_sponge(level: usize) -> Vec<[f64; 3]> {
    super::fractals::menger_sponge(level as u32)
}

/// 3D Cantor dust at `level` (unit cube [0,1]^3): delegates to the existing
/// generator in `fractal::fractals`.
pub fn cantor_dust_3d(level: usize) -> Vec<[f64; 3]> {
    super::fractals::cantor_dust_3d(level as u32)
}

/// `n^3` centres of a solid cube of side `n` (Df 3).
pub fn cube_grid(n: usize) -> Vec<[f64; 3]> {
    let mut pts = Vec::with_capacity(n * n * n);
    for x in 0..n {
        for y in 0..n {
            for z in 0..n {
                pts.push([x as f64 + 0.5, y as f64 + 0.5, z as f64 + 0.5]);
            }
        }
    }
    pts
}

/// `n^2` centres of a solid square of side `n` (Df 2).
pub fn plane_grid(n: usize) -> Vec<[f64; 3]> {
    let mut pts = Vec::with_capacity(n * n);
    for x in 0..n {
        for y in 0..n {
            pts.push([x as f64 + 0.5, y as f64 + 0.5, 0.5]);
        }
    }
    pts
}

/// `n` centres along a segment of length `n` (Df 1).
pub fn line_points(n: usize) -> Vec<[f64; 3]> {
    (0..n)
        .map(|i| [i as f64 + 0.5, 0.5, 0.5])
        .collect()
}

/// One measured point of the progressive-by-layers curve.
#[derive(Debug, Clone)]
pub struct ProgressivePoint {
    /// Number of layers (level) of the figure.
    pub level: usize,
    /// Df measured by 2D box counting (`box_counting(img, 1, side, 12)`).
    pub measured_df: f64,
    /// Analytic Df of the figure.
    pub theoretical_df: f64,
    /// `measured - theoretical` (the error, shown, never hidden).
    pub error: f64,
    /// R² of the box-counting fit.
    pub r_squared: f64,
}

/// Progressive-by-layers measurement of a known 2D figure.
///
/// `figure` is one of `sierpinski_carpet` (levels 1..=7) or
/// `sierpinski_triangle` (levels 1..=6). Each layer is box-counted with the
/// reference parameters (`min box 1`, `max box = side`, `12` scales) and
/// reported next to the analytic Df, the explicit error and the fit's R².
pub fn figure_convergence(figure: &str, max_level: usize) -> Result<Vec<ProgressivePoint>, String> {
    let (theory, max_supported) = match figure {
        "sierpinski_carpet" => (DF_SIERPINSKI_CARPET, 7usize),
        "sierpinski_triangle" => (DF_SIERPINSKI_TRIANGLE, 6usize),
        other => {
            return Err(format!(
                "known figures: unknown figure {other:?} (expected sierpinski_carpet or sierpinski_triangle)"
            ))
        }
    };
    if max_level < 1 || max_level > max_supported {
        return Err(format!(
            "known figures: max_level must be between 1 and {max_supported} for {figure} (got {max_level})"
        ));
    }
    Ok((1..=max_level)
        .map(|level| {
            let img = if figure == "sierpinski_carpet" {
                sierpinski_carpet(level)
            } else {
                sierpinski_triangle(level)
            };
            let side = img.len();
            let r = box_counting_internal(&img, 1, side, 12);
            ProgressivePoint {
                level,
                measured_df: r.dimension,
                theoretical_df: theory,
                error: r.dimension - theory,
                r_squared: r.r_squared,
            }
        })
        .collect())
}

/// Progressive-by-layers measurement of the 2D Sierpiński carpet
/// (`figure_convergence("sierpinski_carpet", max_level)`), kept as the named
/// helper of the issue's reference table.
pub fn carpet_convergence(max_level: usize) -> Result<Vec<ProgressivePoint>, String> {
    figure_convergence("sierpinski_carpet", max_level)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn carpet_convergence_reproduces_the_issue_table() {
        // Issue #333 reference (box_counting(img, 1, side, 12)) + the L=6/7
        // extension the endpoint advertises (MAX_LEVEL=7, JD333-A-001/B-002).
        let table = [1.7967, 1.6955, 1.7758, 1.7984, 1.8523, 1.8562, 1.8429];
        let pts = carpet_convergence(7).expect("carpet curve");
        for (p, want) in pts.iter().zip(table) {
            assert!(
                (p.measured_df - want).abs() < 0.01,
                "L={} measured {:.4} vs table {:.4}",
                p.level,
                p.measured_df,
                want
            );
            assert!((p.error - (p.measured_df - DF_SIERPINSKI_CARPET)).abs() < 1e-12);
        }
    }

    #[test]
    fn carpet_curve_converges_across_every_advertised_layer() {
        // The witness the issue asks for, across the whole advertised range
        // (L=1..7): the best three layers stay inside the converged band, the
        // fit quality never drops below 0.99 there, and every layer from L=3
        // on is closer than the coarse L=2 worst point (JD333-A-002/B-002).
        let pts = carpet_convergence(7).expect("carpet curve");
        for p in &pts {
            assert!(
                p.error < 0.0,
                "L={} measured {:.4} overshoots the theory",
                p.level,
                p.measured_df
            );
            assert!(p.error > -0.25, "L={} error {:.4} out of band", p.level, p.error);
        }
        for p in &pts[4..] {
            assert!(
                p.error.abs() <= 0.06,
                "L={} left the converged band: err {:.4}",
                p.level,
                p.error
            );
            assert!(p.r_squared >= 0.99, "L={} R2 {:.3}", p.level, p.r_squared);
        }
        let worst = &pts[1]; // L=2
        for p in &pts[2..] {
            assert!(p.error.abs() < worst.error.abs());
        }
    }

    #[test]
    fn triangle_curve_reproduces_its_reference_and_validations() {
        let table = [1.5850, 1.4047, 1.3687, 1.4901, 1.5233, 1.5125];
        let pts = figure_convergence("sierpinski_triangle", 6).unwrap();
        for (p, want) in pts.iter().zip(table) {
            assert!(
                (p.measured_df - want).abs() < 0.01,
                "L={} {:.4} vs {:.4}",
                p.level,
                p.measured_df,
                want
            );
            assert!((p.theoretical_df - DF_SIERPINSKI_TRIANGLE).abs() < 1e-12);
        }
        assert!(figure_convergence("nope", 3).is_err());
        assert!(figure_convergence("sierpinski_carpet", 8).is_err());
        assert!(figure_convergence("sierpinski_triangle", 7).is_err());
        assert!(figure_convergence("sierpinski_carpet", 0).is_err());
    }

    #[test]
    fn generators_have_their_analytic_counts() {
        assert_eq!(sierpinski_carpet(1).len(), 3);
        assert_eq!(sierpinski_carpet(3).len(), 27);
        let tri = sierpinski_triangle(4);
        assert_eq!(tri.len(), 16);
        // Menger sponge: 20^L points; L=2 -> 400.
        assert_eq!(menger_sponge(2).len(), 400);
        assert_eq!(menger_sponge(1).len(), 20);
        // Cantor dust: 8^L points; L=2 -> 64.
        assert_eq!(cantor_dust_3d(2).len(), 64);
        assert_eq!(cube_grid(4).len(), 64);
        assert_eq!(plane_grid(5).len(), 25);
        assert_eq!(line_points(7).len(), 7);
    }

    #[test]
    fn theory_constants_match_the_definitions() {
        assert!((DF_SIERPINSKI_CARPET - 8f64.ln() / 3f64.ln()).abs() < 1e-12);
        assert!((DF_SIERPINSKI_TRIANGLE - 3f64.ln() / 2f64.ln()).abs() < 1e-12);
        assert!((DF_MENGER_SPONGE - 20f64.ln() / 3f64.ln()).abs() < 1e-12);
        assert!((DF_CANTOR_DUST_3D - 8f64.ln() / 3f64.ln()).abs() < 1e-12);
    }
}
