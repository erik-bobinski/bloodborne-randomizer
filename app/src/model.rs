//! The player's choices, saved between runs and sent to the randomizer.
use std::{collections::BTreeSet, path::PathBuf};

use anyhow::{Context as _, Result, bail, ensure};
use serde::{Deserialize, Serialize};

const RULES_FORMAT: &str = "bb-randomizer-rules-v1";
const SETTINGS_FORMAT: &str = "bb-randomizer-settings-v1";

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Rules {
    pub shuffle_echo_shop: bool,
    pub shuffle_insight_shop: bool,
    pub shuffle_chalice_shops: bool,
    pub random_starting_weapons: bool,
    pub usable_starting_weapons: bool,
    pub random_starting_clothes: bool,
    pub shuffle_quest_gifts: bool,
    pub keep_basic_supplies: bool,
    pub return_armor: bool,
    pub extra_pickups: i64,
    pub shop_weapon_share: i64,
    pub price_mode: String,
    pub price_percent: i64,
    pub keep_snatcher: bool,
    pub winter_lantern_frenzy: bool,
    pub no_winter_lanterns: bool,
    pub excluded_models: BTreeSet<String>,
    pub max_size_up: i64,
    pub max_size_down: i64,
    pub preserve_locomotion: bool,
    pub normalize_scaling: bool,
}

impl Default for Rules {
    fn default() -> Self {
        Self {
            shuffle_echo_shop: true,
            shuffle_insight_shop: true,
            shuffle_chalice_shops: true,
            random_starting_weapons: true,
            usable_starting_weapons: true,
            random_starting_clothes: true,
            shuffle_quest_gifts: true,
            keep_basic_supplies: true,
            return_armor: true,
            extra_pickups: 90,
            shop_weapon_share: 75,
            price_mode: "souls".into(),
            price_percent: 100,
            keep_snatcher: true,
            winter_lantern_frenzy: true,
            no_winter_lanterns: false,
            excluded_models: BTreeSet::new(),
            max_size_up: 1,
            max_size_down: 3,
            preserve_locomotion: false,
            normalize_scaling: true,
        }
    }
}

const WINTER_LANTERN: &str = "c2560";

impl Rules {
    pub fn has_enemy(&self, id: &str) -> bool {
        !self.excluded_models.contains(id) && !(id == WINTER_LANTERN && self.no_winter_lanterns)
    }

    /// Leaving out Winter Lanterns has its own rule, which also covers the ones in scripted scenes.
    pub fn flip_enemy(&mut self, id: &str) {
        let left_out = !self.has_enemy(id);
        self.excluded_models.remove(id);
        if id == WINTER_LANTERN {
            self.no_winter_lanterns = !left_out;
        } else if !left_out {
            self.excluded_models.insert(id.to_owned());
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// Which set of defaults these settings started from, so a better default can reach them.
    #[serde(default = "first_defaults")]
    defaults: u32,
    pub game_folder: String,
    pub mods_folder: String,
    pub runtime: String,
    pub include_dlc: bool,
    pub randomize_items: bool,
    pub randomize_enemies: bool,
    pub randomize_bosses: bool,
    pub boss_pool: String,
    pub boss_selection: BTreeSet<String>,
    pub rules: Rules,
}

/// 2 turned boss shuffle on; 3 brought the Dark Souls prices.
const DEFAULTS: u32 = 3;

fn first_defaults() -> u32 {
    1
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            defaults: DEFAULTS,
            game_folder: String::new(),
            mods_folder: String::new(),
            runtime: "bbport".into(),
            include_dlc: true,
            randomize_items: true,
            randomize_enemies: true,
            randomize_bosses: true,
            boss_pool: "reviewed".into(),
            boss_selection: BTreeSet::new(),
            rules: Rules::default(),
        }
    }
}

pub fn data_folder() -> PathBuf {
    std::env::var_os("BB_RANDOMIZER_DATA_DIR")
        .map(PathBuf::from)
        .or_else(|| {
            std::env::var_os("LOCALAPPDATA").map(|d| PathBuf::from(d).join("BloodborneRandomizer"))
        })
        .unwrap_or_else(std::env::temp_dir)
}

impl Settings {
    fn path() -> PathBuf {
        data_folder().join("app-settings.json")
    }

    pub fn load() -> Self {
        std::fs::read(Self::path())
            .ok()
            .and_then(|bytes| Self::parse(&bytes))
            .unwrap_or_default()
    }

    /// Read saved settings, dropping rules this version no longer has instead of losing the rest.
    fn parse(bytes: &[u8]) -> Option<Self> {
        let mut saved: serde_json::Value = serde_json::from_slice(bytes).ok()?;
        let known = serde_json::to_value(Rules::default()).ok()?;
        if let Some(rules) = saved.get_mut("rules").and_then(|rules| rules.as_object_mut()) {
            rules.retain(|name, _| known.get(name).is_some());
        }
        let mut settings: Self = serde_json::from_value(saved).ok()?;
        if settings.defaults < 2 {
            settings.randomize_bosses = true;
        }
        // Whoever kept the old default gets the new one; any other choice was made on purpose.
        if settings.defaults < 3 && settings.rules.price_mode == "item" {
            settings.rules.price_mode = Rules::default().price_mode;
        }
        settings.defaults = DEFAULTS;
        Some(settings)
    }

