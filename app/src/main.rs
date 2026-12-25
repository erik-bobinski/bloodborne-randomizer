#![windows_subsystem = "windows"]

mod backend;
mod input;
mod model;
mod pages;
mod pictures;
mod portrait;
mod pose;
mod theme;
mod widgets;

use std::{collections::HashSet, path::PathBuf, sync::Arc, time::Instant};

use gpui::{
    AnyElement, App, Bounds, Context, Entity, FocusHandle, FontWeight, Hsla, KeyBinding,
    PathPromptOptions, ScrollHandle, SharedString, TitlebarOptions, Window, WindowBounds,
    WindowControlArea, WindowOptions, accesskit::Role, actions, div, linear_color_stop, linear_gradient,
    prelude::*, px, size,
};

use backend::{Backend, Catalog, Checks, Event, Library, Look, Run, SeedAction};
use input::{InputEvent, TextInput};
use model::Settings;
use theme::icon;
use widgets::{Handler, button, glyph};

actions!(randomizer, [FocusNext, FocusPrevious]);

#[derive(Clone, Copy, PartialEq)]
pub enum Page {
    Guide,
    Seeds,
    Items,
    Shops,
    Enemies,
    Bosses,
    Folders,
}

impl Page {
    const ALL: [(Page, &'static str); 7] = [
        (Page::Guide, "How to use"),
        (Page::Seeds, "Your seeds"),
        (Page::Items, "Items"),
        (Page::Shops, "Shops and quests"),
        (Page::Enemies, "Enemies"),
        (Page::Bosses, "Bosses"),
        (Page::Folders, "Folders"),
    ];

    fn title(self) -> &'static str {
        Self::ALL.iter().find(|(page, _)| *page == self).map_or("", |(_, title)| title)
    }
}

enum Outcome {
    Added { path: PathBuf, spoilers: Option<PathBuf>, warning: Option<String> },
    Stopped(String),
    Failed { message: String, log: Option<PathBuf> },
}

struct Working {
    run: Run,
    started: Instant,
    stopping: bool,
}

pub struct Randomizer {
    pub settings: Settings,
    pub catalog: Option<Arc<Catalog>>,
    pub checks: Option<Checks>,
    pub enemy_search: Entity<TextInput>,
    /// Enemy pictures that are ready to show.
    pictures: HashSet<PathBuf>,
    drawing: bool,
    pub library: Option<Library>,
    /// A seed whose Delete button was pressed once.
    pub deleting: Option<String>,
    pub library_busy: bool,
    backend: Option<Backend>,
    startup_error: Option<SharedString>,
    notice: Option<(bool, SharedString)>,
    /// The settings a reset or a loaded file replaced, until the next change.
    replaced: Option<Settings>,
    seed: Entity<TextInput>,
    page: Page,
    working: Option<Working>,
    outcome: Option<Outcome>,
    log: Vec<SharedString>,
    show_log: bool,
    check_round: usize,
    page_scroll: ScrollHandle,
    log_scroll: ScrollHandle,
    focus: FocusHandle,
}

/// Turn a method-like closure into a click handler for this view.
pub fn act(
    cx: &Context<Randomizer>,
    action: impl Fn(&mut Randomizer, &mut Window, &mut Context<Randomizer>) + 'static,
) -> Handler {
    Box::new(cx.listener(move |this, _event, window, cx| action(this, window, cx)))
}

impl Randomizer {
    fn new(page: Page, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let seed = cx.new(|cx| TextInput::new("Type a seed", model::roll_seed(), cx));
        let enemy_search = cx.new(|cx| TextInput::new("Find an enemy", String::new(), cx));
        cx.subscribe_in(&seed, window, |this, _seed, event, window, cx| match event {
            InputEvent::Submitted => this.start(window, cx),
            InputEvent::Changed => cx.notify(),
        })
        .detach();
        cx.subscribe(&enemy_search, |_, _, _: &InputEvent, cx| cx.notify()).detach();
        let mut this = Self {
            settings: Settings::load(),
            catalog: None,
            checks: None,
            enemy_search,
            pictures: HashSet::new(),
            drawing: false,
            library: None,
            deleting: None,
            library_busy: false,
            backend: None,
            startup_error: None,
            notice: None,
            replaced: None,
            seed,
            page,
            working: None,
            outcome: None,
            log: Vec::new(),
            show_log: false,
            check_round: 0,
            page_scroll: ScrollHandle::new(),
            log_scroll: ScrollHandle::new(),
            focus: cx.focus_handle(),
        };
        match Backend::locate() {
            Ok(backend) => {
                this.backend = Some(backend.clone());
                let answer = cx.background_executor().spawn(async move { backend.describe() });
                cx.spawn(async move |this, cx| {
                    let answer = answer.await;
                    this.update(cx, |this, cx| {
                        match answer {
                            Ok(catalog) => {
                                this.catalog = Some(Arc::new(catalog));
                                this.draw_pictures(cx);
                            }
                            Err(error) => this.startup_error = Some(error.to_string().into()),
                        }
                        cx.notify();
                    })
                })
                .detach_and_log_err(cx);
                this.check_folders(cx);
                this.seeds(SeedAction::List, cx);
            }
            Err(error) => this.startup_error = Some(error.to_string().into()),
        }
        this
    }

