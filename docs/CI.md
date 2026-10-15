# CI validation boundaries

Public push and pull-request checks in `.github/workflows/tests.yaml` use
committed public source, synthetic fixtures and the reviewed public test ledgers.
They do not restore the private corpus. Release packaging also requires its
public generation and package gates; private research validation is a separate
manual regression run, not a source of downloadable game-derived artifacts.

## Private research validation

`.github/workflows/private-validation.yaml` has only `workflow_dispatch`.
A trusted maintainer must review the selected branch or revision before manually
running it: the selected source executes on machines holding private game inputs.
Do not dispatch unreviewed pull-request or fork code there.

Provision these runners and environments separately:

| Job | Required runner labels | GitHub environment |
| --- | --- | --- |
| Research and private test tier | `self-hosted`, `linux`, `bloodborne-research` | `bloodborne-private-linux` |
| Native suppression binder regressions | `self-hosted`, `Windows`, `X64`, `bloodborne-validation` | `bloodborne-private-windows` |

Set the environment variable **configuration value** `BB_PRIVATE_INPUTS_ROOT`
as a GitHub Actions environment variable (`vars.BB_PRIVATE_INPUTS_ROOT`) in each
of those environments. It must identify an existing local directory on that
runner, with the relative files listed in `research/private-inputs-manifest.json`.
Use environment-specific values when Linux and Windows paths differ. Configure
runner isolation, access restrictions and environment protection according to the
owners' trusted execution policy. This source change creates no runners, copies
no private backup and configures no repository/environment variables.

Each job requires the variable, then calls `tools/restore_private_inputs.py`.
The helper verifies every manifest path, byte size and SHA-256 digest before
restoring missing ignored files. Missing inputs, a stale digest, tracked targets
or an existing differing target fail the job. There is no download, automatic
skip or synthetic fallback for missing corpus inputs.

The Linux job verifies bundle integrity and tool coverage, round-trips the real
parameter table, audits slice-3 witnesses, regenerates parameter joins and
requires a clean diff, and checks standalone enemy data regeneration. It builds
the native suppression writer and supplies a local `BB_STANDALONE_WRITER_INPUTS`
manifest for the original-input integration tests. It clones Archipelago at
`.ap-version`, overlays the reviewed committed source with `git archive HEAD`,
restores the same manifest-verified corpus into that checkout, and runs:

```sh
python tools/run_tests.py --tier private --expect-file tests/expected_counts_private.tsv
```

The job also runs the six corpus-dependent module-level pytest checks:

```sh
python tools/run_pytest_checks.py --tier private
```

Running inside Archipelago ensures the private AP-dependent cases execute.
The reviewed private ledger enforces collection/execution floors and zero
unaccounted skips; its exact legacy compiler/source-fixture allowances remain
explicit. Those allowances do not permit missing manifest corpus or writer inputs.

The Windows job re-mines ObjActParam and checks the committed TSV, builds the
suppression binder twice, verifies the world plan pin and reproducible hashes,
and composes the shop, v1 enemy and v2 enemy permutations. Its negative control
requires the writer to refuse a forged overstacked item.

Both jobs keep restored inputs and regenerated game outputs on their trusted
runner. The workflow contains no artifact upload, cache or release operation.
Treat the workspace and temporary outputs as private and apply the runner's
local retention/cleanup policy. No output from this workflow is approved for
public distribution. Before any separate publication, run the release guard on
every exact archive and attachment as required by `AGENTS.md`.

## Packaged GUI release gate

Public package changes run a synthetic EMEVD write through the frozen windowed
executable and the published native writer. They verify persisted event bytes,
stdout and failure diagnostics outside the source checkout with a restricted
PATH. This uses generated fixtures, not the private corpus. Package filtering
includes the format library, freezing/runtime helpers, and the probe itself.

Standalone releases build and sign on the hosted Windows runner. Before any
release creation or attachment, `validate-gui-generation` downloads that final
ZIP onto `[self-hosted, Windows, X64, bloodborne-validation]`. Configure
`BB_CUSA00900_ROOT` in the `bloodborne-private-windows` environment to the local
CUSA00900 installation (the sibling patch folder is resolved automatically).
The job requires version 1.09 and runs the actual GUI executable with regression
seed `Y9ETW-CXGXF`, items, ordinary enemies, DLC and the custom main-boss pool.
It also runs the synthetic process regression. Missing runner/input/evidence
blocks publication; there is no bypass input or continue-on-error.

Only a sanitized receipt leaves this private job. The separate `publish` job
requires its success, rechecks the receipt against the exact ZIP hash, commit
and version, runs the release guard against the exact outgoing attachments,
and checks the remote tag still names that commit (or does not exist yet).
Keep release tags protected against concurrent movement. A receipt authenticates
generation and byte integrity; it does not claim in-game playtesting.

The workflow changes do not register a runner or configure repository variables.
Provision the labels and environment variables above before dispatching a
release. Generated overlays and diagnostic logs remain local to that runner.

## Avoiding duplicate public execution

The shared job and AP-installed job use `--environment shared` and
`--environment ap`. `tools/ap_test_selection.txt` explicitly lists AP-dependent
test IDs. Their ledgers require executed module counts with zero unaccounted
skips. The partition rejects stale or duplicate IDs; newly collected tests
belong to shared unless explicitly moved to AP. The AP job no longer reruns
the shared test suite. The existing packaged-APWorld generation checks remain.

`--summary-json` now records collection time, per-test and per-module durations;
the console reports the slowest tests. Superseded test runs are cancelled by
branch/PR and event, while release runs retain their non-cancelling concurrency.

## Registered pytest functions

Unittest discovery does not collect module-level pytest functions. The explicit
`tools/pytest_test_selection.json` registry assigns every such function to a
public/private tier and a shared/AP environment. `tools/run_pytest_checks.py`
scans test source with the AST before collection and fails for unregistered or
stale entries. It passes only the selected function nodes to pytest, enforces
per-function collection and execution floors, and permits no skips or xfails.
It applies the same manifest corpus preflight as unittest. Install `pytest` in
each environment that runs this gate.

The public shared gate runs 24 functions (15 synthetic installation compatibility
checks and nine public enemy-drop catalog/planner/fixture checks):

```sh
python tools/run_pytest_checks.py --tier public --environment shared
```

The pinned Archipelago public job runs the one enemy-drop option contract:

```sh
python tools/run_pytest_checks.py --tier public --environment ap
```

The standalone release job runs the 15 synthetic compatibility functions:

```sh
python tools/run_pytest_checks.py --tier public --environment shared --module test_standalone_compatibility
```

The private workflow runs six original-corpus enemy-drop checks, including
catalog regeneration and duplicate ItemLotParam template coverage. Registry
completeness is checked even for a narrow `--module` selection. The AP gate
requires real Archipelago options before executing the legacy option function,
so its conditional import return cannot count as successful AP validation.
