//! Palette, typography and spacing for the instrument-panel look.

use egui::{Color32, FontFamily, FontId};

pub const BG: Color32 = Color32::from_rgb(0x0A, 0x0C, 0x0F);
pub const RAIL: Color32 = Color32::from_rgb(0x07, 0x09, 0x0B);
pub const PANEL: Color32 = Color32::from_rgb(0x0F, 0x13, 0x17);
pub const HAIR: Color32 = Color32::from_rgb(0x1A, 0x1F, 0x26);
pub const HAIR_BRIGHT: Color32 = Color32::from_rgb(0x24, 0x2B, 0x34);
pub const TEXT: Color32 = Color32::from_rgb(0xE8, 0xEA, 0xED);
pub const SECOND: Color32 = Color32::from_rgb(0x98, 0xA2, 0xAE);
pub const MUTED: Color32 = Color32::from_rgb(0x7C, 0x85, 0x90);
pub const DIM: Color32 = Color32::from_rgb(0x5A, 0x63, 0x6E);
pub const ACCENT: Color32 = Color32::from_rgb(0xA7, 0x8B, 0xFA);
pub const OK: Color32 = Color32::from_rgb(0x5B, 0xE3, 0xA6);
pub const WARN: Color32 = Color32::from_rgb(0xF2, 0xB4, 0x55);
pub const BAD: Color32 = Color32::from_rgb(0xF2, 0x68, 0x6B);

pub const TITLE_H: f32 = 40.0;
pub const RAIL_W: f32 = 86.0;
pub const PAD: f32 = 30.0;

pub fn font(size: f32) -> FontId {
    FontId::new(size, FontFamily::Proportional)
}

pub fn mono(size: f32) -> FontId {
    FontId::new(size, FontFamily::Monospace)
}

/// Load Segoe UI and Consolas from Windows so the port keeps the same voice as the Tk build.
pub fn install_fonts(ctx: &egui::Context) {
    let mut fonts = egui::FontDefinitions::default();

    for (key, candidates, family) in [
        (
            "segoe",
            &["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"][..],
            FontFamily::Proportional,
        ),
        (
            "consola",
            &["C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/cour.ttf"][..],
            FontFamily::Monospace,
        ),
    ] {
        let Some(bytes) = candidates.iter().find_map(|path| std::fs::read(path).ok()) else {
            continue;
        };
        fonts
            .font_data
            .insert(key.to_owned(), egui::FontData::from_owned(bytes));
        if let Some(list) = fonts.families.get_mut(&family) {
            list.insert(0, key.to_owned());
        }
    }

    ctx.set_fonts(fonts);
}

/// Dark, low-chrome widget styling so built-in controls sit inside the instrument.
pub fn install_style(ctx: &egui::Context) {
    let mut visuals = egui::Visuals::dark();
    visuals.panel_fill = BG;
    visuals.window_fill = BG;
    visuals.extreme_bg_color = PANEL;
    visuals.faint_bg_color = RAIL;
    visuals.window_stroke = egui::Stroke::new(1.0_f32, HAIR);
    visuals.widgets.noninteractive.bg_fill = BG;
    visuals.widgets.noninteractive.fg_stroke = egui::Stroke::new(1.0_f32, SECOND);
    visuals.widgets.inactive.bg_fill = PANEL;
    visuals.widgets.inactive.fg_stroke = egui::Stroke::new(1.0_f32, SECOND);
    visuals.widgets.inactive.weak_bg_fill = PANEL;
    visuals.widgets.hovered.bg_fill = HAIR_BRIGHT;
    visuals.widgets.hovered.fg_stroke = egui::Stroke::new(1.0_f32, TEXT);
    visuals.widgets.active.bg_fill = HAIR_BRIGHT;
    visuals.widgets.active.fg_stroke = egui::Stroke::new(1.0_f32, TEXT);
    visuals.selection.bg_fill = ACCENT.gamma_multiply(0.35);
    visuals.selection.stroke = egui::Stroke::new(1.0_f32, TEXT);
    ctx.set_visuals(visuals);

    let mut style = (*ctx.style()).clone();
    style.spacing.item_spacing = egui::vec2(8.0, 8.0);
    style.spacing.button_padding = egui::vec2(12.0, 6.0);
    style.spacing.interact_size.y = 28.0;
    ctx.set_style(style);
}