    /// Change a setting, save it, and re-check the folders the choices depend on.
    pub fn change(&mut self, cx: &mut Context<Self>, edit: impl FnOnce(&mut Settings)) {
        edit(&mut self.settings);
        self.notice = None;
        self.replaced = None;
        if let Err(error) = self.settings.save() {
            self.notice = Some((false, format!("Your settings couldn't be saved: {error}").into()));
        }
        self.check_folders(cx);
        cx.notify();
    }

    fn check_folders(&mut self, cx: &mut Context<Self>) {
        self.check_round += 1;
        let round = self.check_round;
        let Some(backend) = self.backend.clone() else { return };
        if self.settings.game_folder.is_empty() || self.settings.mods_folder.is_empty() {
            self.checks = None;
            return;
        }
        let Ok(request) = self.settings.request("check") else { return };
        cx.spawn(async move |this, cx| {
            // Wait for a burst of changes to settle before starting another process.
            cx.background_executor().timer(std::time::Duration::from_millis(250)).await;
            if this.read_with(cx, |this, _| this.check_round != round)? {
                return Ok(());
            }
            let answer = cx.background_executor().spawn(async move { backend.check(request) }).await;
            this.update(cx, |this, cx| {
                if this.check_round == round {
                    match answer {
                        Ok(checks) => {
                            this.checks = Some(checks);
                            this.draw_pictures(cx);
                        }
                        Err(error) => this.notice = Some((false, error.to_string().into())),
                    }
                    cx.notify();
                }
            })
        })
        .detach_and_log_err(cx);
    }

    /// Draw the enemies in the background, once the game folder is known.
    fn draw_pictures(&mut self, cx: &mut Context<Self>) {
        let (Some(catalog), Some(checks)) = (&self.catalog, &self.checks) else { return };
        if self.drawing || !checks.game.ok {
            return;
        }
        let (ready, missing): (Vec<_>, Vec<_>) =
            catalog.looks().into_iter().cloned().partition(|look| pictures::file(look).is_file());
        self.pictures = ready.iter().map(pictures::file).collect();
        self.drawing = true;
        let finished = pictures::draw(&checks.game.path.join("dvdroot_ps4").join("chr"), missing);
        cx.spawn(async move |this, cx| {
            while let Ok(picture) = finished.recv().await {
                this.update(cx, |this, cx| {
                    this.pictures.insert(picture);
                    cx.notify();
                })?;
            }
            anyhow::Ok(())
        })
        .detach_and_log_err(cx);
    }

    pub fn picture(&self, look: &Look) -> Option<PathBuf> {
        self.pictures.get(&pictures::file(look)).cloned()
    }

    pub fn show(&mut self, page: Page, cx: &mut Context<Self>) {
        self.page = page;
        if page == Page::Seeds {
            self.seeds(SeedAction::List, cx);
        }
        self.page_scroll.set_offset(Default::default());
        cx.notify();
    }

    pub fn is_running(&self) -> bool {
        self.working.is_some()
    }

