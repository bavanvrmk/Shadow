use super::*;

pub const REST: Vec2 = vec2(166., 29.);
pub const ICE: Color32 = Color32::from_rgb(148, 226, 255);
const INK: Color32 = Color32::from_rgb(217, 233, 247);

// The Shadow monogram and gold corner from the web workspace.
pub fn mark(p: &Painter, center: Pos2, side: f32) {
    let area = Rect::from_center_size(center, Vec2::splat(side));
    p.rect_filled(area, (side / 4.).round() as u8, ICE);
    let at = center - vec2(side * 0.045, side * 0.035);
    for dx in [0., side * 0.026] {
        p.text(
            at + vec2(dx, 0.),
            Align2::CENTER_CENTER,
            "S",
            FontId::proportional(side * 0.83),
            DARK,
        );
    }
    let corner =
        Rect::from_center_size(center + Vec2::splat(side * 0.30), Vec2::splat(side * 0.21));
    p.rect_filled(corner.expand(0.85), 2, DARK);
    p.rect_filled(corner, 1, GOLD);
}

fn spectrum(p: &Painter, c: Pos2, t: f32, level: f32, count: i32) {
    for i in -count..=count {
        let q = i as f32 / count as f32;
        let envelope = (1. - q * q).powi(2);
        let h = 1.
            + level
                * envelope
                * (6. + 2.1 * (t * 9. + q * 5.).sin() + 1.6 * (t * 14. - q * 4.).cos());
        let x = c.x + i as f32 * 3.;
        p.line_segment(
            [pos2(x, c.y - h), pos2(x, c.y + h)],
            Stroke::new(1.45_f32, INK.gamma_multiply(0.56 + 0.44 * envelope)),
        );
    }
}

fn hit(ui: &mut Ui, r: Rect, id: &str) -> bool {
    let res = ui
        .interact(r, Id::new(id), Sense::click())
        .on_hover_cursor(CursorIcon::PointingHand);
    let glow = ui
        .ctx()
        .animate_bool_with_time(res.id.with("lit"), res.hovered(), 0.09);
    ui.painter().circle_filled(
        r.center(),
        if res.is_pointer_button_down_on() {
            10.
        } else {
            13.
        },
        Color32::from_white_alpha((glow * 32.) as u8),
    );
    res.clicked()
}

fn important(word: &str) -> bool {
    let key = word
        .trim_matches(|c: char| !c.is_alphanumeric())
        .to_lowercase();
    word.chars().any(|c| c.is_ascii_digit())
        || matches!(
            key.as_str(),
            "today"
                | "tomorrow"
                | "am"
                | "pm"
                | "a.m"
                | "p.m"
                | "cancelled"
                | "canceled"
                | "rescheduled"
                | "postponed"
                | "deadline"
                | "due"
                | "urgent"
                | "important"
                | "room"
                | "monday"
                | "tuesday"
                | "wednesday"
                | "thursday"
                | "friday"
                | "saturday"
                | "sunday"
        )
}

fn captions(ui: &mut Ui, r: Rect, state: &Value) {
    let words = text(&state["caption"]);
    let current = state["word"].as_u64().unwrap_or_default() as usize;
    let mut job = text::LayoutJob::default();
    job.wrap.max_width = r.width() - 44.;
    job.halign = Align::Center;
    for (i, word) in words.split_whitespace().enumerate() {
        let color = if important(word) {
            GOLD
        } else if i == current {
            ICE
        } else {
            WHITE
        };
        let style = TextFormat {
            font_id: FontId::proportional(18.),
            color,
            underline: if i == current {
                Stroke::new(1.6_f32, ICE)
            } else {
                Stroke::NONE
            },
            ..Default::default()
        };
        if i > 0 {
            job.append(
                " ",
                0.,
                TextFormat::simple(FontId::proportional(18.), WHITE),
            );
        }
        job.append(word, 0., style);
    }
    let p = ui.painter().with_clip_rect(r);
    let line = p.layout_job(job);
    let y = 42. + (60. - line.size().y).max(0.) / 2.;
    p.line_segment(
        [pos2(18., 38.), pos2(r.width() - 18., 38.)],
        Stroke::new(1_f32, LINE),
    );
    p.galley(pos2(r.center().x, y), line, WHITE);
    if ui
        .interact(
            box_at(0., 40., r.width(), r.height() - 40.),
            Id::new("caption"),
            Sense::click(),
        )
        .on_hover_cursor(CursorIcon::PointingHand)
        .clicked()
    {
        op("read")
    }
}

