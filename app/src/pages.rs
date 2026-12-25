//! What each page offers. Copy lives beside the setting it explains.
use gpui::{AnyElement, Context, Div, div, prelude::*, px};

use crate::{
    Page, Randomizer, act,
    backend::{FolderCheck, SeedAction},
    model::{Rules, Settings},
    theme,
    widgets::{Handler, Range, button, chip, choices, row, section, stepper, switch},
};

type Cx<'a> = Context<'a, Randomizer>;

fn set(cx: &Cx, edit: impl Fn(&mut Settings) + 'static) -> Handler {
    act(cx, move |this, _, cx| this.change(cx, |settings| edit(settings)))
}

fn toggle(cx: &Cx, title: &'static str, detail: &'static str, enabled: bool, on: bool, field: fn(&mut Settings) -> &mut bool) -> AnyElement {
    row(title, detail, enabled, switch(title, title, on, enabled, set(cx, move |settings| {
        let value = field(settings);
        *value = !*value;
    })))
}

fn amount(cx: &Cx, title: &'static str, detail: &'static str, enabled: bool, value: i64, range: Range, field: fn(&mut Rules) -> &mut i64) -> AnyElement {
    row(title, detail, enabled, stepper(title, value, range, enabled, |next| {
        set(cx, move |settings| *field(&mut settings.rules) = next)
    }))
}

impl Randomizer {
    pub fn sections(&self, page: Page, cx: &Cx) -> Vec<Div> {
        match page {
            Page::Seeds => self.seed_list(cx),
            Page::Items => self.items(cx),
            Page::Shops => self.shops(cx),
            Page::Enemies => self.enemies(cx),
            Page::Bosses => self.bosses(cx),
            Page::Folders => self.folders(cx),
        }
    }

    fn seed_list(&self, cx: &Cx) -> Vec<Div> {
        let note = |text: &'static str| div().text_size(px(12.)).text_color(theme::muted()).child(text);
        if self.settings.runtime != "bbport" {
            return vec![note("shadPS4 seeds are switched on and off in BBLauncher's Mod Manager. To play the original game, turn your seed off there.")];
        }
        let Some(library) = &self.library else {
            return vec![note("Choose your folders on the Folders page. The seeds you make will be listed here.")];
        };
        let ready = !self.library_busy && !self.is_running();
        let choose = |id: usize, active: bool, action: SeedAction| {
            if active {
                div().px(px(10.)).py(px(4.)).text_size(px(12.)).text_color(theme::success()).child("Playing this").into_any_element()
            } else {
                button(("use", id), "Play this", ready, act(cx, move |this, _, cx| this.seeds(action.clone(), cx))).into_any_element()
            }
        };
        let original = !library.seeds.iter().any(|seed| seed.active);
        let mut rows = vec![row("Original game", "No randomizer. Your other mods stay as they are.", true, choose(0, original, SeedAction::UseOriginal))];
        rows.extend(library.seeds.iter().enumerate().map(|(index, seed)| {
            let name = seed.name.clone();
            let asked = self.deleting.as_ref() == Some(&seed.name);
            let detail = if seed.active && seed.off_in_bbport {
                "Switched off in BBPort. Turn it on under Mods & patches.".to_owned()
            } else {
                format!("Made {}", ago(seed.made))
            };
            let delete = button(("delete", index), if asked { "Delete for good" } else { "Delete" }, ready, act(cx, move |this, _, cx| {
                if asked {
                    this.seeds(SeedAction::Remove(name.clone()), cx);
                } else {
                    this.deleting = Some(name.clone());
                    cx.notify();
                }
            })).when(asked, |button| button.text_color(theme::danger()));
            row(seed.seed.clone(), detail, true, div().flex().items_center().gap(px(8.))
                .child(delete)
                .child(choose(index + 1, seed.active, SeedAction::Use(seed.name.clone()))))
        }));
        let mut sections = vec![section("", rows)];
        if !library.conflicts.is_empty() {
            sections.push(div().text_size(px(12.)).text_color(theme::danger()).child(format!(
                "{} changes the same files as your seed, so one of them won't work properly. Turn it off in BBPort under Mods & patches.",
                library.conflicts.join(" and "))));
        }
        sections.push(note(if library.seeds.is_empty() {
            "Pick what to shuffle on the other pages, or keep the defaults, then press Randomize."
        } else {
            "Start a new character for each seed. Your saves are never changed, so before you play an older character, switch back to the seed it was made with."
        }));
        sections
    }

