//! Drawing: chrome, rail, dial, source/sink form, telemetry, windows.
//!
//! Layout rules, applied everywhere:
//!   * one pad (30) and one gutter (26) — no ad-hoc numbers per section
//!   * a control is a caption above a 30 px field, never a label beside it
//!   * text in a column is wrapped to that column's width, so it cannot bleed into the next
//!   * values are right-aligned on a fixed baseline; rows share one height

use std::collections::VecDeque;

use egui::{
    Align, Align2, Color32, CursorIcon, Layout, Response, RichText, Sense, Shape, Stroke, Ui, Vec2,
    ViewportCommand,
};

use crate::app::App;
use crate::core::access;
use crate::core::config::SourceMode;
use crate::core::sharing::ShareState;
use crate::core::traffic;
use crate::theme::{self, *};

const GUTTER: f32 = 26.0;
const ROW_H: f32 = 29.0;
const CAPTION_H: f32 = 13.0;
/// Vertical pitch between form rows: caption + control + breathing room.
const ROW_GAP: f32 = 26.0;
/// Every control occupies exactly this height (a select measures 29 px), so captions and box
/// edges line up across columns. Text fields are stretched to it with `min_size` + centring.
const CONTROL_H: f32 = 29.0;

pub fn draw(app: &mut App, ctx: &egui::Context) {
    handle_resize(ctx);

    egui::TopBottomPanel::top("titlebar")
        .exact_height(TITLE_H)
        .frame(egui::Frame::none().fill(BG))
        .show(ctx, |ui| titlebar(app, ui));

    egui::SidePanel::left("rail")
        .exact_width(RAIL_W)
        .resizable(false)
        .frame(egui::Frame::none().fill(RAIL))
        .show(ctx, |ui| rail(app, ui));

    egui::TopBottomPanel::bottom("logstrip")
        .exact_height(if app.log_open { 210.0 } else { 44.0 })
        .resizable(false)
        .frame(egui::Frame::none().fill(BG))
        .show(ctx, |ui| log_strip(app, ui));

    egui::CentralPanel::default()
        .frame(egui::Frame::none().fill(BG))
        .show(ctx, |ui| {
            egui::ScrollArea::vertical()
                .auto_shrink([false, false])
                .show(ui, |ui| main_area(app, ui));
        });

    if app.update_dialog {
        update_window(app, ctx);
    }
    if app.devices_open {
        devices_window(app, ctx);
    }
    if app.diagnostics_open {
        diagnostics_window(app, ctx);
    }
    if app.traffic_open {
        traffic_window(app, ctx);
    }
}

// ------------------------------------------------------------------ chrome

fn window_button(ui: &mut Ui, glyph: &str, hover: Color32) -> Response {
    let (rect, response) = ui.allocate_exact_size(Vec2::new(46.0, TITLE_H), Sense::click());
    let painter = ui.painter();
    if response.hovered() {
        painter.rect_filled(rect, 0.0_f32, hover);
    }
    painter.text(
        rect.center(),
        Align2::CENTER_CENTER,
        glyph,
        theme::font(11.0),
        SECOND,
    );
    response
}

fn titlebar(app: &mut App, ui: &mut Ui) {
    let rect = ui.max_rect();
    let drag = ui.interact(rect, ui.id().with("titlebar"), Sense::click_and_drag());
    if drag.drag_started() {
        ui.ctx().send_viewport_cmd(ViewportCommand::StartDrag);
    }
    if drag.double_clicked() {
        toggle_max(ui.ctx());
    }

    ui.painter().text(
        rect.left_center() + Vec2::new(PAD, 0.0),
        Align2::LEFT_CENTER,
        "AELIVRYA",
        theme::mono(9.0),
        DIM,
    );

    let mut layout = ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
        ui.spacing_mut().item_spacing.x = 0.0;
        if window_button(ui, "\u{2715}", Color32::from_rgb(0x4A, 0x1D, 0x22)).clicked() {
            ui.ctx().send_viewport_cmd(ViewportCommand::Close);
        }
        if window_button(ui, "\u{25a1}", HAIR_BRIGHT).clicked() {
            toggle_max(ui.ctx());
        }
        if window_button(ui, "\u{2013}", HAIR_BRIGHT).clicked() {
            ui.ctx().send_viewport_cmd(ViewportCommand::Minimized(true));
        }
    });
    layout.response.rect = rect;
    let _ = app;
}

fn toggle_max(ctx: &egui::Context) {
    let maximized = ctx.input(|i| i.viewport().maximized.unwrap_or(false));
    ctx.send_viewport_cmd(ViewportCommand::Maximized(!maximized));
}

fn handle_resize(ctx: &egui::Context) {
    let screen = ctx.screen_rect();
    let edge = 6.0;
    let Some(pos) = ctx.input(|i| i.pointer.hover_pos()) else {
        return;
    };

    let right = pos.x > screen.right() - edge;
    let bottom = pos.y > screen.bottom() - edge;

    if right && bottom {
        ctx.set_cursor_icon(CursorIcon::ResizeNwSe);
    } else if right {
        ctx.set_cursor_icon(CursorIcon::ResizeHorizontal);
    } else if bottom {
        ctx.set_cursor_icon(CursorIcon::ResizeVertical);
    }

    if (right || bottom) && ctx.input(|i| i.pointer.primary_down()) {
        let delta = ctx.input(|i| i.pointer.delta());
        let next = Vec2::new(
            if right {
                (screen.width() + delta.x).max(960.0)
            } else {
                screen.width()
            },
            if bottom {
                (screen.height() + delta.y).max(690.0)
            } else {
                screen.height()
            },
        );
        ctx.send_viewport_cmd(ViewportCommand::InnerSize(next));
    }
}

// -------------------------------------------------------------------- rail

