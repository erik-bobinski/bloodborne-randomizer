//! What each page offers. Copy lives beside the setting it explains.
use gpui::{AnyElement, Context, Div, div, prelude::*, px};

use crate::{
    Page, Randomizer, act,
    backend::{FolderCheck, SeedAction},
    model::{Rules, Settings},
    theme,
    widgets::{Handler, Range, button, card, cards, choices, row, section, step, stepper, switch},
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

fn note(text: &'static str) -> Div {
    div().text_size(px(12.)).text_color(theme::muted()).child(text)
}

impl Randomizer {
    pub fn sections(&self, page: Page, cx: &Cx) -> Vec<Div> {
        match page {
            Page::Guide => self.guide(cx),
            Page::Seeds => self.seed_list(cx),
            Page::Items => self.items(cx),
            Page::Shops => self.shops(cx),
            Page::Enemies => self.enemies(cx),
            Page::Bosses => self.bosses(cx),
            Page::Folders => self.folders(cx),
        }
    }

    fn guide(&self, cx: &Cx) -> Vec<Div> {
        let port = self.settings.runtime == "bbport";
        let go = |id: &'static str, label: &'static str, page: Page| button(id, label, true, act(cx, move |this, _, cx| this.show(page, cx)));
        vec![
            section("", vec![
                step(1, "Choose your folders", "Point the app to your game and your mods folder. You only do this once.", Some(go("go-folders", "Folders", Page::Folders))),
                step(2, "Decide what gets shuffled", "Go through Items, Shops and quests, Enemies and Bosses. Not sure? The defaults are a good first run.", Some(go("go-items", "Start with Items", Page::Items))),
                step(3, "Press Randomize", if port { "Close BBPort first. It takes about a minute, and the new seed switches on by itself." } else { "Close the game first. It takes about a minute." }, None),
                step(4, "Start a new character", if port { "Open BBPort and play. Each seed needs a fresh character." } else { "Turn the seed on in BBLauncher's Mod Manager, then play. Each seed needs a fresh character." }, None),
            ]),
            section("Good to know", vec![
                row("You can always undo it", if port { "Press Play this next to Original game. Your game files and saves are never changed." } else { "Turn the seed off in BBLauncher's Mod Manager. Your game files and saves are never changed." }, true, go("go-seeds", "Your seeds", Page::Seeds)),
                row("Play the same run as a friend", "Give them your seed, and the file you get from Save under Your settings.", true, div()),
            ]),
        ]
    }

    fn seed_list(&self, cx: &Cx) -> Vec<Div> {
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
                toggle(cx, "Random starting weapons", "On your first visit to the Hunter's Dream, the messengers offer three random trick weapons and two random guns. Each origin gets its own.", on, settings.rules.random_starting_weapons, |s| &mut s.rules.random_starting_weapons),
                toggle(cx, "Only weapons you can use", "The offers fit the stats your origin starts with. When off, any weapon can show up, even one you need to level up for.", on && settings.rules.random_starting_weapons, settings.rules.usable_starting_weapons, |s| &mut s.rules.usable_starting_weapons),
                toggle(cx, "Random starting clothes", "Each origin starts in its own mix of clothes, shown when you create your character. Every piece is picked separately, from everything you can wear in the game.", on, settings.rules.random_starting_clothes, |s| &mut s.rules.random_starting_clothes),
                toggle(cx, "Keep armor in the world", "Attire can turn up anywhere. When off, those pickups hold consumables.", on, settings.rules.return_armor, |s| &mut s.rules.return_armor),
            ]),
            note("Every seed is checked before you get it: each key item can be reached before the gate that needs it, and every ending is possible."),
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
                row("Set prices by", "Dark Souls rolls a price by how late a slot opens, whatever it sells. Item keeps each item's usual price. Slot keeps the price of what was there before. Random moves the usual price up or down.", shops,
                    choices("price", &[("souls", "Dark Souls"), ("item", "Item"), ("slot", "Slot"), ("random", "Random")], &rules.price_mode, shops,
                        |mode| set(cx, move |s| s.rules.price_mode = mode.into()))),
                amount(cx, "Price level", "Applies to every shuffled shop slot.", shops, rules.price_percent, Range { min: 25, max: 500, step: 25, unit: "%" }, |r| &mut r.price_percent),
            ]),
            section("Quests and drops", vec![
                toggle(cx, "Shuffle gifts and one-time drops", "Changes what characters give you, and what hunters, Wandering Nightmares and other one-time enemies drop. Items a quest needs stay put.", on, rules.shuffle_quest_gifts, |s| &mut s.rules.shuffle_quest_gifts),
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
                toggle(cx, "Keep the Cathedral Ward Snatcher", "Being killed by it takes you to Yahar'gul early. When off, it can be replaced like any other enemy, and no seed will rely on that route.", on, rules.keep_snatcher, |s| &mut s.rules.keep_snatcher),
            ]),
            section("Winter Lanterns", vec![
                toggle(cx, "Frenzy near Winter Lanterns", "They fill your frenzy meter just by seeing you, like in the original game. Their attacks cause frenzy either way.", on && !rules.no_winter_lanterns, rules.winter_lantern_frenzy, |s| &mut s.rules.winter_lantern_frenzy),
                toggle(cx, "No Winter Lanterns", "Replaces every one of them with another enemy.", on, rules.no_winter_lanterns, |s| &mut s.rules.no_winter_lanterns),
            ]),
            section("Size", vec![
                amount(cx, "Sizes larger allowed", "Higher numbers put big enemies in tight spaces, where they can get stuck.", on, rules.max_size_up, step(0, 5), |r| &mut r.max_size_up),
                amount(cx, "Sizes smaller allowed", "How much smaller a replacement can be.", on, rules.max_size_down, step(0, 5), |r| &mut r.max_size_down),
            ]),
        ];
        let Some(catalog) = &self.catalog else { return sections };
        let query = self.enemy_search.read(cx).text().trim().to_lowercase();
        let found: Vec<_> = catalog.enemies.iter().enumerate()
            .filter(|(_, enemy)| enemy.name.to_lowercase().contains(&query))
            .collect();
        let count = catalog.enemies.iter().filter(|enemy| !rules.has_enemy(&enemy.id)).count();
        let detail = match count {
            0 => format!("All {} can appear. Select any you never want to meet.", catalog.enemies.len()),
            1 => "1 is left out.".to_owned(),
            _ => format!("{count} are left out."),
        };
        let list = if found.is_empty() {
            div().px(px(14.)).py(px(12.)).text_color(theme::muted()).child("No enemy has that name.").into_any_element()
        } else {
            cards(found.into_iter().map(|(index, enemy)| {
                let id = enemy.id.clone();
                card(("enemy", index), &enemy.name, self.picture(&enemy.picture), rules.has_enemy(&id), on,
                    set(cx, move |s| s.rules.flip_enemy(&id)))
            }))
        };
        sections.push(section("Choose enemies", vec![
            row("Which enemies can appear", detail, on, div().flex().items_center().gap(px(8.))
                .child(div().w(px(170.)).px(px(9.)).py(px(4.)).rounded(px(6.)).border_1().border_color(theme::border_strong()).bg(theme::canvas()).text_size(px(12.)).child(self.enemy_search.clone()))
                .child(button("all-enemies", "Bring all back", on && count > 0, set(cx, |s| {
                    s.rules.excluded_models.clear();
                    s.rules.no_winter_lanterns = false;
                })))),
            list,
        ]));
        sections.push(note("Every ordinary enemy can move. Hunters and other characters stay where they are, and so do the creatures that are part of the scenery, such as the Amygdalas on the buildings."));
        sections
    }

    fn bosses(&self, cx: &Cx) -> Vec<Div> {
        let settings = &self.settings;
        let on = settings.randomize_bosses;
        let shuffle = toggle(cx, "Randomize bosses", "Bosses trade arenas, in the main game and The Old Hunters. This is still experimental, so a fight may occasionally break.", true, on, |s| &mut s.randomize_bosses);
        let Some(catalog) = &self.catalog else { return vec![section("", vec![shuffle])] };
        let usual = catalog.usual_bosses();
        let picked = catalog.bosses.iter().filter(|boss| settings.has_boss(&boss.id, usual)).count();
        let preset = |id: &'static str, label: &'static str, bosses: &[String]| {
            let (bosses, usual) = (bosses.to_vec(), usual.to_vec());
            button(id, label, on, set(cx, move |s| s.pick_bosses(bosses.iter().cloned().collect(), &usual)))
        };
        let named = |key: &str| catalog.boss_presets.get(key).cloned().unwrap_or_default();
        let mut sections = vec![section("", vec![
            shuffle,
            row("Which bosses can appear", format!("{picked} of {} picked. With only a few, the same boss shows up in several places.", catalog.bosses.len()), on,
                div().flex().gap(px(6.))
                    .child(preset("usual", "Usual", usual))
                    .child(preset("best", "Best fights", &named("good")))
                    .child(preset("all", "All", &named("all")))
                    .child(preset("none", "None", &[]))),
        ])];
        for (group, title) in [("main", "Main game"), ("dlc", "The Old Hunters"), ("chalice", "Chalice Dungeons")] {
            sections.push(section(title, vec![cards(
                catalog.bosses.iter().enumerate().filter(|(_, boss)| boss.group == group).map(|(index, boss)| {
                    let (id, usual) = (boss.id.clone(), usual.to_vec());
                    card(("boss", index), &boss.name, self.picture(&boss.picture), settings.has_boss(&id, &usual), on,
                        set(cx, move |s| s.flip_boss(&id, &usual)))
                }),
            )]));
        }
        sections.push(note("Every arena gets a new boss. Micolash's rooms are small, so only bosses that fit can appear there."));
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
            note(if port { "Your game files are never changed. Close BBPort before you randomize or switch seeds." }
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
