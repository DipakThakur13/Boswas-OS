//! The lock screen and the login greeter: first the clock over the
//! wallpaper (on the lock screen with the weather card, `weather.rs`), then
//! (after any key or a click) the sign-in view.

use boswas_ui::{
    glass::{self, Glass, Kind as GlassKind},
    material::Recipe,
    text::{Face, TextStyle},
    tokens::{tokens, TEXT_CONTRAST},
    Rgba,
};

use crate::{
    action::Action,
    glyph::Glyph,
    state::State,
    ui::{ramp, Echo, Frame, Rect, TextField},
};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Act {
    /// Leave the clock view for the sign-in view.
    Wake,
    Submit,
    /// Greeter: put the caret in the user name field.
    FocusUser,
    FocusPassword,
    Reveal,
    /// Greeter: choose one of the listed users.
    User(usize),
    /// Greeter: type a user name instead.
    OtherUser,
    /// Greeter: the power menu.
    Power,
    /// An expired password: put the caret in the new password (0) or its confirmation (1).
    FocusChange(usize),
    /// Show the on-screen keyboard under the sign-in view, or take it away.
    Keyboard,
}

#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub enum AuthState {
    #[default]
    Idle,
    /// The password is being checked.
    Checking,
    /// The last attempt failed; the text is shown to the user.
    Failed(String),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum Stage {
    /// The clock and the date over the wallpaper.
    #[default]
    Clock,
    SignIn,
}

/// What the lock screen or greeter shows.
#[derive(Default)]
pub struct AuthView {
    pub stage: Stage,
    pub password: TextField,
    pub reveal: bool,
    /// Greeter only: the login name being typed ("Other user").
    pub user_field: Option<TextField>,
    /// Whether keys go to the user name field.
    pub editing_user: bool,
    pub state: AuthState,
    pub caps_lock: bool,
    /// Name shown above the password field.
    pub display_name: String,
    /// Line under the password field when nothing else is to be said.
    pub hint: String,
    /// Greeter only: the people who can sign in (login name, full name).
    pub users: Vec<(String, String)>,
    /// Greeter only: the chosen entry of `users`.
    pub selected: Option<usize>,
    /// This is the greeter (it offers the power menu and the user list).
    pub greeter: bool,
    /// The password was right but has expired: the new one is typed twice (otheruser.rs).
    pub change: Option<crate::otheruser::ChangeView>,
    /// Greeter: the work or school domain this device joined, if any.
    pub domain: Option<String>,
    /// Greeter: the people who are signed in (switchuser.rs).
    pub signed_in: Vec<crate::switchuser::SignedIn>,
    /// The on-screen keyboard is under the sign-in view (osk.rs).
    pub keyboard: bool,
}

impl AuthView {
    /// The field keys currently go to.
    pub fn field(&mut self) -> &mut TextField {
        if let Some(change) = self.change.as_mut() {
            return change.field();
        }
        match (&mut self.user_field, self.editing_user) {
            (Some(user), true) => user,
            _ => &mut self.password,
        }
    }

    /// Greeter: the login name the password is for.
    pub fn login_name(&self) -> String {
        match (&self.user_field, self.selected) {
            (Some(field), _) => field.text().trim().to_owned(),
            (None, Some(index)) => self.users.get(index).map(|u| u.0.clone()).unwrap_or_default(),
            (None, None) => String::new(),
        }
    }

    /// Greeter: chooses a listed user.
    pub fn select(&mut self, index: usize) {
        if let Some((login, name)) = self.users.get(index) {
            self.selected = Some(index);
            self.display_name = if name.is_empty() { login.clone() } else { name.clone() };
            self.user_field = None;
            self.editing_user = false;
            self.password.clear();
            self.reveal = false;
            self.state = AuthState::Idle;
            self.change = None;
            if self.domain.is_some() {
                self.hint = crate::otheruser::GREETER_HINT.into();
            }
            if self.signed_in_session().is_some() {
                self.hint = crate::switchuser::SIGNED_IN_HINT.into();
            }
        }
    }

    /// Greeter: switches to typing a user name.
    pub fn other_user(&mut self) {
        self.selected = None;
        self.display_name = "Other user".into();
        self.user_field = Some(TextField::default());
        self.editing_user = true;
        self.password.clear();
        self.reveal = false;
        self.state = AuthState::Idle;
        self.change = None;
        if let Some(domain) = &self.domain {
            self.hint = crate::otheruser::sign_in_hint(domain);
        }
    }

    /// Whether what is typed now is a secret: a password that is not
    /// shown. The on-screen keyboard then does not show which key is down.
    pub fn typing_secret(&self) -> bool {
        if self.change.is_some() {
            return true;
        }
        !(self.user_field.is_some() && self.editing_user) && !self.reveal
    }

