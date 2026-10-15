# Releasing the standalone randomizer

The standalone randomizer (`BloodborneStandaloneRandomizer-<version>-win-x64.zip`)
is released from this repository on its own tags, independently of the
Archipelago launcher:

| Tag | GitHub release | Use |
| --- | --- | --- |
| `standalone-vX.Y.Z-rc.N` | prerelease | playtest builds |
| `standalone-vX.Y.Z` | normal release, **not** marked latest | the build that goes to Nexus Mods |

The Archipelago product keeps its `v*` tags (`v0.2.0.9`) and GitHub's
"latest release". Its workflow, `.github/workflows/release.yaml`, triggers on
`v*`, which `standalone-v...` does not match. `packaging/standalone_version.py`
refuses any version starting with `v`, and `packaging/version_metadata.py`
refuses `standalone-v...`, so neither product can stamp the other's version.
The site and `release/latest.json` resolve the Archipelago channels from
`release/CHANNELS.tsv`, never from GitHub's latest flag. A final standalone
release is created with `--latest=false`, so it does not displace the
Archipelago release on the Releases page either. Do not add standalone tags
to `CHANNELS.tsv`.

The first release is 1.0.0.

## What CI does

`.github/workflows/standalone-release.yaml` runs on a `standalone-v*` tag push,
or by manual dispatch with a `version` input (a draft by default):

1. **tests** (Ubuntu): checks that the version is a standalone version and
   that `docs/STANDALONE-CHANGELOG.md` has a section for it (a final release
   needs a dated heading, not "unreleased"). Runs `tests/test_standalone*.py`
   and `tools/build_standalone_enemy_data.py --check`.
2. **package** (Windows, `release-signing` environment):
   - refuses an existing tag that names a different commit;
   - builds with `packaging/build_standalone.ps1 -ReleaseVersion <tag> -NoArchive`.
     This stamps `standalone-version.json` (the version the app shows), the
     Windows version resources of all four executables, and the manifest;
   - requires a clean worktree at the tagged commit and checks the version
     resources (`packaging/verify_standalone_version.ps1`);
   - smoke-tests the unsigned package (below);
   - Authenticode-signs the four first-party executables with the same Azure
     Artifact Signing setup as the Archipelago release, and verifies the
     signatures and timestamps;
   - `packaging/finalize_standalone_package.py` refreshes the manifest hashes
     for the signed bytes. It refuses any other change, and any "signed" file
     whose bytes did not change. It then writes the zip and `<zip>.sha256`;
   - extracts the zip and smoke-tests it again, signatures included;
   - attests build provenance (not for drafts), writes the release notes
     (the changelog section, the SHA-256, how to verify the attestation, and
     the exact source), uploads everything as a
     workflow artifact, and creates or updates the GitHub release.

**The smoke** (`packaging/smoke_standalone_package.py`) copies the package
outside the checkout. It runs both executables with `PATH` reduced to the
Windows system directories and Python/.NET variables removed, and checks:

- the manifest against every file;
- `--help` on both executables, and each command's `--help`;
- the version the app would show;
- that every shipped data file opens;
- the frozen enemy planner on the reviewed and expanded pools;
- that the frozen boss builder loads. Once the entry point offers
  `--internal-boss-plan-check`, one boss route is also planned in the frozen
  app with native steps stubbed and compared with the source plan. Until
  then the smoke report records boss planning as "not exercised";
- a **real items-only build, export and verify**, with the packaged item
  writer on the game parameter archives from the inputs bundle. The same seed
  is built twice and must give identical bytes and an identical package name.
  The exporter's refusals are exercised too.

CI has no map, script, event, effect or animation binaries. The enemy writer
and boss shuffle's native steps therefore run for the first time on the
playtest machine. That is what the RC playtest is for.

Pull requests that touch standalone inputs also run the unsigned build and
the smoke (`tests.yaml`, job "standalone package build and smoke"). The zip is
uploaded as a workflow artifact. To get a build from a branch without tagging,
dispatch the `tests` workflow on that branch. Set `standalone_version` (for
example `1.0.0-rc.1`) to stamp it, or leave it blank for a `dev` build. These
builds are unsigned and are not releases.

## Before the first release (once)

- The `release-signing` environment must allow deployments from
  `standalone-v*` tags. If it uses deployment branch or tag rules, add the
  pattern `standalone-v*`. To dispatch drafts from a branch, that branch must
  be allowed too.