fn rail(app: &mut App, ui: &mut Ui) {
    ui.add_space(20.0);
    ui.vertical_centered(|ui| {
        let (rect, _) = ui.allocate_exact_size(Vec2::splat(52.0), Sense::hover());
        paint_mark(app, ui, rect);
    });
    ui.add_space(28.0);

    // Centre the mode buttons under the mark: the indicator bar then sits on the rail's
    // left edge instead of at x = -11 (off-screen).
    ui.vertical_centered(|ui| {
        for mode in [SourceMode::Vpn, SourceMode::Proxy] {
            let active = app.source_mode() == mode;
            let (rect, response) =
                ui.allocate_exact_size(Vec2::new(RAIL_W - 22.0, 30.0), Sense::click());
            let painter = ui.painter();

            if active {
                painter.rect_filled(rect, 7.0_f32, Color32::from_rgb(0x12, 0x17, 0x1C));
                painter.rect_stroke(rect, 7.0_f32, Stroke::new(1.0_f32, HAIR_BRIGHT));
                let bar = egui::Rect::from_min_size(
                    egui::pos2(rect.left() - 11.0, rect.center().y - 7.0),
                    Vec2::new(2.0, 14.0),
                );
                painter.rect_filled(bar, 1.0_f32, ACCENT);
            } else if response.hovered() {
                painter.rect_filled(rect, 7.0_f32, Color32::from_rgb(0x0D, 0x11, 0x15));
            }

            painter.text(
                rect.center(),
                Align2::CENTER_CENTER,
                mode.label(),
                theme::mono(10.0),
                if active { ACCENT } else { MUTED },
            );

            if response.clicked() {
                app.cfg.source_mode = mode.as_str().to_string();
                let _ = app.cfg.save();
            }
            ui.add_space(6.0);
        }
    });

    ui.with_layout(Layout::bottom_up(Align::Center), |ui| {
        ui.add_space(16.0);
        if !app.elevated {
            ui.label(RichText::new("no admin").font(theme::mono(9.0)).color(BAD));
            ui.add_space(4.0);
        }
        ui.label(RichText::new("@amirmff").font(theme::mono(9.0)).color(DIM));
        ui.label(
            RichText::new(format!("v{}", env!("CARGO_PKG_VERSION")))
                .font(theme::mono(9.0))
                .color(DIM),
        );
    });
}

/// The mark: the Aelivrya logo (`assets/logo.png`, the same art as the app icon and the README
/// banner), drawn from a texture so every surface shows the same brand.
fn paint_mark(app: &App, ui: &Ui, rect: egui::Rect) {
    if let Some(texture) = &app.mark {
        ui.painter().image(
            texture.id(),
            rect,
            egui::Rect::from_min_max(egui::pos2(0.0, 0.0), egui::pos2(1.0, 1.0)),
            Color32::WHITE,
        );
        return;
    }

    // Fallback if the embedded PNG could not be decoded: a flat tile and tunnel arch.
    let painter = ui.painter();
    painter.rect_filled(rect, 11.0_f32, ACCENT.gamma_multiply(0.85));
    let c = rect.center();
    let span = rect.width() * 0.28;
    let mut arch = Vec::new();
    for step in 0..=26 {
        let angle = std::f32::consts::PI + std::f32::consts::PI * (step as f32 / 26.0);
        arch.push(c + Vec2::new(angle.cos() * span, angle.sin() * span) - Vec2::new(0.0, span * 0.15));
    }
    painter.add(Shape::line(arch, Stroke::new(span * 0.26, BG)));
    for side in [-1.0f32, 1.0] {
        let x = c.x + side * span;
        painter.line_segment(
            [
                egui::pos2(x, c.y - span * 0.15),
                egui::pos2(x, c.y + span * 0.62),
            ],
            Stroke::new(span * 0.26, BG),
        );
    }
}

// -------------------------------------------------------------------- main

fn main_area(app: &mut App, ui: &mut Ui) {
    backdrop(ui);
    ui.add_space(26.0);

    // header
    ui.horizontal(|ui| {
        ui.add_space(PAD);
        ui.vertical(|ui| {
            ui.label(RichText::new("Aelivrya").font(theme::font(22.0)).color(TEXT));
            ui.add_space(2.0);
            ui.label(
                RichText::new("VPN Share \u{00b7} your tunnel, everywhere")
                    .font(theme::font(11.0))
                    .color(MUTED),
            );
        });
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(PAD);
            if let Some(info) = app.alert.clone() {
                if ui
                    .button(RichText::new("Dismiss").font(theme::font(10.0)).color(BAD))
                    .clicked()
                {
                    app.alert = None;
                }
                ui.add_space(8.0);
                ui.label(RichText::new(info).font(theme::font(11.0)).color(BAD));
            }
        });
    });

    ui.add_space(18.0);
    ui.horizontal(|ui| {
        ui.add_space(PAD);
        hero(app, ui);
    });

    ui.add_space(22.0);
    ui.horizontal(|ui| {
        ui.add_space(PAD);
        form(app, ui);
    });
    ui.add_space(10.0);
}

/// A very low-contrast vertical gradient: the surface reads as lit rather than flat.
fn backdrop(ui: &mut Ui) {
    let rect = ui.max_rect();
    let top = Color32::from_rgb(0x0D, 0x10, 0x15);
    let bottom = BG;

    let mut mesh = egui::Mesh::default();
    for (pos, color) in [
        (rect.left_top(), top),
        (rect.right_top(), top),
        (rect.left_bottom(), bottom),
        (rect.right_bottom(), bottom),
    ] {
        mesh.vertices.push(egui::epaint::Vertex {
            pos,
            uv: egui::epaint::WHITE_UV,
            color,
        });
    }
    mesh.add_triangle(0, 1, 2);
    mesh.add_triangle(1, 3, 2);
    ui.painter().add(Shape::mesh(mesh));
}

fn state_color(state: &ShareState) -> Color32 {
    match state {
        ShareState::Stopped => MUTED,
        ShareState::Starting | ShareState::Stopping => WARN,
        ShareState::Running { .. } => OK,
        ShareState::Error(_) => BAD,
    }
}

