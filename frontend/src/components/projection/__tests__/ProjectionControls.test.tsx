import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

import { ProjectionControls, computeGridCount, computeStepGridCount } from "../ProjectionControls";
import type { ExportProjectionsPayload } from "@/lib/api";

// -----------------------------------------------------------------------------
// Minimal volatile-camera shim for the "3D View" shortcut.
const mockCamera = vi.hoisted(() => ({ azimuth: 0, elevation: 0 }));
vi.mock("@/stores/viewerStore", () => ({
  useViewerCamera: () => mockCamera,
}));

// -----------------------------------------------------------------------------

function renderControls(overrides: {
  onPreview?: ReturnType<typeof vi.fn>;
  onDownloadBatch?: ReturnType<typeof vi.fn>;
  onExport?: ReturnType<typeof vi.fn>;
} = {}) {
  const onPreview = overrides.onPreview ?? vi.fn();
  const onDownloadBatch = overrides.onDownloadBatch ?? vi.fn();
  // vi.fn's inferred return type is `unknown`, which doesn't widen to the
  // component's `void | Promise<void>` signature under TS's strict checks.
  // Cast explicitly so the mock is still assertable AND the types line up.
  const onExport =
    overrides.onExport ??
    (vi.fn(async () => undefined) as unknown as ReturnType<typeof vi.fn>);
  const result = render(
    <ProjectionControls
      onPreview={onPreview}
      onDownloadBatch={onDownloadBatch}
      onExport={
        onExport as unknown as (
          payload: unknown,
          onProgress?: unknown,
        ) => Promise<void>
      }
    />,
  );
  return { ...result, onPreview, onDownloadBatch, onExport };
}

function modeSelect(): HTMLSelectElement {
  return screen.getByLabelText(/sampling mode/i) as HTMLSelectElement;
}

function selectMode(value: "grid" | "fibonacci" | "legacy") {
  fireEvent.change(modeSelect(), { target: { value } });
}

function setNumber(label: RegExp, value: number) {
  const input = screen.getByLabelText(label) as HTMLInputElement;
  fireEvent.change(input, { target: { value: String(value) } });
}

// -----------------------------------------------------------------------------

describe("computeGridCount (R1 formula)", () => {
  it("matches n_az*(n_el-2) + 2 for known inputs", () => {
    expect(computeGridCount(10, 5)).toBe(32); // 10*3 + 2
    expect(computeGridCount(4, 3)).toBe(6); // 4*1 + 2
    expect(computeGridCount(1, 2)).toBe(2); // both poles only
    expect(computeGridCount(10, 7)).toBe(52); // 10*5 + 2
  });

  it("returns 0 for invalid inputs (n_el<2, n_az<1, NaN)", () => {
    expect(computeGridCount(10, 1)).toBe(0);
    expect(computeGridCount(0, 5)).toBe(0);
    expect(computeGridCount(NaN, 5)).toBe(0);
  });
});

