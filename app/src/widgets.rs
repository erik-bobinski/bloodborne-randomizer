//! The handful of controls the settings pages are built from.
use std::path::PathBuf;

use gpui::{
    AnyElement, App, ClickEvent, Div, ElementId, FontWeight, SharedString, Stateful, Window,
    accesskit::{Role, Toggled}, div, img, prelude::*, px,
};

use crate::theme::{self, icon};

pub fn glyph(code: &'static str, size: f32) -> Div {
    div().font(theme::icon_font()).text_size(px(size)).line_height(px(size + 2.)).child(code)
}

/// A list of rows separated by hairlines. Leave the title empty when the page title says it.
pub fn section(title: &'static str, rows: Vec<AnyElement>) -> Div {
    let list = div()
        .flex()
        .flex_col()
        .rounded(px(8.))
        .border_1()
        .border_color(theme::border())
        .bg(theme::surface())
        .children(rows.into_iter().enumerate().map(|(index, row)| {
            div()
                .when(index > 0, |line| line.border_t_1().border_color(theme::border()))
                .child(row)
        }));
    div()
        .flex()
        .flex_col()
        .gap(px(8.))
        .when(!title.is_empty(), |section| {
            section.child(div().font_weight(FontWeight::SEMIBOLD).child(title))
        })
        .child(list)
}

/// A setting: what it is and does on the left, its control on the right.
pub fn row(
    title: impl Into<SharedString>,
    detail: impl Into<SharedString>,
    enabled: bool,
    control: impl IntoElement,
) -> AnyElement {
    let detail: SharedString = detail.into();
    div()
        .flex()
        .items_center()
        .justify_between()
        .gap(px(28.))
        .px(px(14.))
        .py(px(11.))
        .child(
            div()
                .flex()
                .flex_col()
                .flex_1()
                .min_w_0()
                .gap(px(2.))
                .when(!enabled, |text| text.opacity(0.45))
                .child(div().child(title.into()))
                .when(!detail.is_empty(), |text| {
                    text.child(
                        div().text_size(px(12.)).text_color(theme::muted()).max_w(px(460.)).child(detail),
                    )
                }),
        )
        .child(div().flex_none().when(!enabled, |control| control.opacity(0.45)).child(control))
        .into_any_element()
}

/// One numbered step of a real sequence, with an optional way to get there.
pub fn step(number: usize, title: &'static str, detail: &'static str, action: Option<Stateful<Div>>) -> AnyElement {
    div()
        .flex()
        .items_center()
        .gap(px(14.))
        .px(px(14.))
        .py(px(12.))
        .child(
            div()
                .flex_none()
                .size(px(24.))
                .flex()
                .items_center()
                .justify_center()
                .rounded_full()
                .bg(theme::pressed())
                .text_size(px(12.))
                .font_weight(FontWeight::SEMIBOLD)
                .child(number.to_string()),
        )
        .child(
            div()
                .flex()
                .flex_col()
                .flex_1()
                .min_w_0()
                .gap(px(2.))
                .child(title)
                .child(div().text_size(px(12.)).text_color(theme::muted()).max_w(px(460.)).child(detail)),
        )
        .children(action)
        .into_any_element()
}

fn focusable(element: Stateful<Div>, enabled: bool) -> Stateful<Div> {
    if enabled {
        element.tab_index(0).cursor_pointer().focus_visible(|style| style.border_color(theme::text()))
    } else {
        element
    }
}

pub type Handler = Box<dyn Fn(&ClickEvent, &mut Window, &mut App)>;

pub fn switch(id: impl Into<ElementId>, label: &'static str, on: bool, enabled: bool, handler: Handler) -> Stateful<Div> {
    let track = div()
        .id(id)
        .role(Role::Switch)
        .aria_label(label)
        .aria_toggled(if on { Toggled::True } else { Toggled::False })
        .w(px(34.))
        .h(px(20.))
        .p(px(2.))
        .flex()
        .items_center()
        .rounded_full()
        .border_1()
        .border_color(if on { theme::solid() } else { theme::border_strong() })
        .bg(if on { theme::solid() } else { theme::raised() })
        .when(on, |track| track.justify_end())
        .child(div().size(px(14.)).rounded_full().bg(if on { theme::on_solid() } else { theme::muted() }));
    focusable(track, enabled).when(enabled, |track| track.on_click(handler))
}

