//! The player's choices, saved between runs and sent to the randomizer.
use std::{collections::BTreeSet, path::PathBuf};

use anyhow::{Context as _, Result, ensure};
use serde::{Deserialize, Serialize};

pub const RULES_FORMAT: &str = "bb-randomizer-rules-v1";

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Rules {
    pub shuffle_echo_shop: bool,
    pub shuffle_insight_shop: bool,
    pub shuffle_chalice_shops: bool,
    pub shuffle_quest_gifts: bool,
    pub keep_basic_supplies: bool,
    pub return_armor: bool,
    pub extra_pickups: i64,
    pub shop_weapon_share: i64,
    pub price_mode: String,
    pub price_percent: i64,
    pub effects: String,
    pub effect_budget_mb: i64,
    pub keep_snatcher: bool,
    pub exclude_idle_enemies: bool,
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
            shuffle_quest_gifts: true,
            keep_basic_supplies: true,
            return_armor: true,
            extra_pickups: 90,
            shop_weapon_share: 75,
            price_mode: "item".into(),
            price_percent: 100,
            effects: "all".into(),
            effect_budget_mb: 24,
            keep_snatcher: true,
            exclude_idle_enemies: true,
            excluded_models: BTreeSet::new(),
            max_size_up: 1,
            max_size_down: 3,
            preserve_locomotion: false,
            normalize_scaling: true,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub game_folder: String,
    pub mods_folder: String,
    pub runtime: String,
    pub include_dlc: bool,
    pub randomize_items: bool,
    pub randomize_enemies: bool,
    pub randomize_bosses: bool,
    pub boss_pool: String,
    pub boss_selection: BTreeSet<String>,
    pub no_winter_lanterns: bool,
    pub rules: Rules,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            game_folder: String::new(),
            mods_folder: String::new(),
            runtime: "bbport".into(),
            include_dlc: true,
            randomize_items: true,
            randomize_enemies: true,
            randomize_bosses: false,
            boss_pool: "reviewed".into(),
            boss_selection: BTreeSet::new(),
            no_winter_lanterns: false,
            rules: Rules::default(),
        }
    }
}

#[derive(Serialize)]
struct Request<'a> {
    seed: &'a str,
    #[serde(flatten)]
    settings: &'a Settings,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct RulesFile {
    format: String,
    rules: Rules,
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
        serde_json::from_value(saved).ok()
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
        Ok(serde_json::to_vec(&Request { seed, settings: self })?)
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

pub fn read_rules(bytes: &[u8]) -> Result<Rules> {
    let file: RulesFile = serde_json::from_slice(bytes).context("This isn't a rules file")?;
    ensure!(file.format == RULES_FORMAT, "This rules file is from a different version");
    Ok(file.rules)
}

pub fn write_rules(rules: &Rules) -> Result<Vec<u8>> {
    Ok(serde_json::to_vec_pretty(&RulesFile {
        format: RULES_FORMAT.into(),
        rules: rules.clone(),
    })?)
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
    fn rules_files_round_trip_and_reject_strangers() {
        let mut rules = Rules::default();
        rules.price_percent = 50;
        rules.excluded_models.insert("c4010".into());
        assert_eq!(read_rules(&write_rules(&rules).unwrap()).unwrap(), rules);
        assert!(read_rules(br#"{"format":"other","rules":{}}"#).is_err());
        assert!(read_rules(br#"{"format":"bb-randomizer-rules-v1","rules":{"nope":1}}"#).is_err());
    }

    #[test]
    fn settings_survive_rules_that_were_removed() {
        let saved = br#"{"game_folder":"G","goal":"old","rules":{"gone":true,"price_percent":50}}"#;
        let settings = Settings::parse(saved).unwrap();
        assert_eq!((settings.game_folder.as_str(), settings.rules.price_percent), ("G", 50));
        assert!(settings.include_dlc);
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
        assert_eq!(settings.summary(), "Randomizes items, shops, gifts and enemies");
        settings.randomize_items = false;
        assert_eq!(settings.summary(), "Randomizes enemies");
    }
}