describe("ProjectionControls", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCamera.azimuth = 0;
    mockCamera.elevation = 0;
  });

  it("renders with grid mode selected by default", () => {
    renderControls();
    expect(modeSelect().value).toBe("grid");
  });

  it("projects the volatile current 3D camera", () => {
    mockCamera.azimuth = 37;
    mockCamera.elevation = 12;
    const { onPreview } = renderControls();

    fireEvent.click(screen.getByRole("button", { name: /3d view/i }));

    expect(onPreview).toHaveBeenCalledWith({
      azimuth: 37,
      elevation: 12,
      format: "png",
    });
  });

  it("shows n_az and n_el inputs in grid mode", () => {
    renderControls();
    expect(screen.getByLabelText(/azimuth samples/i)).toBeTruthy();
    expect(screen.getByLabelText(/elevation samples/i)).toBeTruthy();
    // Fibonacci / legacy inputs are NOT in the DOM.
    expect(screen.queryByLabelText(/number of directions/i)).toBeNull();
    expect(screen.queryByText(/^az start$/i)).toBeNull();
  });

  it("preview count for grid mode uses the R1 formula", () => {
    renderControls();
    setNumber(/azimuth samples/i, 10);
    setNumber(/elevation samples/i, 5);

    const preview = screen.getByTestId("projection-count-preview");
    // 10*(5-2) + 2 = 32
    expect(preview.textContent).toMatch(/32/);
  });

  it("counts the step grid with the backend loop (no pole dedup) (#497)", () => {
    expect(computeStepGridCount(30, 30)).toBe(84); // 12 azimuths x 7 rings
    expect(computeStepGridCount(360, 360)).toBe(1);
    expect(computeStepGridCount(0, 30)).toBe(0);
  });

  it("matches the backend loop when the step does not divide the span (#497)", () => {
    // The backend walks `az` while < 360 and `el` while <= 90 from -90, so a
    // step that leaves a short last interval still emits that row. 70: az =
    // 0,70,140,210,280,350 -> 6. 45: el = -90,-45,0,45,90 -> 5.
    expect(computeStepGridCount(70, 45)).toBe(30);
    // 7 does not divide 180 either: el = -90 + 7k <= 90 -> k = 0..25 -> 26.
    expect(computeStepGridCount(120, 7)).toBe(3 * 26);
    // A step wider than the span keeps the single starting row/column.
    expect(computeStepGridCount(359, 180)).toBe(2 * 2);
  });

  it("offers a grid definition selector defaulting to points (#497)", () => {
    renderControls();
    const select = screen.getByLabelText(/grid definition/i) as HTMLSelectElement;
    expect(select.value).toBe("points");
    expect(screen.getByLabelText(/azimuth samples/i)).toBeTruthy();
    expect(screen.queryByLabelText(/azimuth step/i)).toBeNull();
  });

  it("switching the grid definition to steps swaps the inputs and the count (#497)", () => {
    renderControls();
    fireEvent.change(screen.getByLabelText(/grid definition/i), {
      target: { value: "steps" },
    });
    expect(screen.getByLabelText(/azimuth step/i)).toBeTruthy();
    expect(screen.getByLabelText(/elevation step/i)).toBeTruthy();
    expect(screen.queryByLabelText(/azimuth samples/i)).toBeNull();
    const preview = screen.getByTestId("projection-count-preview");
    expect(preview.textContent).toMatch(/84/);
  });

  it("submit in grid-by-steps mode sends az_step/el_step (#497)", async () => {
    const { onExport } = renderControls();
    fireEvent.change(screen.getByLabelText(/grid definition/i), {
      target: { value: "steps" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /download zip/i }));
    });
    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
    const [payload] = onExport.mock.calls[0] as [ExportProjectionsPayload];
    expect(payload.mode).toBe("grid");
    expect(payload.az_step).toBe(30);
    expect(payload.el_step).toBe(30);
    expect(payload.n_az).toBeUndefined();
    expect(payload.n_el).toBeUndefined();
  });

  it("switching to fibonacci mode shows only the n input", () => {
    renderControls();
    selectMode("fibonacci");

    expect(screen.getByLabelText(/number of directions/i)).toBeTruthy();
    expect(screen.queryByLabelText(/azimuth samples/i)).toBeNull();
    expect(screen.queryByLabelText(/elevation samples/i)).toBeNull();
    expect(screen.queryByText(/^az start$/i)).toBeNull();
  });

  it("fibonacci preview count matches n exactly", () => {
    renderControls();
    selectMode("fibonacci");
    setNumber(/number of directions/i, 50);

    const preview = screen.getByTestId("projection-count-preview");
    expect(preview.textContent).toMatch(/50/);
    expect(preview.textContent).toMatch(/uniform/i);
  });

  it("switching to legacy mode shows the original 6 sweep inputs", () => {
    renderControls();
    selectMode("legacy");

    // All 6 legacy fields appear as text labels (they use implicit labels,
    // not htmlFor — matching the pre-change component verbatim).
    expect(screen.getByText(/^az start$/i)).toBeTruthy();
    expect(screen.getByText(/^az end$/i)).toBeTruthy();
    expect(screen.getByText(/^az step$/i)).toBeTruthy();
    expect(screen.getByText(/^el start$/i)).toBeTruthy();
    expect(screen.getByText(/^el end$/i)).toBeTruthy();
    expect(screen.getByText(/^el step$/i)).toBeTruthy();
    // Grid/fib inputs are gone
    expect(screen.queryByLabelText(/azimuth samples/i)).toBeNull();
    expect(screen.queryByLabelText(/number of directions/i)).toBeNull();
  });

  it("submit calls onExport with a grid payload matching the inputs", async () => {
    const { onExport } = renderControls();
    setNumber(/azimuth samples/i, 8);
    setNumber(/elevation samples/i, 4);

    const submitBtn = screen.getByRole("button", { name: /download zip/i });
    await act(async () => {
      fireEvent.click(submitBtn);
    });

    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
    const [payload] = onExport.mock.calls[0] as [ExportProjectionsPayload];
    expect(payload.mode).toBe("grid");
    expect(payload.n_az).toBe(8);
    expect(payload.n_el).toBe(4);
    // Fibonacci-only fields are NOT present for grid mode.
    expect(payload.n).toBeUndefined();
  });

  it("submit calls onExport with a fibonacci payload", async () => {
    const { onExport } = renderControls();
    selectMode("fibonacci");
    setNumber(/number of directions/i, 123);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /download zip/i }));
    });

    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
    const [payload] = onExport.mock.calls[0] as [ExportProjectionsPayload];
    expect(payload.mode).toBe("fibonacci");
    expect(payload.n).toBe(123);
    // Grid-only fields absent.
    expect(payload.n_az).toBeUndefined();
    expect(payload.n_el).toBeUndefined();
  });

  it("submit in legacy mode calls onExport with a legacy payload", async () => {
    const { onExport } = renderControls();
    selectMode("legacy");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /download zip/i }));
    });

    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
    const [payload] = onExport.mock.calls[0] as [ExportProjectionsPayload];
    expect(payload.mode).toBe("legacy");
    expect(payload.azimuth_start).toBe(0);
    expect(payload.azimuth_end).toBe(150);
    expect(payload.azimuth_step).toBe(30);
    expect(payload.elevation_start).toBe(0);
    expect(payload.elevation_end).toBe(90);
    expect(payload.elevation_step).toBe(30);
  });

  it("grid with n_el<2 surfaces an error and disables submit", () => {
    renderControls();
    setNumber(/elevation samples/i, 1);

    expect(screen.getByTestId("grid-n-el-error")).toBeTruthy();
    const submitBtn = screen.getByRole("button", {
      name: /download zip/i,
    }) as HTMLButtonElement;
    expect(submitBtn.disabled).toBe(true);
  });

  it("caps the point grid at the backend's 360 x 181 (#497 JD A-001/B-001)", () => {
    // Filenames round the direction to whole degrees, so a finer grid than
    // one point per degree collides. The backend refuses it in
    // parse_points_grid (GRID_MAX_AZ / GRID_MAX_EL); the form must not let
    // the user reach that 400.
    renderControls();
    const nAz = screen.getByLabelText(/azimuth samples/i) as HTMLInputElement;
    const nEl = screen.getByLabelText(/elevation samples/i) as HTMLInputElement;
    expect(nAz.max).toBe("360");
    expect(nEl.max).toBe("181");

    setNumber(/azimuth samples/i, 361);
    expect(screen.getByTestId("grid-points-error")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: /download zip/i }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    setNumber(/azimuth samples/i, 10);
    setNumber(/elevation samples/i, 182);
    expect(screen.getByTestId("grid-points-error")).toBeTruthy();

    setNumber(/elevation samples/i, 181);
    expect(screen.queryByTestId("grid-points-error")).toBeNull();
  });

  it("rounds a fractional point count instead of truncating it (#497 JD A-004)", async () => {
    // The backend rejects non-integers outright; the form sends whole
    // numbers, and 10.6 reads as 11, not the 10 that int() would truncate.
    const onExport = vi.fn();
    renderControls({ onExport });
    fireEvent.change(screen.getByLabelText(/azimuth samples/i), {
      target: { value: "10.6" },
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /download zip/i }));
    });

    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
    const [payload] = onExport.mock.calls[0] as [ExportProjectionsPayload];
    expect(payload.n_az).toBe(11);
  });

  it("fibonacci with n<1 or n>10000 surfaces an error and disables submit", () => {
    renderControls();
    selectMode("fibonacci");
    setNumber(/number of directions/i, 0);
    expect(screen.getByTestId("fib-n-error")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: /download zip/i }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    setNumber(/number of directions/i, 100000);
    expect(screen.getByTestId("fib-n-error")).toBeTruthy();
  });

  it("disables submit in legacy mode when elevation_end exceeds 90", () => {
    renderControls();
    selectMode("legacy");
    const elEndInput = screen.getByLabelText(/^el end$/i) as HTMLInputElement;
    fireEvent.change(elEndInput, { target: { value: "150" } });

    expect(screen.getByTestId("legacy-validation-error").textContent).toMatch(
      /elevation end must be between/i,
    );
    expect(
      (screen.getByRole("button", { name: /download zip/i }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
  });

  it("shows Grid nudge in legacy mode", () => {
    renderControls();
    selectMode("legacy");
    expect(
      screen.getByText(/legacy mode kept for backwards compatibility/i),
    ).toBeTruthy();
  });

  it("no Grid nudge in grid mode", () => {
    renderControls();
    expect(
      screen.queryByText(/backwards compatibility/i),
    ).toBeNull();
  });

  it("falls back to onDownloadBatch in legacy mode when onExport is not provided", async () => {
    const onDownloadBatch = vi.fn();
    render(
      <ProjectionControls
        onPreview={vi.fn()}
        onDownloadBatch={onDownloadBatch}
      />,
    );
    selectMode("legacy");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /download zip/i }));
    });

    await waitFor(() => expect(onDownloadBatch).toHaveBeenCalledTimes(1));
    const [payload] = onDownloadBatch.mock.calls[0];
    expect(payload.azimuth_start).toBe(0);
    expect(payload.elevation_end).toBe(90);
    expect(payload.format).toBe("png");
  });
});

