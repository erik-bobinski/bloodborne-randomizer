# Standalone randomizer with bbhost

The standalone package contains complete modified game files. On bbhost
`070c4d345f7af98e10c602db810f5f894139c746`, the built-in randomizer reads
an active mod MSB as input and writes a new MSB into its plugin overlay. bbhost
serves the active mod first, so an overlapping boss map hides the built-in
enemy shuffle. A stock bbhost build cannot compose those maps.

The opt-in [companion source patch](../packaging/bbhost-070c4d-offline-composition.patch)
makes only randomizer-generated `dvdroot_ps4/map/MapStudio/*.msb.dcx` files win
over active mods when `BBHOST_COMPOSE_RANDOMIZER_MSB=1`. The plugin still reads
the standalone map as input through `game_file`, which deliberately excludes
plugin overlays. Other files keep bbhost's normal precedence. Under that same
switch, both game HTTP and bbhost account/matching HTTP return a connection
failure before sending requests. The patched randomizer keeps its own item,
shop and chalice changes off; its enemy changes stay within each map and do
not introduce roaming bosses or require new AI bundles. Enemy mix is fixed to
evenly. The patched binary answers
`--bb-ap-capability` with `bb-ap-composition-v2;offline-http-v1;fixed-options-v2`, allowing the
standalone app to reject stock binaries before launch.

To build the companion host, check out the **exact pinned commit** in a separate
bbhost source tree, confirm it is clean, then apply the patch with
`git apply --check <patch>` followed by `git apply <patch>`. Build bbhost using
its own [build instructions](https://github.com/droogie/bbhost/tree/070c4d345f7af98e10c602db810f5f894139c746).
`python -m tools.bbhost_compat --overlay <verified-build> --bbhost-source
<clean-source> --patch-output <new-file>` can regenerate the same diff. The
companion binary must report the capability before the standalone app prepares
an isolated offline profile.

On Windows with Visual Studio 2022 Community C++ tools, run
`python tests/run_bbhost_overlay_harness.py`. It compiles the exact generated
filesystem ordering function and checks stock ordering, composed map ordering,
script ordering, and the plugin-free input path. This is a focused C++ check;
the full companion host has not been compiled here.

The app's offline profile points `paths.mods` at the verified standalone
overlay, `paths.app0` at a complete 1.09 game dump with the update merged in,
and `paths.eboot` at bbhost's supported decrypted 1.09 ELF. It keeps data and
saves in a stable profile folder for that build identity. Subsequent launches
reuse the same saves and bbhost seed after checking a receipt and config hash.
Rebuilding the same identity at a new output path reuses the previously
verified overlay named by the profile; the launcher reports that actual path.
Keep that overlay while the profile is in use.
It rejects a separate update folder and verifies that the merged dump's source
files match the build's recorded hashes again before each launch. It disables update checks, directs any
remaining online address to loopback, and launches with the composition switch.
The original dump, existing bbhost configuration, and saves are untouched.

Category ownership is fixed for this mode: the standalone build supplies its
selected item and boss changes; bbhost shuffles ordinary enemies within their
current map. If standalone items are off, item placements remain as in the
game. bbhost's shop and chalice randomization is off. The build identity must
name the `bbhost` runtime, and the profile receipt binds that identity, the
game sources, the host executable and the generated config.

This is an **offline composition path**. bbhost's online rules identify its own
randomizer seed and options; they do not identify the standalone boss map or
transfer its assets to peers. Online play with this build is unsupported. A
source patch applying cleanly and a capability probe establish the intended
code path, but an actual compiled companion binary and in-game combined-map
test are still needed for runtime acceptance.