    /// Every choice back to its default, keeping this PC's folders and launcher.
    pub fn with_default_choices(&self) -> Self {
        Self {
            game_folder: self.game_folder.clone(),
            mods_folder: self.mods_folder.clone(),
            runtime: self.runtime.clone(),
            ..Self::default()
        }
    }

    pub fn save(&self) -> Result<()> {
        let path = Self::path();
        std::fs::create_dir_all(data_folder())?;
        let staged = path.with_extension("json.tmp");
        std::fs::write(&staged, serde_json::to_vec_pretty(self)?)?;
        std::fs::rename(staged, path)?;
        Ok(())
    }

    pub fn request(&self, seed: &str) -> Result<Vec<u8>> {
        let mut request = serde_json::to_value(self)?;
        let fields = request.as_object_mut().context("no settings")?;
        fields.remove("defaults");
        fields.insert("seed".into(), seed.into());
        Ok(serde_json::to_vec(&request)?)
    }

    /// Whether a boss can appear. `usual` are the bosses picked until the player changes them.
    pub fn has_boss(&self, id: &str, usual: &[String]) -> bool {
        if self.boss_pool == "custom" { self.boss_selection.contains(id) } else { usual.iter().any(|boss| boss == id) }
    }

    /// Pick exactly these bosses. The usual ones have their own pool, which uses each boss once.
    pub fn pick_bosses(&mut self, picked: BTreeSet<String>, usual: &[String]) {
        let same = picked.len() == usual.len() && usual.iter().all(|boss| picked.contains(boss));
        self.boss_pool = if same { "reviewed" } else { "custom" }.into();
        self.boss_selection = if same { BTreeSet::new() } else { picked };
    }

    pub fn flip_boss(&mut self, id: &str, usual: &[String]) {
        let mut picked =
            if self.boss_pool == "custom" { self.boss_selection.clone() } else { usual.iter().cloned().collect() };
        if !picked.remove(id) {
            picked.insert(id.to_owned());
        }
        self.pick_bosses(picked, usual);
    }

    pub fn anything_enabled(&self) -> bool {
        self.randomize_items || self.randomize_enemies || self.randomize_bosses
    }

    /// What this run changes, in the player's words.
    pub fn summary(&self) -> String {
        let shops = self.rules.shuffle_echo_shop
            || self.rules.shuffle_insight_shop
            || self.rules.shuffle_chalice_shops;
        let mut parts = Vec::new();
        if self.randomize_items {
            parts.push("items");
            if shops {
                parts.push("shops");
            }
            if self.rules.shuffle_quest_gifts {
                parts.push("gifts");
            }
        }
        if self.randomize_enemies {
            parts.push("enemies");
        }
        if self.randomize_bosses {
            parts.push("bosses");
        }
        match parts.split_last() {
            None => "Nothing is set to be randomized".into(),
            Some((only, [])) => format!("Randomizes {only}"),
            Some((last, rest)) => format!("Randomizes {} and {last}", rest.join(", ")),
        }
    }
}

/// Folders and the launcher belong to this PC, so a shared settings file leaves them out.
const LOCAL: [&str; 4] = ["game_folder", "mods_folder", "runtime", "defaults"];

pub fn write_choices(settings: &Settings) -> Result<Vec<u8>> {
    let mut choices = serde_json::to_value(settings)?;
    if let Some(choices) = choices.as_object_mut() {
        choices.retain(|name, _| !LOCAL.contains(&name.as_str()));
    }
    Ok(serde_json::to_vec_pretty(&serde_json::json!({
        "format": SETTINGS_FORMAT, "settings": choices,
    }))?)
}

/// Apply a settings file to `current`. A rules file from the command line works too.
pub fn read_choices(bytes: &[u8], current: &Settings) -> Result<Settings> {
    let mut file: serde_json::Value =
        serde_json::from_slice(bytes).context("This isn't a settings file")?;
    let part = match file["format"].as_str() {
        Some(SETTINGS_FORMAT) => file["settings"].take(),
        Some(RULES_FORMAT) => serde_json::json!({ "rules": file["rules"].take() }),
        _ => bail!("This isn't a settings file"),
    };
    let mut merged = serde_json::to_value(current)?;
    for (name, value) in part.as_object().context("This settings file is damaged")? {
        ensure!(
            merged.get(name).is_some() && !LOCAL.contains(&name.as_str()),
            "This settings file is from a different version"
        );
        merged[name] = value.clone();
    }
    serde_json::from_value(merged).context("This settings file is from a different version")
}