pub fn choices(
    id: &'static str,
    options: &[(&'static str, &'static str)],
    current: &str,
    enabled: bool,
    handler: impl Fn(&'static str) -> Handler,
) -> Div {
    div()
        .flex()
        .p(px(2.))
        .gap(px(2.))
        .rounded(px(7.))
        .bg(theme::canvas())
        .border_1()
        .border_color(theme::border())
        .children(options.iter().map(|&(value, label)| {
            let active = value == current;
            let option = div()
                .id((id, value.as_ptr() as usize))
                .role(Role::RadioButton)
                .aria_label(label)
                .aria_toggled(if active { Toggled::True } else { Toggled::False })
                .px(px(10.))
                .py(px(3.))
                .rounded(px(5.))
                .border_1()
                .border_color(gpui::transparent_black())
                .text_size(px(12.))
                .text_color(if active { theme::text() } else { theme::muted() })
                .when(active, |option| option.bg(theme::pressed()))
                .when(!active && enabled, |option| option.hover(|style| style.text_color(theme::text())))
                .child(label);
            focusable(option, enabled).when(enabled, |option| option.on_click(handler(value)))
        }))
}

pub struct Range {
    pub min: i64,
    pub max: i64,
    pub step: i64,
    pub unit: &'static str,
}

pub fn stepper(
    id: &'static str,
    value: i64,
    range: Range,
    enabled: bool,
    handler: impl Fn(i64) -> Handler,
) -> Div {
    let button = |key: usize, code: &'static str, label: &'static str, next: i64| {
        let usable = enabled && (range.min..=range.max).contains(&next);
        let button = div()
            .id((id, key))
            .role(Role::Button)
            .aria_label(label)
            .size(px(24.))
            .flex()
            .items_center()
            .justify_center()
            .rounded(px(5.))
            .border_1()
            .border_color(gpui::transparent_black())
            .text_color(if usable { theme::muted() } else { theme::border_strong() })
            .when(usable, |button| {
                button.hover(|style| style.bg(theme::pressed()).text_color(theme::text()))
            })
            .child(glyph(code, 10.));
        focusable(button, usable).when(usable, |button| button.on_click(handler(next)))
    };
    div()
        .flex()
        .items_center()
        .p(px(2.))
        .rounded(px(7.))
        .bg(theme::canvas())
        .border_1()
        .border_color(theme::border())
        .child(button(0, icon::MINUS, "Decrease", value - range.step))
        .child(
            div().min_w(px(52.)).flex().justify_center().text_size(px(12.)).child(format!("{value}{}", range.unit)),
        )
        .child(button(1, icon::PLUS, "Increase", value + range.step))
}

/// A quiet text button; `solid` is reserved for the one main action.
pub fn button(id: impl Into<ElementId>, label: impl Into<SharedString>, enabled: bool, handler: Handler) -> Stateful<Div> {
    let label = label.into();
    let element = div()
        .id(id)
        .role(Role::Button)
        .aria_label(label.clone())
        .px(px(10.))
        .py(px(4.))
        .rounded(px(6.))
        .border_1()
        .border_color(theme::border_strong())
        .bg(theme::raised())
        .text_size(px(12.))
        .when(enabled, |button| button.hover(|style| style.bg(theme::pressed())))
        .when(!enabled, |button| button.opacity(0.45))
        .child(label);
    focusable(element, enabled).when(enabled, |button| button.on_click(handler))
}

/// Something the player can keep or leave out, shown by its picture.
pub fn card(id: (&'static str, usize), name: &str, picture: Option<PathBuf>, on: bool, enabled: bool, handler: Handler) -> Stateful<Div> {
    let name = SharedString::from(name.to_owned());
    let element = div()
        .id(id)
        .role(Role::CheckBox)
        .aria_label(name.clone())
        .aria_toggled(if on { Toggled::True } else { Toggled::False })
        .relative()
        .w(px(108.))
        .flex()
        .flex_col()
        .items_center()
        .gap(px(4.))
        .p(px(6.))
        .rounded(px(8.))
        .border_1()
        .border_color(if on { theme::border() } else { gpui::transparent_black().into() })
        .when(on, |card| card.bg(theme::card()))
        .when(enabled, |card| card.hover(|style| style.border_color(theme::faint())))
        .when(!enabled, |card| card.opacity(0.45))
        .child(
            div().size(px(92.)).when(!on, |frame| frame.opacity(0.22)).children(picture.map(|file| img(file).size_full())),
        )
        .child(
            div()
                .w_full()
                .h(px(28.))
                .flex()
                .flex_col()
                .justify_center()
                .text_center()
                .text_size(px(11.))
                .line_height(px(14.))
                .when(!on, |label| label.text_color(theme::faint()))
                .child(div().w_full().child(name)),
        )
        .when(!on, |card| {
            card.child(
                div()
                    .absolute()
                    .top(px(44.))
                    .px(px(8.))
                    .py(px(1.))
                    .rounded_full()
                    .bg(theme::raised())
                    .text_size(px(11.))
                    .text_color(theme::muted())
                    .child("Off"),
            )
        });
    focusable(element, enabled).when(enabled, |card| card.on_click(handler))
}

pub fn cards(cards: impl IntoIterator<Item = Stateful<Div>>) -> AnyElement {
    div().flex().flex_wrap().gap(px(8.)).p(px(10.)).children(cards).into_any_element()
}
