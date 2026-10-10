# Nexus Mods page draft: Bloodborne Standalone Randomizer

Copy for the shadPS4 / BBLauncher standalone release. Final Nexus category
and site permission settings are publisher choices. Match the file and version
to the verified release artifact before uploading.

Nexus fields:

- **Name:** Bloodborne Standalone Randomizer
- **Version:** 1.0.0 (match the GitHub release `standalone-v1.0.0`)
- **Category:** choose the closest available gameplay/randomizer category in Nexus.
- **Main file:** `BloodborneStandaloneRandomizer-1.0.0-win-x64.zip` from the
  GitHub release, with its SHA-256 checked against the release's `.sha256`
  file
- **Changelog:** the `## 1.0.0` section of `docs/STANDALONE-CHANGELOG.md`

## Summary (Nexus limit: about 350 characters)

<!-- summary -->
Single-player randomizer for Bloodborne (CUSA03173, v1.09) on shadPS4. Independently shuffles items, ordinary enemies and bosses (experimental), then builds a mod package you activate in BBLauncher. Same seed, same result. Windows desktop app; no Archipelago or internet needed. It never changes your game files or saves.
<!-- /summary -->

## Description (Nexus BBCode)

```bbcode
[size=5][b]Bloodborne Standalone Randomizer[/b][/size]

A single-player randomizer for [b]Bloodborne[/b] played on [b]shadPS4[/b]. Pick a seed and a few options, press [b]Randomize[/b], and it builds a new mod package from your own game files. Activate the package in [b]BBLauncher[/b]'s Mod Manager and start a new character.

It runs entirely on your PC: no Archipelago, no server, no internet connection, and no Python or .NET to install.

[size=4][b]Features[/b][/size]
[list]
[*][b]Item randomizer[/b]: item pickups and other item awards are shuffled across the game. Progression items are only placed where you can reach them, and every seed is checked to be completable for the ending you chose before anything is written.
[*][b]Options[/b]: the ending that completes the run (Childhood's Beginning, Yharnam Sunrise or Honoring Wishes), and The Old Hunters item locations. Every seed uses the full item pool.
[*][b]Enemy randomizer[/b] (optional): ordinary enemies are swapped across every placement the randomizer can change, each scaled to the area it now stands in. One seed drives every selected category.
[*][b]Boss shuffle[/b] (independently selectable, [b]experimental[/b]): changes which boss you fight in which arena. Choose the "Reviewed" pool or the experimental "Only the good bosses" pool, Items, ordinary enemies and bosses can be selected independently, including a Bosses only preset. No Winter Lanterns is an optional ordinary-enemy setting.
[*][b]Same seed, same result[/b]: the same seed and options always build the same package, so you can share seeds.
[*][b]Safe[/b]: it reads your game files and never modifies them, never activates a mod, never starts the game and never touches saves. Every build and export is verified before it is reported as done.
[*]A desktop app, plus a command line ([i]build[/i], [i]export[/i], [i]verify[/i]) for scripted use.
[/list]

[size=4][b]Boss shuffle status[/b][/size]
Boss shuffle is experimental: a shuffled fight may be broken or unwinnable. If one is, rebuild with another seed or turn bosses off, and report the seed, options and log. Gehrman stays unchanged and is excluded as a replacement. The One Reborn is excluded as a replacement everywhere; Reviewed mode leaves his encounter unchanged (20 randomized arenas), while Only the good bosses replaces his arena with another donor (21 families and arenas). Oversized bosses cannot replace Micolash; Blood-starved Beast remains eligible.

[size=4][b]Requirements[/b][/size]
[list]
[*]Windows 10 or 11, 64-bit.
[*]Bloodborne [b]CUSA03173[/b], updated to [b]1.09[/b], installed for [b]shadPS4[/b]. Other regions and versions are not supported.
[*][b]BBLauncher[/b], started at least once so that it has a Mods folder.
[*]A few GB of free disk space if you randomize enemies and bosses.
[/list]

[size=4][b]Installation[/b][/size]
[list=1]
[*]Download the main file and extract the whole [i]BloodborneStandaloneRandomizer[/i] folder somewhere of its own (not inside the game or BBLauncher folders).
[*]Run [b]BloodborneRandomizer.exe[/b].
[*][b]Game folder[/b]: choose your [i]CUSA03173[/i] folder. A separate [i]CUSA03173-UPDATE[/i] or [i]CUSA03173-patch[/i] folder next to it is found automatically.
[*][b]BBLauncher Mods folder[/b]: choose the [i]Mods[/i] folder inside BBLauncher. Never choose [i]Mods-Active (DO NOT DELETE)[/i].
[*]Choose a seed and options, then press [b]Randomize[/b]. Enemy randomization and boss shuffle can take several minutes.
[*]Close the game. In BBLauncher's Mod Manager, deactivate any other randomizer package and activate the new [i]Bloodborne-Standalone-...[/i] package.
[*]Start the game from BBLauncher with a [b]new character[/b].
[/list]

[size=4][b]Uninstalling[/b][/size]
Deactivate and delete the package in BBLauncher's Mod Manager, then delete the randomizer folder. The app also keeps builds, receipts, logs and settings in [i]%LOCALAPPDATA%\BloodborneRandomizer[/i], which you can delete. Your game folder is never changed.

[size=4][b]FAQ[/b][/size]
[b]Windows or my antivirus warns about the program.[/b]
Windows may warn about new programs, and some antivirus products flag programs built with PyInstaller. Check the release ZIP against its published SHA-256 checksum. Signing status is listed in the final release notes.

[b]Do I need Archipelago?[/b]
No. This is a standalone randomizer and makes no network connections. For multiworld play, use the Bloodborne Archipelago launcher instead.

[b]Can I use my existing save?[/b]
Pickups you have already collected stay collected, so start a new character to play a seed from the beginning. The randomizer never edits saves.

[b]It says a file is missing or refuses to export.[/b]
The app checks every file it needs before it starts, and it refuses rather than overwrite an existing package or export into [i]Mods-Active[/i]. The message names the problem. Use "Copy log" when asking for help.

[b]A build stopped with an error.[/b]
Try another seed. Please report it with the log (Copy log or Open log folder). Report problems through the Nexus Bugs tab or [url=https://github.com/4laric/bb-archipelago/issues]GitHub issues[/url].

[b]A boss fight is broken.[/b]
Boss shuffle is experimental. Rebuild with another seed (or with enemies and bosses off), and report the seed, the options and the log.

[size=4][b]Known limitations[/b][/size]
[list]
[*]Windows x64 only; Bloodborne CUSA03173 v1.09 on shadPS4 through BBLauncher only.
[*]Boss shuffle and "Only the good bosses" are experimental.
[*]Hunter's Dream / bbhost composition is experimental and unverified; no companion binary is included. This release supports shadPS4 through BBLauncher. bbhost support is planned separately.
[*]Item placement is a local single-player fill: no item tracker and no hints.
[*]Some events stay as they are: the Forbidden Woods password and the Moon Presence ending are fixed progression.
[*]Packages do not update themselves; build again after updating the randomizer.
[*]Use one randomizer package at a time.
[/list]

[size=4][b]Source, licenses and verification[/b][/size]
The randomizer's source, release notes, checksums and build-provenance attestations are on GitHub. [url=https://github.com/4laric/bb-archipelago]Source repository[/url] and [url=https://github.com/4laric/bb-archipelago/releases]releases[/url]. The included native writers use SoulsFormatsNEXT (GPL-3.0); see [i]LICENSING.md[/i] in the download.

[size=4][b]Credits[/b][/size]
SoulsFormatsNEXT, Python, PyInstaller and .NET. See the included LICENSING.md and third-party notices for component licenses.

```

## Notes for the owner

- The description claims only what the package does by construction (file
  checks, verification, determinism, no network, no save writes). It makes no
  gameplay-testing claims. Add any only after the release-candidate playtest.
- Factual third-party components in the download, for your credits and
  permissions: SoulsFormatsNEXT (GPL-3.0, linked by the two native writers),
  the Python runtime and the PyInstaller bootloader (the two executables),
  and the .NET runtime (self-contained in the native writers).
- Set Nexus upload/modification/asset permissions consistently with LICENSE
  and LICENSING.md. Confirm final signing status from the release artifact.
- bbhost runtime validation is future work and does not block this shadPS4 release.
