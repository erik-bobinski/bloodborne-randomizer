# Private research inputs

Game-derived research inputs must remain outside public source revisions and
release archives. The old databases and full native event catalog have been
removed from the proposed source tree. Removing them from a new revision does
not erase older Git commits or previously distributed archives.

Player builds use their own installed game files. Neither the standalone
randomizer nor the AP tools require this research corpus. The old corpus is
retained privately for development comparisons and regression tests.

## Restore a private research workspace

An owner with a matching local backup can restore the ignored development paths:

```powershell
python tools/restore_private_inputs.py --source C:/private/bloodborne-research
python tools/bb_inputs.py --verify
```

The source directory must mirror the paths in
`research/private-inputs-manifest.json`. That public manifest contains file names,
sizes and hashes, not game content. Restoration verifies every source file before
writing anything, refuses differing existing files, and requires destinations to
be both untracked and ignored. It does not download files or add them to Git.

To build a new private research database from locally extracted inputs:

```powershell
python tools/bb_inputs.py --build C:/private/bloodborne-dump --bundle C:/private/bb_inputs.db
python tools/bb_inputs.py --bundle C:/private/bb_inputs.db --verify
python tools/bb_inputs.py --bundle C:/private/bb_inputs.db --extract work/inputs
```

This legacy research builder expects the extraction layout listed in its
`SOURCES` definitions, including decompiled events. It is not a player installer.
Do not replace the reviewed corpus or its hash manifest merely to make a test
pass; review the changed game version and regenerate comparison evidence.

## Public source and release checks

```powershell
python packaging/source_audit.py
python packaging/distribution_audit.py build/BloodborneAPLauncher
```

The source check inspects the actual Git index. An ignored working copy is not
published; a prohibited staged blob still fails even if its working file was
overwritten. The package check examines the assembled distribution, including
nested ZIP/APWorld archives. Both detect known payload patterns and supplement
human provenance review; neither certifies arbitrary binary contents.

Research jobs that need real game inputs must run with privately supplied data.
The test runner now supports `--tier public` and `--tier private`. A private
run verifies every fixture in the private manifest before collection; a public
run refuses a checkout containing those fixtures. Tests opt into the private
tier with `tools.test_tiers.private_inputs`, applied to a class or method.
Selection prints every excluded test ID and never converts missing inputs into
skips. Existing count and skip ledgers still apply unchanged.

Classification now accounts for 2,508 unittest cases: 785 private and
1,723 public, including seven report/privacy, four runtime-notice, and two freezer-environment regression cases. The
earlier Linux public ledger passed with all 1,710 cases collected and
46 explicit allowances (45 require Archipelago, one is Windows-only). The
Windows-only positive control is required separately and its 12-test module
passed with zero skips. The AP-enabled Linux profile passed 1,710 cases with
only the Windows control skipped, using Archipelago 0.6.7. The additional
report/privacy tests passed separately; those full-run results precede them.

The combined private run completed 784 cases with 38 exact legacy
compiler/source-fixture skips, no failures, and all gates passed. All five native
writer cases ran in that combined run. Original input and writer hashes were
unchanged. The subsequently added Insight case passed separately. `expected_counts_private.tsv`
requires all 785 cases, permits only those 38 specific legacy skips, and requires
all five writer cases plus the real-binder Insight armor regression without skips.
The Insight test also runs through normal private discovery and accepts the same
writer manifest; its focused private run passed with zero skips. Set `BB_STANDALONE_WRITER_INPUTS` to the
local writer/gameparam/paramdef manifest before running that ledger. Do not
publish private test outputs or research inputs as CI artifacts.

For an owner-controlled validation machine, use the private wrapper:

```powershell
python tools/run_private_validation.py --evidence-root C:/private/bb-validation --writer-inputs C:/private/writer-inputs.json
```

The writer manifest names `writer`, `gameparam`, and `paramdef` with absolute
local file paths. The wrapper requires an evidence directory outside Git
repositories, creates a unique run directory, and keeps detailed test output
and input receipts there. It prints only numeric counts and a pass/fail result.
Only `summary.json` is intended for external review. Do not upload the directory,
`private-tests.log`, `raw-summary.json`, or `private-input-receipt.json`. Keep
the evidence root outside web-served and synchronized public directories too.
The wrapper checks original input and writer hashes before and after testing;
its summary is evidence of that local test run, not a signed release attestation.

The remaining CI corpus-dependent jobs are being migrated; a clean public
checkout must not be described as passing those jobs until private provisioning
and public synthetic-test coverage have been verified. Do not restore the
database to Git to fix a missing-input failure.
