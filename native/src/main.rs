#![windows_subsystem = "windows"]
use eframe::egui::*;
mod island;
use serde_json::{json, Value};
use std::{
    io::{self, BufRead, Write},
    sync::mpsc,
    thread,
    time::Duration,
};

const GOLD: Color32 = Color32::from_rgb(255, 205, 104);
const WHITE: Color32 = Color32::from_rgb(246, 246, 249);
const DIM: Color32 = Color32::from_rgb(160, 161, 174);
const LINE: Color32 = Color32::from_rgb(49, 49, 55);
const CARD: Color32 = Color32::from_rgb(21, 21, 25);
const DARK: Color32 = Color32::from_rgb(10, 10, 13);
const GREEN: Color32 = Color32::from_rgb(115, 228, 191);
fn send(data: Value) {
    let _ = writeln!(io::stdout().lock(), "{data}");
}
fn op(name: &str) {
    send(json!({"op":name}))
}
fn label(ui: &Ui, x: f32, y: f32, s: &str, size: f32, c: Color32) {
    ui.painter().text(
        pos2(x, y),
        Align2::LEFT_CENTER,
        s,
        FontId::proportional(size),
        c,
    );
}
fn box_at(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(w, h))
}
fn card(ui: &Ui, r: Rect, radius: u8, bg: Color32, edge: Color32) {
    ui.painter()
        .rect(r, radius, bg, Stroke::new(1_f32, edge), StrokeKind::Inside);
}
fn button(ui: &mut Ui, id: &str, r: Rect, s: &str, selected: bool) -> bool {
    let response = ui
        .interact(r, Id::new(id), Sense::click())
        .on_hover_cursor(CursorIcon::PointingHand);
    let h = ui
        .ctx()
        .animate_bool_with_time(response.id.with("hover"), response.hovered(), 0.14);
    let bg = if selected {
        island::ICE
    } else {
        CARD.lerp_to_gamma(Color32::from_gray(56), h)
    };
    card(ui, r, 10, bg, if selected { island::ICE } else { LINE });
    ui.painter().text(
        r.center(),
        Align2::CENTER_CENTER,
        s,
        FontId::proportional(14.),
        if selected { DARK } else { WHITE },
    );
    response.clicked()
}
fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn short(s: &str, n: usize) -> String {
    let mut a: String = s
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(n)
        .collect();
    if s.chars().count() > n {
        a.push('…')
    }
    a
}
#[derive(Clone, Copy, PartialEq)]
enum View {
    Idle,
    Entry,
    Home,
    Settings,
    Detail,
}
struct Shell {
    rx: mpsc::Receiver<Value>,
    view: View,
    state: Value,
    prefs: Value,
    preferred_name: String,
    rows: Value,
    devices: Value,
    planner: String,
    input: String,
    focus: bool,
    note: String,
    tab: usize,
    index: usize,
    sz: Vec2,
    last: Vec2,
    until: f64,
    details: bool,
}
impl Shell {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let mut style = (*cc.egui_ctx.style()).clone();
        style.visuals = Visuals::dark();
        style.visuals.selection.bg_fill = Color32::from_rgb(117, 82, 28);
        cc.egui_ctx.set_style(style);
        let (tx, rx) = mpsc::channel();
        let ctx = cc.egui_ctx.clone();
        thread::spawn(move || {
            for line in io::stdin().lock().lines().map_while(Result::ok) {
                if let Ok(data) = serde_json::from_str::<Value>(&line) {
                    if tx.send(data).is_err() {
                        return;
                    }
                    ctx.request_repaint();
                }
            }
            ctx.send_viewport_cmd(ViewportCommand::Close);
        });
        Self::with_receiver(rx)
    }
    fn with_receiver(rx: mpsc::Receiver<Value>) -> Self {
        Self {
            rx,
            view: View::Idle,
            state: Value::Null,
            prefs: Value::Null,
            preferred_name: String::new(),
            rows: Value::Null,
            devices: Value::Null,
            planner: String::new(),
            input: String::new(),
            focus: false,
            note: String::new(),
            tab: 0,
            index: 0,
            sz: island::REST,
            last: Vec2::ZERO,
            until: 0.,
            details: false,
        }
    }
    fn change(&mut self, v: View) {
        self.view = v;
        self.details = false;
        self.until = 0.;
        self.note.clear();
        self.focus = v == View::Entry;
        if matches!(v, View::Home | View::Settings) {
            op("refresh")
        }
    }
    fn active(&self) -> bool {
        self.state["active"] == true
    }
    fn busy(&self) -> bool {
        self.state["busy"] == true
    }
    fn input(&mut self, ui: &mut Ui, r: Rect) {
        card(ui, r, 17, CARD, LINE);
        let field = ui.put(
            box_at(r.left() + 16., r.center().y - 11., r.width() - 173., 26.),
            TextEdit::singleline(&mut self.input)
                .id(Id::new("command"))
                .frame(false)
                .font(FontId::proportional(16.))
                .text_color(WHITE)
                .hint_text("Ask Shadow…")
                .desired_width(r.width() - 173.),
        );
        if self.focus {
            ui.ctx().send_viewport_cmd(ViewportCommand::Focus);
            field.request_focus();
            self.focus = false;
        }
        if button(
            ui,
            "mic",
            box_at(r.right() - 149., r.center().y - 17., 76., 34.),
            if self.active() { "Mute" } else { "Voice" },
            self.active(),
        ) {
            op("mic")
        }
        let run = button(
            ui,
            "run",
            box_at(r.right() - 66., r.center().y - 17., 56., 34.),
            "Run",
            true,
        );
        if (run || (field.lost_focus() && ui.input(|i| i.key_pressed(Key::Enter))))
            && !self.input.trim().is_empty()
            && !self.busy()
        {
            send(json!({"op":"run","text":self.input.trim()}));
            self.input.clear();
            self.change(View::Idle);
        }
    }
    fn desk(&mut self, ui: &mut Ui, r: Rect, t: f32) {
        let (w, h) = (r.width(), r.height());
        card(ui, r, 20, DARK, LINE);
        ui.painter().rect_filled(
            box_at(1., 1., 217., h - 2.),
            18,
            Color32::from_rgb(16, 16, 20),
        );
        island::mark(ui.painter(), pos2(36., 41.), 34.);
        label(ui, 67., 34., "Shadow", 22., WHITE);
        label(ui, 68., 57., "Antigravity", 13., DIM);
        for (i, title) in ["Timeline", "Settings"].iter().enumerate() {
            let view = if i == 0 { View::Home } else { View::Settings };
            if button(
                ui,
                title,
                box_at(16., 94. + 46. * i as f32, 186., 38.),
                title,
                view == self.view,
            ) {
                self.change(view)
            }
        }
        label(ui, 22., 214., "RECENT TASKS", 11., DIM);
        for i in 0..((h - 315.) / 38.) as usize {
            if self.rows[i].is_null() {
                break;
            }
            let rect = box_at(14., 236. + i as f32 * 38., 190., 34.);
            let b = ui
                .interact(rect, Id::new(("history", i)), Sense::click())
                .on_hover_cursor(CursorIcon::PointingHand);
            if b.hovered() {
                ui.painter().rect_filled(rect, 8, LINE);
            }
            label(
                ui,
                22.,
                rect.center().y,
                &short(text(&self.rows[i]["title"]), 21),
                13.,
                WHITE,
            );
            if b.clicked() {
                self.index = i;
                self.change(View::Detail)
            }
        }
        if button(
            ui,
            "shortcut",
            box_at(16., h - 66., 186., 43.),
            "Ctrl + Shift + Space",
            self.active(),
        ) {
            op("mic")
        }
        let x = 248.;
        let width = w - x - 30.;
        let drag = ui.interact(
            box_at(x, 2., width - 120., 54.),
            Id::new("drag"),
            Sense::drag(),
        );
        if drag.drag_started() {
            ui.ctx().send_viewport_cmd(ViewportCommand::StartDrag);
        }
        if button(
            ui,
            "minimize",
            box_at(w - 108., 17., 76., 32.),
            "Island",
            false,
        ) {
            self.change(View::Idle)
        }
        match self.view {
            View::Settings => self.settings(ui, x, width, h),
            View::Detail => {
                label(ui, x, 42., "Task details", 24., WHITE);
                let row = &self.rows[self.index];
                label(ui, x, 91., text(&row["status"]), 15., island::ICE);
                ui.scope_builder(
                    UiBuilder::new().max_rect(box_at(x, 130., width, h - 165.)),
                    |ui| {
                        ScrollArea::vertical().show(ui, |ui| {
                            ui.label(RichText::new(text(&row["title"])).size(22.).color(WHITE));
                            ui.add_space(20.);
                            ui.label(RichText::new(text(&row["detail"])).size(16.).color(DIM));
                        });
                    },
                );
            }
            _ => {
                let c = pos2(x + width / 2., h * 0.4);
                for i in 0..36 {
                    let a = i as f32 / 36.;
                    let pts = (0..121)
                        .map(|j| {
                            let q = j as f32 / 60. - 1.;
                            let envelope = (1. - q * q).powi(2);
                            c + vec2(
                                q * width * 0.43,
                                envelope * (q * 6. + t * 1.4 + a * 3.).sin() * 62. * (q * 4.).sin(),
                            )
                        })
                        .collect();
                    ui.painter().add(Shape::line(
                        pts,
                        Stroke::new(
                            1_f32,
                            Color32::from_rgba_unmultiplied(255, 155 + (a * 90.) as u8, 96, 75),
                        ),
                    ));
                }
                ui.painter().circle_filled(c, 35., CARD);
                island::mark(ui.painter(), c, 44.);
                for (dy, msg, size, col) in [
                    (99., "What can I do for you?", 30., WHITE),
                    (
                        139.,
                        "Type below or press Ctrl + Shift + Space to speak",
                        15.,
                        DIM,
                    ),
                ] {
                    ui.painter().text(
                        c + vec2(0., dy),
                        Align2::CENTER_CENTER,
                        msg,
                        FontId::proportional(size),
                        col,
                    );
                }
                let msg = if self.busy() {
                    text(&self.state["step"])
                } else {
                    text(&self.state["voice"])
                };
                label(
                    ui,
                    x,
                    h - 125.,
                    &short(if msg.is_empty() { "Ready" } else { msg }, 54),
                    14.,
                    island::ICE,
                );
                if self.busy() {
                    if button(
                        ui,
                        "stop",
                        box_at(w - 145., h - 96., 110., 44.),
                        "Stop task",
                        true,
                    ) {
                        op("cancel")
                    }
                } else {
                    self.input(ui, box_at(x, h - 96., width, 64.));
                }
            }
        }
    }
    fn settings(&mut self, ui: &mut Ui, x: f32, w: f32, h: f32) {
        label(ui, x, 40., "Settings", 26., WHITE);
        label(ui, x, 73., "Make Shadow work for you on this PC.", 15., DIM);
        let step = w / 3.;
        for (i, s) in ["Voice", "Controls", "Model"].iter().enumerate() {
            if button(
                ui,
                &format!("tab{i}"),
                box_at(x + i as f32 * step, 105., step - 5., 36.),
                s,
                self.tab == i,
            ) {
                self.tab = i;
                self.note.clear();
            }
        }
        let l = x + 20.;
        card(
            ui,
            box_at(x, 163., w, if self.tab == 0 { 338. } else { 302. }),
            17,
            CARD,
            LINE,
        );
        match self.tab {
            0 => {
                label(ui, l, 192., "Microphone", 18., WHITE);
                let meter = box_at(l + 109., 190., 78., 5.);
                ui.painter().rect_filled(meter, 3, LINE);
                let peak = self.state["level"].as_f64().unwrap_or_default() as f32;
                ui.painter().rect_filled(
                    box_at(meter.left(), meter.top(), peak * meter.width(), 5.),
                    3,
                    GREEN,
                );
                let device = text(&self.prefs["voice_device"]).to_owned();
                let name = if device.is_empty() {
                    "System default"
                } else {
                    &device
                };
                ui.scope_builder(
                    UiBuilder::new().max_rect(box_at(l + 94., 209., w - 275., 30.)),
                    |ui| {
                        ComboBox::from_id_salt("device")
                            .width((w - 280.).min(330.))
                            .selected_text(short(name, 30))
                            .show_ui(ui, |ui| {
                                ui.selectable_value(
                                    &mut self.prefs["voice_device"],
                                    json!(""),
                                    "System default",
                                );
                                for d in self.devices.as_array().into_iter().flatten() {
                                    ui.selectable_value(
                                        &mut self.prefs["voice_device"],
                                        d.clone(),
                                        text(d),
                                    );
                                }
                            });
                    },
                );
                label(
                    ui,
                    l,
                    220.,
                    if self.state["ready"] == true {
                        "Listening"
                    } else if self.active() {
                        "Starting"
                    } else {
                        "Muted"
                    },
                    14.,
                    if self.active() { GREEN } else { DIM },
                );
                if button(
                    ui,
                    "listen",
                    box_at(x + w - 145., 186., 122., 36.),
                    if self.active() {
                        "Mute"
                    } else {
                        "Start listening"
                    },
                    false,
                ) {
                    op("mic")
                }
                label(ui, l, 262., "Voice recognition", 15., WHITE);
                for (i, (v, s)) in [
                    ("owner", "Only me"),
                    ("anyone", "Any voice"),
                    ("off", "Off"),
                ]
                .iter()
                .enumerate()
                {
                    if button(
                        ui,
                        v,
                        box_at(l + i as f32 * 106., 282., 100., 34.),
                        s,
                        self.prefs["voice_input"] == *v,
                    ) {
                        self.prefs["voice_input"] = json!(v)
                    }
                }
                if self.prefs["voice_input"] == "owner" {
                    if button(
                        ui,
                        "recal",
                        box_at(x + w - 142., 282., 120., 34.),
                        "Recalibrate",
                        false,
                    ) {
                        send(json!({"op":"recalibrate","preferred_name":self.preferred_name}));
                    }
                } else if self.prefs["voice_input"] == "anyone" {
                    label(
                        ui,
                        l,
                        337.,
                        "Anyone nearby can control Shadow while listening.",
                        13.,
                        island::ICE,
                    );
                }
                label(ui, l, 373., "Spoken answers", 15., WHITE);
                for (i, (v, s)) in [
                    ("supertonic", "Supertonic"),
                    ("windows", "Windows"),
                    ("off", "Text only"),
                ]
                .iter()
                .enumerate()
                {
                    if button(
                        ui,
                        &format!("voice{i}"),
                        box_at(l + i as f32 * 130., 396., 124., 36.),
                        s,
                        self.prefs["answer_voice"] == *v,
                    ) {
                        self.prefs["answer_voice"] = json!(v)
                    }
                }
                label(ui, l, 467., "What should I call you?", 15., WHITE);
                ui.put(
                    box_at(l + 184., 451., (w - 228.).min(300.), 32.),
                    TextEdit::singleline(&mut self.preferred_name)
                        .char_limit(32)
                        .margin(Margin::symmetric(10, 6))
                        .font(FontId::proportional(15.))
                        .hint_text("No name"),
                );
            }
            1 => {
                for (i, (k, title)) in [
                    ("pii_redaction_enabled", "Mask sensitive screen text"),
                    ("visual_thinking_enabled", "Show visual feedback"),
                ]
                .iter()
                .enumerate()
                {
                    let y = 204. + i as f32 * 60.;
                    label(ui, l, y, title, 16., WHITE);
                    let on = self.prefs[*k] == true;
                    if button(
                        ui,
                        k,
                        box_at(x + w - 100., y - 16., 76., 32.),
                        if on { "On" } else { "Off" },
                        on,
                    ) {
                        self.prefs[*k] = json!(!on)
                    }
                }
                label(ui, l, 333., "Command island     Ctrl + Space", 16., DIM);
                label(
                    ui,
                    l,
                    378.,
                    "Microphone              Ctrl + Shift + Space",
                    16.,
                    DIM,
                );
                label(ui, l, 423., "Collapse                    Esc", 16., DIM);
            }
            _ => {
                label(ui, l, 199., "Speech model", 17., DIM);
                let engine = text(&self.state["engine"]);
                label(
                    ui,
                    l,
                    235.,
                    if engine == "Parakeet" {
                        "Parakeet · local fallback"
                    } else {
                        "Cohere Transcribe 2 Nano"
                    },
                    23.,
                    WHITE,
                );
                label(
                    ui,
                    l,
                    272.,
                    &format!("On this PC   /   {engine}"),
                    15.,
                    island::ICE,
                );
                label(ui, l, 337., "Planning provider", 16., DIM);
                label(ui, l, 375., "Google Antigravity", 21., WHITE);
                label(ui, l, 412., &self.planner, 15., DIM);
            }
        }
        let info = match text(&self.state["engine"]) {
            "Parakeet" => "Parakeet  /  Install Cohere Nano to switch engines".to_owned(),
            s => format!("Cohere Transcribe 2 Nano   /   {s}"),
        };
        label(
            ui,
            x,
            if self.tab == 0 { 516. } else { 492. },
            &short(
                if self.note.is_empty() {
                    &info
                } else {
                    &self.note
                },
                55,
            ),
            14.,
            island::ICE,
        );
        if button(
            ui,
            "more",
            box_at(x, h - 70., 174., 40.),
            "More settings ↗",
            false,
        ) {
            op("settings")
        }
        if button(
            ui,
            "save",
            box_at(x + w - 116., h - 70., 116., 40.),
            "Save",
            true,
        ) {
            self.prefs["preferred_name"] = json!(self.preferred_name);
            send(json!({"op":"save","preferences":self.prefs}));
        }
    }
}
impl eframe::App for Shell {
    fn clear_color(&self, _: &Visuals) -> [f32; 4] {
        [0.; 4]
    }
    fn update(&mut self, ctx: &Context, _: &mut eframe::Frame) {
        while let Ok(v) = self.rx.try_recv() {
            if !v["state"].is_null() {
                if self.state["busy"] == true && v["state"]["busy"] != true {
                    self.until = ctx.input(|i| i.time) + 1.5;
                    self.details = false;
                }
                if v["state"]["waiting"] == true {
                    self.details = false;
                }
                self.state = v["state"].clone();
            }
            if v["toggle"] == true {
                self.change(if self.view == View::Idle {
                    View::Entry
                } else {
                    View::Idle
                })
            }
            match text(&v["view"]) {
                "answer"
                    if self.view == View::Idle
                        || self.input.is_empty() && self.view == View::Entry =>
                {
                    self.change(View::Idle)
                }
                "settings" => self.change(View::Settings),
                "timeline" => self.change(View::Home),
                _ => {}
            }
            if let Some(n) = v["note"].as_str() {
                self.note = n.into();
            }
            if v["history"].is_array() {
                self.rows = v["history"].clone();
                self.devices = v["devices"].clone();
                self.prefs = v["preferences"].clone();
                self.preferred_name = text(&self.prefs["preferred_name"]).to_owned();
                self.planner = text(&v["planner"]).to_string();
            }
        }
        let (now, screen, hover, esc, dt) = ctx.input(|i| {
            (
                i.time,
                i.viewport().monitor_size.unwrap_or(vec2(1440., 900.)),
                i.pointer.hover_pos().is_some(),
                i.key_pressed(Key::Escape),
                i.stable_dt,
            )
        });
        if ctx.input(|i| i.modifiers.ctrl && i.key_pressed(Key::Comma)) {
            self.change(View::Settings);
        }
        if ctx.input(|i| i.modifiers.ctrl && i.key_pressed(Key::T)) {
            self.change(View::Home);
        }
        if esc {
            self.change(View::Idle)
        }

        let moving = self.state["motion"] != false;
        let t = if moving { now as f32 } else { 0. };
        let desk = matches!(self.view, View::Settings | View::Home | View::Detail);
        let dim = if desk {
            vec2(
                (screen.x - 48.).clamp(800., 1120.),
                (screen.y - 74.).clamp(585., 720.),
            )
        } else {
            self.dimensions(now)
        };
        let switched = (self.sz.y > 300.) != desk;
        if switched || !moving {
            self.sz = dim
        } else {
            self.sz += (dim - self.sz) * (1. - (-dt.min(0.04) * 20.).exp());
        }
        if (self.sz - dim).length() < 1. {
            self.sz = dim
        }
        let size = self.sz.round();
        if size != self.last {
            ctx.send_viewport_cmd(ViewportCommand::InnerSize(size));
            ctx.send_viewport_cmd(ViewportCommand::OuterPosition(pos2(
                (screen.x - size.x) * 0.5,
                if desk { (screen.y - size.y) * 0.46 } else { 0. },
            )));
            ctx.send_viewport_cmd(ViewportCommand::WindowLevel(if desk {
                WindowLevel::Normal
            } else {
                WindowLevel::AlwaysOnTop
            }));
            self.last = size;
        }
        CentralPanel::default().frame(Frame::NONE).show(ctx, |ui| {
            let r = ui.max_rect();
            if desk && r.height() > 500. {
                self.desk(ui, r, t)
            } else if !desk && r.height() < 200. {
                self.island(ui, r, t)
            }
        });
        ctx.request_repaint_after(Duration::from_millis(if size != dim {
            1
        } else if self.wide(now) || desk || hover || self.active() {
            14
        } else {
            34
        }));
    }
}
fn main() -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: ViewportBuilder::default()
            .with_title("Shadow Island")
            .with_inner_size(island::REST)
            .with_decorations(false)
            .with_transparent(true)
            .with_active(false)
            .with_always_on_top()
            .with_resizable(false),
        persist_window: false,
        ..Default::default()
    };
    eframe::run_native(
        "Shadow Island",
        options,
        Box::new(|cc| Ok(Box::new(Shell::new(cc)))),
    )
}