    /// Back to the clock: what was typed is wiped, and the keyboard goes
    /// with the view.
    pub fn sleep(&mut self) {
        self.keyboard = false;
        self.stage = Stage::Clock;
        self.password.clear();
        self.change = None;
        self.reveal = false;
        if matches!(self.state, AuthState::Failed(_)) {
            self.state = AuthState::Idle;
        }
    }
}

/// The people who can sign in, from the text of `/etc/passwd`: regular
/// accounts (uid 1000 to 59999) with a login shell. At most eight.
pub fn login_users(passwd: &str) -> Vec<(String, String)> {
    passwd
        .lines()
        .filter_map(|line| {
            let fields: Vec<&str> = line.split(':').collect();
            if fields.len() < 7 {
                return None;
            }
            let uid: u32 = fields[2].parse().ok()?;
            let shell = fields[6].trim();
            if !(1000..60000).contains(&uid) || shell.ends_with("nologin") || shell.ends_with("/false") || fields[0].is_empty() {
                return None;
            }
            let name = fields[4].split(',').next().unwrap_or("").trim();
            Some((fields[0].to_owned(), name.to_owned()))
        })
        .take(8)
        .collect()
}

fn status_icons(f: &mut Frame, st: &State, right: f32, y: f32) -> f32 {
    let mut x = right;
    let mut icons: Vec<&str> = Vec::new();
    if st.sys.network.available {
        icons.push(st.sys.network_icon());
    } else {
        icons.push(st.status.network.icon());
    }
    if let Some(icon) = st.sys.battery_icon().or(st.status.battery.as_ref().map(|b| b.icon())) {
        icons.push(icon);
    }
    for icon in icons.into_iter().rev() {
        x -= 20.0;
        f.icon_tinted(icon, x, y, 20.0, Rgba::WHITE);
        x -= 14.0;
    }
    if let Some(layout) = st.keyboard_layout() {
        let label: String = layout.chars().take(3).collect::<String>().to_uppercase();
        x -= 34.0;
        f.text_centered(&label, Rect::new(x, y - 2.0, 34.0, 24.0), &ramp("body-strong", Rgba::WHITE));
    }
    x
}

/// The weather card of the clock view at `now` (seconds since the epoch),
/// if any: only on the lock screen (the login screen runs before anyone's
/// files are known), only once the session's settings arrived and allow
/// it, and only while the summary is recent.
pub fn weather_shown(st: &State, now: i64) -> Option<crate::weather::Shown<'_>> {
    if st.auth.greeter || !st.desktop_known || !st.desktop.lock_weather {
        return None;
    }
    st.weather.summary.as_ref()?.shown(now)
}

