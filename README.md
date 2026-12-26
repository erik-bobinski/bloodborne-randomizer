# Bloodborne Item/Enemy Randomizer

**This is a fork of [Peliarch's Bloodborne randomizer](https://git.peliarch.ca/alaric/bb-archipelago-public) by 4laric.**
The item, enemy and boss randomizers, the logic that keeps seeds finishable, and the native
file writers are their work.

## What this fork adds

![Choosing which enemies can appear](app/docs/enemies.png)

- **Shops, character gifts and one-time enemy drops** are shuffled together with ordinary pickups.
  Hunter badges still unlock stock.
- **A different start for every origin.** Each one gets a random mix of clothes, which you see while
  creating your character. The messengers in the Hunter's Dream offer it three random trick weapons and two
  random guns it has the stats for. You can also allow any weapon. The idea comes from [HotPocketRemix's
  Dark Souls Item Randomizer](https://github.com/HotPocketRemix/DarkSoulsItemRandomizer).
- **Dark Souls style prices.** What a shop slot costs depends on how early or late it opens, not on what it
  sells, as in the same randomizer. Other price rules are a click away.
- **Wandering Nightmares always drop something**, wherever they end up: one random item each, once.
- **No early hints.** A moved boss's stage effects, such as the Living Failures' starry sky, wait for its
  fight to start.
- **Darkbeast Paarl and the Yahar'gul kidnapping** count like any other area and route.
- **Every boss arena and every ordinary enemy takes part**, including Gehrman, The One Reborn, Living
  Failures, Maneater Boars and the ghosts of Cainhurst. Bosses that bring helpers or teleport keep them
  inside the new arena.
- **Visible projectiles.** The game loads effects per area, so enemies moved elsewhere could fire
  projectiles you couldn't see. Their effects now come with them.
- **No more props as enemies.** Things that can't fight on their own, such as cutscene Queen Yharnam, are
  never placed.
- **Winter Lanterns still cause frenzy when they see you**, wherever they end up. You can turn that off, or
  remove them completely.
- **Adjustable rules** for prices, shops, enemies and bosses, which you can save and share.
- **A desktop app** in [`app/`](app), written in Rust with GPUI. It shows a picture of every enemy and boss
  you can leave out, drawn on your PC from your own game files. It also keeps a list of your seeds and
  switches between them, or back to the original game, with one click on BBPort.

It is based on standalone release 1.0.1-rc.7 (source `ef63030`), and the original history is kept.
Compare with commit `5f8b066` to see every change.

## Download

Get the ZIP from the [latest release](https://github.com/erik-bobinski/bloodborne-randomizer/releases/latest),
extract all of it, and open **Bloodborne Randomizer.exe**. Windows may warn you the first time because the
app isn't signed. If it does, choose **More info**, then **Run anyway**.

## Use it

1. Close Bloodborne and BBPort, then open the app and choose your game and mods folders.
2. Change anything you like and press **Randomize**. The new seed is switched on for you in BBPort.
   With shadPS4, turn it on in BBLauncher's Mod Manager.
3. Start a new character.

To undo it, open **Your seeds** and press **Play this** next to **Original game**. Your game files and
saves are never changed.

![The seed list, with the original game at the top](app/docs/seeds.png)

## Known limits

- Every key item, including all four umbilical cords, is placed where you can reach it before the gate
  that needs it, and a seed is only accepted if every shuffled spot can be collected. This is checked by
  a simulation, not by playing each seed.
- The Old Hunters is included by default. Turn it off if you don't have the DLC, because a seed may
  put key items there.
- One Snatcher in Cathedral Ward is kept so the kidnapping to Yahar'gul always works. You can turn
  this off.
- Loot from enemies that come back stays the same, so you can still farm vials, bullets and blood stones.
- Enemies, bosses and items inside the Chalice Dungeons are unchanged. Only the shops there are shuffled.
- Some quest items, such as the Tiny Music Box, and repeatable gifts, such as Arianna's blood, stay put.
- Boss shuffle is on by default and still experimental, so a fight may occasionally break. Every arena
  gets a new boss; Micolash's rooms are small, so only bosses that fit can appear there.
- Every ordinary enemy can move. Hunters and other characters stay where they are, and so do the
  creatures that are part of the scenery, such as the Amygdalas on the buildings.

## What you need

- Bloodborne 1.09, CUSA03173 or CUSA00900, dumped from your own copy. No game files are included here.
- BBPort, or shadPS4 with BBLauncher.
- Windows 10 or 11, 64-bit.

The shops, effects, Winter Lanterns and boss arenas have been tried in game on BBPort with CUSA03173. Other
setups are untested.

## Build it

You need Python 3.12 with PyInstaller, and Rust. The native writers come unchanged from the official
release, so download and extract [1.0.1-rc.7](https://peliarch.ca/downloads) first.

```powershell
python packaging/build_release.py <extracted official release> dist
```

This makes the same ZIP as the release page, though not byte for byte.

You can also use the command line without the app:

```powershell
BloodborneRandomizer.exe rules > rules.json
BloodborneRandomizer.exe build --runtime bbport --game-root <game folder> --seed <seed> --output <folder> --randomize-enemies --rules rules.json
```

## License

The original project is MIT licensed, copyright 2026 4laric. This fork's changes use the same
[license](LICENSE). [LICENSING.md](LICENSING.md) covers third-party parts and game material.
Bloodborne belongs to Sony Interactive Entertainment and FromSoftware, who have no part in this project.
