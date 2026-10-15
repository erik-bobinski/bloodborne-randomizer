# Spec: in-game tracker

Status: design for review, 2026-10-12. Rollout steps 1 to 7 (section 11) are implemented, with
the exceptions noted there; nothing is live-tested yet.
Revised the same day after reading `from-software-archipelago-clients` (`main` at `a3a97e3`):
most of the rendering surface already exists in the Bloodborne client, so phase 1 builds on it
instead of adding a launcher-side overlay.

Elden Ring Archipelago ships an in-game tracker on F6: checks grouped by region with done/total
counts, locked regions dimmed and labeled with the item that opens them. This spec brings the
same surface to Bloodborne, for both Archipelago seeds and standalone seeds. Standalone is the
case that matters most, because a solo player with no host and no rescue console has nobody to
ask whether they are locked out.

## Decisions recorded

| question | decision (Alaric, 2026-10-12) |
| --- | --- |
| Controller toggle | Deferred. Keyboard only until the Vulkan layer (phase 2) exists. |
| Grouping | Logic regions only. No landmark sub-grouping. |
| Standalone | In scope. The tracker must work with no AP server, from a standalone plan. |
| Docked side and width | Configurable from the first release (section 4). |
| Stranded standalone seeds | An optional **Hint** button, offered only when stuck (section 6.1). |

## 1. What the player gets

The tracker is a **Tracker** view in the native client's existing egui window. With
**Dock to game** on, that window snaps over the right edge of the shadPS4 render window and
becomes click-through. **F6** cycles **Hidden → Regions → In logic**, and works only while
shadPS4 is the foreground window.

```
┌───────────────────────────────────────────────┐
│ Goal: Moon Presence   Gehrman ✗   Cords 2/3   │
│ 143 / 501 checked · 22 in logic               │
├───────────────────────────────────────────────┤
│ Central Yharnam              41/41            │
│ Cathedral Ward               28/33    ◆ 5     │
│ Old Yharnam                  12/19    ◆ 7     │
│ Hemwick Charnel Lane          0/24    needs Hemwick Access │
│ Byrgenwerth                   0/7     needs Defeat Shadows of Yharnam │
│ Moonside Lake                 0/3     needs Lunarium Key   │
│ …                                             │
├───────────────────────────────────────────────┤
│ ▸ Received Lunarium Key from Alice            │
└───────────────────────────────────────────────┘
```

- **Regions**: one row per active logic region, in `data.REGIONS` order (roughly game order).
  `◆ N` counts unchecked locations that are in logic now. An unreachable region is dimmed and
  shows the smallest missing requirement (section 5.3). Completed regions collapse to one dim row.
- **In logic**: every unchecked, in-logic location by name, grouped by region. Hinted locations
  show the hinted item and recipient. **F7** and **F8** page the list.
- **Received feed**: the client's existing toast lane (`standalone-egui` `toast_events`,
  three visible, four-second lifetime). In docked mode it also covers the gap in
  `KNOWN-LIMITATIONS.md`, "Received items show no in-game popup yet", without touching the
  native popup work in `NATIVE-ITEM-POPUPS.md`.
- **Header**: goal progress from the seed's `goal`, plus overall and in-logic counts.
- **Stuck line**: if the in-logic count is zero, the goal is unmet, and the client is healthy,
  the header says so plainly. The generator guarantees a reachable path, so this state means
  a missed questline, a check that never fired, or a client fault. AP seeds point at `rescue`
  and the server's own `!hint`. Standalone seeds offer the **Hint** button (6.1) and the
  bug-report page.

### Spoiler policy

The tracker shows *where* checks are, never *what* they hold. An item name appears beside a
location only when the AP server has a hint for it, or when the player pressed the standalone
**Hint** button (6.1). The client already scouts its own
placements for toast text (`toasts.rs`, `PlacementScouts`). The tracker must not read that, or
`slot_data.toast_placeholders`, or a standalone plan's `placements`, for display. Standalone
logic needs the placements internally (section 6), and a test pins that they never reach a
rendered string (section 9).

## 2. Constraints this design inherits

- **Observation before mutation** (`CONTRIBUTING-LIVE-PROBES.md`): no new RVA and no call into
  an unmapped routine.