/// Draws the view. `interactive` is false on secondary outputs, which show
/// the clock and the date only.
pub fn draw(f: &mut Frame, st: &State, interactive: bool) {
    let view = &st.auth;
    let theme = f.theme();
    let (w, h) = (f.canvas.width(), f.canvas.height());
    let full = Rect::new(0.0, 0.0, w, h);
    let signing_in = interactive && view.stage == Stage::SignIn;
    // The caller painted the wallpaper; behind the sign-in view it blurs
    // into glass (saturated, grained, darkened as far as white text needs;
    // the picture is made once per size and kept), or with glass off is
    // only darkened.
    if signing_in {
        let glass_look = Glass::of(theme).filter(|_| f.res.transparency);
        match (f.res.backdrop.as_mut(), glass_look) {
            (Some(backdrop), Some(g)) => {
                let extremes = backdrop.extremes(g.blur, g.saturation);
                let recipe = Recipe {
                    blur: g.blur,
                    saturation: g.saturation,
                    layers: [(Rgba::BLACK, sign_in_dimming(&extremes)), (Rgba::TRANSPARENT, 0.0)],
                    noise: g.noise,
                };
                backdrop.fill_recipe(f.canvas, 0.0, 0.0, w, h, [0.0; 4], (0.0, 0.0), &recipe);
            }
            _ => f.canvas.fill_rect(0.0, 0.0, w, h, Rgba::BLACK.alpha(0.55)),
        }
    } else {
        // The clock view darkens the wallpaper only as far as its large
        // white text needs (3:1 over the brightest part of the picture,
        // WCAG 1.4.3 for large text): a light wallpaper is darkened more.
        let dim = match f.res.backdrop.as_mut() {
            Some(backdrop) => dimming(&backdrop.extremes(CLOCK_BLUR, 1.0), CLOCK_DIM, 3.0),
            None => CLOCK_DIM,
        };
        f.canvas.fill_rect(0.0, 0.0, w, h, Rgba::BLACK.alpha(dim));
    }

    if !signing_in {
        if interactive {
            f.area(full, Action::Lock(Act::Wake));
        }
        // The clock in the display face of the tokens, which is Inter
        // SemiBold since Platinum Lilac (ADR-0106; Orbitron before).
        let size = (h * 0.12).clamp(52.0, 124.0);
        let clock = TextStyle::new(size, Rgba::WHITE).weight(600).face(Face::Display);
        let y = (h * 0.16).max(24.0);
        f.text_centered(&st.status.time, Rect::new(0.0, y, w, clock.line_height()), &clock);
        let date = TextStyle::new((size * 0.24).clamp(18.0, 28.0), Rgba::WHITE).weight(500);
        let long_date = chrono::Local::now().format("%A, %-d %B").to_string();
        let date_y = y + clock.line_height() + 2.0;
        f.text_centered(&long_date, Rect::new(0.0, date_y, w, date.line_height()), &date);
        if interactive {
            let hint = ramp("body", Rgba::WHITE.alpha(0.85));
            let text = if view.greeter { "Press any key to sign in" } else { "Press any key to unlock" };
            // The hint on a pill of smoke, dark enough for small white
            // text (4.5:1) over any wallpaper.
            let hint_w = f.res.text.measure(text, &hint).0.min(w - 48.0);
            let pill = Rect::new(((w - hint_w) / 2.0 - 16.0).round(), h - 72.0 - 6.0, hint_w + 32.0, hint.line_height() + 12.0);
            let smoke = match f.res.backdrop.as_mut() {
                Some(backdrop) => {
                    let dimmed: Vec<Rgba> = backdrop.extremes(CLOCK_BLUR, 1.0).iter().map(|e| glass::blend(*e, Rgba::BLACK, CLOCK_DIM)).collect();
                    dimming(&dimmed, 0.18, TEXT_CONTRAST + 0.5)
                }
                None => 0.3,
            };
            f.canvas.fill_rounded_rect(pill.x, pill.y, pill.w, pill.h, pill.h / 2.0, Rgba::BLACK.alpha(smoke));
            f.text_centered(text, Rect::new(0.0, h - 72.0, w, hint.line_height()), &hint);
            status_icons(f, st, w - 28.0, h - 48.0);
            if let Some(shown) = weather_shown(st, chrono::Utc::now().timestamp()) {
                let hint_w = f.res.text.measure(text, &hint).0.min(w);
                let room = crate::weather::Room {
                    width: w,
                    height: h,
                    top: date_y + date.line_height(),
                    hint: Rect::new((w - hint_w) / 2.0, h - 72.0, hint_w, hint.line_height()),
                };
                crate::weather::draw(f, &shown, room);
            }
        }
        return draw_osd(f, st, interactive);
    }

    let radius = tokens().radius_pill;
    let centre = w / 2.0;
    let field_w = 320.0_f32.min(w - 48.0);
    // The on-screen keyboard has the bottom of the surface; the view is
    // laid out in what is left above it.
    let board = keyboard_rect(view, w, h);
    let floor = board.map_or(h, |board| board.y);
    let name = ramp("title", Rgba::WHITE).weight(500);
    let (mut y, avatar) = column_start(view, h, floor, name.line_height());
    // Avatar (the account picture, where there is one) and name.
    let login = if view.greeter { view.login_name() } else { st.user.clone() };
    if avatar > 0.0 {
        if !crate::accounts::draw(f, st.pictures.get(&login), centre, y + avatar, avatar) {
            // The user tile: a disc of glass (in the scheme's card tint, so the
            // figure on it takes the scheme's text colour).
            let figure = match f.glass() {
                Some(g) => {
                    glass::draw_surface(f.canvas, centre - avatar, y, 2.0 * avatar, 2.0 * avatar, avatar, &g, GlassKind::Card, g.card, None);
                    theme.text
                }
                None => {
                    f.canvas.fill_circle(centre, y + avatar, avatar, Rgba::WHITE.alpha(0.16));
                    f.canvas.stroke_circle(centre, y + avatar, avatar - 0.5, 1.0, Rgba::WHITE.alpha(0.22));
                    Rgba::WHITE
                }
            };
            let figure_size = (avatar * 56.0 / 60.0).round();
            f.icon_tinted("avatar-default-symbolic", centre - figure_size / 2.0, y + avatar - figure_size / 2.0, figure_size, figure);
        }
        y += 2.0 * avatar + 16.0;
    }
    f.text_centered(&view.display_name, Rect::new(24.0, y, w - 48.0, name.line_height()), &name);
    y += name.line_height() + 20.0;

    let x = centre - field_w / 2.0;
    if let Some(user) = &view.user_field {
        let rect = Rect::new(x, y, field_w, 36.0);
        f.area(rect, Action::Lock(Act::FocusUser));
        glass_field(f, rect);
        f.text_box(rect, user, "User name", view.editing_user, Echo::Plain, 12.0, 12.0);
        y += 44.0;
    }
    if let Some(change) = &view.change {
        // An expired password: the new one, twice (otheruser.rs).
        y = crate::otheruser::draw_change(f, change, Rect::new(x, y, field_w, 36.0), view.state == AuthState::Checking);
    } else if view.greeter && view.user_field.is_none() && view.signed_in_session().is_some() {
        // A person who is signed in: their session, not a new one (switchuser.rs).
        crate::switchuser::draw_go_to(f, Rect::new(x, y, field_w, 36.0), view.state == AuthState::Checking);
        y += 48.0;
    } else {
        password_field(f, view, Rect::new(x, y, field_w, 36.0));
        y += 48.0;
    }

    let (message, color) = match &view.state {
        AuthState::Failed(message) => (message.as_str(), tokens().color("coral.300").unwrap_or(theme.danger)),
        AuthState::Checking => ("", Rgba::WHITE),
        AuthState::Idle => (view.hint.as_str(), Rgba::WHITE.alpha(0.85)),
    };
    let message_style = ramp("body", color);
    f.text_centered(message, Rect::new(24.0, y, w - 48.0, message_style.line_height()), &message_style);
    y += message_style.line_height() + 8.0;
    if view.caps_lock {
        let caps = ramp("body", tokens().color("sun.300").unwrap_or(theme.warning));
        let (cw, ch) = f.res.text.measure("Caps Lock is on", &caps);
        f.icon_tinted("caps-lock-symbolic", centre - cw / 2.0 - 24.0, y + (ch - 16.0) / 2.0, 16.0, caps.color);
        f.text("Caps Lock is on", centre - cw / 2.0, y, None, &caps);
    }

    // Greeter: the people who can sign in, bottom left. Above the keyboard
    // there may not be room for all of them: the rows that fit are shown,
    // the chosen person among them (else the last ones, with "Other
    // user"); the keyboard's own key takes it away and shows them all.
    if view.greeter && (view.users.len() > 1 || view.user_field.is_some() || view.users.is_empty()) {
        let rows = view.users.len() + 1;
        let room = (((floor - 40.0) / 48.0).floor().max(1.0) as usize).min(rows);
        let first = view.selected.filter(|_| view.user_field.is_none()).map_or(rows - room, |chosen| chosen.min(rows - room));
        let mut uy = floor - 32.0 - room as f32 * 48.0;
        let name_style = ramp("body", Rgba::WHITE);
        for index in first..first + room {
            let row = Rect::new(24.0, uy, 240.0_f32.min(w * 0.4), 44.0);
            let (label, action, selected) = match view.users.get(index) {
                Some((login, name)) => (if name.is_empty() { login.as_str() } else { name.as_str() }, Act::User(index), view.selected == Some(index)),
                None => ("Other user", Act::OtherUser, view.user_field.is_some()),
            };
            let touch = f.hit(row, Action::Lock(action));
            if selected || touch.hovered {
                f.canvas.fill_rounded_rect(row.x, row.y, row.w, row.h, radius, Rgba::WHITE.alpha(if touch.pressed { 0.10 } else { 0.16 }));
            }
            if touch.focused {
                f.focus_ring(row, radius);
            }
            let picture = view.users.get(index).and_then(|(login, _)| st.pictures.get(login));
            if !crate::accounts::draw(f, picture, row.x + 22.0, row.y + 22.0, 14.0) {
                f.canvas.fill_circle(row.x + 22.0, row.y + 22.0, 14.0, Rgba::WHITE.alpha(0.18));
                f.icon_tinted("avatar-default-symbolic", row.x + 14.0, row.y + 14.0, 16.0, Rgba::WHITE);
            }
            let signed_in = view.users.get(index).is_some_and(|(login, _)| view.signed_in.iter().any(|s| s.user == *login));
            if signed_in {
                // Under the name: this person is signed in (switchuser.rs).
                let caption = ramp("caption", Rgba::WHITE.alpha(0.8));
                f.text_left(label, Rect::new(row.x + 46.0, row.y + 3.0, row.w - 54.0, row.h / 2.0), &name_style);
                f.text_left(crate::switchuser::SIGNED_IN, Rect::new(row.x + 46.0, row.y + row.h / 2.0, row.w - 54.0, row.h / 2.0 - 3.0), &caption);
            } else {
                f.text_left(label, Rect::new(row.x + 46.0, row.y, row.w - 54.0, row.h), &name_style);
            }
            uy += 48.0;
        }
    }

    // Bottom right: status, the greeter's power button, and the button for
    // the on-screen keyboard.
    let mut right = w - 28.0;
    if view.greeter {
        let power = Rect::new(right - 36.0, floor - 56.0, 36.0, 36.0);
        let touch = f.hit(power, Action::Lock(Act::Power));
        f.tip("Power");
        if touch.hovered {
            f.canvas.fill_rounded_rect(power.x, power.y, power.w, power.h, radius, Rgba::WHITE.alpha(0.16));
        }
        if touch.focused {
            f.focus_ring(power, radius);
        }
        f.icon_tinted("system-shutdown-symbolic", power.x + 8.0, power.y + 8.0, 20.0, Rgba::WHITE);
        right = power.x - 8.0;
    }
    // Always there: a device without a keyboard has no other way to it
    // (a finger on a field brings it too, input.rs).
    let keys = Rect::new(right - 36.0, floor - 56.0, 36.0, 36.0);
    let touch = f.hit(keys, Action::Lock(Act::Keyboard));
    f.tip(if view.keyboard { "Hide the on-screen keyboard" } else { "On-screen keyboard" });
    f.name("On-screen keyboard");
    f.kind(crate::a11y::Kind::Toggle);
    f.checked(view.keyboard);
    if touch.hovered || view.keyboard {
        f.canvas.fill_rounded_rect(keys.x, keys.y, keys.w, keys.h, radius, Rgba::WHITE.alpha(if touch.pressed { 0.10 } else { 0.16 }));
    }
    if touch.focused {
        f.focus_ring(keys, radius);
    }
    if !f.icon_tinted("input-keyboard-symbolic", keys.x + 8.0, keys.y + 8.0, 20.0, Rgba::WHITE) {
        f.glyph(Glyph::Keyboard, Rect::new(keys.x + 8.0, keys.y + 8.0, 20.0, 20.0), Rgba::WHITE);
    }
    right = keys.x - 16.0;
    status_icons(f, st, right, floor - 48.0);
    draw_osd(f, st, interactive);
    if let Some(board) = board {
        crate::osk::draw_in(f, st, board, view.typing_secret());
    }
}

