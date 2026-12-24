//! Fractal analysis methods.

pub mod ahlfors;
pub mod box_counting;
pub mod estimators;
pub mod box_counting_3d;
pub mod fractals;
pub mod fraktal;
pub mod kf_analytic;
pub mod known_figures;
pub mod limits;
pub mod ph0;
pub mod result;

#[cfg(test)]
mod integration_tests;
