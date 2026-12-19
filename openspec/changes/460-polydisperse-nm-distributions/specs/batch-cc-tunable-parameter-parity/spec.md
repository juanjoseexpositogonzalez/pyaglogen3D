# Delta: batch-cc-tunable-parameter-parity

## MODIFIED Requirements

### Requirement: R2 — particle_radius_config Grid Key

The system MUST accept `parameter_grid.particle_radius_config` as an array of primary-particle
size configs in the same `mode`-keyed shape, and MUST write each entry into its children under
the name the worker reads (`dpo_distribution`).

| Shape | Validation |
|-------|-----------|
| `{mode: "fixed", value}` | `value > 0` |
| `{mode: "normal", mean, std}` | `mean > 0`, `std > 0`, `std/mean <= 0.3` |
| `{mode: "uniform", min, max}` | `min > 0`, `min < max` |

`uniform` is accepted here because the engine implements `dpo_mode="uniform"` and R13.6 depends
on it being reachable. The batch form offers the same three shapes, so a `uniform` primary size is
configurable from the interface and not only through the API.

The cap on `std/mean` exists to prevent negative radii and MUST NOT be weakened. It therefore
follows the **magnitude**, not the spelling: it applies to `particle_radius_config` and to
`dpo_distribution` alike, on every surface R13 enumerates. Guarding one name and leaving the
other open would let the same value reach the same engine input by renaming the key, which is
weakening it by another route: measured, `particle_radius_config` answered 400 and
`dpo_distribution` 201 for the same `std/mean = 0.5`.

This key varies the primary particle size **per run**, not within a run: the engine samples the
distribution once at run start and every particle of that run shares the sampled value (measured:
a `uniform` 0.5-2.0 dpo leaves all 60 particles of the run at 0.5008). What the interface may call
it is governed by R10, which this change modifies; stating it here too would leave two
requirements to drift apart.

Children carry the configuration under **both** `particle_radius_config` and `dpo_distribution`,
on the same terms as R1.

The refusal scenarios in this requirement are read under the convention R13 states.

**#460 annotation (no semantic change).** `primary_size` (the per-primary distribution in nm, `cc-tunable-aggregation` R-PRIMARY-SIZE) is a direct-flow simulation parameter key: it is NOT a new grid key. The batch study surface for primary size stays exactly as this requirement states (`particle_radius_config` → `dpo_distribution`, per run), including the `std/mean <= 0.3` cap on both spellings.


#### Scenario R2.1 — Normal polydispersity within ratio limit

- GIVEN `parameter_grid = {particle_radius_config: [{mode:"normal", mean:1.0, std:0.2}]}`
- WHEN the serializer validates
- THEN accepted (`std/mean = 0.2 <= 0.3`)

#### Scenario R2.2 — Excessive std/mean ratio rejected

- GIVEN `parameter_grid = {particle_radius_config: [{mode:"normal", mean:1.0, std:0.5}]}`
- WHEN the serializer validates
- THEN a 400 response identifying `std/mean <= 0.3` constraint (prevents negative radii)

#### Scenario R2.3 — Fixed radius accepted

- GIVEN `parameter_grid = {particle_radius_config: [{mode:"fixed", value:1.5}]}`
- WHEN the serializer validates
- THEN accepted; the child sim's params contain that config under **both** `particle_radius_config`, which the result views read, and `dpo_distribution`, which the worker translates
- AND the engine call for that child receives `dpo_mode="fixed"` and `dpo_value=1.5`

