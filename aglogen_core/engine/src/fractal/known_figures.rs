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

/// Menger sponge at `level`: centres of the `20^level` occupied voxels in a
/// `3^level` cube (voxel side 1, coordinates in [0, 3^level]).
pub fn menger_sponge(level: usize) -> Vec<[f64; 3]> {
    let side = 3usize.pow(level as u32);
    let mut pts = Vec::new();
    for x in 0..side {
        for y in 0..side {
            for z in 0..side {
                let (mut xx, mut yy, mut zz) = (x, y, z);
                let mut keep = true;
                for _ in 0..level {
                    let holes = ((xx % 3 == 1) as u8)
                        + ((yy % 3 == 1) as u8)
                        + ((zz % 3 == 1) as u8);
                    if holes >= 2 {
                        keep = false;
                        break;
                    }
                    xx /= 3;
                    yy /= 3;
                    zz /= 3;
                }
                if keep {
                    pts.push([x as f64 + 0.5, y as f64 + 0.5, z as f64 + 0.5]);
                }
            }
        }
    }
    pts
}

/// 3D Cantor dust at `level`: centres of the `8^level` occupied voxels, where
/// each cube keeps the 8 corners `{0, 2}^3` of its 27 sub-cubes.
pub fn cantor_dust_3d(level: usize) -> Vec<[f64; 3]> {
    let side = 3usize.pow(level as u32);
    let mut pts = Vec::new();
    for x in 0..side {
        for y in 0..side {
            for z in 0..side {
                let (mut xx, mut yy, mut zz) = (x, y, z);
                let mut keep = true;
                for _ in 0..level {
                    if xx % 3 == 1 || yy % 3 == 1 || zz % 3 == 1 {
                        keep = false;
                        break;
                    }
                    xx /= 3;
                    yy /= 3;
                    zz /= 3;
                }
                if keep {
                    pts.push([x as f64 + 0.5, y as f64 + 0.5, z as f64 + 0.5]);
                }
            }
        }
    }
    pts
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

/// Progressive-by-layers measurement of the 2D Sierpiński carpet: for levels
/// `1..=max_level`, box-count the `3^L` image with the reference parameters
/// (issue #333: min box 1, max box = side, 12 scales) and report measured vs
/// theoretical Df.
pub fn carpet_convergence(max_level: usize) -> Vec<ProgressivePoint> {
    (1..=max_level)
        .map(|level| {
            let img = sierpinski_carpet(level);
            let side = img.len();
            let r = box_counting_internal(&img, 1, side, 12);
            ProgressivePoint {
                level,
                measured_df: r.dimension,
                theoretical_df: DF_SIERPINSKI_CARPET,
                error: r.dimension - DF_SIERPINSKI_CARPET,
                r_squared: r.r_squared,
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn carpet_convergence_reproduces_the_issue_table() {
        // Issue #333 reference (box_counting(img, 1, side, 12)).
        let table = [1.7967, 1.6955, 1.7758, 1.7984, 1.8523];
        let pts = carpet_convergence(5);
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
    fn carpet_curve_converges_downward_from_below() {
        // The witness the issue asks for: the curve must converge. The error at
        // the finest layer is smaller than at the coarse one, and R² grows.
        let pts = carpet_convergence(5);
        let first = &pts[1]; // L=2
        let last = &pts[4]; // L=5
        assert!(
            last.error.abs() < first.error.abs(),
            "curve stopped converging: L=2 err {:.4} vs L=5 err {:.4}",
            first.error,
            last.error
        );
        assert!(last.r_squared > first.r_squared);
        assert!(last.error < 0.0, "converges from below at L=5");
    }

    #[test]
    fn generators_have_their_analytic_counts() {
        assert_eq!(sierpinski_carpet(1).len(), 3);
        assert_eq!(sierpinski_carpet(3).len(), 27);
        let tri = sierpinski_triangle(4);
        assert_eq!(tri.len(), 16);
        // Menger sponge: 20^L points; L=2 -> 400.
        assert_eq!(menger_sponge(2).len(), 400);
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
