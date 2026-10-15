# BBLauncher-AP local test bundle

The bundle builder is `packaging/build_fork_bundle.ps1`. It freezes this
checkout's backend, deploys Qt dependencies for the compiled fork and copies
the explicitly supplied native tools, client and authored patch templates. It creates
a new directory under `build/`; it does not replace an installed launcher,
change a game directory, publish a release or claim gameplay acceptance.

```text
BBLauncher-AP/
  BBLauncher-AP.exe
  Qt*.dll, platforms/, ...
  candidate-manifest.json
  source-fork/                # launcher + recursive dependency source and recipe
  source-qt/                  # exact reviewed Qt sources and SDK/runtime receipts
  licenses/                   # original GPL, Qt, asset and dependency notices
  ap_backend/
    bb-ap-backend.exe
    _internal/                 # Python runtime, world tables and research
    tools/                     # packaged native writers and planners
    ap-client/bb-ap-client.exe
    _internal/tools/suppression_plan_template.json
```

Example from the AP checkout (replace input paths with your actual builds):

```powershell
./packaging/build_fork_bundle.ps1 `
  -ForkExecutable C:/build/BB_Launcher.exe `
  -QtBin C:/Qt/6.10.0/msvc2022_64/bin `
  -QtSourceArchives C:/build/qt-source-materials/archives `
  -ToolsDirectory C:/build/BloodborneAPLauncher/tools `
  -ClientRef <client-source-commit> `
  -ForkSourceRoot C:/source/BB_Launcher-AP `
  -OutputRoot ./build/fork-candidate
```

Use `-DebugBuild` only for a local Debug build with the matching compiler
runtime installed. Use `-PythonExecutable` to select the build environment
with PyInstaller installed. The player does not need Python. A separate
`-ClientPath` can override the client executable in the tools directory.

AP preparation reads the player's parameter archives and builds its suppression
archive in the private state cache. The template omits original parameter row
names; the native writer reads them locally so the historical plan hash and
existing seed contract remain unchanged. No suppression archive ships in the
package. Existing explicit binder/manifest overrides remain supported.

The backend also bundles the standalone item award catalog. The script runs
`smoke_fork_bundle.py` against the actual packaged Qt executable,
frozen backend and enemy planner from a temporary working directory. It checks
startup, seed inspection, and increased coverage with the shipped expansion data.
Qt widget/coordinator tests and the repository gate remain separate checks;
none of these replaces the live game test. The manifest records source and
client provenance, executable/tool/catalog hashes, optional fork source revision,
and that gameplay has not been tested. The frozen standalone enemy planner must
produce the same default curated swaps as the packaged AP planner.

Open the candidate from its own folder. Keep the working original launcher
available. Select the existing game and emulator through the fork's settings,
then open the randomizer page and choose Archipelago or Standalone. In AP mode,
choose a seed file and player; in standalone, enter a seed string and select
base-game or DLC content. **Randomize** prepares an inactive mod; **Launch**
verifies and activates it before starting the game. Standalone starts no AP
client. Unknown fork provenance is an informational warning, not a build-approval
gate or an extra checkbox.
The game and AP client must stop before switching seeds or removing AP mods.

The enemy choice is reviewed randomization, expanded experimental coverage, or
vanilla in either mode. Reviewed boss shuffle runs with AP enemy randomization;
standalone randomizes ordinary enemies only. Advanced tuning stays collapsed.
AP's enemy seed is editable; leaving it blank uses the seed file. Changing build inputs
invalidates the prepared selection. Preparation reports the generated result.

The short next-run acceptance procedure is in
[BBLAUNCHER-NEXT-RUN.md](../docs/BBLAUNCHER-NEXT-RUN.md). Fixture tests and offline
exports do not substitute for that live acceptance.

## Release integration

The release workflow publishes `BBLauncher-AP-win-x64.zip` beside the existing
`BloodborneAPLauncher-win-x64.zip` and `bloodborne.apworld`. Keep the old archive
name available for existing links and the original launcher. The release tag
and `release/latest.json` identify the version; `latest.json` does not choose a
launcher archive for a downloader. The site currently links the original archive
explicitly, so adding the fork asset does not redirect those visitors.

The workflow first builds the original launcher with
`packaging/build_launcher.ps1 -NoArchive`. Its `tools` directory includes
`BBBossEncounterBuilder` and the other native writers and planners. Pass that
whole directory as `-ToolsDirectory` to `build_fork_bundle.ps1`; the fork bundle
builder copies it into `ap_backend/tools` and checks the required executables.

To update the fork in a release, merge the desired work into fork `main` in
`4laric/BB_Launcher-AP`, then update `packaging/bblauncher-ref.txt` to fork
`main`'s full commit SHA. The workflow checks out that revision; `packaging/build_bblauncher.ps1`
verifies the pin, builds the Qt executable, and runs the fork tests. The backend packaged by
`build_fork_bundle.ps1` comes from this repository's release-tagged checkout;
the fork's `ap-backend-ref` is a CI hint, not a release override. The AP client
revision comes from the existing `packaging/client-ref.txt` release pin.
After the bundle smoke, `packaging/finalize_fork_release.ps1` verifies signatures
and creates the signed archive. Publish the fork archive with the same tag,
attestation, hash list, and scan reporting as the original archive.

The pin only moves forward. The new fork commit must contain the previous pin,
or `tools/check_bblauncher_pin.py` fails the pull request and the release.
The release compares with the pin of the release published most recently.
Merging into a stacked branch after that branch has reached fork `main` leaves
fork `main` behind. c054fca then re-pinned to that older fork `main` and
dropped fork pull requests #6 to #12, including the shadPS4 IPC `START` fix, and BBLauncher-AP
**Launch** left shadPS4 on a black screen in v0.2.0.9 and v0.2.0.10 (#520).
Merge such work into fork `main` before re-pinning. A pin that is not on fork
`main` passes with a warning. A deliberate rollback takes an
`Allow-BBLauncher-Pin-Rollback` trailer; see "The BBLauncher-AP pin" in
CONTRIBUTING.md.

When the original Git checkout is unavailable, `-ForkSourceArchive` on both
`build_bblauncher.ps1` and `build_fork_bundle.ps1` accepts the exact reviewed
source snapshot locked by `packaging/bblauncher-source-lock.json`. The archive
must match its retained SHA-256 and the current launcher pin; every unpacked
source file must match, and additional files are rejected. Use `-BuildRoot`
outside `-ForkSourceRoot`. The builder stamps the locked revision into generated
build metadata and records the resulting executable hash. Packaging checks that
receipt and preserves the original archive bytes. This route records snapshot
provenance explicitly and does not manufacture a replacement Git history.

For the reviewed Central Yharnam sleep routine, randomized replacements start
awake with their own AI. The fallback removes only that placement's sleep-routine
invocation; it leaves spawn triggers, quest logic and unrandomized actors intact.
This behavior is checked statically and in native writer fixtures, not yet in game.

In AP mode, the Qt backend protocol passes opaque play/arm IDs. The backend
retains the prepared launch plan behind those IDs and starts only the AP client; Qt owns
the emulator. Neither the player nor the UI needs to select receipt files.

For development, backend discovery checks the adjacent frozen bundle first,
then `BB_AP_BACKEND`, then `BB_AP_SOURCE_ROOT` with `BB_AP_PYTHON` or Python
discovered on PATH. Remove the adjacent development backend copy if testing
source changes; otherwise it takes precedence.