fn hero(app: &mut App, ui: &mut Ui) {
    let state = app.state();
    let time = ui.ctx().input(|input| input.time) as f32;

    let (rect, _) = ui.allocate_exact_size(Vec2::splat(268.0), Sense::hover());
    dial(ui, rect, &state, time);
    ui.add_space(34.0);

    ui.vertical(|ui| {
        ui.horizontal(|ui| {
            let (dot, _) = ui.allocate_exact_size(Vec2::splat(9.0), Sense::hover());
            ui.painter().circle_filled(dot.center(), 4.0, state_color(&state));
            ui.add_space(10.0);
            ui.label(
                RichText::new(state.word())
                    .font(theme::font(34.0))
                    .color(TEXT),
            );
        });
        ui.add_space(2.0);

        let caption = match &state {
            ShareState::Stopped => "Pick a source and a hotspot adapter, then start.",
            ShareState::Starting => "Negotiating the hotspot\u{2026}",
            ShareState::Running { .. } => "Clients on this hotspot are routed through the tunnel.",
            ShareState::Stopping => "Tearing down the hotspot\u{2026}",
            ShareState::Error(message) => message,
        };
        ui.label(RichText::new(caption).font(theme::font(12.0)).color(SECOND));

        ui.add_space(20.0);
        telemetry_block(app, ui);

        ui.add_space(18.0);
        let running = matches!(state, ShareState::Running { .. });
        let busy = app.sharing.is_busy();
        let label = if running { "Stop sharing" } else { "Start sharing" };
        let button = egui::Button::new(
            RichText::new(label)
                .font(theme::font(13.0))
                .color(if running { BAD } else { BG }),
        )
        .min_size(Vec2::new(200.0, 40.0))
        .fill(if running {
            Color32::from_rgb(0x1C, 0x11, 0x14)
        } else {
            Color32::from_rgb(0xED, 0xEF, 0xF2)
        });

        if ui.add_enabled(!busy, button).clicked() {
            if running {
                app.stop();
            } else {
                app.start();
            }
        }
    });
}

/// Telemetry: fixed-width captions, right-aligned values, one hairline per row.
fn telemetry_block(app: &mut App, ui: &mut Ui) {
    let info = app.sharing.running_info();
    let width = 460.0;

    let source = match app.source_mode() {
        SourceMode::Vpn => app
            .source_adapter()
            .map(|a| a.name.clone())
            .unwrap_or_else(|| "\u{2014}".into()),
        SourceMode::Proxy => format!(
            "{}:{}",
            if app.cfg.proxy_host.is_empty() {
                "127.0.0.1"
            } else {
                &app.cfg.proxy_host
            },
            app.cfg.proxy_port
        ),
    };

    let hotspot = if info.hotspot_adapter.is_empty() {
        app.hotspot_adapter()
            .map(|a| a.name.clone())
            .unwrap_or_else(|| "Auto".into())
    } else {
        info.hotspot_adapter.clone()
    };

    let mut rows: Vec<(&str, String)> = vec![
        ("SOURCE", source),
        ("HOTSPOT", hotspot),
    ];
    if app.source_mode() == SourceMode::Proxy {
        // The address a phone has to be told. It is not obvious, so it belongs in telemetry.
        rows.push(("RELAY", format!("192.168.137.1:{}", app.relay_port())));
    }
    rows.extend([
        (
            "DEVICES",
            format!(
                "{} connected \u{00b7} {} blocked",
                app.clients.len(),
                app.blocked_ips.len()
            ),
        ),
    ]);

    if app.sharing.is_running() {
        let t = app.meter.traffic();
        rows.push((
            "DOWN",
            format!(
                "{}  \u{00b7}  {}",
                traffic::rate(t.rate_in),
                traffic::bytes(t.total_in)
            ),
        ));
        rows.push((
            "UP",
            format!(
                "{}  \u{00b7}  {}",
                traffic::rate(t.rate_out),
                traffic::bytes(t.total_out)
            ),
        ));
    }

    for (label, value) in rows {
        telemetry_row(ui, label, &value, width);
    }
}

fn telemetry_row(ui: &mut Ui, label: &str, value: &str, width: f32) {
    let (rect, _) = ui.allocate_exact_size(Vec2::new(width, ROW_H), Sense::hover());
    let painter = ui.painter();
    painter.text(
        rect.left_center(),
        Align2::LEFT_CENTER,
        label,
        theme::mono(9.0),
        MUTED,
    );
    painter.text(
        rect.right_center(),
        Align2::RIGHT_CENTER,
        value,
        theme::font(12.0),
        TEXT,
    );
    painter.line_segment(
        [
            egui::pos2(rect.left(), rect.bottom()),
            egui::pos2(rect.right(), rect.bottom()),
        ],
        Stroke::new(1.0_f32, HAIR),
    );
}

