import { describe, it, expect } from "vitest";

import {
  computeGridDirections,
  modeConfigToGridConfig,
  deriveGeneratedDirections,
} from "../projection-grid";

// ---------------------------------------------------------------------------
// Grid mode
// ---------------------------------------------------------------------------
describe("computeGridDirections — grid mode", () => {
  it("generates correct count for az_step=30, el_step=15", () => {
    // Az: 0, 30, 60, ..., 330 → 12 values
    // El: 0, 15, 30, 45, 60, 75, 90 → 7 values
    // At El=90° (pole), only 1 point (deduplicated)
    // Total = 12 * 6 + 1 = 73
    const result = computeGridDirections("grid", { az_step: 30, el_step: 15 });
    expect(result.length).toBe(73);
  });

  it("generates correct count for az_step=90, el_step=45", () => {
    // Az: 0, 90, 180, 270 → 4 values
    // El: 0, 45, 90 → 3 values
    // Non-pole: 4 * 2 = 8, pole: 1 → 9
    const result = computeGridDirections("grid", { az_step: 90, el_step: 45 });
    expect(result.length).toBe(9);
  });

  it("all elevations are in [0, 90]", () => {
    const result = computeGridDirections("grid", { az_step: 30, el_step: 15 });
    for (const d of result) {
      expect(d.el).toBeGreaterThanOrEqual(0);
      expect(d.el).toBeLessThanOrEqual(90);
    }
  });

  it("all azimuths are in [0, 360)", () => {
    const result = computeGridDirections("grid", { az_step: 30, el_step: 15 });
    for (const d of result) {
      expect(d.az).toBeGreaterThanOrEqual(0);
      expect(d.az).toBeLessThan(360);
    }
  });

  it("contains the pole (El=90) exactly once", () => {
    const result = computeGridDirections("grid", { az_step: 30, el_step: 15 });
    const poles = result.filter((d) => d.el === 90);
    expect(poles.length).toBe(1);
  });

  it("returns empty for az_step=0", () => {
    const result = computeGridDirections("grid", { az_step: 0, el_step: 15 });
    expect(result).toEqual([]);
  });

  it("returns empty for el_step=0", () => {
    const result = computeGridDirections("grid", { az_step: 30, el_step: 0 });
    expect(result).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// Fibonacci mode
// ---------------------------------------------------------------------------
describe("computeGridDirections — fibonacci mode", () => {
  it("returns exactly n points", () => {
    const result = computeGridDirections("fibonacci", { n: 50 });
    expect(result.length).toBe(50);
  });

  it("all elevations are in [0, 90]", () => {
    const result = computeGridDirections("fibonacci", { n: 100 });
    for (const d of result) {
      expect(d.el).toBeGreaterThanOrEqual(0);
      expect(d.el).toBeLessThanOrEqual(90);
    }
  });

  it("all azimuths are in [0, 360)", () => {
    const result = computeGridDirections("fibonacci", { n: 100 });
    for (const d of result) {
      expect(d.az).toBeGreaterThanOrEqual(0);
      expect(d.az).toBeLessThan(360);
    }
  });

  it("n=1 returns a single point near the pole", () => {
    const result = computeGridDirections("fibonacci", { n: 1 });
    expect(result.length).toBe(1);
    // Single point should be at El=90 (top of hemisphere)
    expect(result[0].el).toBe(90);
  });

  it("no duplicate directions (min distance > 0 for n=50)", () => {
    const result = computeGridDirections("fibonacci", { n: 50 });
    for (let i = 0; i < result.length; i++) {
      for (let j = i + 1; j < result.length; j++) {
        const azDiff = Math.abs(result[i].az - result[j].az);
        const elDiff = Math.abs(result[i].el - result[j].el);
        // At least one coordinate must differ by more than 0.01°
        expect(azDiff > 0.01 || elDiff > 0.01).toBe(true);
      }
    }
  });
});

// ---------------------------------------------------------------------------
// Legacy mode
// ---------------------------------------------------------------------------
describe("computeGridDirections — legacy mode", () => {
  it("produces same output as grid mode for same parameters", () => {
    const gridResult = computeGridDirections("grid", { az_step: 30, el_step: 15 });
    const legacyResult = computeGridDirections("legacy", { az_step: 30, el_step: 15 });
    expect(legacyResult).toEqual(gridResult);
  });
});

// ---------------------------------------------------------------------------
// modeConfigToGridConfig — converts controls config to grid config
// ---------------------------------------------------------------------------
describe("modeConfigToGridConfig", () => {
  // #497 / JD A-007: the point-count grid is NOT a step grid. Its elevations
  // are linspace(-90, +90, n_el) with both poles dedup'd (engine R1,
  // aglogen_core/engine/src/projection/directions.rs::generate_grid). A step
  // loop starting at El=0 cannot express it: for even n_el the grid has no
  // El=0 row at all. So counts are passed through verbatim and expanded by
  // computeGridDirections, never flattened into az_step/el_step.
  it("passes the grid point counts through verbatim", () => {
    const result = modeConfigToGridConfig("grid", { n_az: 10, n_el: 5 });
    expect(result).toEqual({ n_az: 10, n_el: 5 });
  });

  it("passes grid angle steps through as-is", () => {
    const result = modeConfigToGridConfig("grid", { az_step: 30, el_step: 15 });
    expect(result).toEqual({ az_step: 30, el_step: 15 });
  });

  it("passes fibonacci config through as-is", () => {
    const result = modeConfigToGridConfig("fibonacci", { n: 50 });
    expect(result).toEqual({ n: 50 });
  });

  it("passes legacy config through as-is", () => {
    const result = modeConfigToGridConfig("legacy", { az_step: 30, el_step: 30 });
    expect(result).toEqual({ az_step: 30, el_step: 30 });
  });
});

// ---------------------------------------------------------------------------
// #497 — grid by point count (n_az x n_el), upper hemisphere of engine R1
// ---------------------------------------------------------------------------
describe("computeGridDirections — grid mode by point count (#497)", () => {
  // Helper: the distinct elevations the viz draws, sorted.
  const elevationsOf = (dirs: Array<{ az: number; el: number }>) =>
    Array.from(new Set(dirs.map((d) => d.el))).sort((a, b) => a - b);

  it("n_az=10, n_el=5 draws the El=0,45,90 rows of the R1 grid", () => {
    // R1 elevations: -90, -45, 0, 45, 90. Upper hemisphere: 0, 45, 90.
    // 2 full rows x 10 azimuths + the dedup'd pole = 21.
    const result = computeGridDirections("grid", { n_az: 10, n_el: 5 });
    expect(elevationsOf(result)).toEqual([0, 45, 90]);
    expect(result.length).toBe(21);
    expect(result.filter((d) => d.el === 90).length).toBe(1);
  });

  it("n_az=12, n_el=7 draws El=0,30,60,90", () => {
    const result = computeGridDirections("grid", { n_az: 12, n_el: 7 });
    expect(elevationsOf(result)).toEqual([0, 30, 60, 90]);
    expect(result.length).toBe(12 * 3 + 1);
  });

  it("even n_el has no El=0 row — the step approximation got this wrong", () => {
    // R1 elevations for n_el=4: -90, -30, 30, 90. Upper: 30 and the pole.
    const result = computeGridDirections("grid", { n_az: 6, n_el: 4 });
    expect(elevationsOf(result)).toEqual([30, 90]);
    expect(result.length).toBe(6 + 1);
  });

  it("n_el=2 is the two poles — the hemisphere shows exactly one point", () => {
    const result = computeGridDirections("grid", { n_az: 4, n_el: 2 });
    expect(result).toEqual([{ az: 0, el: 90 }]);
  });

  it("azimuths are 360*j/n_az in [0, 360)", () => {
    const result = computeGridDirections("grid", { n_az: 4, n_el: 5 });
    const azOfRow = result.filter((d) => d.el === 0).map((d) => d.az);
    expect(azOfRow).toEqual([0, 90, 180, 270]);
  });

  it("the hemisphere rows are exactly half of the full R1 count", () => {
    // R1 total = n_az*(n_el-2)+2 = 32. Upper 21 + lower 11 = 32: the pole is
    // counted once on each side and the El=0 row belongs to the upper half.
    const upper = computeGridDirections("grid", { n_az: 10, n_el: 5 }).length;
    const total = 10 * (5 - 2) + 2;
    const lowerRows = 10 * 1 + 1; // El=-45 row + south pole
    expect(upper + lowerRows).toBe(total);
  });

  it("returns empty for out-of-domain counts", () => {
    expect(computeGridDirections("grid", { n_az: 0, n_el: 5 })).toEqual([]);
    expect(computeGridDirections("grid", { n_az: 10, n_el: 1 })).toEqual([]);
    expect(computeGridDirections("grid", { n_az: 10.5, n_el: 5 })).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// deriveGeneratedDirections — computes what was generated from export payload
// ---------------------------------------------------------------------------
describe("deriveGeneratedDirections", () => {
  it("derives the grid from the angle-step payload (#497)", () => {
    const result = deriveGeneratedDirections({
      mode: "grid",
      az_step: 90,
      el_step: 45,
    });
    // Same family as the grid+steps computeGridDirections: az 0,90,180,270
    // (4) x el 0,45 (2) + one pole = 9.
    expect(result.length).toBe(9);
    expect(result.every((d) => typeof d.projectionId === "string")).toBe(true);
  });

  it("returns grid directions with synthetic projectionId for grid export", () => {
    const result = deriveGeneratedDirections({
      mode: "grid",
      n_az: 4,
      n_el: 3,
    });
    // R1 elevations for n_el=3: -90, 0, 90 → upper hemisphere is the El=0 row
    // (4 azimuths) plus the dedup'd pole = 5.
    expect(result.length).toBe(5);
    expect(result[0]).toHaveProperty("projectionId");
    expect(result[0].projectionId).toMatch(/^az\d+_el\d+$/);
  });

  it("returns fibonacci directions for fibonacci export", () => {
    const result = deriveGeneratedDirections({
      mode: "fibonacci",
      n: 10,
    });
    expect(result.length).toBe(10);
    expect(result[0]).toHaveProperty("projectionId");
  });

  it("returns legacy directions for legacy export", () => {
    const result = deriveGeneratedDirections({
      mode: "legacy",
      azimuth_start: 0,
      azimuth_end: 90,
      azimuth_step: 90,
      elevation_start: 0,
      elevation_end: 90,
      elevation_step: 45,
    });
    // The legacy export carries start/end ranges, but the derivation rebuilds the
    // full grid from the steps - asserted as a number, because "greater than zero"
    // would pass for an empty start/end interpretation too.
    expect(result.length).toBe(9);
    expect(result[0]).toHaveProperty("projectionId");
  });

  it("returns empty array when mode is missing", () => {
    const result = deriveGeneratedDirections({});
    expect(result).toEqual([]);
  });
});