    /// List, switch or delete seeds. BBLauncher keeps its own list, so this is for BBPort only.
    pub fn seeds(&mut self, action: SeedAction, cx: &mut Context<Self>) {
        self.deleting = None;
        let Some(backend) = self.backend.clone() else { return };
        if self.settings.runtime != "bbport" || self.settings.mods_folder.is_empty() {
            self.library = None;
            return;
        }
        let Ok(request) = self.settings.request("seeds") else { return };
        let listing = matches!(action, SeedAction::List);
        if !listing {
            self.notice = None;
            self.outcome = None;
            self.library_busy = true;
        }
        let answer = cx.background_executor().spawn(async move { backend.seeds(request, &action) });
        cx.spawn(async move |this, cx| {
            let answer = answer.await;
            this.update(cx, |this, cx| {
                this.library_busy = false;
                match answer {
                    Ok(library) => this.library = Some(library),
                    Err(_) if listing => this.library = None,
                    Err(error) => this.notice = Some((false, error.to_string().into())),
                }
                cx.notify();
            })
        })
        .detach_and_log_err(cx);
        cx.notify();
    }

    pub fn choose_folder(&mut self, game: bool, cx: &mut Context<Self>) {
        let chosen = cx.prompt_for_paths(PathPromptOptions {
            files: false,
            directories: true,
            multiple: false,
            prompt: None,
        });
        cx.spawn(async move |this, cx| {
            if let Ok(Ok(Some(paths))) = chosen.await
                && let Some(path) = paths.into_iter().next()
            {
                let path = path.to_string_lossy().into_owned();
                this.update(cx, |this, cx| {
                    this.change(cx, |settings| {
                        if game {
                            settings.game_folder = path;
                        } else {
                            settings.mods_folder = path;
                        }
                    });
                    this.seeds(SeedAction::List, cx);
                })?;
            }
            anyhow::Ok(())
        })
        .detach_and_log_err(cx);
    }

    fn load_settings(&mut self, cx: &mut Context<Self>) {
        let chosen = cx.prompt_for_paths(PathPromptOptions {
            files: true,
            directories: false,
            multiple: false,
            prompt: None,
        });
        cx.spawn(async move |this, cx| {
            if let Ok(Ok(Some(paths))) = chosen.await
                && let Some(path) = paths.into_iter().next()
            {
                let bytes = std::fs::read(&path);
                this.update(cx, |this, cx| match bytes
                    .map_err(Into::into)
                    .and_then(|bytes| model::read_choices(&bytes, &this.settings))
                {
                    Ok(settings) => {
                        this.replace_settings(settings, "Settings loaded", cx);
                    }
                    Err(error) => {
                        this.notice = Some((false, format!("{error}. Your settings haven't changed.").into()));
                        cx.notify();
                    }
                })?;
            }
            anyhow::Ok(())
        })
        .detach_and_log_err(cx);
    }

    fn replace_settings(&mut self, next: Settings, notice: &'static str, cx: &mut Context<Self>) {
        let before = self.settings.clone();
        self.change(cx, |settings| *settings = next);
        if self.notice.is_none() {
            self.notice = Some((true, notice.into()));
        }
        self.replaced = (before != self.settings).then_some(before);
        self.outcome = None;
    }

    fn save_settings(&mut self, cx: &mut Context<Self>) {
        let folder = std::env::var_os("USERPROFILE").map(PathBuf::from).unwrap_or_default().join("Documents");
        let chosen = cx.prompt_for_new_path(&folder, Some("randomizer-settings.json"));
        let settings = self.settings.clone();
        cx.spawn(async move |this, cx| {
            if let Ok(Ok(Some(path))) = chosen.await {
                let saved = model::write_choices(&settings)
                    .and_then(|bytes| std::fs::write(path, bytes).map_err(Into::into));
                this.update(cx, |this, cx| {
                    this.notice = Some(match saved {
                        Ok(()) => (true, "Settings saved".into()),
                        Err(error) => (false, format!("Your settings couldn't be saved to that file: {error}").into()),
                    });
                    cx.notify();
                })?;
            }
            anyhow::Ok(())
        })
        .detach_and_log_err(cx);
    }

    /// Why Randomize is unavailable, phrased as what to do next.
    fn blocker(&self, cx: &App) -> Option<SharedString> {
        if let Some(error) = &self.startup_error {
            return Some(error.clone());
        }
        if self.catalog.is_none() {
            return Some("Starting the randomizer".into());
        }
        if self.settings.game_folder.is_empty() || self.settings.mods_folder.is_empty() {
            return Some("Choose your game and mods folders to begin".into());
        }
        if !self.settings.anything_enabled() {
            return Some("Turn on items, enemies or bosses".into());
        }
        if self.settings.randomize_enemies
            && let Some(catalog) = &self.catalog
            && !catalog.enemies.iter().any(|enemy| self.settings.rules.has_enemy(&enemy.id))
        {
            return Some("Leave at least one enemy on".into());
        }
        if self.settings.randomize_bosses
            && self.settings.boss_pool == "custom"
            && self.settings.boss_selection.is_empty()
        {
            return Some("Pick at least one boss".into());
        }
        if self.seed.read(cx).text().trim().is_empty() {
            return Some("Type a seed or roll one".into());
        }
        match &self.checks {
            None => Some("Checking your folders".into()),
            Some(checks) if !checks.game.ok => Some("The game folder needs attention".into()),
            Some(checks) if !checks.mods.ok => Some("The mods folder needs attention".into()),
            Some(_) => None,
        }
    }