impl Shell {
    pub fn wide(&self, now: f64) -> bool {
        self.details
            || self.busy()
            || self.state["hint"] == true
            || self.state["talking"] == true
            || self.state["hearing"] == true
            || !text(&self.state["step"]).is_empty()
            || now < self.until
    }
    pub fn dimensions(&self, now: f64) -> Vec2 {
        if self.view == View::Entry {
            return vec2(556., 50.);
        }
        if self.details {
            return vec2(478., 132.);
        }
        if self.state["talking"] == true {
            return vec2(532., 108.);
        }
        if self.state["preview"] == true {
            return vec2(604., 41.);
        }
        if self.wide(now) {
            vec2(376., 39.)
        } else {
            REST
        }
    }
    pub fn island(&mut self, ui: &mut Ui, r: Rect, t: f32) {
        let w = r.width();
        let now = ui.input(|i| i.time);
        let p = ui.painter().clone();
        let radius = CornerRadius {
            nw: 0,
            ne: 0,
            sw: 13,
            se: 13,
        };
        p.rect_filled(r, radius, Color32::from_rgba_unmultiplied(7, 11, 17, 244));
        let a = ((w - REST.x) / 205.).clamp(0., 1.);
        let y = 14.5 + a * 5.;
        mark(&p, pos2(19., y), 18.);
        if self.view == View::Entry && w > 495. {
            self.input(ui, box_at(36., 4., w - 80., 42.));
            if button(ui, "menu", box_at(w - 40., 8., 34., 32.), "•••", false) {
                self.change(View::Home)
            }
            return;
        }
        let speaking = self.state["talking"] == true;
        let hearing = self.state["hearing"] == true;
        let level = self.state["level"].as_f64().unwrap_or_default() as f32;
        let activity = if speaking {
            0.95
        } else {
            level.sqrt().clamp(0., 1.)
        };
        let meter = ui
            .ctx()
            .animate_value_with_time(Id::new("meter"), activity, 0.085);
        let stop = self.busy() || self.state["answer"] == true;
        let wide = self.wide(now);
        let show_details = self.details && r.height() > 50.;
        if a < 1. {
            let mut idle = p.clone();
            idle.set_opacity((1. - a * 1.5).max(0.));
            spectrum(
                &idle,
                pos2(REST.x / 2. - a * 35., y),
                t,
                meter.max(if self.active() { 0.09 } else { 0. }),
                8,
            );
            if self.active() {
                idle.circle_filled(pos2(w - 18., y), 2.5, ICE);
            }
        }
        if a > 0.38 {
            ui.set_opacity(((a - 0.38) / 0.62).min(1.));
            let p = ui.painter().clone();
            let step = text(&self.state["step"]);
            let voice = text(&self.state["voice"]);
            let reply = text(&self.state["reply"]);
            let title = text(&self.state["command"]);
            let (phase, message) = if self.state["hint"] == true {
                ("Voice", voice)
            } else if hearing {
                ("Listening", voice)
            } else if speaking {
                ("Speaking", reply)
            } else if self.busy() {
                (
                    if self.state["waiting"] == true {
                        "Waiting"
                    } else {
                        "Thinking"
                    },
                    step,
                )
            } else if !step.is_empty() {
                ("Done", step)
            } else if self.state["answer"] == true {
                ("Done", reply)
            } else if self.active() {
                (
                    "Listening",
                    if self.state["ready"] == true {
                        ""
                    } else {
                        voice
                    },
                )
            } else {
                ("Muted", "")
            };
            if show_details {
                spectrum(&p, pos2(66., y), t, meter.max(0.4), 9);
                label(
                    ui,
                    111.,
                    y,
                    &short(if title.is_empty() { message } else { title }, 38),
                    14.,
                    INK,
                );
            } else {
                let c = pos2(48., y);
                match phase {
                    "Thinking" => {
                        for i in 0..3 {
                            let k = i as f32;
                            p.circle_filled(
                                c + vec2(6. * (k - 1.), 0.),
                                2.,
                                ICE.gamma_multiply(0.63 + 0.37 * (t * 7. - k * 1.2).sin()),
                            );
                        }
                    }
                    "Done" => {
                        p.circle_filled(c, 8., Color32::from_rgb(38, 66, 83));
                        p.add(Shape::line(
                            vec![c + vec2(-3., 0.), c + vec2(-1., 2.5), c + vec2(4., -3.)],
                            Stroke::new(1.6_f32, ICE),
                        ));
                    }
                    "Speaking" => spectrum(&p, c, t, meter, 4),
                    _ => {
                        p.circle_stroke(
                            c,
                            6.5 + 1.5 * (t * 4.).sin(),
                            Stroke::new(1_f32, ICE.gamma_multiply(0.35)),
                        );
                        p.circle_filled(c, 3., ICE);
                    }
                }
                label(ui, 68., y, phase, 14., WHITE);
                if speaking && !self.details {
                    if r.height() > 44. {
                        captions(ui, r, &self.state);
                    }
                } else {
                    let left = 143.;
                    let right = w - 81.;
                    let clip = box_at(left, 0., right - left, 39.);
                    let display = message.split_whitespace().collect::<Vec<_>>().join(" ");
                    let font = FontId::proportional(13.);
                    let line = p.layout_no_wrap(display, font, INK);
                    p.with_clip_rect(clip)
                        .galley(pos2(left, y - line.size().y / 2.), line, INK);
                }
            }
            if show_details {
                let rows = [
                    ("Plan", text(&self.state["plan"])),
                    ("Tools", text(&self.state["tool"])),
                    ("Reply", reply),
                ];
                for (i, (name, value)) in rows.iter().enumerate() {
                    let base = 55. + i as f32 * 26.;
                    if base > r.height() - 4. {
                        break;
                    }
                    label(ui, 15., base, name, 12., ICE);
                    let row = box_at(70., base - 11., w - 84., 22.);
                    let line = p.layout_no_wrap(
                        if value.is_empty() {
                            "—".into()
                        } else {
                            value.replace('\n', " ")
                        },
                        FontId::proportional(13.),
                        INK,
                    );
                    p.with_clip_rect(row)
                        .galley(pos2(70., base - line.size().y / 2.), line, INK);
                }
            }
            let m = pos2(w - 56., y);
            let color = if self.active() { ICE } else { DIM };
            p.rect_filled(
                Rect::from_center_size(m - vec2(0., 2.), vec2(6., 10.)),
                3,
                color,
            );
            let arc = (0..=16)
                .map(|i| m + Vec2::angled(i as f32 * std::f32::consts::PI / 16.) * 6.)
                .collect();
            p.add(Shape::line(arc, Stroke::new(1.3_f32, color)));
            p.line_segment(
                [m + vec2(0., 6.), m + vec2(0., 9.)],
                Stroke::new(1.4_f32, color),
            );
            if !self.active() {
                p.line_segment(
                    [m + vec2(-7., -7.), m + vec2(7., 7.)],
                    Stroke::new(1.5_f32, color),
                );
            }
            if hit(ui, Rect::from_center_size(m, vec2(30., 32.)), "mic-toggle") {
                op("mic");
                self.until = now + 1.6
            }
            let close = pos2(w - 21., y);
            if stop {
                p.rect_filled(Rect::from_center_size(close, vec2(10., 10.)), 2, WHITE);
            } else {
                for k in -1..=1 {
                    p.circle_filled(close + vec2(k as f32 * 5., 0.), 1.6, WHITE);
                }
            }
            if hit(
                ui,
                Rect::from_center_size(close, vec2(32., 32.)),
                "stop-menu",
            ) {
                if stop {
                    op("cancel");
                    self.details = false;
                    self.until = now + 1.35
                } else {
                    self.change(View::Home)
                }
            }
        }
        if hit(ui, box_at(3., 0., 32., y * 2.), "brand") {
            self.change(View::Home);
            return;
        }
        let target = box_at(36., 0., if a <= 0.38 { w - 36. } else { w - 112. }, y * 2.);
        let tap = ui
            .interact(target, Id::new("notch"), Sense::click())
            .on_hover_cursor(CursorIcon::PointingHand);
        if tap.secondary_clicked() {
            self.change(View::Entry)
        } else if tap.clicked() {
            if !wide {
                if self.state["mode"] == "off" {
                    self.change(View::Entry);
                    return;
                }
                if !self.active() && !stop {
                    op("mic")
                }
                self.until = now + 2.4;
            } else {
                self.details = !self.details;
                self.until = now + 1.3;
            }
        }
        if self.details
            && ui
                .interact(box_at(0., 40., w, 92.), Id::new("rows"), Sense::click())
                .clicked()
        {
            if self.state["answer"] == true
                && ui.input(|i| i.pointer.interact_pos().is_some_and(|p| p.y >= 94.))
            {
                op("read");
            }
            self.details = false;
            self.until = now + 1.3;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn click(shell: &mut Shell, at: Pos2, button: PointerButton) {
        let ctx = Context::default();
        let rect = Rect::from_min_size(Pos2::ZERO, shell.dimensions(1.));
        for (i, pressed) in [None, Some(true), Some(false)].into_iter().enumerate() {
            let mut events = vec![Event::PointerMoved(at)];
            if let Some(pressed) = pressed {
                events.push(Event::PointerButton {
                    pos: at,
                    button,
                    pressed,
                    modifiers: Modifiers::NONE,
                });
            }
            let input = RawInput {
                screen_rect: Some(rect),
                events,
                time: Some(1. + i as f64 / 60.),
                ..Default::default()
            };
            let _ = ctx.run(input, |ctx| {
                CentralPanel::default()
                    .frame(Frame::NONE)
                    .show(ctx, |ui| shell.island(ui, rect, 1.));
            });
        }
    }
    #[test]
    fn notch_expands_on_click_then_collapses_after_completion() {
        let mut shell = Shell::with_receiver(mpsc::channel().1);
        assert_eq!(shell.dimensions(1.), REST);
        click(&mut shell, pos2(88., 14.), PointerButton::Primary);
        assert!(shell.dimensions(1.).x > REST.x);
        shell.state = json!({"active":true,"ready":true});
        click(&mut shell, pos2(174., 15.), PointerButton::Primary);
        assert!(shell.details);
        assert!(shell.dimensions(1.).y > 110.);
        shell.state = json!({"busy":true});
        click(&mut shell, pos2(457., 18.), PointerButton::Primary);
        assert!(!shell.details);
        shell.state = json!({"busy":false});
        assert_eq!(shell.dimensions(4.), REST);
    }
    #[test]
    fn spoken_caption_expands_and_marks_facts() {
        let mut shell = Shell::with_receiver(mpsc::channel().1);
        shell.state =
            json!({"talking":true,"answer":true,"caption":"Physics at 9:30 in R14","word":2});
        assert_eq!(shell.dimensions(1.), vec2(532., 108.));
        for word in ["9:30", "R14", "Friday,", "cancelled."] {
            assert!(important(word));
        }
        assert!(!important("the"));
        click(&mut shell, pos2(167., 65.), PointerButton::Primary);
        shell.state = json!({"talking":false});
        assert_eq!(shell.dimensions(9.), REST);
    }
    #[test]
    fn logo_opens_timeline_and_secondary_click_types() {
        let mut shell = Shell::with_receiver(mpsc::channel().1);
        click(&mut shell, pos2(19., 15.), PointerButton::Primary);
        assert!(shell.view == View::Home);
        shell.change(View::Idle);
        click(&mut shell, pos2(84., 15.), PointerButton::Secondary);
        assert!(shell.view == View::Entry);
    }
}