fn dial(ui: &mut Ui, rect: egui::Rect, state: &ShareState, time: f32) {
    let painter = ui.painter();
    let c = rect.center();
    let r = 124.0;
    let tint = state_color(state);

    // Soft glow: a fan whose alpha falls to zero well outside the ring, so no hard edge shows.
    let mut mesh = egui::Mesh::default();
    mesh.vertices.push(egui::epaint::Vertex {
        pos: c,
        uv: egui::epaint::WHITE_UV,
        color: Color32::from_rgba_unmultiplied(0xA7, 0x8B, 0xFA, 34),
    });
    let steps = 96u32;
    for step in 0..=steps {
        let angle = step as f32 / steps as f32 * std::f32::consts::TAU;
        mesh.vertices.push(egui::epaint::Vertex {
            pos: c + Vec2::new(angle.cos(), angle.sin()) * r * 1.32,
            uv: egui::epaint::WHITE_UV,
            color: Color32::TRANSPARENT,
        });
    }
    for step in 1..=steps {
        mesh.add_triangle(0, step, step + 1);
    }
    painter.add(egui::Shape::mesh(mesh));

    // bezel: dark rim, inner rim, and a specular highlight along the top
    painter.circle_filled(c, r + 6.0, Color32::from_rgb(0x0B, 0x0E, 0x12));
    painter.circle_stroke(c, r + 2.0, Stroke::new(2.0_f32, Color32::from_rgb(0x14, 0x19, 0x1F)));
    painter.circle_stroke(c, r, Stroke::new(1.0_f32, HAIR));

    let mut specular = Vec::new();
    for step in 0..=26 {
        let angle = std::f32::consts::PI * (1.06 + 0.88 * step as f32 / 26.0);
        specular.push(c + Vec2::new(angle.cos(), angle.sin()) * (r + 2.0));
    }
    painter.add(Shape::line(
        specular,
        Stroke::new(1.0_f32, Color32::from_rgb(0x2E, 0x37, 0x42)),
    ));

    // ticks: 60 marks, every fifth one longer and brighter
    for index in 0..60 {
        let angle = (index as f32 * 6.0 - 90.0).to_radians();
        let major = index % 5 == 0;
        let inner = r - if major { 16.0 } else { 9.0 };
        let outer = r - 3.0;
        let dir = Vec2::new(angle.cos(), angle.sin());
        painter.line_segment(
            [c + dir * inner, c + dir * outer],
            Stroke::new(
                if major { 1.6_f32 } else { 1.0_f32 },
                if major {
                    Color32::from_rgb(0x3A, 0x44, 0x51)
                } else {
                    Color32::from_rgb(0x22, 0x29, 0x32)
                },
            ),
        );
    }

    // state ring
    match state {
        ShareState::Running { .. } => {
            let pulse = 0.5 + 0.5 * (time * 1.6).sin();
            painter.circle_stroke(c, r, Stroke::new(1.6_f32 + pulse * 1.4, tint));
        }
        ShareState::Starting | ShareState::Stopping => {
            let start = (time * 260.0) % 360.0;
            let mut points = Vec::new();
            for step in 0..=44 {
                let angle = (start + 90.0 * step as f32 / 44.0).to_radians();
                points.push(c + Vec2::new(angle.cos(), angle.sin()) * r);
            }
            painter.add(Shape::line(points, Stroke::new(2.4_f32, tint)));
        }
        ShareState::Error(_) => {
            painter.circle_stroke(c, r, Stroke::new(2.0_f32, tint));
        }
        ShareState::Stopped => {
            painter.circle_stroke(c, r, Stroke::new(1.0_f32, HAIR_BRIGHT));
        }
    }

    // glyph: a tunnel mouth - wide arch, straight jambs, heavy stroke so it reads at a glance
    let span = 30.0;
    let lift = 16.0;
    let mut arch = Vec::new();
    for step in 0..=32 {
        let angle = std::f32::consts::PI + std::f32::consts::PI * (step as f32 / 32.0);
        arch.push(c + Vec2::new(angle.cos() * span, angle.sin() * span) - Vec2::new(0.0, lift));
    }
    painter.add(Shape::line(arch, Stroke::new(3.2_f32, tint)));
    for side in [-1.0f32, 1.0] {
        let x = c.x + side * span;
        painter.line_segment(
            [egui::pos2(x, c.y - lift), egui::pos2(x, c.y + span * 0.62)],
            Stroke::new(3.2_f32, tint),
        );
    }
    // a faint inner arch gives the mouth a little depth
    let mut inner = Vec::new();
    for step in 0..=26 {
        let angle = std::f32::consts::PI + std::f32::consts::PI * (step as f32 / 26.0);
        inner.push(
            c + Vec2::new(angle.cos() * (span - 9.0), angle.sin() * (span - 9.0))
                - Vec2::new(0.0, lift),
        );
    }
    painter.add(Shape::line(
        inner,
        Stroke::new(1.0_f32, tint.gamma_multiply(0.35)),
    ));

    painter.text(
        c + Vec2::new(0.0, 52.0),
        Align2::CENTER_CENTER,
        state.sub().to_uppercase(),
        theme::mono(9.0),
        if matches!(state, ShareState::Stopped) {
            DIM
        } else {
            tint
        },
    );
}

// -------------------------------------------------------------------- form