/// Where the on-screen keyboard is on a sign-in view `w` by `h`: along the
/// bottom, as high as the desktop's on such a screen (osk.rs). None while
/// it is not shown, and on the clock view.
pub fn keyboard_rect(view: &AuthView, w: f32, h: f32) -> Option<Rect> {
    (view.keyboard && view.stage == Stage::SignIn).then(|| {
        let height = crate::osk::height((w, h), crate::ui::text_scale());
        Rect::new(0.0, h - height, w, height)
    })
}

/// How far down a surface `h` high the lock screen has room for what it
/// shows: to the on-screen keyboard, or to the bottom.
pub fn floor(view: &AuthView, w: f32, h: f32) -> f32 {
    keyboard_rect(view, w, h).map_or(h, |board| board.y)
}

/// Where the sign-in view's column begins and how large the account's
/// picture is (its radius; 0: none): a quarter down the screen with a
/// picture of 120 pixels, as long as the column ends above `floor`. Over
/// the on-screen keyboard of a small screen with large text it does not:
/// the column is then in the middle of what is left, and the picture is
/// smaller or gives way, so that the fields are never under the keyboard.
fn column_start(view: &AuthView, h: f32, floor: f32, name_line: f32) -> (f32, f32) {
    let usual = (h * 0.24).max(24.0);
    let body = ramp("body", Rgba::WHITE).line_height();
    let fields = if view.user_field.is_some() { 44.0 } else { 0.0 }
        + if view.change.is_some() { 2.0 * 44.0 + ramp("caption", Rgba::WHITE).line_height() + 12.0 } else { 48.0 };
    let below = name_line + 20.0 + fields + body + 8.0 + if view.caps_lock { body } else { 0.0 };
    // The bottom row (status, power, keyboard button) keeps 64 pixels where
    // the column would reach it.
    for avatar in [60.0, 36.0, 0.0] {
        let picture = if avatar > 0.0 { 2.0 * avatar + 16.0 } else { 0.0 };
        let needed = picture + below;
        if usual + needed <= floor - 64.0 {
            return (usual, avatar);
        }
        if floor >= h {
            // No keyboard: the view is as it always was.
            return (usual, 60.0);
        }
        if needed + 12.0 <= floor - 64.0 || avatar == 0.0 {
            return (((floor - 64.0 - needed) / 2.0).max(8.0).round(), avatar);
        }
    }
    (usual, 60.0)
}

