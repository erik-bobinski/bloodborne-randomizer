# Reproducible boss risk triage

Run from a development checkout; input remains read-only:

```powershell
python tools/triage_boss_matrix.py --suite C:/Users/alari/bb-archipelago/work/boss-smoke-run-2026-10-04 --output work/triage/report.json --markdown work/triage/report.md
```

The scope uses the builder's full 22 story ARENAS and 31 donor PACKAGES, excludes
native identities, and includes chalice donors without adding chalice arenas.
The report records the source suite SHA256. Rerun on the same checkout and
suite/checkpoints to reproduce the ordering. The live suite has 31 donors;
do not silently invent a 32nd donor to make a requested arithmetic target.
That gives 660 nonnative pairings and 22 native controls, 682 matrix cells.
Loran Darkbeast is a declared family variant without a source/package
implementation and is listed separately as an unimplemented donor variant.

Current `pass`/`fail` become passed/failed. Everything else remains untested:
pending retests, invalid observations, adapter-missing cases and absent suite
entries. Historical observations remain attached but do not supersede the
latest status. Read the notes and recorded build hash: a pass describing
“fought, not killed” does not validate defeat, rewards, or subsequent progression.

Scores deliberately express a testing heuristic, not failure probabilities or
measured geometry. Constrained story rooms receive five points for a large
donor and four for a jumping/mobile donor. Transformations, helpers/groups and
scripted AI add four each; effect/projectile-heavy donors add two; special Rom
or Micolash receiver entry adds three. Scores of ten or more are high, five to
nine medium, and lower scores still require gameplay. Failures precede untested
cases; within each outcome higher scores precede lower, with IDs breaking ties.

`ready` requires a registered route, captured checkpoint, passed vanilla
control and an existing suite case with pending or failed status. Newly
registered adapter-missing cases require a suite queue refresh first.
Availability does not reduce risk: blocked
high-risk cases remain visible while a separate ready list supplies actionable
tests. Registration is taken from the checkout's `good_boss_routes()` and does
not claim a native build was attempted or passed.

For each high-risk test observe entry/activation, movement near walls and
edges, damage/health, phase handoff, helper cleanup, visible projectiles,
defeat/completion and reset. Record a fresh vanilla control if checkpoint or
overlay assumptions changed. Retest failures on the corrected build and retain
the old notes/build receipt rather than converting them to passes.

The local board at `work/playtest-board/board.py` already separates checkpoint,
control and adapter coverage from smoke status. A future board integration can
join this JSON's `pairs` by `id` and expose `risk_score`, `risk_factors`, `ready`
and `blockers`; it must preserve board statuses and notes. This CLI does not
write to the live board, suite, overlays, saves or game process.

## Staged harness and board integration

The reviewed copies live under the private checkout's
`work/risk-integration/tools/boss_smoke.py` and
`work/risk-integration/playtest-board/{board.py,index.html}`. Corresponding
`boss_smoke.py.patch`, `board.py.patch`, `index.html.patch` and `manifest.json`
are in `work/risk-integration/`. These patch the user's existing untracked
tooling, so they are external integration artifacts rather than replacements
for tracked repository files. The manifest contains baseline and staged file
hashes. Apply only to unchanged baseline files or reconcile a diff first.
For these Windows copies, use `git apply --ignore-space-change` to tolerate
their existing CRLF line endings; patch application was checked on fresh
isolated copies of all three baseline files.

1. Install the committed `tools/triage_boss_matrix.py` with the frozen compiler
   used by the smoke harness. Apply `boss_smoke.py.patch` to that harness copy.
   `next` and `run next` now rank pending controls first, followed by pending
   encounters by descending structural risk. They retain arena filtering,
   checkpoint/control gates and all saved outcomes. A pending active case
   blocks selection until it is recorded. Failed cases remain explicit retests.
2. Apply board patches to an isolated copy first, then restart the local board
   against the existing suite. The backend recomputes risk from current cases;
   JSON exports `risk_score`, `risk_band`, `risk_factors` and `risk_queue`.
   The frontend shows ranked upcoming cases and risk reasons in the detail
   dialog. Existing statuses, notes, counts and current-case selection remain.
3. Once native checks pass, extract only successful case IDs into a JSON list
   and prepare the queue proposal:

   ```powershell
   python tools/prepare_boss_queue_refresh.py --suite C:/Users/alari/bb-archipelago/work/boss-smoke-run-2026-10-04 --verified-cases work/verified-case-ids.json --output work/queue-refresh-proposal.json
   ```

   The proposal contains a complete preserved suite object, changed IDs and
   SHA256 hashes for both source suite and session. Review the change list.
   Before applying, reread both live files and require their hashes to match;
   otherwise regenerate to incorporate new observations. Back up `suite.json`,
   then atomically replace it with the proposal's `suite` object. Do not copy
   the proposal envelope over `suite.json` and do not write `session.json`.
   Only `adapter-missing` cases on the successful-ID list become `pending`;
   the active case is excluded. No result, history or build receipt is cleared.
4. Regenerate the triage report and board snapshot after the refresh. Adapter
   registration, native build verification and gameplay remain separate facts.

No integration step requires recreating the suite, modifying saves, restarting
the game, or changing the active encounter. The staged board and harness were
read-tested on the real suite with byte-for-byte checks of suite and session.