- **No modal UI** (`TOASTS.md`, `NATIVE-ITEM-POPUPS.md`).
- **No external writes to guest data pages** (issue #144).
- **The apworld and the client are a hash-matched pair**, and slot data is the contract between
  them (`config.rs` `apply_slot_data`).

The tracker writes nothing to the guest. On AP seeds it only reads state the client already
holds. On standalone seeds it adds read-only event-flag polling, through the `LiveEventFlags`
reader that automatic checks already use.

## 3. What already exists

Found in the clients repo, `crates/`:

| piece | where | state |
| --- | --- | --- |
| Transparent, always-on-top window with a click-through mode | `standalone-egui/src/app.rs` (`with_transparent`, `MousePassthrough`, `WindowLevel::AlwaysOnTop`) | shipping |
| Compact "overlay shape", toggled by double-clicking the title | same, `COMPACT_SIZE` | shipping |
| Global hotkey on its own message thread | `standalone-egui/src/hotkey.rs` (Ctrl+Shift+F10 escape hatch) | shipping; F6/F7/F8 reuse the pattern |
| Unchecked locations grouped by region | `client-ui` `group_unchecked_locations`; `app.rs` "Unchecked locations" | shipping, but every row lands in `Other` (below) |
| Per-location `region` in slot data | `config.rs` `SlotLocationBinding.region` | client reads it; **the world never sends it** |
| Tracker aggregation and a deduplicated `HintSet` with `found` handling | `er-logic/src/tracker.rs` | ER-only; reusable |
| Read-only event-flag reader | `bb-archipelago/src/event_flags.rs` `LiveEventFlags`; `bin/bb-flag-probe.rs` | shipping |
| Toasts for received items | `standalone-egui/src/view.rs` `toast_events` | shipping |

The client window even prints "Known reachability is not supplied by this seed." That sentence is
the gap this spec closes.

In this repo, the active-graph filtering used to exist **three times**: `BloodborneWorld.create_regions`
and `_active_locations` in `worlds/bloodborne/__init__.py`, and the standalone planner's
`_world` and `_closure` in `tools/bb_standalone/generate.py`. The standalone copy carried
a rule the world copy did not: Amelia's altar grants `forbidden_woods_password` natively.
Rollout step 2 folded them into `worlds/bloodborne/logic_graph.py` (5.1).

## 4. Rendering

| | approach | exclusive fullscreen | OBS game capture | verdict |
| --- | --- | --- | --- | --- |
| A | Native game UI (tally goods, FMG text) | yes | yes | rejected: live counts need inventory writes and pollute the save |
| B | DLL injected into `shadPS4.exe` | yes | yes | rejected: code injection into an emulator that changes every release |
| C | Launcher-side tkinter overlay | no | no | superseded by C′ |
| C′ | **Client egui window, docked** | no | no | **phase 1** |
| D | **Vulkan layer** for the shadPS4 child the launcher spawns | yes | yes | **phase 2** |

**C′, docked mode.** This adds one option to `WindowOptions`. When on, a follower finds
shadPS4's top-level window, using the PID the client already resolves in `open_shad`, and
re-reads its client rectangle every 250 ms. It then sends egui `OuterPosition` and `InnerSize`
viewport commands to cover a strip of the game image, forces click-through on, and hides the viewport
whenever shadPS4 is minimized or not foreground. Leaving docked mode restores the saved
geometry. The Ctrl+Shift+F10 escape hatch keeps its meaning. Undocked, the same Tracker view
is an ordinary tab in the client window, which suits a second monitor.

The strip is configurable in the settings popover and persisted with the other
`WindowOptions`:

| setting | values | default |
| --- | --- | --- |
| `dock_side` | `left`, `right` | `right` |
| `dock_width_pct` | 15–50, as a share of the game's client width | 30 |
| `dock_vertical` | `full`, `top`, `bottom` (`top`/`bottom` use the upper or lower 60%) | `full` |

Bloodborne's HUD sits top-left (health, stamina, vials) and bottom-right (equipment), so
`right` + `top` or `left` + `bottom` keeps either one clear. Widths are relative so a resize or
a borderless toggle keeps the same layout. Options restored from an older state file default
missing fields, the way `WindowOptions::normalized` already treats geometry.

**D, Vulkan layer.** The launcher sets `VK_ADD_LAYER_PATH` and `VK_INSTANCE_LAYERS` on the
shadPS4 child process only. The layer hooks `vkCreateSwapchainKHR` and `vkQueuePresentKHR` and
draws a Dear ImGui pass from a view file the client writes (section 7.3). Nothing in shadPS4 is
patched. This is also where controller toggling lands, because a layer can draw its own
on-screen prompt.

*As built (clients `crates/bb-tracker-layer`, `crates/bb-overlay-view`):*
- **No ImGui.** The layer draws with `vkCmdClearAttachments` only: text from the public-domain 8x8
  font, one rectangle per run of lit pixels, with a dark shadow underneath. No pipeline, shader,
  descriptor or texture is created inside the emulator's renderer. The cost is no translucent
  panel.
- **Swapchain and present.** The layer adds colour-attachment use to swapchain images where the
  surface allows it. On present it submits one command buffer on the presenting queue, waiting
  on the application's semaphores and presenting on its own. Any failure leaves the frame as the
  application made it.
- **The view.** It is laid out by the tracker window (`--overlay-view`) and written at least once
  a second. A view older than 5 s is not drawn, so a closed client leaves no frozen overlay.
- **Controller toggle.** Holding Back + R3 for half a second hides or shows the overlay. It reads
  XInput on its own thread, never inside present, and has no on-screen prompt yet. Non-XInput
  pads cannot toggle it; F6 still can.
- **Launcher.** The Play option *In-game tracker overlay* adds the three variables to shadPS4's
  entry in the process plan, and only there. A plan may set no other variables. `VK_INSTANCE_LAYERS`
  and `VK_ADD_LAYER_PATH` join any list the player already has.
- **Where it works.** The overlay takes effect only where the launcher itself starts shadPS4. In
  BBLauncher mode the fork starts the game.
- **Tested so far.** A test app on NVIDIA at 1280x720 B8G8R8A8: the layer's dumped frame shows the
  view drawn in the right strip, and all frames present. It has not yet run inside shadPS4.

## 5. Logic

### 5.1 One graph builder

Add `worlds/bloodborne/logic_graph.py`, with no Archipelago import:

```python
@dataclass(frozen=True)
class GraphProfile:
    include_dlc: bool
    alternate_gaol: bool
    hemwick_gate: bool
    one_time_enemy_checks: bool
    native_password: bool   # standalone: Amelia grants forbidden_woods_password

def active_graph(profile: GraphProfile) -> ActiveGraph:
    """Regions, entrances (Hemwick-gated rule substituted), locations with
    rules and locked events, and implied grants."""
```

`create_regions` builds AP `Region` objects from it. `tools/bb_standalone/generate.py` replaces
`_world` and `_closure` with it. The tracker table (5.2) is serialized from it. One builder means
generation, standalone placement and the tracker cannot disagree about an edge.

### 5.2 `tracker_logic` table

The table is emitted into slot data and into the standalone plan, in the same shape:

```json
{
  "format": "bb-tracker-logic-v1",
  "regions": ["Menu", "Hunter's Dream", "Central Yharnam", "…"],
  "entrances": [
    {"from": "Central Yharnam", "to": "Cathedral Ward",
     "any_of": [["oedon_tomb_key", "event_gascoigne_defeated"]]}
  ],
  "locations": {
    "<ap location id>": {"key": "boss_rom", "region": "Moonside Lake", "any_of": [[]],
                          "event": "event_rom_defeated", "questline": false}
  },
  "items": {"<ap item id>": "lunarium_key"},
  "starting": ["…STARTING_TOOL_KEYS…"],
  "implied": [{"when": "event_amelia_defeated", "grants": "forbidden_woods_password"}],
  "labels": {"lunarium_key": "Lunarium Key", "event_rom_defeated": "Defeat Rom"}
}
```

`event` is `null` for a location with no locked event. `any_of` clauses are sorted, so the table
is byte-stable. `items` lists only the items the logic mentions, because any other received item
changes nothing. The standalone plan's copy adds `event_flag` to every row (6). The serializer is
`tracker_logic()` in `worlds/bloodborne/logic_graph.py`.

A default seed's table is about 500 rows, 20 entrances and 74 KB of JSON; everything on is about
110 KB. The client falls back to today's behaviour when the key is absent, the same migration
rule `apply_slot_data` already uses for `runtime_locations`.

As a separate one-line fix: add `"region"` to every `runtime_locations` row in
`build_runtime_slot_data`. That alone turns today's all-`Other` unchecked list into region
groups, and it needs no client release.

### 5.3 Evaluation (Rust, `bb-archipelago/src/tracker.rs`)

1. **Inventory**: the `starting` keys, every received AP item mapped through `items`, and the
   `event` of every checked location. A boss check is sent from the boss's own defeat flag, so
   a checked `boss_rom` means `event_rom_defeated` holds. Then apply `implied` grants to a
   fixed point.
2. **Reach**: breadth-first search from `Menu` over entrances whose `any_of` has a clause that
   is a subset of the inventory.
3. **In logic**: a location is in logic when its region is reached and its own `any_of` allows.
   Questline locations count toward totals but are marked `quest` instead of `◆`.
4. **Needs label**: for an unreached region, consider its entrances from reached regions. Take
   the clause missing the fewest keys, print those keys through `labels`, and break ties by
   entrance order so the label is stable from frame to frame. A region with no entrance from a
   reached region shows "needs <parent region>", where the parent is the source of the first
   entrance into it in table order. `evaluate_tracker_logic` in `logic_graph.py` is the Python
   reference for these four steps.

The aggregation reuses the ER `TrackerModel` shape. Its `coarse_of` and `open_coarse_regions`
inputs become the per-location in-logic bit computed here. `HintSet`, with its `found` handling
from client#221, moves from `er-logic` to `shared` so both games use one implementation.

### 5.4 Fail-closed behaviour

| condition | shown |
| --- | --- |
| client snapshot `stale` (existing flag) | the existing stale banner; tracker counts dimmed and frozen |
| `tracker_logic` absent (older seed) | counts and region groups only; no `◆`, no needs labels |
| `tracker_logic` names an unknown region or item | refuse logic for the session, log it, show counts only |
| location id not in the table | counted under `Other`, never dropped |
| standalone: save identity not yet bound | "Waiting for a loaded character" and no counts |

A wrong "in logic" is worse than none, because players route by it.

## 6. Standalone seeds

Standalone seeds have no AP server and no client today. The items are baked into
`gameparam`. The tracker therefore needs its own small process.

**`bb-ap-client --tracker-only --plan <plan.json>`** is a mode of the existing binary, not a new
one, so it reuses the window, the docking, the flag reader and save binding:

- no AP connection, no grant payload, no install, no writes of any kind;
- polls `LiveEventFlags` for each plan location's event flag, with the same three-read debounce
  as automatic checks;
- checked set: debounced true flags. Inventory: the plan's item at each checked location, plus
  `starting` and `implied`. This is the only place placements are read, and only as logic input;
- binds to the first verified save identity (`native/save_identity.rs`), like the AP client, so
  a second character never shows the first one's progress;
- writes nothing back to the plan. Progress is recomputed from flags, so it survives a
  restart for free.

The standalone package ships `tools/bb-tracker.exe` and `BloodborneRandomizer.exe` gains a
`track` subcommand that starts it with the right paths. BBLauncher still launches the game itself.

*As built:* the standalone package deliberately refuses `bb-ap-client` as network runtime
(`build_standalone.ps1`), so the tracker is its own binary in the clients repo, `bb-tracker`,
running the same worker as `bb-ap-client --tracker-only` with no code path to a server. The
standalone release workflow builds it from `packaging/client-ref.txt` and passes it in with
`-TrackerPath`. The standalone table also carries each location's display name, since there
is no server datapackage; AP slot data does not.

### 6.1 The Hint button

A solo player has no host, no `!hint` and no rescue console. When a standalone seed is stuck
(header stuck line from section 1), the tracker offers a **Hint** button. It never appears
otherwise, and it is off entirely when the player unticks **Offer hints when stuck** (default
on). Pressing it is the only way anything is revealed.

One press reveals one location, chosen deterministically:

1. Candidates are unchecked locations whose planned item is progression and, added to the
   current inventory, reaches at least one new region or in-logic location. An item that
   changes nothing does not unblock the player and is never offered.
2. Prefer candidates that are **in logic but marked `quest`**. These are the questline rewards
   the stuck line is most likely about.
3. Then candidates that are in logic and not quest. A check here usually means a pickup whose
   flag never fired; the hint names it so the player can go back or report it.
4. Ties break by the region order of `data.REGIONS`, then by AP location id.

The revealed row reads like an AP hint: `Hunter Chief Emblem — Cathedral Ward: <location name>`,
marked `hint` in both views. Each later press reveals the next candidate. When no candidate
remains, the button says so and links the bug report. In that case the seed is stuck for a
reason the plan cannot explain.

Revealed hints persist in a hints file. It lists location ids and
`revealed_unix_ms`, written atomically, so a restart keeps them and a re-press cannot reveal a
different answer. The header shows the count (`Hints used: 2`) so a shared solo run is honest
about it. AP seeds do not get the button: hints there belong to the server's hint economy.

*As built:* the file is `%LOCALAPPDATA%\BloodborneRandomizer	racker\<plan sha256 prefix>.hints.json`,
not beside the plan: plans live inside verified builds and exported BBLauncher packages, which
must not gain files after verification. "Stuck" means nothing outside questlines is in logic,
so rule 3 rarely has candidates; it is kept for the order.

**Owed before this ships**: confirm the standalone writer keeps each lot's acquisition flag, so
the flag that `runtime_bindings` names for a location still fires when its rewritten lot is
picked up. The writer's "retirement target set" wording in `STANDALONE-RANDOMIZER.md` suggests
some vanilla targets are retired, so this needs a check against `award_targets.json`, plus one
live pickup. If any location's flag changes, the plan must carry the flag the tracker should read.

*Static half done, 2026-10-12:* `StandaloneItems.cs` edits only `lotItemCategory`, `lotItemId`
and `lotItemNum` of each target slot and never `getItemFlagId`, so acquisition flags survive the
write. Of the 655 placeable locations, 632 read the delivery lot's own acquisition flag. The
other 23 read EMEVD flags the item writer does not touch: 21 boss defeats, one one-time enemy,
and the Eye of a Blood-drunk Hunter gift. One live pickup is still owed.

## 7. Contracts

### 7.1 Slot data

- `runtime_locations[id].region`: new and optional (5.2).
- `tracker_logic`: new and optional, `bb-tracker-logic-v1` (5.2).

### 7.2 Standalone plan

`bb-standalone-item-plan-v1` gains a `tracker_logic` block with `native_password` set. Event
flags come from `runtime_bindings` per location. The format stays v1: `verify_plan` and the C#
writer (`StandaloneItems.cs`, default `System.Text.Json` options) ignore unknown keys, and
`verification.plan_sha256` covers only the placement rows. Plans are otherwise byte-identical
to those generated before the key was added.

### 7.3 Phase 2 view file

`tracker-view.json` in the session directory holds laid-out rows, the header, the feed and
`updated_unix_ms`. The client writes it atomically like `client-health.json` (`health.rs`
`write_atomic`). The Vulkan layer only draws it.

## 8. Code layout

| repo | path | what |
| --- | --- | --- |
| bb-archipelago | `worlds/bloodborne/logic_graph.py` | `GraphProfile`, `active_graph`, `tracker_logic` serializer |
| bb-archipelago | `worlds/bloodborne/__init__.py` | `create_regions` and slot data use 5.1; `region` in `runtime_locations` |
| bb-archipelago | `tools/bb_standalone/generate.py` | placement uses 5.1; plan carries `tracker_logic` |
| bb-archipelago | `tests/fixtures/tracker-logic-cases.json` | shared parity fixture (section 9) |
| clients | `crates/shared` | `HintSet` and `TrackerModel` moved from `er-logic` |
| clients | `crates/bb-archipelago/src/tracker.rs` | table parsing, inventory, BFS, needs labels |
| clients | `crates/bb-archipelago/src/main.rs` | `HintSet` fed from `Print::Hint`; tracker model into the snapshot; `--tracker-only` |
| clients | `crates/client-ui` | `ClientSnapshot.tracker: Option<TrackerView>` |
| clients | `crates/standalone-egui` | Tracker view, docked mode, F6/F7/F8 hotkeys |
| clients | `tools/bb_tracker_layer/` | phase 2 |

The launcher gains one Play checkbox, **Dock tracker to game**, passed to the client as a
flag. The launcher holds no tracker logic.

## 9. Tests

- **Graph parity** (AP tier): for all sixteen `GraphProfile` combinations without
  `native_password`, `active_graph` equals what `create_regions` built before the refactor.
- **Standalone placement unchanged**: existing standalone seeds produce byte-identical plans
  apart from the new `tracker_logic` key.
- **Cross-language logic parity**: `tools/build_tracker_logic_cases.py` writes
  `tests/fixtures/tracker-logic-cases.json`: two tables (`ap-all`, every AP graph option on, and
  `standalone-dlc`) and cases of `held` item keys and `checked` location ids, with the expected
  reached regions, in-logic and quest locations, and needs entries. The expectations come from
  `evaluate_tracker_logic`, the Python reference for 5.3. Cases replay each sphere of a fixed
  standalone DLC plan, which needs no Archipelago, instead of the `examples/*.yaml` playthroughs.
  They also cover the Oedon tomb gate, the Moon Presence `Rule.any`, the Hemwick gate on and off,
  the DLC Amygdala grasp, and the standalone password. `tests/test_tracker_logic.py` fails on a
  stale fixture. A Rust test consumes the same file. A check like `check_contract_drift.py`
  keeps the copies equal.
- **Spoiler guard**: build a tracker view from a snapshot whose scouts and plan contain item
  names, and assert that none reaches a rendered string unless a hint names that location.
- **Hint button**: hidden when not stuck and when the option is off; a press reveals exactly one
  location; the order prefers quest, then non-quest, then region order; a candidate that unlocks
  nothing is never offered; `hints.json` round-trips across a restart; and an exhausted
  candidate list shows the bug-report state.
- **Dock geometry**: every `dock_side` × `dock_vertical` × width bound maps to the expected rect
  for a few window sizes, and an older state file without the fields restores the defaults.
- **Fail-closed rows** (5.4), one fixture each.
- **Docked follower**: a pure function from window rects and focus to a viewport command list,
  tested like the existing `next_main_window_visible` helpers in `shared/src/overlay.rs`.

## 10. Live checks owed

1. **Docked alignment**: windowed and borderless, through a resize, a move and a borderless
   toggle. Pass: no visible offset after each change.
2. **Focus**: game input is never lost while docked, alt-tab hides the overlay, and F6 does
   nothing while another window is foreground.
3. **Frame pacing**: shadPS4 FPS readout over 60 s in Central Yharnam, docked versus hidden.
   Pass: within noise. Record whether DWM leaves independent flip.
4. **Exclusive fullscreen**: expected to fail for C′. Record the result, and make the client say
   so instead of failing silently.
5. **Standalone flags**: one pickup on a standalone seed, and its tracker row checks. This is the
   acquisition-flag question from section 6.

## 11. Rollout

1. `region` in `runtime_locations`. The existing client UI improves immediately. *(done)*
2. `logic_graph.py` extraction, with parity tests. No behaviour change. *(done:
   `tests/test_logic_graph.py`; all sixteen AP profiles and the standalone plans were
   fingerprinted identical before and after)*
3. `tracker_logic` in slot data and the standalone plan, plus the shared fixture. *(done)*
4. Clients: shared `HintSet`, `tracker.rs`, the Tracker view (undocked). *(done except the
   `HintSet` move)*
5. Docked mode and F6/F7/F8; the launcher checkbox. *(code done: clients
   `agent/bb-tracker-logic`, and the Play checkbox here, which adds `--dock-tracker` to the
   generated process plan. A client older than the flag reads it as its password, so
   `packaging/client-ref.txt` must name a client with the flag before a release ships the
   checkbox. Live checks 1-4 in section 10 are still owed.)*
6. *(code done; live check 5's pickup still owed)* `--tracker-only` and
   `BloodborneRandomizer.exe track`, gated on live check 5; the Hint
   button ships with it.
7. Phase 2 Vulkan layer and controller toggling. *(code done; not yet run inside shadPS4; see
   section 4, D)*

## 12. Open questions

None outstanding. Docked placement and stranded standalone seeds were decided on 2026-10-12;
see the decisions table.