fn form(app: &mut App, ui: &mut Ui) {
    let total = ui.available_width() - PAD;
    let column = ((total - GUTTER * 2.0) / 3.0).max(180.0);

    let adapters: Vec<(String, String)> = app
        .adapters
        .iter()
        .map(|a| (a.guid.clone(), a.display()))
        .collect();
    let wifi: Vec<(String, String)> = app
        .wifi_adapters()
        .into_iter()
        .map(|a| {
            (
                a.guid.clone(),
                format!("{} [{}]", a.name, if a.up { "Up" } else { "Down" }),
            )
        })
        .collect();

    ui.horizontal_top(|ui| {
        // ---- SOURCE: where traffic leaves ----------------------------------
        column_block(ui, column, |ui| {
            caption(ui, "SOURCE \u{00b7} WHERE TRAFFIC LEAVES");
            match app.source_mode() {
                SourceMode::Vpn => {
                    control_cell(ui, column, |ui| {
                        select(
                            ui,
                            "source-vpn",
                            column,
                            &mut app.cfg.source_adapter_guid,
                            &adapters,
                            "Select a VPN adapter",
                        );
                    });
                }
                SourceMode::Proxy => {
                    control_cell(ui, column, |ui| {
                        ui.horizontal(|ui| {
                            let half = (column - 12.0) / 2.0;
                            ui.add(
                                egui::TextEdit::singleline(&mut app.cfg.proxy_host)
                                    .desired_width(half)
                                    .min_size(Vec2::new(0.0, CONTROL_H))
                                    .vertical_align(Align::Center)
                                    .font(theme::mono(11.0)),
                            );
                            let mut port = app.cfg.proxy_port.to_string();
                            if ui
                                .add(
                                    egui::TextEdit::singleline(&mut port)
                                        .desired_width(column - half - 10.0)
                                        .min_size(Vec2::new(0.0, CONTROL_H))
                                        .vertical_align(Align::Center)
                                        .font(theme::mono(11.0)),
                                )
                                .changed()
                            {
                                app.cfg.proxy_port =
                                    port.parse().unwrap_or(app.cfg.proxy_port);
                            }
                        });
                    });
                }
            }

            // Reserve the second row (caption + field) so this note lines up with the notes in
            // the other columns instead of floating next to the BAND caption.
            ui.add_space(ROW_GAP);
            caption(ui, " ");
            control_cell(ui, column, |_ui| {});
            match app.source_mode() {
                SourceMode::Vpn => hint(
                    ui,
                    column,
                    "Shares this adapter's own connection profile. If it is down, start the VPN first.",
                ),
                SourceMode::Proxy => hint(
                    ui,
                    column,
                    &format!(
                        "Clients set their HTTP proxy to 192.168.137.1:{}; traffic exits through the upstream proxy above.",
                        app.relay_port()
                    ),
                ),
            }
        });

        ui.add_space(GUTTER);

        // ---- HOTSPOT: the radio (adapter, then band) ------------------------
        column_block(ui, column, |ui| {
            caption(ui, "HOTSPOT \u{00b7} THE RADIO THAT BROADCASTS");
            let mut options = vec![(String::new(), "Auto (let Windows choose)".to_string())];
            options.extend(wifi.iter().cloned());
            control_cell(ui, column, |ui| {
                select(
                    ui,
                    "sink",
                    column,
                    &mut app.cfg.hotspot_adapter_guid,
                    &options,
                    "Auto",
                );
            });
            ui.add_space(ROW_GAP);
            caption(ui, "BAND");
            control_cell(ui, column, |ui| {
                select(
                    ui,
                    "band",
                    column,
                    &mut app.cfg.hotspot_band,
                    &[
                        ("2.4".to_string(), "2.4 GHz (recommended)".to_string()),
                        ("5".to_string(), "5 GHz".to_string()),
                        ("auto".to_string(), "Auto".to_string()),
                    ],
                    "2.4 GHz",
                );
            });
            hint(
                ui,
                column,
                "A chosen adapter must be the one Windows tethers on, or start fails.",
            );
        });

        ui.add_space(GUTTER);

        // ---- NETWORK: what clients join with (name first, then password) ----
        column_block(ui, column, |ui| {
            caption(ui, "NETWORK NAME");
            control_cell(ui, column, |ui| {
                ui.add(
                    egui::TextEdit::singleline(&mut app.cfg.hotspot_ssid)
                        .desired_width(column)
                        .min_size(Vec2::new(column, CONTROL_H))
                        .vertical_align(Align::Center)
                        .font(theme::font(12.0)),
                );
            });
            ui.add_space(ROW_GAP);
            caption(ui, "PASSWORD");
            control_cell(ui, column, |ui| {
                ui.horizontal(|ui| {
                    let field = column - 42.0;
                    ui.add(
                        egui::TextEdit::singleline(&mut app.cfg.hotspot_password)
                            .password(!app.show_password)
                            .hint_text("8+ characters")
                            .desired_width(field)
                            .min_size(Vec2::new(field, CONTROL_H))
                            .vertical_align(Align::Center)
                            .font(theme::font(12.0)),
                    );
                    let tip = if app.show_password {
                        "Hide password"
                    } else {
                        "Show password"
                    };
                    if eye_toggle(ui, app.show_password)
                        .on_hover_text(tip)
                        .clicked()
                    {
                        app.show_password = !app.show_password;
                    }
                });
            });
        });
    });
}

/// One quadratic Bézier, sampled into a polyline for the eye outline.
fn bezier(from: egui::Pos2, control: egui::Pos2, to: egui::Pos2) -> Vec<egui::Pos2> {
    (0..=12)
        .map(|step| {
            let t = step as f32 / 12.0;
            let u = 1.0 - t;
            egui::pos2(
                u * u * from.x + 2.0 * u * t * control.x + t * t * to.x,
                u * u * from.y + 2.0 * u * t * control.y + t * t * to.y,
            )
        })
        .collect()
}

/// Eye toggle for the password field: open eye (with pupil) when the password is visible, a
/// slashed eye when it is hidden. Painted rather than a font glyph so it stays crisp and matches
/// the instrument style. Sits in the same 29 px slot as every other control.
fn eye_toggle(ui: &mut Ui, visible: bool) -> Response {
    let (rect, response) = ui.allocate_exact_size(Vec2::new(34.0, CONTROL_H), Sense::click());
    let response = response.on_hover_cursor(CursorIcon::PointingHand);
    let color = if response.hovered() { TEXT } else { SECOND };
    let c = rect.center();
    let half_w = 8.5;
    let half_h = 4.6;
    let left = egui::pos2(c.x - half_w, c.y);
    let right = egui::pos2(c.x + half_w, c.y);
    let top = egui::pos2(c.x, c.y - half_h * 1.75);
    let bottom = egui::pos2(c.x, c.y + half_h * 1.75);

    let mut outline = bezier(left, top, right);
    outline.extend(bezier(right, bottom, left).into_iter().skip(1));

    let painter = ui.painter();
    if response.hovered() {
        painter.rect_filled(rect, 6.0_f32, HAIR);
    }
    painter.add(Shape::line(outline, Stroke::new(1.4_f32, color)));
    if visible {
        painter.circle_filled(c, 2.3, color);
    } else {
        painter.line_segment(
            [
                egui::pos2(c.x - 7.0, c.y + 6.8),
                egui::pos2(c.x + 7.0, c.y - 6.8),
            ],
            Stroke::new(1.6_f32, color),
        );
    }
    response
}

fn column_block(ui: &mut Ui, width: f32, add: impl FnOnce(&mut Ui)) {
    ui.allocate_ui_with_layout(
        Vec2::new(width, 0.0),
        Layout::top_down(Align::Min),
        |ui| {
            ui.set_width(width);
            add(ui);
        },
    );
}

fn caption(ui: &mut Ui, text: &str) {
    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), CAPTION_H), Sense::hover());
    ui.painter().text(
        rect.left_center(),
        Align2::LEFT_CENTER,
        text,
        theme::mono(9.0),
        MUTED,
    );
    ui.add_space(4.0);
}