/// A short seed without easily confused characters, such as `K7QF2-M9XRA`.
pub fn roll_seed() -> String {
    use std::hash::{BuildHasher, Hasher};
    const ALPHABET: &[u8] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    let mut bits = std::collections::hash_map::RandomState::new().build_hasher().finish();
    let mut seed = String::with_capacity(11);
    for index in 0..10 {
        if index == 5 {
            seed.push('-');
        }
        seed.push(ALPHABET[(bits % ALPHABET.len() as u64) as usize] as char);
        bits /= ALPHABET.len() as u64;
    }
    seed
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_settings_carry_every_choice_but_no_folders() {
        let mut mine = Settings { game_folder: "MINE".into(), include_dlc: false, ..Settings::default() };
        mine.rules.price_percent = 50;
        mine.boss_selection.insert("ludwig".into());
        let file = write_choices(&mine).unwrap();
        assert!(!String::from_utf8_lossy(&file).contains("MINE"));
        let theirs = Settings { game_folder: "THEIRS".into(), ..Settings::default() };
        let loaded = read_choices(&file, &theirs).unwrap();
        assert_eq!(loaded, Settings { game_folder: "THEIRS".into(), ..mine });
        assert_eq!(loaded.with_default_choices(), theirs);
    }

    #[test]
    fn settings_files_reject_strangers_and_accept_rules_files() {
        let now = Settings::default();
        for bad in [
            &br#"not json"#[..],
            br#"{"format":"other"}"#,
            br#"{"format":"bb-randomizer-settings-v1","settings":{"game_folder":"X"}}"#,
            br#"{"format":"bb-randomizer-settings-v1","settings":{"rules":{"nope":1}}}"#,
        ] {
            assert!(read_choices(bad, &now).is_err());
        }
        let rules = br#"{"format":"bb-randomizer-rules-v1","rules":{"price_percent":25}}"#;
        assert_eq!(read_choices(rules, &now).unwrap().rules.price_percent, 25);
    }

    #[test]
    fn settings_survive_rules_that_were_removed() {
        let saved = br#"{"game_folder":"G","goal":"old","rules":{"gone":true,"price_percent":50}}"#;
        let settings = Settings::parse(saved).unwrap();
        assert_eq!((settings.game_folder.as_str(), settings.rules.price_percent), ("G", 50));
        assert!(settings.include_dlc);
    }

    #[test]
    fn the_new_boss_default_reaches_old_settings_once() {
        let mut settings = Settings::parse(br#"{"randomize_bosses":false}"#).unwrap();
        assert!(settings.randomize_bosses);
        settings.randomize_bosses = false;
        let saved = serde_json::to_vec(&settings).unwrap();
        assert!(!Settings::parse(&saved).unwrap().randomize_bosses);
        assert!(!String::from_utf8(settings.request("S").unwrap()).unwrap().contains("defaults"));
    }

    #[test]
    fn the_new_price_default_reaches_old_settings_once() {
        let mode = |saved: &[u8]| Settings::parse(saved).unwrap().rules.price_mode;
        assert_eq!(mode(br#"{"defaults":2,"rules":{"price_mode":"item"}}"#), "souls");
        assert_eq!(mode(br#"{"defaults":2,"rules":{"price_mode":"slot"}}"#), "slot");
        assert_eq!(mode(br#"{"defaults":3,"rules":{"price_mode":"item"}}"#), "item");
    }

    #[test]
    fn winter_lanterns_have_one_switch() {
        let mut rules = Rules::default();
        for id in ["c1000", WINTER_LANTERN] {
            rules.flip_enemy(id);
            assert!(!rules.has_enemy(id));
        }
        assert!(rules.no_winter_lanterns && rules.excluded_models.len() == 1);
        rules.flip_enemy(WINTER_LANTERN);
        rules.flip_enemy("c1000");
        assert_eq!(rules, Rules::default());
    }

    #[test]
    fn picking_the_usual_bosses_again_returns_to_their_pool() {
        let usual = ["rom".to_owned(), "ludwig".to_owned()];
        let mut settings = Settings::default();
        assert!(settings.has_boss("rom", &usual) && !settings.has_boss("undead-giant", &usual));
        settings.flip_boss("rom", &usual);
        assert_eq!((settings.boss_pool.as_str(), settings.boss_selection.len()), ("custom", 1));
        assert!(!settings.has_boss("rom", &usual) && settings.has_boss("ludwig", &usual));
        settings.flip_boss("rom", &usual);
        assert_eq!(settings, Settings::default());
    }

    #[test]
    fn seeds_have_the_expected_shape() {
        let seed = roll_seed();
        assert_eq!((seed.len(), seed.as_bytes()[5]), (11, b'-'));
        assert_ne!(seed, roll_seed());
    }

    #[test]
    fn summary_reads_as_a_sentence() {
        let mut settings = Settings::default();
        assert_eq!(settings.summary(), "Randomizes items, shops, gifts, enemies and bosses");
        settings.randomize_items = false;
        settings.randomize_bosses = false;
        assert_eq!(settings.summary(), "Randomizes enemies");
    }
}
