//! Neutral charcoal surfaces with off-white controls. Colour is kept for outcomes.
use gpui::{Font, FontFallbacks, Rgba, SharedString, font, rgb};

pub const UI_FONT: &str = "Segoe UI Variable Text";
pub const LOG_FONT: &str = "Cascadia Mono";

macro_rules! colors {
    ($($name:ident = $value:expr;)*) => { $(pub fn $name() -> Rgba { rgb($value) })* };
}

colors! {
    canvas = 0x181818;
    sidebar = 0x141414;
    surface = 0x1f1f1f;
    raised = 0x2a2a2a;
    pressed = 0x333333;
    border = 0x2b2b2b;
    border_strong = 0x3d3d3d;
    text = 0xe4e4e4;
    muted = 0x9a9a9a;
    faint = 0x6e6e6e;
    solid = 0xe4e4e4;
    solid_hover = 0xffffff;
    on_solid = 0x181818;
    success = 0x7fb798;
    danger = 0xe08a80;
    selection = 0x3f4a59;
}

/// Windows' own icon font, so no image assets are needed.
pub fn icon_font() -> Font {
    let mut icons = font("Segoe Fluent Icons");
    icons.fallbacks = Some(FontFallbacks::from_fonts(vec!["Segoe MDL2 Assets".into()]));
    icons
}

pub mod icon {
    pub const MINIMIZE: &str = "\u{E921}";
    pub const MAXIMIZE: &str = "\u{E922}";
    pub const RESTORE: &str = "\u{E923}";
    pub const CLOSE: &str = "\u{E8BB}";
    pub const START: &str = "\u{E74A}";
    pub const ROLL: &str = "\u{E72C}";
    pub const MINUS: &str = "\u{E738}";
    pub const PLUS: &str = "\u{E710}";
}

pub fn ui_font() -> SharedString {
    UI_FONT.into()
}