fn hint(ui: &mut Ui, width: f32, text: &str) {
    ui.add_space(6.0);
    ui.allocate_ui_with_layout(
        Vec2::new(width, 0.0),
        Layout::top_down(Align::Min),
        |ui| {
            ui.set_width(width);
            ui.label(
                RichText::new(text)
                    .font(theme::font(9.0))
                    .color(DIM),
            );
        },
    );
}

fn control_cell(ui: &mut Ui, width: f32, add: impl FnOnce(&mut Ui)) {
    // Every field gets a slot of exactly CONTROL_H, whatever widget it holds: a ComboBox is a few
    // pixels taller than a TextEdit, and without this the following captions drifted apart
    // between columns. `set_min_height` expands the child's used rect to the slot height.
    ui.allocate_ui_with_layout(
        Vec2::new(width, CONTROL_H),
        Layout::top_down(Align::Min),
        |ui| {
            ui.set_width(width);
            ui.set_min_height(CONTROL_H);
            add(ui);
        },
    );
}

fn select(
    ui: &mut Ui,
    id: &str,
    width: f32,
    value: &mut String,
    options: &[(String, String)],
    empty: &str,
) {
    let selected = options
        .iter()
        .find(|(key, _)| key == value)
        .map(|(_, label)| label.clone())
        .unwrap_or_else(|| empty.to_string());

    egui::ComboBox::from_id_salt(id)
        .selected_text(selected)
        .width(width)
        .show_ui(ui, |ui| {
            for (key, label) in options {
                ui.selectable_value(value, key.clone(), label.clone());
            }
        });
}

// --------------------------------------------------------------------- log

fn log_strip(app: &mut App, ui: &mut Ui) {
    // Hairline on the strip's top edge, painted rather than allocated, so the row below can be
    // centred in the 44 px strip instead of being pushed against the window's bottom edge.
    let top = ui.cursor().top();
    let width = ui.available_width();
    ui.painter().rect_filled(
        egui::Rect::from_min_size(egui::pos2(ui.cursor().left(), top), Vec2::new(width, 1.0)),
        0.0_f32,
        HAIR,
    );
    ui.add_space(7.0);

    // A fixed 30 px row keeps the 29 px buttons and the log preview on one centre line.
    ui.allocate_ui_with_layout(
        Vec2::new(width, 30.0),
        Layout::left_to_right(Align::Center),
        |ui| {
        ui.add_space(PAD);

        let arrow = if app.log_open { "\u{25be}" } else { "\u{25b8}" };
        if ui
            .button(RichText::new(arrow).font(theme::mono(10.0)).color(MUTED))
            .clicked()
        {
            app.log_open = !app.log_open;
        }

        // One line of the latest *meaningful* output: DEBUG chatter is skipped, and the text is
        // clipped so it can never reach the actions on the right.
        let snapshot = app.log.snapshot();
        let last = snapshot
            .iter()
            .rev()
            .find(|line| !line.contains("DEBUG"))
            .cloned()
            .or_else(|| app.log.last())
            .unwrap_or_else(|| "no output yet".into());
        let mut preview: String = last.chars().take(64).collect();
        if last.chars().count() > 64 {
            preview.push_str("\u{2026}");
        }
        ui.label(
            RichText::new(format!("LOG   {preview}"))
                .font(theme::mono(10.0))
                .color(MUTED),
        );

        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            ui.add_space(PAD);
            ui.spacing_mut().item_spacing.x = 8.0;

            if ui.button(RichText::new("Traffic").font(theme::font(10.0))).clicked() {
                app.traffic_open = true;
            }
            if ui
                .button(RichText::new("Diagnostics").font(theme::font(10.0)))
                .clicked()
            {
                app.diagnostics_open = true;
            }
            if ui.button(RichText::new("Devices").font(theme::font(10.0))).clicked() {
                app.devices_open = true;
            }
            if ui.button(RichText::new("Save").font(theme::font(10.0))).clicked() {
                app.save();
            }
            if let Some(release) = app.update.clone() {
                let chip = egui::Button::new(
                    RichText::new(format!("UPDATE {}", release.version))
                        .font(theme::mono(9.0))
                        .color(BG),
                )
                .fill(ACCENT);
                if ui.add(chip).clicked() {
                    app.update_dialog = true;
                }
            }
        });
        },
    );

    if app.log_open {
        ui.add_space(4.0);
        egui::ScrollArea::vertical()
            .stick_to_bottom(true)
            .auto_shrink([false, false])
            .show(ui, |ui| {
                for line in app.log.snapshot() {
                    let tint = second_for(&line);
                    ui.label(RichText::new(line).font(theme::mono(10.0)).color(tint));
                }
            });
    }
}

/// Truncate to `width` characters with an ellipsis, so diagnostic columns stay aligned.
fn fit(text: &str, width: usize) -> String {
    if text.chars().count() <= width {
        text.to_string()
    } else {
        let mut out: String = text.chars().take(width.saturating_sub(1)).collect();
        out.push('\u{2026}');
        out
    }
}

fn second_for(line: &str) -> Color32 {
    if line.contains("ERROR") {
        BAD
    } else if line.contains("WARN") {
        WARN
    } else {
        Color32::from_rgb(0x8E, 0x97, 0xA3)
    }
}

// ----------------------------------------------------------------- windows

fn window_frame() -> egui::Frame {
    egui::Frame::none()
        .fill(Color32::from_rgb(0x0D, 0x11, 0x15))
        .stroke(Stroke::new(1.0_f32, HAIR_BRIGHT))
        .inner_margin(14.0)
}

fn devices_window(app: &mut App, ctx: &egui::Context) {
    let mut open = app.devices_open;
    egui::Window::new(RichText::new("Devices").color(TEXT).font(theme::font(17.0)))
        .open(&mut open)
        .resizable(true)
        .default_size([580.0, 440.0])
        .frame(window_frame())
        .show(ctx, |ui| {
            // egui windows size to their content; this floor keeps the dialog a proper size in
            // every state, including "no devices yet".
            ui.set_min_size(Vec2::new(552.0, 378.0));
            devices_body(app, ui);
        });
    app.devices_open = open;
}