/// The password field: reveal and submit sit inside the box.
fn password_field(f: &mut Frame, view: &AuthView, rect: Rect) {
    let theme = f.theme();
    let radius = tokens().radius_pill;
    f.area(rect, Action::Lock(Act::FocusPassword));
    let checking = view.state == AuthState::Checking;
    let placeholder = if checking { "Checking…" } else { "Password" };
    glass_field(f, rect);
    f.text_box(rect, &view.password, placeholder, !view.editing_user && !checking, Echo::Secret { shown: view.reveal }, 16.0, 76.0);
    if !view.password.is_empty() {
        let eye = if view.reveal { "eye-closed-symbolic" } else { "eye-open-symbolic" };
        f.icon_button(Rect::new(rect.right() - 66.0, rect.y + 4.0, 28.0, 28.0), eye, if view.reveal { "Hide password" } else { "Show password" }, Action::Lock(Act::Reveal));
    }
    // Submit: a round button in the accent inside the pill's end.
    let submit = Rect::new(rect.right() - 32.0, rect.y + 4.0, 28.0, 28.0);
    let touch = f.hit(submit, Action::Lock(Act::Submit));
    f.tip("Submit");
    let fill = if touch.pressed {
        theme.accent_pressed
    } else if touch.hovered {
        theme.accent_hover
    } else {
        theme.accent
    };
    f.canvas.fill_rounded_rect(submit.x, submit.y, submit.w, submit.h, radius, fill);
    f.glyph(Glyph::ArrowRight, submit.inset(6.0), theme.on_accent);
    if touch.focused {
        f.focus_ring(submit, radius);
    }
}

