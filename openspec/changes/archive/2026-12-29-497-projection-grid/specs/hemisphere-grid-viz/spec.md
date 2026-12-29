## MODIFIED Requirements

### Requirement: Mode Independence

The component MUST render identically regardless of how `gridDirections` was populated.

The component draws the **upper hemisphere**, so its caller passes the `el ≥ 0` directions of whatever grid was configured, not the whole sphere. When the grid is given as point counts, those directions MUST be the engine's R1 grid restricted to that half — elevations `linspace(-90, +90, n_el)` with each pole emitted once and `360·j/n_az` azimuths on every other ring. They MUST NOT be approximated by converting the counts into an `az_step`/`el_step` sweep: R1's elevations are anchored at the poles, so a sweep anchored at El=0 lands on different rings, and for even `n_el` the El=0 row it starts from does not exist in the grid at all.

#### Scenario: Grid mode directions render correctly

- GIVEN `gridDirections` computed from grid mode params (n_az=10, n_el=5)
- WHEN the component renders
- THEN the 21 upper-hemisphere directions of that 32-direction grid appear at their correct stereographic positions — the El=0 and El=45 rings (10 each) plus the single north pole

#### Scenario: Fibonacci mode directions render correctly

- GIVEN `gridDirections` computed from fibonacci mode (n=50)
- WHEN the component renders
- THEN all 50 dots appear; no error about invalid projections

#### Scenario: Legacy mode directions render correctly

- GIVEN `gridDirections` from a legacy sweep (az 0→180 step 45, el 0→90 step 45)
- WHEN the component renders
- THEN all expected dots appear at their correct stereographic positions

#### Scenario: Even elevation counts have no equator ring

- GIVEN grid mode params n_az=6, n_el=4 — R1 elevations −90, −30, 30, 90
- WHEN the directions are computed for the viz
- THEN the El=30 ring (6 dots) and the north pole appear, and no dot sits on El=0