    fn items(&self, cx: &Cx) -> Vec<Div> {
        let settings = &self.settings;
        let on = settings.randomize_items;
        vec![
            section("", vec![
                toggle(cx, "Randomize items", "Shuffles pickups, rewards, keys and hunter badges.", true, on, |s| &mut s.randomize_items),
                toggle(cx, "Include The Old Hunters", "Items and gifts in the DLC areas join in, and you may need to go there. Turn this off if you don't have the DLC.", on, settings.include_dlc, |s| &mut s.include_dlc),
                toggle(cx, "Keep armor in the world", "Attire can turn up anywhere. When off, those pickups hold consumables.", on, settings.rules.return_armor, |s| &mut s.rules.return_armor),
            ]),
            div().text_size(px(12.)).text_color(theme::muted()).child(
                "Every seed is checked before you get it: each key item can be reached before the gate that needs it, and every ending is possible."),
        ]
    }

    fn shops(&self, cx: &Cx) -> Vec<Div> {
        let rules = &self.settings.rules;
        let on = self.settings.randomize_items;
        let shops = on && (rules.shuffle_echo_shop || rules.shuffle_insight_shop || rules.shuffle_chalice_shops);
        let any = shops || on && rules.shuffle_quest_gifts;
        vec![
            section("Shops", vec![
                toggle(cx, "Shuffle the Blood Echo shop", "Hunter badges still unlock stock, but what they unlock changes.", on, rules.shuffle_echo_shop, |s| &mut s.rules.shuffle_echo_shop),
                toggle(cx, "Shuffle the Insight shop", "Chalice materials stay where they are.", on, rules.shuffle_insight_shop, |s| &mut s.rules.shuffle_insight_shop),
                toggle(cx, "Shuffle the Chalice Dungeon shops", "The messengers and Patches there sell random stock. Nothing is taken out of the main game to fill it.", on, rules.shuffle_chalice_shops, |s| &mut s.rules.shuffle_chalice_shops),
                toggle(cx, "Always sell vials and bullets", "Blood Vials and Quicksilver Bullets are never shuffled away.", shops, rules.keep_basic_supplies, |s| &mut s.rules.keep_basic_supplies),
                amount(cx, "Weapons in shops", "Chance that a slot with unlimited stock sells a weapon.", shops, rules.shop_weapon_share, Range { min: 0, max: 100, step: 5, unit: "%" }, |r| &mut r.shop_weapon_share),
            ]),
            section("Prices", vec![
                row("Set prices by", "Item keeps each item's usual price. Slot keeps the price of whatever was there before.", shops,
                    choices("price", &[("item", "Item"), ("slot", "Slot"), ("random", "Random")], &rules.price_mode, shops,
                        |mode| set(cx, move |s| s.rules.price_mode = mode.into()))),
                amount(cx, "Price level", "Applies to every shuffled shop slot.", shops, rules.price_percent, Range { min: 25, max: 500, step: 25, unit: "%" }, |r| &mut r.price_percent),
            ]),
            section("Quests and drops", vec![
                toggle(cx, "Shuffle gifts and one-time drops", "Changes what characters give you, and what hunters and other enemies that never come back drop. Items a quest needs stay put.", on, rules.shuffle_quest_gifts, |s| &mut s.rules.shuffle_quest_gifts),
                amount(cx, "World pickups to mix in", "Higher numbers spread shop and quest items further across the world.", any, rules.extra_pickups, Range { min: 0, max: 300, step: 10, unit: "" }, |r| &mut r.extra_pickups),
            ]),
        ]
    }