/// The glass under a field of the sign-in view (a card of glass: the field
/// stays legible over any wallpaper); nothing with glass off.
fn glass_field(f: &mut Frame, rect: Rect) {
    if let Some(g) = f.glass() {
        let radius = crate::ui::pill(rect);
        glass::draw_surface(f.canvas, rect.x, rect.y, rect.w, rect.h, radius, &g, GlassKind::Card, g.card, None);
    }
}

/// How dark the clock view makes the wallpaper at least, and the blur over
/// which it looks for the brightest part of it.
const CLOCK_DIM: f32 = 0.22;
const CLOCK_BLUR: f32 = 24.0;

/// The black that keeps white text at `ratio` over every one of `extremes`:
/// from `least` up in steps of 0.02, at most 0.9.
fn dimming(extremes: &[Rgba], least: f32, ratio: f32) -> f32 {
    let mut alpha = least;
    while alpha < 0.9 && extremes.iter().any(|e| Rgba::WHITE.contrast(glass::blend(*e, Rgba::BLACK, alpha)) < ratio) {
        alpha += 0.02;
    }
    alpha
}

/// How dark the sign-in view's glass is: the black of the darkened
/// wallpaper, from 0.42 up in steps of 0.02 until white text keeps 4.5:1
/// on the brightest parts of the blurred wallpaper.
fn sign_in_dimming(extremes: &[Rgba]) -> f32 {
    dimming(extremes, 0.42, TEXT_CONTRAST)
}

