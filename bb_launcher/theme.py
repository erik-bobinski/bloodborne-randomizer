"""Compatibility re-export: the theme now lives in :mod:`tools.bb_tk_theme`.

It moved so the standalone randomizer, which ships without ``bb_launcher``,
can share the same look.
"""
from tools.bb_tk_theme import (  # noqa: F401
    THEME_BACKGROUND, THEME_SIDEBAR, THEME_PANEL, THEME_PANEL_HOVER, THEME_BORDER,
    THEME_BORDER_SOFT, THEME_FOREGROUND, THEME_MUTED, THEME_DIM, THEME_BLOOD,
    THEME_BLOOD_ACTIVE, THEME_GOLD, THEME_GOLD_DIM, THEME_ON_BLOOD, THEME_OK,
    THEME_WARN, THEME_BAD, FONT_BODY, FONT_SMALL, FONT_CAPTION, FONT_BRAND,
    FONT_PAGE_TITLE, FONT_NAV, FONT_PRIMARY, FONT_MONO, SIDEBAR_WIDTH, apply_theme,
    text_well, autohide, section, field, option, radio_option, scroll_page, page_header,
    Sidebar, health_tone, Dialogs, enable_dark_titlebar,
)