- The Azure federated credential used by `azure/login` must accept this
  workflow. A credential keyed on the environment
  (`repo:4laric/bb-archipelago:environment:release-signing`) already does. One
  keyed on a branch or tag does not.
- The workflow uses the same secrets and variables as `release.yaml`:
  `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` (secrets);
  `ARTIFACT_SIGNING_ENDPOINT`, `ARTIFACT_SIGNING_ACCOUNT_NAME`,
  `ARTIFACT_SIGNING_CERTIFICATE_PROFILE_NAME` and, optionally,
  `ARTIFACT_SIGNING_EXPECTED_SUBJECT` (variables).

## Procedure

1. **Prepare.** On the commit to release, make sure `docs/STANDALONE-CHANGELOG.md`
   has a `## X.Y.Z (unreleased)` section that describes the release for
   players, CI is green, and `python tools/build_standalone_enemy_data.py --check`
   passes.
2. **Cut a release candidate.**

   ```sh
   git tag -a standalone-v1.0.0-rc.1 -m "Standalone randomizer 1.0.0-rc.1"
   git push origin standalone-v1.0.0-rc.1
   ```

3. **Wait for CI.** The workflow publishes a prerelease named
   "Bloodborne Standalone Randomizer 1.0.0-rc.1" with the zip and its
   `.sha256`. If it fails, fix the problem on a new commit and cut `-rc.2`.
   Never move a tag that has been pushed.
4. **Download and check it** on the playtest machine:

   ```powershell
   Get-FileHash .\BloodborneStandaloneRandomizer-1.0.0-rc.1-win-x64.zip -Algorithm SHA256
   gh attestation verify .\BloodborneStandaloneRandomizer-1.0.0-rc.1-win-x64.zip --repo 4laric/bb-archipelago
   ```

5. **Playtest** with the checklist below. Record which seeds and options were
   played. Any failure means a fix and a new `-rc.N`.
6. **Release.** In one commit on the candidate's code, change the heading to
   `## 1.0.0 (YYYY-MM-DD)`, then tag that commit and push:

   ```sh
   git tag -a standalone-v1.0.0 -m "Standalone randomizer 1.0.0"
   git push origin standalone-v1.0.0
   ```

   The release must contain no code change after the last candidate that
   was playtested. Check that `git diff standalone-v1.0.0-rc.N standalone-v1.0.0`
   shows only the changelog. CI publishes a normal release with `--latest=false`.
   Then open the Releases page and confirm that the Archipelago release is
   still marked **Latest**.
7. **Upload to Nexus Mods by hand.**
   - Download the zip from the GitHub release, not from a workflow artifact.
   - Check its SHA-256 against the release's `.sha256`.
   - Upload it as the main file, with version `1.0.0`.
   - Use `docs/STANDALONE-NEXUS-PAGE.md` for the page text, after filling in
     its owner TODOs.
   - Paste the changelog section into Nexus's changelog.
8. **Afterwards.** A fix is a new patch version (`1.0.1`), released the same
   way with a new changelog section. Old tags and releases stay as they are.

### Manual dispatch and drafts

Dispatching `standalone release` with `version` and `draft` builds the
dispatched commit. `draft` defaults to true, which creates a draft release
that only collaborators can see; drafts are not attested. A release candidate
draft is also marked prerelease.

**Never publish a final (non-rc) standalone draft from the GitHub web UI.** Its
"Set as the latest release" box is ticked by default, and publishing would take
"latest" from the Archipelago product. To publish it, push the tag instead
(step 6). The workflow then publishes the existing draft with
`--draft=false --prerelease=false --latest=false`. If a standalone release ever
becomes latest by mistake, edit the newest Archipelago release on the Releases
page and tick "Set as the latest release".

## RC playtest checklist

Use a release candidate downloaded from its GitHub prerelease. Note the seed
and options of every run.

**Install and first run**
- [ ] Clean Windows machine or user account with no Python, .NET or
      Archipelago installed: extract the zip to a new folder and run
      `BloodborneRandomizer.exe`. The window opens with no console left behind,
      and the title shows the RC version (for example `1.0.0-rc.1`), not `dev`.
- [ ] SmartScreen and signature: note any SmartScreen prompt, and its wording,
      for both executables. In file Properties, Digital Signatures shows a
      valid, timestamped signature, and Details shows the product name and
      version. Note any antivirus reaction.
