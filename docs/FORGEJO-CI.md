# Forgejo CI for the proposed public source snapshot

The Windows AP client source needed for release packaging has a separate
history-free candidate. `packaging/client-public-source.json` records its new
source commit and the historical `6d537f` revision used by older binaries.
The client candidate is prepared for branch `bb-release-source` in
`alaric/from-software-archipelago-clients-public`. After that branch is
published, manual Windows workflows default to that repository and the exact
source commit. This source branch does not change older binary receipts.

This candidate retains the legacy `.github/workflows/` definitions because
release-contract tests inspect them, but removes their automatic push, PR,
schedule, repository-dispatch, and tag triggers. Bundle-dependent GitHub jobs
now require the same external, verified private ZIP as Forgejo. No release
workflow has been dispatched or validated on this candidate. Both Forgejo
workflows are manual `workflow_dispatch` only. Repository Actions
are disabled. Keep them disabled until the private runner and public-source
trust boundary are reviewed; neither workflow uploads artifacts or publishes a
release. A green Linux run does not certify the Windows launcher, native writer,
signing, or a release package.

`private-ci.yaml` checks the clean public-source tree. Its unit job installs
Python 3.11, tkinter, pytest, and PyYAML in the runner's Debian container. It
runs the public test tier module by module within the runner's 4 GiB limit,
enforcing `tests/expected_counts_public.tsv` and the launcher execution floor.
Only the explicitly pytest-owned enemy-drop module runs separately, with a
16-executed-test floor. The source job rejects known extracted-game payloads in
the Git index, runs source/distribution audit regressions, and checks generated
site files. Private-input tests are never silently converted to skips; they
belong to the separate private ledger documented in `docs/INPUTS-BUNDLE.md`.

`private-research.yaml` preserves the old research-reproduction checks using
external, owner-controlled input data. It fails before those checks if either
`BB_PRIVATE_INPUTS_ZIP_URL` or `BB_PRIVATE_INPUTS_ZIP_SHA256` is unavailable,
if the URL is not HTTPS, or if the downloaded ZIP and every member do not
match `research/private-inputs-manifest.json`. The ZIP must contain exactly the
six paths listed in that manifest, under those relative names. Store its
private HTTPS URL and archive SHA-256 as repository secrets; do not commit the
archive or a working copy. The workflow restores only ignored local files in
its disposable container, regenerates research outputs, and requires a clean
diff. The private unittest/native writer ledger also needs owner-supplied writer
and game inputs and remains an owner-controlled local validation; this workflow
does not claim that tier ran.

The public snapshot does not carry the old extracted research database or full
event catalog. `packaging/source_audit.py` is a known-payload check, not a
complete rights review. Review the exact source, dependency notices, assets,
and generated delta tables before changing repository visibility.