    fn enemies(&self, cx: &Cx) -> Vec<Div> {
        let settings = &self.settings;
        let rules = &settings.rules;
        let on = settings.randomize_enemies;
        let step = |min, max| Range { min, max, step: 1, unit: "" };
        let mut sections = vec![
            section("", vec![
                toggle(cx, "Randomize enemies", "Swaps ordinary enemies across the whole game.", true, on, |s| &mut s.randomize_enemies),
                toggle(cx, "Match each area's difficulty", "Adjusts health and damage to suit where an enemy ends up.", on, rules.normalize_scaling, |s| &mut s.rules.normalize_scaling),
                toggle(cx, "Keep movement types", "Flying enemies replace flying enemies, and so on.", on, rules.preserve_locomotion, |s| &mut s.rules.preserve_locomotion),
                toggle(cx, "Skip enemies that can't fight", "Leaves out scenery and cutscene characters, such as Queen Yharnam.", on, rules.exclude_idle_enemies, |s| &mut s.rules.exclude_idle_enemies),
            ]),
            section("Size", vec![
                amount(cx, "Sizes larger allowed", "Higher numbers put big enemies in tight spaces, where they can get stuck.", on, rules.max_size_up, step(0, 5), |r| &mut r.max_size_up),
                amount(cx, "Sizes smaller allowed", "How much smaller a replacement can be.", on, rules.max_size_down, step(0, 5), |r| &mut r.max_size_down),
            ]),
            section("Visual effects", vec![
                row("Bring effects along", "Without these, moved enemies can fire projectiles you can't see.", on,
                    choices("effects", &[("all", "All"), ("projectiles", "Projectiles"), ("off", "Off")], &rules.effects, on,
                        |mode| set(cx, move |s| s.rules.effects = mode.into()))),
                amount(cx, "Extra effects per area", "Memory for glows and flashes. Projectiles are always included.", on && rules.effects == "all", rules.effect_budget_mb, Range { min: 0, max: 64, step: 4, unit: " MB" }, |r| &mut r.effect_budget_mb),
            ]),
        ];
        sections.push(section("Other", vec![
            toggle(cx, "Keep the Cathedral Ward Snatcher", "Being killed by it takes you to Yahar'gul early. When off, it can be replaced like any other enemy, and no seed will rely on that route.", on, rules.keep_snatcher, |s| &mut s.rules.keep_snatcher),
        ]));
        if let Some(catalog) = &self.catalog {
            let query = self.enemy_search.read(cx).text().trim().to_lowercase();
            let found: Vec<_> = catalog.enemies.iter().enumerate()
                .filter(|(_, enemy)| query.is_empty() || enemy.name.to_lowercase().contains(&query) || enemy.id == query)
                .collect();
            let count = rules.excluded_models.len();
            let detail = match count {
                0 => "Select any enemy you never want to meet.".to_owned(),
                1 => "1 enemy is left out.".to_owned(),
                _ => format!("{count} enemies are left out."),
            };
            let list = if found.is_empty() {
                div().px(px(14.)).py(px(12.)).text_color(theme::muted()).child("No enemy has that name.")
            } else {
                div().flex().flex_wrap().gap(px(6.)).p(px(14.)).children(found.into_iter().map(|(index, enemy)| {
                    let id = enemy.id.clone();
                    chip(("enemy", index), enemy.name.clone(), rules.excluded_models.contains(&enemy.id), true, on,
                        set(cx, move |s| flip(&mut s.rules.excluded_models, &id)))
                }))
            };
            sections.push(section("Left-out enemies", vec![
                row("Never use these enemies", detail, on, div().flex().items_center().gap(px(8.))
                    .child(div().w(px(180.)).px(px(9.)).py(px(4.)).rounded(px(6.)).border_1().border_color(theme::border_strong()).bg(theme::canvas()).text_size(px(12.)).child(self.enemy_search.clone()))
                    .child(button("clear-enemies", "Clear", on && count > 0, set(cx, |s| s.rules.excluded_models.clear())))),
                list.into_any_element(),
            ]));
        }
        sections
    }