// ---------------------------------------------------------------------------
// onModeChange callback — notifies parent of current mode + config
// ---------------------------------------------------------------------------
describe("ProjectionControls — onModeChange callback", () => {
  it("fires onModeChange with grid config on mount (default mode)", () => {
    const onModeChange = vi.fn();
    render(
      <ProjectionControls
        onPreview={vi.fn()}
        onModeChange={onModeChange}
      />,
    );
    // Default mode is 'grid' with nAz=10, nEl=5
    expect(onModeChange).toHaveBeenCalledWith("grid", { n_az: 10, n_el: 5 });
  });

  it("fires onModeChange when switching to fibonacci", () => {
    const onModeChange = vi.fn();
    render(
      <ProjectionControls
        onPreview={vi.fn()}
        onModeChange={onModeChange}
      />,
    );
    onModeChange.mockClear();
    selectMode("fibonacci");
    expect(onModeChange).toHaveBeenCalledWith("fibonacci", { n: 50 });
  });

  it("fires onModeChange when switching to legacy", () => {
    const onModeChange = vi.fn();
    render(
      <ProjectionControls
        onPreview={vi.fn()}
        onModeChange={onModeChange}
      />,
    );
    onModeChange.mockClear();
    selectMode("legacy");
    expect(onModeChange).toHaveBeenCalledWith("legacy", {
      az_step: 30,
      el_step: 30,
    });
  });

  it("fires onModeChange when grid n_az changes", () => {
    const onModeChange = vi.fn();
    render(
      <ProjectionControls
        onPreview={vi.fn()}
        onModeChange={onModeChange}
      />,
    );
    onModeChange.mockClear();
    setNumber(/azimuth samples/i, 20);
    expect(onModeChange).toHaveBeenCalledWith("grid", { n_az: 20, n_el: 5 });
  });
});