    fn start(&mut self, _window: &mut Window, cx: &mut Context<Self>) {
        if self.working.is_some() || self.blocker(cx).is_some() {
            return;
        }
        let Some(backend) = &self.backend else { return };
        let seed = self.seed.read(cx).text().trim().to_owned();
        self.log.clear();
        self.outcome = None;
        self.notice = None;
        let started = self.settings.request(&seed).and_then(|request| backend.run(request));
        let (run, events) = match started {
            Ok(started) => started,
            Err(error) => {
                self.outcome = Some(Outcome::Failed { message: error.to_string(), log: None });
                cx.notify();
                return;
            }
        };
        self.working = Some(Working { run, started: Instant::now(), stopping: false });
        cx.spawn(async move |this, cx| {
            while let Ok(event) = events.recv().await {
                this.update(cx, |this, cx| {
                    this.receive(event);
                    if this.working.is_none() {
                        this.seeds(SeedAction::List, cx);
                    }
                    cx.notify();
                })?;
            }
            anyhow::Ok(())
        })
        .detach_and_log_err(cx);
        cx.spawn(async move |this, cx| {
            // Keep the elapsed time moving while the randomizer is quiet.
            loop {
                cx.background_executor().timer(std::time::Duration::from_secs(1)).await;
                let working = this.update(cx, |this, cx| {
                    cx.notify();
                    this.working.is_some()
                });
                if !working.unwrap_or(false) {
                    break;
                }
            }
        })
        .detach();
        cx.notify();
    }

    fn receive(&mut self, event: Event) {
        self.outcome = Some(match event {
            Event::Log { line } => {
                self.log.push(line.into());
                self.log_scroll.scroll_to_bottom();
                return;
            }
            Event::Done { path, spoilers, warning } => {
                self.page = Page::Seeds;
                Outcome::Added { path, spoilers, warning }
            }
            Event::Cancelled { message } => Outcome::Stopped(message),
            Event::Failed { message, log } => Outcome::Failed { message, log },
        });
        self.working = None;
    }

    fn stop(&mut self, _window: &mut Window, cx: &mut Context<Self>) {
        if let Some(working) = &mut self.working {
            working.stopping = true;
            working.run.cancel();
            cx.notify();
        }
    }

    // Layout -----------------------------------------------------------------------------------

    fn titlebar(&self, window: &Window) -> impl IntoElement {
        let control = |id: &'static str, label: &'static str, code, area| {
            div()
                .id(id)
                .role(Role::Button)
                .aria_label(label)
                .window_control_area(area)
                .w(px(46.))
                .h_full()
                .flex()
                .items_center()
                .justify_center()
                .text_color(theme::muted())
                .hover(|style| style.bg(theme::raised()).text_color(theme::text()))
                .child(glyph(code, 10.))
        };
        let size_icon = if window.is_maximized() { icon::RESTORE } else { icon::MAXIMIZE };
        div()
            .h(px(36.))
            .flex_none()
            .flex()
            .items_center()
            .bg(theme::sidebar())
            .child(
                div()
                    .window_control_area(WindowControlArea::Drag)
                    .flex_1()
                    .h_full()
                    .flex()
                    .items_center()
                    .pl(px(16.))
                    .text_size(px(12.))
                    .text_color(theme::muted())
                    .child("Bloodborne Randomizer"),
            )
            .child(control("minimize", "Minimize", icon::MINIMIZE, WindowControlArea::Min))
            .child(control("maximize", "Maximize", size_icon, WindowControlArea::Max))
            .child(control("close", "Close", icon::CLOSE, WindowControlArea::Close))
    }

