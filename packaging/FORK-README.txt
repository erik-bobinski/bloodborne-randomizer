BBLauncher-AP: local next-run candidate

Keep this folder intact and run BBLauncher-AP.exe. Select your existing
Bloodborne CUSA03173 or CUSA00900 installation at update 1.09 and a
compatible shadPS4 build in the launcher's settings.
On first launch, the AP fork looks for a regular BBLauncher setup beside its
folder or in Downloads and imports valid game/emulator paths and ordinary
preferences. It preserves the original config and any existing AP config.

Open the Archipelago page:
- Archipelago: choose your AP seed file and player/connection details.
- Standalone: enter any seed text and choose whether to include the DLC.
  No AP server or client is needed for this mode.

Randomize prepares an inactive mod. Launch verifies and activates the selected
run, then starts the game. Changed generation inputs invalidate preparation.
AP parameters are generated from your installed game during preparation;
the original game files are left unchanged.
If a prepared AP mod already exists, Rerandomize enemies chooses a fresh enemy
and boss seed while keeping the AP world and item placements.
AP boss randomization can be disabled independently. Scaling defaults on.
Chalice Dungeon boss donors support CUSA03173 and CUSA00900 1.09, using
available original donor maps from the installed release.
On Launch, a verified mod from the previous AP launcher is retired automatically
before the new mod is activated; unrelated merged files are preserved.
Regular play removes the randomizer package owned by this launcher while
preserving unrelated mods. Stop the game before changing active mods or modes.

Both modes support reviewed or expanded ordinary-enemy coverage. AP also
supports reviewed boss shuffle; standalone does not shuffle bosses. Boss gameplay and the full
roster expansion remain experimental; this package includes landed fixes.

The candidate has offline build and fixture-test evidence, not completed live
gameplay acceptance. See docs/BBLAUNCHER-NEXT-RUN.md for the short next-run check.
candidate-manifest.json records the bundled versions and file hashes.

The Qt launcher is GPLv3. Its source, recursive dependencies and build recipe
are included in source-fork; matching Qt sources are in source-qt. Original
licenses and credits are under licenses and ap_backend/licenses. The native
writers and client's separate source material is under ap_backend/tools.
The trophy artwork is now original SVG artwork; the old Mac mark was replaced
with the Archipelago flower, with its MIT notice preserved.

This Windows package relies on the supported Windows system's Direct3D and
ICU libraries and installed WebView2 runtime. It does not bundle Windows system
DLLs, a WebView2 installer, Mesa software OpenGL, or FFmpeg.

This candidate is a separate application folder. It does not replace your
existing launcher during extraction. Retain the previous folder for rollback;
do not switch back while the game is running or leave a randomizer mod active
under two different mod managers.
