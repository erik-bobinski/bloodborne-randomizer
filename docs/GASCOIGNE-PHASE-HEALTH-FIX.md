# Gascoigne phase-health recipient lifecycle

When Gascoigne is a replacement boss, human-form damage is referred to the hidden beast body's health pool. The adapter disabled that body and made it invincible before transformation. This differs from native event12414807, which keeps the beast enabled below the arena with gravity disabled until its phase warp.

Keep the parked beast enabled, vulnerable, AI disabled, gravity disabled and health bar hidden. Preserve its source-relative offset from the human instead of placing both bodies at the destination anchor. The existing transformation warp places it at the human's combat location, restores gravity and starts the beast phase. Destination death, fog and reward ownership stay intact.

This is a source-backed correction for the reported full-health transformation. Runtime causality and the corrected fight still require a fresh game test; unit and native-template coverage are not gameplay validation. No new placements or geometry changes are included.

Six updated cleanup event recipes come from the pinned development oracle used for the testing-branch fix. The release port retains the release catalog's sources and coverage and imports only bodies whose exact text hashes match the changed release adapters. The route list, body hashes and oracle artifact hash are in `research/validation/gascoigne-phase-health-release-port.json`.
