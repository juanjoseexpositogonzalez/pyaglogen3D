//! Build script — expose the aglogen-engine crate version to the bindings.
//!
//! #508: `aglogen_core.version()` is the traceability stamp persisted as
//! `engine_version` on every saved result row. It must track the
//! aglogen-engine crate version (which bumps whenever numerical behavior
//! changes), not this bindings crate's own version, which only tracks the
//! binding surface. Parsing the engine's Cargo.toml at build time bakes the
//! version into the binary so installed wheels report it without needing the
//! source tree at runtime.

use std::fs;

fn main() {
    let engine_manifest = fs::read_to_string("../engine/Cargo.toml")
        .expect("aglogen-python build.rs: cannot read ../engine/Cargo.toml");
    let version = engine_manifest
        .lines()
        .find_map(|l| l.strip_prefix("version = "))
        .map(|v| v.trim().trim_matches('"'))
        .expect("aglogen-engine Cargo.toml must declare a package version");
    println!("cargo:rustc-env=AGLOGEN_ENGINE_VERSION={version}");
    println!("cargo:rerun-if-changed=../engine/Cargo.toml");
}