fn devices_body(app: &mut App, ui: &mut Ui) {
    ui.horizontal(|ui| {
        // An inline label, not `caption()`: caption allocates the full remaining width, which
        // inside a horizontal row pushed every control out of the window.
        ui.label(RichText::new("LIMIT").font(theme::mono(9.0)).color(MUTED));
        let limit = ui.add(
            egui::TextEdit::singleline(&mut app.limit_text)
                .desired_width(34.0)
                .min_size(Vec2::new(34.0, 24.0))
                .vertical_align(Align::Center)
                .font(theme::mono(10.0)),
        );
        if limit.changed() {
            app.cfg.max_devices = app.limit_text.trim().parse().unwrap_or(0);
            let _ = app.cfg.save();
        }
        ui.add_space(4.0);
        let mut whitelist = app.cfg.whitelist_only;
        if ui
            .checkbox(
                &mut whitelist,
                RichText::new("Only listed MACs").font(theme::font(10.0)),
            )
            .changed()
        {
            app.cfg.whitelist_only = whitelist;
            let _ = app.cfg.save();
            app.enforce();
        }
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            if ui
                .button(RichText::new("Clear blocks").font(theme::font(10.0)))
                .clicked()
            {
                app.clear_blocks();
            }
            if ui
                .button(RichText::new("Apply").font(theme::font(10.0)))
                .clicked()
            {
                app.enforce();
            }
        });
    });

    ui.add_space(8.0);
    ui.label(
        RichText::new(format!(
            "{} connected \u{00b7} {} blocked",
            app.clients.len(),
            app.blocked_ips.len()
        ))
        .font(theme::mono(9.0))
        .color(MUTED),
    );
    ui.add_space(6.0);

    egui::CollapsingHeader::new(
        RichText::new("MAC lists")
            .font(theme::mono(9.0))
            .color(MUTED),
    )
    .id_salt("mac-lists")
    .show(ui, |ui| {
        caption(ui, "ALLOWED");
        let mut allowed = app.cfg.whitelist_macs.clone();
        if ui
            .add(
                egui::TextEdit::multiline(&mut allowed)
                    .desired_rows(2)
                    .desired_width(f32::INFINITY)
                    .font(theme::mono(10.0))
                    .hint_text("AA:BB:CC:DD:EE:FF, \u{2026}"),
            )
            .changed()
        {
            app.cfg.whitelist_macs = allowed;
            let _ = app.cfg.save();
            app.enforce();
        }
        caption(ui, "BANNED");
        let mut banned = app.cfg.banned_macs.clone();
        if ui
            .add(
                egui::TextEdit::multiline(&mut banned)
                    .desired_rows(2)
                    .desired_width(f32::INFINITY)
                    .font(theme::mono(10.0))
                    .hint_text("AA:BB:CC:DD:EE:FF, \u{2026}"),
            )
            .changed()
        {
            app.cfg.banned_macs = banned;
            let _ = app.cfg.save();
            app.enforce();
        }
    });

    ui.add_space(6.0);
    if app.clients.is_empty() {
        ui.label(
            RichText::new("No devices on the hotspot yet.")
                .font(theme::font(11.0))
                .color(MUTED),
        );
        return;
    }

    let mut action: Option<(String, DeviceAction)> = None;
    egui::ScrollArea::vertical()
        .auto_shrink([false, false])
        .show(ui, |ui| {
            for client in &app.clients {
                let mac = access::normalise_mac(&client.mac);
                let banned = access::parse_list(&app.cfg.banned_macs).contains(&mac);
                let kicked = app.kicked.contains(&mac);
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new("\u{25cf}")
                            .font(theme::font(8.0))
                            .color(if banned || kicked { BAD } else { OK }),
                    );
                    ui.label(
                        RichText::new(format!("{}   {}", client.ip, client.mac))
                            .font(theme::mono(10.0))
                            .color(TEXT),
                    );
                    if kicked {
                        ui.label(RichText::new("kicked").font(theme::mono(9.0)).color(WARN));
                    }
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if banned || kicked {
                            if ui.small_button("Allow").clicked() {
                                action = Some((client.mac.clone(), DeviceAction::Allow));
                            }
                        } else {
                            if ui.small_button("Ban").clicked() {
                                action = Some((client.mac.clone(), DeviceAction::Ban));
                            }
                            if ui.small_button("Kick").clicked() {
                                action = Some((client.mac.clone(), DeviceAction::Kick));
                            }
                        }
                    });
                });
            }
        });

    if let Some((mac, what)) = action {
        match what {
            DeviceAction::Kick => app.kick(&mac),
            DeviceAction::Ban => app.ban(&mac),
            DeviceAction::Allow => app.allow(&mac),
        }
    }
}

#[derive(Clone, Copy)]
enum DeviceAction {
    Kick,
    Ban,
    Allow,
}

fn diagnostics_window(app: &mut App, ctx: &egui::Context) {
    let mut open = app.diagnostics_open;
    egui::Window::new(
        RichText::new("Diagnostics")
            .color(TEXT)
            .font(theme::font(17.0)),
    )
    .open(&mut open)
    .resizable(true)
    .default_size([660.0, 480.0])
    .frame(window_frame())
    .show(ctx, |ui| {
        ui.set_min_size(Vec2::new(632.0, 420.0));
        ui.label(
            RichText::new(format!(
                "elevated {}   adapters {}   state {}",
                app.elevated,
                app.adapters.len(),
                app.state().word()
            ))
            .font(theme::mono(9.0))
            .color(MUTED),
        );
        ui.add_space(8.0);

        egui::ScrollArea::vertical()
            .auto_shrink([false, false])
            .show(ui, |ui| {
                for adapter in &app.adapters {
                    ui.label(
                        RichText::new(format!(
                            "{:<9} {:<26} {:<15} {}",
                            adapter.kind.label(),
                            fit(&adapter.name, 26),
                            adapter.ipv4.clone().unwrap_or_else(|| "-".into()),
                            if adapter.up { "up" } else { "down" }
                        ))
                        .font(theme::mono(9.0))
                        .color(if adapter.up { SECOND } else { DIM }),
                    );
                }
                ui.add_space(10.0);
                for line in app.log.snapshot().iter().rev().take(120).rev() {
                    let tint = second_for(line);
                    ui.label(RichText::new(line).font(theme::mono(9.0)).color(tint));
                }
            });
    });
    app.diagnostics_open = open;
}

