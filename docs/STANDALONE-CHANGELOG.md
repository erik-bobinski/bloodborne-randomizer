# Bloodborne Standalone Randomizer: changelog

Player-facing changes to the standalone randomizer (the
`BloodborneStandaloneRandomizer` download). It is versioned separately from
the Archipelago launcher: standalone releases are tagged `standalone-vX.Y.Z`
in this repository. The release workflow publishes the section that matches
the version, so each released version needs a dated `## X.Y.Z (YYYY-MM-DD)`
heading here. A release candidate (`X.Y.Z-rc.N`) uses its `X.Y.Z` section,
which may still say "unreleased".

## 1.0.1 (unreleased)

- Linux release candidates now use the current MIT BBFormats native writers and
  include the same chosen-boss repeat generation as Windows. Linux gameplay
  remains unverified.

- Add a BBPort target to the desktop app and CLI for item, enemy and boss
  randomization. Export verified loose-file packages into BBPort's configured
  mods folder, with separate remembered folders for BBPort and BBLauncher.
  BBPort needs a merged 1.09 installation and enables new mod folders
  automatically; close it before exporting and disable older randomizer seeds
  in Mods & patches before playing. A limited Awakenchan/BloodBorneButPc
  v0.9.23 Windows playtest loaded a shuffled fight. Canonical Linux BBPort
  gameplay remains unverified. Living Failures can end prematurely while
  shared health remains; that separate completion bug is under investigation.
- Read original enemy placements, scaling parameters and boss event data from
  the player's installation. The download no longer needs the extracted event
  database, script catalog, or pre-extracted enemy tables.
- Apply boss edits locally using the included native tool; DarkScript is not
  required.
- Use the MIT-licensed BBFormats library for native game-format writes.
- Reject known original-game payloads during package creation and in the
  release workflows.
- Support Bloodborne CUSA00900 1.09. Every file the item, DLC, enemy and
  reviewed boss options read is byte-identical to CUSA03173 1.09, so the same
  seed builds the same package for those options. Chalice Dungeon bosses use
  available donor maps from the installed region. Not yet
  gameplay tested on CUSA00900.
- Rename the "Reviewed" boss pool to "Vanilla bosses".
- Replace "Only the good bosses" with "Choose bosses" (experimental): pick any
  of 28 bosses, including the Chalice Dungeon bosses on both supported regions, or start
  from a preset. Every one of the 21 arenas is filled; with fewer than 21
  bosses chosen, bosses repeat. The Good bosses preset is the former pool.
  Saved settings for the old pool open as that preset. Command line:
  `--boss-pool custom --bosses ...`.
- "Choose bosses" no longer limits repeats: any boss can fill every arena, so
  one boss alone is a valid choice. Each repeated copy gets its own map
  objects, event IDs and flags. A chosen boss can keep its own arena's vanilla
  fight when that is the only way to fill every arena, and Micolash keeps his
  vanilla fight when no chosen boss fits his arena. Single-boss seeds pass
  native builds; in-game validation is outstanding.
- Add `BloodborneRandomizer inspect`, a read-only compatibility report for an
  installation.
- Fix the third Shadow spawning inside the Cleric Beast bridge carriage and
  keep Living Failures spawns inside that arena.
- Restore boss startup, phase, helper and scaling fixes for Amelia, Paarl,
  Logarius, Gascoigne, Wet Nurse, Laurence, Micolash, Celestial Emissary, Rom
  and Chalice Dungeon donors.

## 1.0.0 (2026-10-07)

The first release of the standalone randomizer: a single-player randomizer
for Bloodborne that runs on your own PC and needs no Archipelago, server or
internet connection.

### What it does

- **Item randomizer.** Shuffles item pickups and other native item awards
  across the game. Progression items are only placed where you can reach
  them, and every seed is checked to be completable for the ending you pick
  before any file is written.
- **Options:** the ending that completes the run (Childhood's Beginning by
  default, Yharnam Sunrise or Honoring Wishes) and whether The Old Hunters
  item locations are included. Every seed uses the full item pool.
- **Enemy randomizer (optional).** Swaps ordinary enemies across every
  placement the randomizer can change, each scaled for where it now stands.
  One seed drives all selected categories.
- **Boss shuffle (experimental, independently selectable).** Swaps which boss fights in
  which arena, using the same reviewed encounter builder as the Archipelago
  launcher. Under "Advanced boss options", choose the "Reviewed" pool or the
  experimental "Only the good bosses" pool. No Winter Lanterns is an optional
  ordinary-enemy setting.
  Items, ordinary enemies and bosses can be enabled independently; a Bosses only
  preset leaves item placements and ordinary enemies unchanged.
- **Same seed, same result.** The same seed and options always produce the
  same mod package.
- **Desktop app and command line.** Double-click `BloodborneRandomizer.exe`
  for a small window; the same executable is also a command-line tool
  (`build`, `export`, `verify`) for scripted use.
- **Installs through BBLauncher.** The randomizer writes one new, inactive mod
  package into BBLauncher's `Mods` folder; you activate it in BBLauncher's
  Mod Manager. It finds a separate 1.09 update folder next to the base game
  by itself.
- **Experimental bbhost source patch.** Included for future offline composition
  work. No companion binary is included; full-host compilation and in-game
  validation remain pending. Supported release use is shadPS4 through BBLauncher.
- **Safe by design.** It reads your own game files and never changes them,
  never activates a BBLauncher mod. Optional bbhost launches use a separate
  profile and save directory.
  Every build and export is verified byte for byte before it is reported as
  done, and it refuses rather than overwriting an existing package.
- No Python, .NET or Archipelago installation is needed.

### Known limitations

- Windows x64 only. It supports Bloodborne CUSA03173 updated to 1.09, played
  on shadPS4 through BBLauncher. The bbhost integration remains experimental and
  unverified, with support planned separately.
- Release boss pools leave Gehrman unchanged and exclude him as a replacement.
  Oversized bosses cannot replace Micolash. The One Reborn is excluded as a donor
  after a new Blood-starved Beast arena runtime failure superseded earlier
  smoke passes. Reviewed mode leaves its native encounter unchanged and
  randomizes 20 arenas. Good mode still replaces its arena and randomizes
  21 families and arenas because its donor roster already omitted One Reborn.
- Boss shuffle is experimental. A shuffled fight may be broken or unwinnable;
  if one is, build again with another seed (or with enemies and bosses off)
  and report the seed with its log. "Only the good bosses" is more experimental still.
- Boss shuffle reads many more of your game files and needs a few GB of free
  disk space while it builds. Enemy randomization and boss shuffle can take
  several minutes.
- Item placement is a local, single-player fill. It is not Archipelago's
  multiworld fill, and there is no item tracker or hint system.
- Some events stay as they are: the Forbidden Woods password and the Moon
  Presence ending are fixed progression, not randomized items.
- Items you have already picked up on an existing save stay picked up. Start
  a new character to play a seed from the beginning.
- Run only one randomizer package at a time: deactivate other randomizer or
  conflicting mods in BBLauncher before activating a new one.
- A package does not update itself. Packages built with an older version keep
  their old behaviour; build again to get fixes.
- Some antivirus products flag new, rarely downloaded programs, including
  programs built with PyInstaller. Each release lists SHA-256 checksums of
  what it ships; consult the final release notes for signing status.