/// The level of the volume and brightness keys, in the lock screen's own
/// surface: while the session is locked the compositor shows nothing else.
fn draw_osd(f: &mut Frame, st: &State, interactive: bool) {
    if let (true, Some(osd)) = (interactive, st.osd.as_ref()) {
        let (w, h) = (f.canvas.width(), f.canvas.height());
        crate::osd::paint(f, osd, crate::osd::auth_rect(w, floor(&st.auth, w, h)));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_clock_view_darkens_a_light_wallpaper_as_far_as_its_white_text_needs() {
        assert_eq!(dimming(&[Rgba::rgb(10, 10, 10)], CLOCK_DIM, 3.0), CLOCK_DIM, "a dark wallpaper keeps the usual dimming");
        let light = dimming(&[Rgba::rgb(243, 243, 245)], CLOCK_DIM, 3.0);
        assert!(light > CLOCK_DIM && Rgba::WHITE.contrast(glass::blend(Rgba::rgb(243, 243, 245), Rgba::BLACK, light)) >= 3.0, "{light}");
    }

    #[test]
    fn the_sign_in_view_is_dark_enough_for_white_text() {
        assert_eq!(sign_in_dimming(&[Rgba::rgb(20, 20, 30)]), 0.42, "a dark wallpaper keeps the usual dimming");
        let white = sign_in_dimming(&[Rgba::WHITE, Rgba::rgb(20, 20, 30)]);
        assert!(white > 0.42 && Rgba::WHITE.contrast(glass::blend(Rgba::WHITE, Rgba::BLACK, white)) >= TEXT_CONTRAST, "{white}");
    }

    /// A sign-in view of each kind, with the keyboard under it.
    fn views() -> Vec<(&'static str, State)> {
        let base = |greeter: bool| {
            let mut st = State::for_tests();
            st.mode = if greeter { crate::state::Mode::Greeter } else { crate::state::Mode::Lock };
            st.auth.greeter = greeter;
            st.auth.stage = Stage::SignIn;
            st.auth.keyboard = true;
            st.auth.display_name = "Asha Rao".into();
            st.auth.hint = "Enter your password to unlock".into();
            st.osk.keymap = crate::osk::Keymap::from_names("us", "");
            st
        };
        let lock = base(false);
        let mut failed = base(false);
        failed.auth.state = AuthState::Failed("The password is incorrect. Try again.".into());
        failed.auth.caps_lock = true;
        let mut expired = base(false);
        expired.auth.change = Some(crate::otheruser::ChangeView::new(zeroize::Zeroizing::new("old".to_owned())));
        expired.auth.state = AuthState::Failed(crate::greetd::EXPIRED.into());
        let mut many = base(true);
        many.auth.users = (0..8).map(|i| (format!("user{i}"), format!("Person Number {i}"))).collect();
        many.auth.select(0);
        let mut other = base(true);
        other.auth.users = vec![("asha".into(), "Asha Rao".into())];
        other.auth.other_user();
        other.auth.caps_lock = true;
        vec![("the lock screen", lock), ("a wrong password with Caps Lock", failed), ("an expired password", expired), ("eight people", many), ("another user", other)]
    }

    #[test]
    fn the_sign_in_view_ends_above_the_on_screen_keyboard() {
        use crate::ui::testing;
        for (width, height) in [(1024.0, 720.0), (1280.0, 800.0), (1366.0, 768.0), (1920.0, 1080.0), (3840.0, 2160.0)] {
            for percent in [100, 150, 200, 225] {
                crate::ui::set_text_scale(percent);
                for (what, st) in views() {
                    let at = format!("{what} at {width} by {height}, {percent} %");
                    let board = keyboard_rect(&st.auth, width, height).expect("the keyboard is shown");
                    assert_eq!(board.bottom(), height);
                    assert_eq!(floor(&st.auth, width, height), board.y);
                    let (canvas, hits) = testing::render(width, height, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, true));
                    assert!(testing::hits_are_inside(&hits, width, height), "{at}");
                    // The keys are the board's; everything else is above it.
                    let keys = hits.iter().filter(|hit| matches!(hit.action, Action::Osk(_))).count();
                    assert_eq!(keys, crate::osk::rows(false).iter().map(Vec::len).sum::<usize>(), "{at}");
                    let mut fields = Vec::new();
                    for hit in hits.iter().filter(|hit| matches!(hit.action, Action::Lock(_))) {
                        assert!(hit.rect.bottom() <= board.y && hit.rect.y >= 0.0, "{at}: {:?} reaches from {} to {}, the keyboard begins at {}", hit.action, hit.rect.y, hit.rect.bottom(), board.y);
                        if matches!(hit.action, Action::Lock(Act::FocusPassword | Act::FocusUser | Act::FocusChange(_))) {
                            fields.push(hit.rect);
                        }
                    }
                    // There is a field to type into, whole, and nothing of
                    // the bottom row or the list of people lies on it.
                    assert!(!fields.is_empty(), "{at}: no field");
                    for hit in hits.iter().filter(|hit| matches!(hit.action, Action::Lock(Act::Keyboard | Act::Power | Act::User(_) | Act::OtherUser))) {
                        assert!(fields.iter().all(|field| !crate::ui::overlap(field, &hit.rect)), "{at}: {:?} lies on a field", hit.action);
                    }
                    // The button that takes the keyboard away again.
                    assert!(hits.iter().any(|hit| hit.action == Action::Lock(Act::Keyboard)), "{at}");
                    // Of a list of people that does not fit, the chosen
                    // person stays.
                    if let (true, Some(chosen)) = (st.auth.users.len() > 1, st.auth.selected) {
                        assert!(hits.iter().any(|hit| hit.action == Action::Lock(Act::User(chosen))), "{at}: the chosen person is not in the list");
                    }
                    // The board is opaque: nothing of the view shows through it.
                    let row = (board.y as usize + 2) * (width as usize) * 4;
                    assert!(canvas.data()[row..].chunks_exact(4).all(|p| p[3] == 255), "{at}");
                }
            }
        }
        crate::ui::set_text_scale(100);
    }

    /// Pictures of the sign-in view over the on-screen keyboard, to look at:
    /// `BOSWAS_SHELL_PICTURES=DIR cargo test -p boswas-shell -- --ignored
    /// sign_in_keyboard_pictures`.
    #[test]
    #[ignore = "writes pictures for people to look at"]
    fn sign_in_keyboard_pictures() {
        use crate::ui::testing;
        let Some(out) = std::env::var_os("BOSWAS_SHELL_PICTURES").map(std::path::PathBuf::from) else {
            return;
        };
        let mut background = crate::wallpaper::Background::default();
        background.load_picture("");
        for (width, height) in [(1024.0, 720.0), (1440.0, 900.0)] {
            for percent in [100, 200] {
                crate::ui::set_text_scale(percent);
                for (index, (_, st)) in views().into_iter().enumerate() {
                    let theme = boswas_ui::Theme::of(boswas_ui::Scheme::Dark);
                    let mut res = crate::ui::Resources::new(theme);
                    res.backdrop = background.reduced(theme, width, height).and_then(|reduced| boswas_ui::material::Backdrop::new(&reduced, width, height));
                    let (canvas, _) = testing::render_with(res, width, height, 1.0, None, None, |f| {
                        background.paint(f.canvas, theme);
                        draw(f, &st, true);
                    });
                    let file = format!("sign-in-keyboard-{index}-{}x{}-{percent}.png", width as u32, height as u32);
                    std::fs::write(out.join(file), boswas_ui::icons::encode_png(canvas.pixmap()).unwrap()).unwrap();
                }
            }
        }
        crate::ui::set_text_scale(100);
    }

    #[test]
    fn without_the_keyboard_the_sign_in_view_is_where_it_was() {
        use crate::ui::testing;
        for (_, mut st) in views() {
            st.auth.keyboard = false;
            for (width, height) in [(1024.0, 720.0), (1920.0, 1080.0)] {
                assert_eq!(keyboard_rect(&st.auth, width, height), None);
                assert_eq!(floor(&st.auth, width, height), height);
                let name = ramp("title", Rgba::WHITE).weight(500).line_height();
                assert_eq!(column_start(&st.auth, height, height, name), ((height * 0.24_f32).max(24.0), 60.0));
                let (_, hits) = testing::render(width, height, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, true));
                // No key, and the button that brings the keyboard.
                assert!(!hits.iter().any(|hit| matches!(hit.action, Action::Osk(_))));
                let button = hits.iter().find(|hit| hit.action == Action::Lock(Act::Keyboard)).expect("the keyboard's button");
                assert!(button.rect.bottom() <= height - 16.0 && button.rect.right() <= width - 16.0);
                assert!(button.focusable, "it is reached with the Tab key too");
            }
        }
        // On the clock view there is neither: any key or a touch wakes it.
        let mut st = State::for_tests();
        st.auth.keyboard = true;
        assert_eq!(keyboard_rect(&st.auth, 1280.0, 800.0), None);
        let (_, hits) = testing::render(1280.0, 800.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, true));
        assert!(!hits.iter().any(|hit| matches!(hit.action, Action::Osk(_) | Action::Lock(Act::Keyboard))));
        // Nor on a monitor that only shows the clock.
        st.auth.stage = Stage::SignIn;
        let (_, hits) = testing::render(1280.0, 800.0, 1.0, boswas_ui::Scheme::Dark, None, None, |f| draw(f, &st, false));
        assert!(hits.is_empty());
    }

    #[test]
    fn a_secret_is_what_is_typed_into_a_password_that_is_not_shown() {
        let mut view = AuthView::default();
        assert!(view.typing_secret(), "the lock screen's password");
        view.reveal = true;
        assert!(!view.typing_secret(), "the person chose to show it");
        view.reveal = false;
        view.other_user();
        assert!(!view.typing_secret(), "a user name");
        view.editing_user = false;
        assert!(view.typing_secret());
        view.reveal = true;
        view.change = Some(crate::otheruser::ChangeView::new(zeroize::Zeroizing::new("old".to_owned())));
        assert!(view.typing_secret(), "a new password is never shown");
        // Back to the clock: the keyboard goes with the view.
        view.keyboard = true;
        view.stage = Stage::SignIn;
        view.sleep();
        assert!(!view.keyboard && view.stage == Stage::Clock);
    }

    #[test]
    fn keys_go_to_the_focused_field() {
        let mut view = AuthView {
            user_field: Some(TextField::default()),
            editing_user: true,
            ..AuthView::default()
        };
        view.field().insert("asha");
        view.editing_user = false;
        view.field().insert("secret");
        assert_eq!(view.user_field.as_ref().unwrap().text(), "asha");
        assert_eq!(view.password.text(), "secret");
        assert_eq!(view.login_name(), "asha");
        let mut lock = AuthView::default();
        lock.editing_user = true;
        lock.field().insert("pw");
        assert_eq!(lock.password.text(), "pw", "without a user field keys are always the password");
    }

    #[test]
    fn only_people_who_can_log_in_are_listed() {
        let passwd = "root:x:0:0:root:/root:/bin/bash\n\
            daemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n\
            asha:x:1000:1000:Asha Rao,,,:/home/asha:/bin/bash\n\
            build:x:1001:1001::/home/build:/usr/sbin/nologin\n\
            ravi:x:1002:1002:Ravi:/home/ravi:/bin/zsh\n\
            nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n\
            broken:line\n";
        assert_eq!(login_users(passwd), [("asha".to_owned(), "Asha Rao".to_owned()), ("ravi".to_owned(), "Ravi".to_owned())]);
        let many: String = (0..30).map(|i| format!("u{i}:x:{}:1::/home/u{i}:/bin/sh\n", 1000 + i)).collect();
        assert_eq!(login_users(&many).len(), 8);
        assert!(login_users("").is_empty());
    }

    #[test]
    fn choosing_a_user_wipes_what_was_typed() {
        let mut view = AuthView {
            users: vec![("asha".into(), "Asha Rao".into()), ("ravi".into(), String::new())],
            greeter: true,
            ..AuthView::default()
        };
        view.select(0);
        view.password.insert("secret");
        view.state = AuthState::Failed("Incorrect password".into());
        view.select(1);
        assert_eq!(view.display_name, "ravi", "the login name stands in for a missing full name");
        assert!(view.password.is_empty());
        assert_eq!(view.state, AuthState::Idle);
        assert_eq!(view.login_name(), "ravi");
        view.other_user();
        assert!(view.editing_user && view.user_field.is_some() && view.selected.is_none());
        view.field().insert(" guest ");
        assert_eq!(view.login_name(), "guest");
        view.select(7);
        assert!(view.user_field.is_some(), "an index that does not exist changes nothing");
        view.stage = Stage::SignIn;
        view.password.insert("x");
        view.sleep();
        assert!(view.stage == Stage::Clock && view.password.is_empty());
    }
}