fn traffic_window(app: &mut App, ctx: &egui::Context) {
    let mut open = app.traffic_open;
    egui::Window::new(RichText::new("Traffic").color(TEXT).font(theme::font(17.0)))
        .open(&mut open)
        .resizable(true)
        .default_size([560.0, 440.0])
        .frame(window_frame())
        .show(ctx, |ui| {
            ui.set_min_size(Vec2::new(532.0, 380.0));
            let t = app.meter.traffic().clone();
            if !t.sampled {
                ui.label(
                    RichText::new("Start sharing to measure traffic.")
                        .font(theme::font(11.0))
                        .color(MUTED),
                );
                return;
            }

            ui.horizontal(|ui| {
                traffic_stat(ui, "DOWN", traffic::rate(t.rate_in), traffic::bytes(t.total_in), OK);
                ui.add_space(36.0);
                traffic_stat(ui, "UP", traffic::rate(t.rate_out), traffic::bytes(t.total_out), ACCENT);
            });

            ui.add_space(14.0);
            sparkline(ui, &t.history_in, OK, "download");
            ui.add_space(12.0);
            sparkline(ui, &t.history_out, ACCENT, "upload");

            ui.add_space(10.0);
            ui.label(
                RichText::new(
                    "Totals are for the hotspot interface. Windows exposes no per-client byte \
                     counters, so per-device figures are not available.",
                )
                .font(theme::font(9.0))
                .color(DIM),
            );
        });
    app.traffic_open = open;
}

fn traffic_stat(ui: &mut Ui, label: &str, rate: String, total: String, color: Color32) {
    ui.vertical(|ui| {
        ui.label(RichText::new(label).font(theme::mono(9.0)).color(MUTED));
        ui.label(RichText::new(rate).font(theme::font(22.0)).color(color));
        ui.label(RichText::new(total).font(theme::mono(10.0)).color(SECOND));
    });
}

fn sparkline(ui: &mut Ui, data: &VecDeque<f32>, color: Color32, caption: &str) {
    ui.label(RichText::new(caption).font(theme::mono(9.0)).color(DIM));
    let height = 62.0;
    let width = ui.available_width();
    let (rect, _) = ui.allocate_exact_size(Vec2::new(width, height), Sense::hover());
    let painter = ui.painter_at(rect);
    painter.rect_filled(rect, 6.0_f32, Color32::from_rgb(0x0B, 0x0E, 0x12));

    for step in 1..4 {
        let y = rect.top() + rect.height() * step as f32 / 4.0;
        painter.line_segment(
            [egui::pos2(rect.left(), y), egui::pos2(rect.right(), y)],
            Stroke::new(1.0_f32, HAIR),
        );
    }

    if data.len() < 2 {
        return;
    }

    let peak = data.iter().cloned().fold(0.0f32, f32::max).max(1.0);
    let step = rect.width() / (data.len() - 1).max(1) as f32;
    let mut points = Vec::with_capacity(data.len());
    for (index, value) in data.iter().enumerate() {
        let x = rect.left() + index as f32 * step;
        let y = rect.bottom() - 4.0 - (value / peak) * (rect.height() - 8.0);
        points.push(egui::pos2(x, y));
    }

    let mut area = points.clone();
    area.push(egui::pos2(rect.right(), rect.bottom()));
    area.push(egui::pos2(rect.left(), rect.bottom()));
    painter.add(Shape::convex_polygon(
        area,
        color.gamma_multiply(0.18),
        Stroke::NONE,
    ));
    painter.add(Shape::line(points, Stroke::new(1.5_f32, color)));
}

fn update_window(app: &mut App, ctx: &egui::Context) {
    let Some(release) = app.update.clone() else {
        app.update_dialog = false;
        return;
    };

    let mut open = app.update_dialog;
    egui::Window::new(
        RichText::new(format!("Aelivrya {}", release.version))
            .color(TEXT)
            .font(theme::font(17.0)),
    )
    .open(&mut open)
    .resizable(true)
    .default_size([520.0, 380.0])
    .frame(window_frame())
    .show(ctx, |ui| {
        ui.set_min_size(Vec2::new(492.0, 320.0));
        ui.label(
            RichText::new(format!("you are running {}", env!("CARGO_PKG_VERSION")))
                .font(theme::mono(9.0))
                .color(MUTED),
        );
        ui.add_space(10.0);

        egui::ScrollArea::vertical()
            .max_height(220.0)
            .auto_shrink([false, false])
            .show(ui, |ui| {
                ui.label(
                    RichText::new(if release.notes.is_empty() {
                        "No release notes.".to_string()
                    } else {
                        release.notes.clone()
                    })
                    .font(theme::mono(10.0))
                    .color(SECOND),
                );
            });

        ui.add_space(10.0);
        if let Some(status) = &app.update_status {
            ui.label(RichText::new(status).font(theme::mono(9.0)).color(MUTED));
            ui.add_space(6.0);
        }

        ui.horizontal(|ui| {
            let busy = app.update_busy;
            let button = egui::Button::new(
                RichText::new("Download and restart")
                    .font(theme::font(12.0))
                    .color(BG),
            )
            .min_size(Vec2::new(190.0, 34.0))
            .fill(Color32::from_rgb(0xED, 0xEF, 0xF2));

            if ui.add_enabled(!busy, button).clicked() {
                app.begin_update();
            }
            if ui.button(RichText::new("Later").font(theme::font(11.0))).clicked() {
                app.update_dialog = false;
            }
        });

        ui.add_space(4.0);
        ui.label(
            RichText::new("github.com/amirmff/Aelivrya")
                .font(theme::mono(9.0))
                .color(DIM),
        );
    });
    app.update_dialog = open;
}
