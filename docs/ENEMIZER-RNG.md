# Enemy placement RNG versions

Ordinary enemies have two explicit algorithms, independent of the
`bb-enemizer-plan-v2` manifest schema and boss assignment algorithms:

- `legacy-v1` retains the original SHA-256 seed and shared Python RNG stream,
  including its two draws per successful logical placement. Traversal and
  candidate ordering are unchanged. Old requests and old saved setups keep it.
- `slot-v2` derives separate family and variant streams from SHA-256 over the
  length-framed UTF-8 components `bb-enemizer`, `slot-v2`, decision domain,
  seed and canonical logical placement key. Lengths are unsigned 8-byte
  big-endian byte counts. The full digest seeds Python `random.Random`.

The logical identity is the inventory's canonical map plus authored part name,
not entity ID, traversal index, physical map path or alternate-state suffix.
All copies still share one choice; their original physical source fields remain
separate. Family selection remains uniform over compatible model families,
then the closest destination-scaled variant is chosen, with its own tie draw.
Stress seeds use the selected version for tied candidates too.

`slot-v2` guarantees stability when another placement is removed, protected or
rejected **and the remaining placement's candidate pool, policy and source stay
unchanged**. Removing the sole donor of an archetype, changing compatibility,
adding a family or changing scaling can still change choices. This is not a
promise that every later catalog or policy revision reproduces a seed.
It adds no placement restrictions and changes no boss assignment RNG.

## Migration and receipts

New AP slot data and `.bbseed.json` requests record
`enemizer_rng_version: "slot-v2"`. A missing field in either supported request
format means `legacy-v1`; unknown or null versions are refused. The planner
reads this version with `--ap-request`; a conflicting `--rng-version` is
refused. Direct planner `--seed` calls default to `legacy-v1` and opt into the
new algorithm with `--rng-version slot-v2`.

The AP launcher resolves the version from the request, including when the
player edits the enemy seed. An explicit `EnemizerOptions.rng_version` or
integrated `enemizer.rng_version` selects a deliberate override. Its cache
identity records the effective `enemy_rng_version`. Each ordinary plan records
`rng_version`, retained with the cache plan receipt; a mismatched plan refuses
building or verification. Old plans, cache identities and receipts without the
field remain readable as legacy. The canary and boss-only planner keep their
existing algorithms.

Fresh standalone GUI settings and both standalone build CLIs choose `slot-v2`.
The GUI's **Advanced enemy options** exposes both algorithms. Existing
`settings.json` records missing `enemy_rng_version` load as `legacy-v1`, which
is shown and retained on save. CLI reproduction of an older enemy seed uses
`--enemy-rng-version legacy-v1`. The low-level `EnemyOptions` Python API keeps
its legacy default for existing callers; new callers can set `rng_version`.
The integrated standalone protocol also keeps missing `enemy_rng_version`
legacy and accepts an explicit version.

Standalone identities record the actual algorithm in
`options.enemies.rng_version`; plan and export verification check agreement.
The version participates in package identity, so the two versions cannot reuse
one package under the same seed and input hashes. Existing exported packages
are verified with their recorded identity and are never rebuilt implicitly.

## Reproduce on Windows without launching the game

From this checkout, with Python available:

```powershell
python -m unittest discover -s tests -p test_enemizer_rng.py -v
python -m tools.bb_enemizer.cli --seed 12345 --rng-version legacy-v1 `
  --inventory research/enemizer/standalone_enemy_inventory.tsv --output work/rng-legacy.json
python -m tools.bb_enemizer.cli --seed 12345 --rng-version slot-v2 `
  --inventory research/enemizer/standalone_enemy_inventory.tsv --output work/rng-slot.json
python -m tools.bb_enemizer.cli --seed 12345 --rng-version slot-v2 `
  --inventory research/enemizer/standalone_enemy_inventory.tsv --output work/rng-slot-again.json
(Get-FileHash work/rng-slot.json).Hash -eq (Get-FileHash work/rng-slot-again.json).Hash
.\build.ps1 -Test -Preflight
```

Both plans have 308 ordinary swaps with the current conservative catalog,
but their choices differ. The full enriched legacy swap list is pinned to
SHA-256 `d4cf32e59ce907747c92690b103e3bab144593e31379155d44aa5f05e20dd8ff`
using sorted-key compact JSON in `test_exact_legacy_catalog_fixture`. That
fixture was compared against the original planner before this change.
The tests also remove, protect and reject a redundant donor placement while
holding the candidate roster constant, witness the old shared-stream cascade,
check alternate copies and input reversal, and exercise request and cache
migration. These are planner and receipt checks; no game behavior claim is
made from them.