    fn bosses(&self, cx: &Cx) -> Vec<Div> {
        let settings = &self.settings;
        let on = settings.randomize_bosses;
        let custom = on && settings.boss_pool == "custom";
        let mut sections = vec![section("", vec![
            toggle(cx, "Randomize bosses", "Bosses trade arenas. This is experimental, and a fight may occasionally break.", true, on, |s| &mut s.randomize_bosses),
            row("Choose from", "Main game uses each boss once. Your pick repeats bosses to fill every arena.", on,
                choices("pool", &[("reviewed", "Main game"), ("custom", "Your pick")], &settings.boss_pool, on,
                    |pool| set(cx, move |s| s.boss_pool = pool.into()))),
            toggle(cx, "No Winter Lanterns", "Needs enemies and bosses to both be randomized.", on && settings.randomize_enemies, settings.no_winter_lanterns, |s| &mut s.no_winter_lanterns),
        ])];
        if let (true, Some(catalog)) = (settings.boss_pool == "custom", &self.catalog) {
            let preset = |key: &'static str, label: &'static str| {
                let bosses = catalog.boss_presets.get(key).cloned().unwrap_or_default();
                button(key, label, custom, set(cx, move |s| s.boss_selection = bosses.iter().cloned().collect()))
            };
            let grid = |chalice: bool| {
                div().flex().flex_wrap().gap(px(6.)).p(px(14.)).children(
                    catalog.bosses.iter().enumerate().filter(move |(_, boss)| boss.chalice == chalice).map(|(index, boss)| {
                        let id = boss.id.clone();
                        chip(("boss", index), boss.name.clone(), settings.boss_selection.contains(&boss.id), false, custom,
                            set(cx, move |s| flip(&mut s.boss_selection, &id)))
                    }),
                ).into_any_element()
            };
            let detail = match settings.boss_selection.len() {
                0 => "Pick at least one.".to_owned(),
                count => format!("{count} of {} picked.", catalog.bosses.len()),
            };
            sections.push(section("Your pick", vec![
                row("Start from", detail, custom, div().flex().gap(px(6.))
                    .child(preset("main", "Main game"))
                    .child(preset("good", "Best fights"))
                    .child(preset("all", "All"))
                    .child(button("no-bosses", "None", custom, set(cx, |s| s.boss_selection.clear())))),
                grid(false),
            ]));
            sections.push(section("Chalice Dungeon bosses", vec![grid(true)]));
        }
        sections
    }

    fn folders(&self, cx: &Cx) -> Vec<Div> {
        let settings = &self.settings;
        let folder = |title: &'static str, path: &str, hint: &'static str, check: Option<&FolderCheck>, game: bool| {
            let problem = check.filter(|check| !check.ok && !path.is_empty()).map(|check| check.message.clone());
            let shown = if path.is_empty() { hint.to_owned() } else { path.to_owned() };
            div()
                .child(row(title, shown, true, button(title, if path.is_empty() { "Choose folder" } else { "Change" }, true,
                    act(cx, move |this, _, cx| this.choose_folder(game, cx)))))
                .when_some(problem, |entry, message| {
                    entry.child(div().px(px(14.)).pb(px(12.)).text_size(px(12.)).text_color(theme::danger()).child(message))
                })
                .into_any_element()
        };
        let port = settings.runtime == "bbport";
        vec![
            section("", vec![row("Launcher", "Decides how the finished mod is packaged.", true,
                choices("runtime", &[("bbport", "BBPort"), ("shadps4", "shadPS4")], &settings.runtime, true,
                    |runtime| set(cx, move |s| s.runtime = runtime.into())))]),
            section("", vec![
                folder("Game folder", &settings.game_folder, "Your Bloodborne 1.09 folder, usually named CUSA03173.", self.checks.as_ref().map(|c| &c.game), true),
                folder("Mods folder", &settings.mods_folder,
                    if port { "The mods folder inside your BBPort folder." } else { "The Mods folder inside your BBLauncher folder." },
                    self.checks.as_ref().map(|c| &c.mods), false),
            ]),
            div().text_size(px(12.)).text_color(theme::muted()).child(
                if port { "Your game files are never changed. Close BBPort before you randomize or switch seeds." }
                else { "Your game files are never changed. Turn the new seed on in BBLauncher's Mod Manager when it's ready." }),
        ]
    }
}

/// How long ago something happened, in everyday words.
fn ago(seconds: u64) -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
    let (count, unit) = match now.saturating_sub(seconds) {
        0..60 => return "just now".into(),
        past @ 60..3600 => (past / 60, "minute"),
        past @ 3600..86400 => (past / 3600, "hour"),
        past => (past / 86400, "day"),
    };
    format!("{count} {unit}{} ago", if count == 1 { "" } else { "s" })
}

fn flip(set: &mut std::collections::BTreeSet<String>, id: &str) {
    if !set.remove(id) {
        set.insert(id.to_owned());
    }
}