    fn sidebar(&self, cx: &Context<Self>) -> impl IntoElement {
        let item = |id: SharedString, label: &'static str, active: bool, handler: Handler| {
            div()
                .id(id)
                .role(Role::Tab)
                .aria_label(label)
                .aria_selected(active)
                .tab_index(0)
                .px(px(10.))
                .py(px(5.))
                .rounded(px(6.))
                .border_1()
                .border_color(gpui::transparent_black())
                .cursor_pointer()
                .text_color(if active { theme::text() } else { theme::muted() })
                .when(active, |item| item.bg(theme::raised()))
                .when(!active, |item| item.hover(|style| style.text_color(theme::text())))
                .focus_visible(|style| style.border_color(theme::text()))
                .on_click(handler)
                .child(label)
        };
        div()
            .w(px(196.))
            .flex_none()
            .flex()
            .flex_col()
            .justify_between()
            .p(px(10.))
            .bg(theme::sidebar())
            .border_r_1()
            .border_color(theme::border())
            .child(div().flex().flex_col().gap(px(2.)).children(Page::ALL.map(|(page, title)| {
                item(title.into(), title, page == self.page, act(cx, move |this, _, cx| this.show(page, cx)))
            })))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap(px(7.))
                    .px(px(4.))
                    .pb(px(6.))
                    .child(div().text_size(px(12.)).text_color(theme::muted()).child("Your settings"))
                    .child(
                        div()
                            .flex()
                            .gap(px(6.))
                            .child(button("save", "Save", true, act(cx, |this, _, cx| this.save_settings(cx))).aria_label("Save your settings to a file"))
                            .child(button("load", "Load", !self.is_running(), act(cx, |this, _, cx| this.load_settings(cx))).aria_label("Load settings from a file"))
                            .child(button("reset", "Reset", !self.is_running(), act(cx, |this, _, cx| {
                                this.replace_settings(this.settings.with_default_choices(), "Settings reset", cx);
                            })).aria_label("Reset your settings")),
                    ),
            )
    }

    fn log_panel(&self) -> impl IntoElement {
        div()
            .id("log")
            .h(px(180.))
            .flex_none()
            .overflow_y_scroll()
            .track_scroll(&self.log_scroll)
            .rounded(px(8.))
            .border_1()
            .border_color(theme::border())
            .bg(theme::sidebar())
            .p(px(10.))
            .font_family(theme::LOG_FONT)
            .text_size(px(11.))
            .text_color(theme::muted())
            .children(self.log.iter().cloned().map(|line| div().child(line)))
    }

    fn status(&self, cx: &Context<Self>) -> Option<AnyElement> {
        let line = |color, message: SharedString| {
            div().flex_1().min_w_0().text_color(color).child(message)
        };
        let content = match &self.outcome {
            _ if self.working.is_some() => return None,
            Some(Outcome::Added { path, spoilers, warning }) => {
                let folder = path.clone();
                let (color, message) = match warning {
                    Some(warning) => (theme::danger(), format!("Your seed is ready. {warning}")),
                    None if self.settings.runtime == "bbport" => {
                        (theme::success(), "Your seed is ready and switched on. Open BBPort and start a new character.".into())
                    }
                    None => (theme::success(), "Your seed is ready. Turn it on in BBLauncher's Mod Manager, then start a new character.".into()),
                };
                div()
                    .child(line(color, message.into()))
                    .child(button("folder", "Open folder", true, Box::new(move |_, _, _| backend::reveal(&folder))))
                    .when_some(spoilers.clone(), |bar, file| {
                        bar.child(button("spoilers", "Show item list", true, Box::new(move |_, _, _| backend::reveal(&file))))
                    })
            }
            Some(Outcome::Stopped(message)) => div().child(line(theme::muted(), message.clone().into())),
            Some(Outcome::Failed { message, log }) => div()
                .child(line(theme::danger(), message.clone().into()))
                .when_some(log.clone(), |bar, file| {
                    bar.child(button("show-log", "Open log", true, Box::new(move |_, _, _| backend::reveal(&file))))
                }),
            None => {
                let (good, message) = self.notice.clone()?;
                div()
                    .child(line(if good { theme::muted() } else { theme::danger() }, message))
                    .when_some(self.replaced.clone(), |bar, before| {
                        bar.child(button("undo", "Undo", true, act(cx, move |this, _, cx| {
                            let before = before.clone();
                            this.change(cx, |settings| *settings = before);
                        })))
                    })
            }
        };
        Some(content.flex().items_center().gap(px(8.)).px(px(4.)).text_size(px(12.)).into_any_element())
    }

    /// The seed is the prompt: always in reach, with one round button to send it.
    fn composer(&self, cx: &Context<Self>) -> impl IntoElement {
        let blocker = self.blocker(cx);
        let ready = blocker.is_none();
        let caption: SharedString = match &self.working {
            Some(working) if working.stopping => "Stopping".into(),
            Some(working) => {
                let seconds = working.started.elapsed().as_secs();
                format!("Randomizing, {}:{:02}", seconds / 60, seconds % 60).into()
            }
            None => blocker.unwrap_or_else(|| self.settings.summary().into()),
        };
        let running = self.working.is_some();
        let usable = if running { !self.working.as_ref().is_some_and(|w| w.stopping) } else { ready };
        let main = div()
            .id("randomize")
            .role(Role::Button)
            .aria_label(if running { "Stop" } else { "Randomize" })
            .h(px(30.))
            .px(px(14.))
            .flex_none()
            .flex()
            .items_center()
            .gap(px(8.))
            .rounded_full()
            .border_2()
            .font_weight(FontWeight::SEMIBOLD)
            .text_size(px(12.))
            .border_color(theme::surface())
            .bg(if usable { theme::solid() } else { theme::pressed() })
            .text_color(if usable { theme::on_solid() } else { theme::faint() })
            .when(running, |button| {
                button.child(div().size(px(8.)).rounded(px(2.)).bg(if usable { theme::on_solid() } else { theme::faint() }))
            })
            .child(if running { "Stop" } else { "Randomize" })
            .when(usable, |button| {
                button
                    .tab_index(0)
                    .cursor_pointer()
                    .hover(|style| style.bg(theme::solid_hover()))
                    .focus_visible(|style| style.border_color(theme::faint()))
                    .on_click(if running {
                        act(cx, |this, window, cx| this.stop(window, cx))
                    } else {
                        act(cx, |this, window, cx| this.start(window, cx))
                    })
            });
        let roll = div()
            .id("roll")
            .role(Role::Button)
            .aria_label("Roll a new seed")
            .flex()
            .items_center()
            .gap(px(6.))
            .px(px(8.))
            .py(px(3.))
            .rounded(px(6.))
            .border_1()
            .border_color(gpui::transparent_black())
            .text_size(px(12.))
            .text_color(theme::muted())
            .child(glyph(icon::ROLL, 11.))
            .child("Roll seed")
            .when(running, |roll| roll.opacity(0.45))
            .when(!running, |roll| {
                roll.tab_index(0)
                    .cursor_pointer()
                    .hover(|style| style.bg(theme::raised()).text_color(theme::text()))
                    .focus_visible(|style| style.border_color(theme::text()))
                    .on_click(act(cx, |this, window, cx| {
                        this.seed.update(cx, |seed, cx| seed.set_text(model::roll_seed(), window, cx));
                    }))
            });
        let has_log = !self.log.is_empty();
        div()
            .flex()
            .flex_col()
            .gap(px(10.))
            .px(px(12.))
            .pt(px(12.))
            .pb(px(8.))
            .rounded(px(12.))
            .border_1()
            .border_color(theme::border_strong())
            .bg(theme::surface())
            .child(
                div()
                    .px(px(2.))
                    .text_size(px(16.))
                    .line_height(px(22.))
                    .when(running, |field| field.opacity(0.6).child(SharedString::from(self.seed.read(cx).text().to_owned())))
                    .when(!running, |field| field.child(self.seed.clone())),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(8.))
                    .child(roll)
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .truncate()
                            .text_size(px(12.))
                            .text_color(theme::muted())
                            .child(caption),
                    )
                    .when(has_log, |bar| {
                        let label = if self.show_log { "Hide log" } else { "Show log" };
                        bar.child(button("toggle-log", label, true, act(cx, |this, _, cx| {
                            this.show_log = !this.show_log;
                            this.log_scroll.scroll_to_bottom();
                            cx.notify();
                        })))
                    })
                    .child(main),
            )
    }
}