- [ ] `BloodborneRandomizer.exe --help` and `build --help` work from PowerShell.

**Game-folder detection**
- [ ] Split install: base `CUSA03173` plus a separate `CUSA03173-UPDATE` or
      `CUSA03173-patch` folder. The app finds the update and logs where the
      version was checked.
- [ ] Merged install: 1.09 files inside `CUSA03173` itself.
- [ ] Choosing `CUSA03173`, its `dvdroot_ps4`, and a parent folder all work.
      A wrong folder or a wrong game version gives a clear message before
      anything is written.

**Seeds and options** (start a new character for each played seed)
- [ ] Items only, default options: play from the start through the first
      few areas. Randomized pickups give the expected items, and progression
      works.
- [ ] Items only with DLC and reduced item pool, and each of the three goals
      at least to build time.
- [ ] Items + enemies with "Normalize enemy scaling" on (the default): play
      several areas. Enemies are swapped and scaled sensibly for the area.
- [ ] Items + enemies with scaling off: replaced enemies keep their own
      strength.
- [ ] Items + enemies + "Expanded coverage": builds, and the expanded areas
      play (including the Central Yharnam wakeup fallback).
- [ ] Boss shuffle, pool "Vanilla bosses": build, then fight several shuffled
      bosses. Arenas start and end the fight, rewards and progression flags
      fire, and the run can continue.
- [ ] Boss shuffle, pool "Choose bosses" with the Good bosses preset: build,
      and fight at least one Chalice-sourced boss.
- [ ] Boss shuffle, pool "Choose bosses" with three bosses: build, and fight
      the same boss in two different arenas.
- [ ] Boss shuffle, pool "Choose bosses" with one boss (Orphan of Kos): build,
      and fight it in two arenas of one map (Blood-starved Beast's and
      Darkbeast Paarl's).
- [ ] Boss shuffle with "No Winter Lanterns": no Winter Lantern spawns at their
      usual places.
- [ ] Same seed twice gives the same package. Build the same seed and options
      twice, and the second run reports that the existing package matches byte
      for byte. Build the same seed and options once from the app and once
      with `BloodborneRandomizer.exe build` + `export`, and the package names
      and files are identical.
- [ ] Watch every enemy-scaling build for a **"source tier drift"** refusal
      (see Known risks).

**Export refusals**
- [ ] Choosing `Mods-Active (DO NOT DELETE)` as the Mods folder is refused.
- [ ] A different seed while an older package exists creates a new package
      and leaves the old one alone. Editing a file inside an exported package
      and re-running the same seed is refused rather than overwritten.
- [ ] A missing game file is listed by path before anything is written.

**BBLauncher**
- [ ] The new package appears inactive in BBLauncher's Mod Manager. Activate
      it with the game stopped, start the game from BBLauncher, and the
      changes are live.
- [ ] Save, quit and reload: progress and randomized pickups persist, and
      already-collected pickups stay collected.
- [ ] Deactivating the package in BBLauncher returns the game to vanilla
      behaviour for a new character.

**Uninstall**
- [ ] Deactivate and delete the package in BBLauncher, delete the extracted
      randomizer folder and `%LOCALAPPDATA%\BloodborneRandomizer`. Nothing in
      the game folder was changed: compare a few file hashes taken before the
      first build.

## Known risks to watch

- **"source tier drift" refusals.** The Python planner's
  `npc_native_level` (`tools/bb_enemizer/scaling.py`) maps
  `GameClearSpEffectID` 7420–7429 to area tiers for every NPC, but the native
  writer's `ScalingTransplant.NativeLevel`
  (`tools/bb_enemizer_writer/ScalingTransplant.cs`) maps 7420–7429 only when
  `bossTiers` is set. An ordinary enemy on one of those rows (Mensis Shadows,
  Yharnam huntsmen and Church Servants among them) could then be planned with
  a tier that the writer reads as 0. The writer refuses the build with
  "source tier drift" before anything is published, so this fails safe, but
  some seeds would not build with scaling on. Record the seed and options of
  every such refusal. It is a release blocker if it shows up for default
  options.
- **SmartScreen reputation.** A newly signed executable can still get a
  SmartScreen prompt until it builds reputation. Note the wording, so that
  the Nexus FAQ matches what players see.
- **Untested native paths in CI.** Only the item writer runs in CI. The enemy
  writer and boss shuffle are exercised only by the playtest.