impl Render for Randomizer {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let sections = self.sections(self.page, cx);
        div()
            .size_full()
            .flex()
            .flex_col()
            .bg(theme::canvas())
            .text_color(theme::text())
            .font_family(theme::ui_font())
            .text_size(px(13.))
            .line_height(px(18.))
            .track_focus(&self.focus)
            .on_action(|_: &FocusNext, window, cx| window.focus_next(cx))
            .on_action(|_: &FocusPrevious, window, cx| window.focus_prev(cx))
            .child(self.titlebar(window))
            .child(
                div().flex().flex_1().min_h_0().child(self.sidebar(cx)).child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .flex()
                        .flex_col()
                        .child(
                            div()
                                .id("page")
                                .flex_1()
                                .min_h_0()
                                .overflow_y_scroll()
                                .track_scroll(&self.page_scroll)
                                .child(
                                    div().flex().justify_center().px(px(28.)).pt(px(24.)).pb(px(36.)).child(
                                        div()
                                            .w_full()
                                            .max_w(px(720.))
                                            .flex()
                                            .flex_col()
                                            .gap(px(22.))
                                            .child(
                                                div()
                                                    .text_size(px(18.))
                                                    .line_height(px(24.))
                                                    .font_weight(FontWeight::SEMIBOLD)
                                                    .child(self.page.title()),
                                            )
                                            .children(sections),
                                    ),
                                ),
                        )
                        .child(
                            div()
                                .relative()
                                .flex_none()
                                .flex()
                                .justify_center()
                                .px(px(28.))
                                .pb(px(18.))
                                // Settings fade out as they scroll towards the seed box.
                                .child(div().absolute().left_0().right_0().top(px(-28.)).h(px(28.)).bg(
                                    linear_gradient(
                                        0.,
                                        linear_color_stop(theme::canvas(), 0.),
                                        linear_color_stop(Hsla::from(theme::canvas()).opacity(0.), 1.),
                                    ),
                                ))
                                .child(
                                div()
                                    .w_full()
                                    .max_w(px(720.))
                                    .flex()
                                    .flex_col()
                                    .gap(px(10.))
                                    .when(self.show_log && !self.log.is_empty(), |column| column.child(self.log_panel()))
                                    .children(self.status(cx))
                                    .child(self.composer(cx)),
                            ),
                        ),
                ),
            )
    }
}

/// `--draw CHR_FOLDER SWITCHES.json OUTPUT_FOLDER` draws enemies without opening a window, for development.
fn draw_all(arguments: &[String]) -> anyhow::Result<()> {
    let [characters, list, output] = arguments else { anyhow::bail!("three paths are needed") };
    let list: std::collections::BTreeMap<String, u32> = serde_json::from_slice(&std::fs::read(list)?)?;
    std::fs::create_dir_all(output)?;
    let mut problems = String::new();
    for (name, switches) in list {
        let target = PathBuf::from(output).join(format!("{name}.png"));
        if let Err(error) = portrait::create(characters.as_ref(), &name, switches, &target) {
            problems += &format!("{name}: {error:#}\n");
        }
    }
    std::fs::write(PathBuf::from(output).join("problems.txt"), problems)?;
    Ok(())
}

fn main() {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    if arguments.first().is_some_and(|argument| argument == "--draw") {
        std::process::exit(i32::from(draw_all(&arguments[1..]).is_err()));
    }
    // `--page enemies` opens a page directly.
    let wanted = std::env::args().skip_while(|argument| argument != "--page").nth(1).unwrap_or_default();
    gpui_platform::application().run(move |cx: &mut App| {
        input::bind_keys(cx);
        cx.bind_keys([
            KeyBinding::new("tab", FocusNext, None),
            KeyBinding::new("shift-tab", FocusPrevious, None),
        ]);
        cx.on_window_closed(|cx, _| {
            if cx.windows().is_empty() {
                cx.quit();
            }
        })
        .detach();
        let first = if Settings::load().game_folder.is_empty() { Page::Guide } else { Page::Seeds };
        let page = Page::ALL
            .iter()
            .find(|(_, title)| title.to_lowercase().starts_with(&wanted.to_lowercase()) && !wanted.is_empty())
            .map_or(first, |(page, _)| *page);
        let options = WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(Bounds::centered(None, size(px(980.), px(740.)), cx))),
            window_min_size: Some(size(px(760.), px(520.))),
            titlebar: Some(TitlebarOptions {
                title: Some("Bloodborne Randomizer".into()),
                appears_transparent: true,
                traffic_light_position: None,
            }),
            ..Default::default()
        };
        cx.open_window(options, move |window, cx| cx.new(|cx| Randomizer::new(page, window, cx)))
            .detach_and_log_err(cx);
        cx.activate(true);
    });
}
