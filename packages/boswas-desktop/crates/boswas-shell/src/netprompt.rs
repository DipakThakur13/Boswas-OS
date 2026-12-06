//! The network sign-in dialogs: what NetworkManager's secret agent asks
//! (a Wi-Fi password, an 802.1X user name and password, a VPN password or
//! one-time code, a key's passphrase), and the first sign-in to an
//! enterprise (802.1X) Wi-Fi network from quick settings.
//!
//! Both are glass dialogs in the middle of the screen, like Windows'
//! network sign-in. What is typed into a secret field goes from its
//! `TextField` (which wipes itself) into a `Secret` for the services and
//! nowhere else; it is never drawn (one dot per character, capped) unless
//! the person asks to see it.

use boswas_services::{CaChoice, EapMethod, EnterpriseLogin, Phase2, Secret, SecretKind, SecretProgress, SecretRequest};
use boswas_ui::tokens::tokens;

use crate::{
    action::Action,
    dialogs::{self, Act},
    glyph::Glyph,
    ui::{ramp, ButtonKind, Echo, Frame, Rect, TextField},
};

pub const WIDTH: f32 = 460.0;
const FIELD_ROW: f32 = 40.0;
const CHECK_ROW: f32 = 30.0;
/// The longest secret a field takes (NetworkManager's limits are lower).
const MAX_SECRET: usize = 1024;

/// A choice in the enterprise sign-in.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Choice {
    Method(EapMethod),
    Inner(Phase2),
    Certificate(CaChoice),
}

// --- the secret agent's prompt --------------------------------------------------------

pub struct SecretDialog {
    pub request: SecretRequest,
    /// One per field of the request, in its order.
    pub fields: Vec<TextField>,
    /// The field typed text goes to.
    pub active: usize,
    pub reveal: bool,
    pub remember: bool,
    /// Signing in with what was typed (OpenConnect): the text to show.
    pub working: Option<String>,
    pub error: Option<String>,
    /// When NetworkManager's question appeared (dialogs::Dialog::takes_keys).
    pub opened: std::time::Instant,
}

impl SecretDialog {
    pub fn new(request: SecretRequest) -> Self {
        let fields: Vec<TextField> = request
            .fields
            .iter()
            .map(|field| {
                let mut text = TextField::default();
                if !field.secret && !field.value.is_empty() {
                    text.set(&field.value);
                }
                text
            })
            .collect();
        // The keyboard starts in the first field that needs typing.
        let active = request.fields.iter().zip(&fields).position(|(field, text)| !field.optional && text.is_empty()).unwrap_or(0);
        let remember = request.remember.unwrap_or(false);
        Self { request, fields, active, reveal: false, remember, working: None, error: None, opened: std::time::Instant::now() }
    }

    /// Whether the answer can be sent: nothing on its way and every field
    /// that is not optional filled.
    pub fn ready(&self) -> bool {
        self.working.is_none() && self.request.fields.iter().zip(&self.fields).all(|(field, text)| field.optional || !text.is_empty())
    }

    /// The answer for the services. Secret fields are emptied (their copy
    /// wipes itself); a user name stays for another try.
    pub fn answer(&mut self) -> Vec<(String, Secret)> {
        let mut values = Vec::new();
        for (field, text) in self.request.fields.iter().zip(self.fields.iter_mut()) {
            if text.is_empty() && field.optional {
                continue;
            }
            let value = if field.secret { std::mem::take(&mut *text.take()) } else { text.text().trim().to_owned() };
            let value: String = value.chars().take(MAX_SECRET).collect();
            values.push((field.key.clone(), Secret::new(value)));
        }
        self.reveal = false;
        values
    }

    /// Applies what the agent reported. True when the dialog closes.
    pub fn progress(&mut self, progress: SecretProgress) -> bool {
        match progress {
            SecretProgress::Working(text) => {
                self.working = Some(clip(&text, 80));
                self.error = None;
            }
            SecretProgress::Failed(text) => {
                self.working = None;
                self.error = Some(clip(&text, 240));
                // Back to the first secret field to type again.
                if let Some(index) = self.request.fields.iter().position(|field| field.secret) {
                    self.active = index;
                }
            }
            SecretProgress::Done => return true,
        }
        false
    }

    pub fn focus(&mut self, index: usize) {
        if index < self.fields.len() && self.working.is_none() {
            self.active = index;
        }
    }

    /// Tab: the next (or previous) field. False past the last (first) one.
    pub fn next_field(&mut self, back: bool) -> bool {
        match (back, self.active) {
            (true, 0) => false,
            (true, index) => {
                self.active = index - 1;
                true
            }
            (false, index) if index + 1 < self.fields.len() => {
                self.active = index + 1;
                true
            }
            _ => false,
        }
    }

    pub fn field(&mut self) -> Option<&mut TextField> {
        if self.working.is_some() {
            return None;
        }
        self.fields.get_mut(self.active)
    }

    pub(crate) fn title(&self) -> String {
        let name = &self.request.connection;
        match self.request.kind {
            SecretKind::Wifi => format!("Enter the password for {name}"),
            SecretKind::WifiEnterprise => format!("Sign in to {name}"),
            SecretKind::Wired => "Sign in to the wired network".to_owned(),
            SecretKind::Vpn => format!("Connect to {name}"),
            SecretKind::Other => format!("{name} needs a secret"),
        }
    }

    fn subtitle(&self) -> String {
        let r = &self.request;
        match r.kind {
            SecretKind::Wifi => "Wi-Fi network".to_owned(),
            SecretKind::WifiEnterprise => "Enterprise Wi-Fi: your organisation's user name and password".to_owned(),
            SecretKind::Wired => format!("{}: your organisation's user name and password", r.connection),
            SecretKind::Vpn if r.vpn_type.is_empty() => "VPN".to_owned(),
            SecretKind::Vpn => format!("{} VPN", r.vpn_type),
            SecretKind::Other => "NetworkManager needs this to connect".to_owned(),
        }
    }

    fn icon(&self) -> &'static [&'static str] {
        match self.request.kind {
            SecretKind::Wifi | SecretKind::WifiEnterprise => &["network-wireless-signal-excellent-symbolic", "network-wireless-symbolic"],
            SecretKind::Wired => &["network-wired-symbolic"],
            SecretKind::Vpn => &["network-vpn-symbolic", "system-lock-screen-symbolic", "dialog-password-symbolic"],
            SecretKind::Other => &["dialog-password-symbolic"],
        }
    }

    fn notice(&self) -> Option<(String, bool)> {
        if let Some(error) = &self.error {
            return Some((error.clone(), true));
        }
        if let Some(working) = &self.working {
            return Some((working.clone(), false));
        }
        if !self.request.message.is_empty() {
            return Some((self.request.message.clone(), false));
        }
        self.request.retry.then(|| ("That did not work. Check what you typed and try again.".to_owned(), true))
    }

    pub fn height(&self) -> f32 {
        let notice = if self.notice().is_some() { 44.0 } else { 0.0 };
        let remember = if self.request.remember.is_some() { CHECK_ROW + 20.0 } else { 0.0 };
        100.0 + notice + FIELD_ROW * self.fields.len() as f32 + remember + 72.0
    }
}

fn clip(text: &str, max: usize) -> String {
    text.chars().filter(|c| !c.is_control() || *c == '\n').take(max).collect()
}

/// A check box with its label; the whole row toggles it.
pub fn checkbox(f: &mut Frame, rect: Rect, label: &str, on: bool, enabled: bool, action: Action) {
    let theme = f.theme();
    let touch = if enabled { f.hit(rect, action) } else { Default::default() };
    f.state_layer(rect, tokens().radius_control, touch, false);
    let boxed = Rect::new(rect.x + 4.0, rect.y + (rect.h - 18.0) / 2.0, 18.0, 18.0);
    if on {
        f.canvas.fill_rounded_rect(boxed.x, boxed.y, boxed.w, boxed.h, 4.0, if enabled { theme.accent } else { theme.text_muted });
        f.glyph(Glyph::Check, boxed.inset(3.0), theme.on_accent);
    } else {
        let fill = f.res.fill("control");
        f.canvas.fill_rounded_rect(boxed.x, boxed.y, boxed.w, boxed.h, 4.0, fill);
        f.canvas.stroke_rounded_rect(boxed.x, boxed.y, boxed.w, boxed.h, 4.0, 1.0, theme.text_secondary);
    }
    let color = if enabled { theme.text } else { theme.text_muted };
    f.text_left(label, Rect::new(boxed.right() + 10.0, rect.y, rect.w - 32.0, rect.h), &ramp("body", color));
}

/// A text field of a dialog with its eye button when it is a secret.
#[allow(clippy::too_many_arguments)]
fn field_box(f: &mut Frame, rect: Rect, text: &TextField, placeholder: &str, focused: bool, secret: bool, reveal: bool, index: usize) {
    f.area(rect, Action::Dialog(Act::Input(index)));
    let echo = if secret { Echo::Secret { shown: reveal } } else { Echo::Plain };
    f.text_box(rect, text, placeholder, focused, echo, 10.0, if secret { 40.0 } else { 10.0 });
    if secret && focused {
        let eye = if reveal { "eye-closed-symbolic" } else { "eye-open-symbolic" };
        f.icon_button(Rect::new(rect.right() - 34.0, rect.y + 2.0, 28.0, 28.0), eye, if reveal { "Hide" } else { "Show" }, Action::Dialog(Act::Reveal));
    }
}

/// The dialog's head: icon, title and a line under it. Returns where the
/// content starts.
fn head(f: &mut Frame, panel: Rect, icons: &[&str], title: &str, subtitle: &str) -> f32 {
    let theme = f.theme();
    let x = panel.x + 24.0;
    let w = panel.w - 48.0;
    f.icon_or_placeholder(icons, x, panel.y + 26.0, 20.0);
    f.text_left(title, Rect::new(x + 30.0, panel.y + 20.0, w - 30.0, 32.0), &ramp("subtitle", theme.text));
    let mut y = panel.y + 58.0;
    y += f.text_wrapped(subtitle, x, y, w, 2, &ramp("caption", theme.text_secondary));
    y + 10.0
}

pub fn draw_secret(f: &mut Frame, dialog: &SecretDialog, panel: Rect) {
    let theme = f.theme();
    let x = panel.x + 24.0;
    let w = panel.w - 48.0;
    let mut y = head(f, panel, dialog.icon(), &dialog.title(), &dialog.subtitle());
    if let Some((text, error)) = dialog.notice() {
        let color = if error { theme.danger } else { theme.text };
        f.text_wrapped(&text, x, y, w, 2, &ramp("body", color));
        y += 44.0;
    }
    let busy = dialog.working.is_some();
    for (index, (field, text)) in dialog.request.fields.iter().zip(&dialog.fields).enumerate() {
        let placeholder = if field.optional { field.label.clone() } else { field.label.clone() };
        field_box(f, Rect::new(x, y, w, 32.0), text, &placeholder, !busy && index == dialog.active, field.secret, dialog.reveal, index);
        y += FIELD_ROW;
    }
    if let Some(saved) = dialog.request.remember {
        checkbox(f, Rect::new(x - 4.0, y, w + 8.0, CHECK_ROW), "Remember my sign-in info", dialog.remember, !busy, Action::Dialog(Act::Check));
        let note = match (dialog.remember, saved) {
            (true, _) => "Kept by NetworkManager on this device, readable by administrators only.",
            (false, _) => "You are asked again each time you connect.",
        };
        f.text_left(note, Rect::new(x + 28.0, y + CHECK_ROW - 4.0, w - 28.0, 18.0), &ramp("caption", theme.text_muted));
    }
    let primary = if dialog.request.vpn_type == "OpenConnect" { "Sign in" } else { "Connect" };
    dialogs::footer(f, panel, primary, "Cancel", dialog.ready(), true);
}

// --- the first sign-in to an enterprise Wi-Fi network --------------------------------

/// The fields of the enterprise sign-in, in the order Tab goes through them.
pub const IDENTITY: usize = 0;
pub const PASSWORD: usize = 1;
pub const DOMAIN: usize = 2;
pub const ANONYMOUS: usize = 3;

pub struct EnterpriseDialog {
    pub ssid: String,
    pub method: EapMethod,
    pub inner: Phase2,
    pub ca: CaChoice,
    /// User name, password, domain, anonymous identity.
    pub fields: [TextField; 4],
    pub active: usize,
    pub reveal: bool,
    pub remember: bool,
    /// The method, the inner sign-in and the anonymous identity are shown.
    pub more: bool,
    /// Sent; waiting for the network to connect or to say why not.
    pub busy: bool,
    pub error: Option<String>,
}

impl EnterpriseDialog {
    pub fn new(ssid: String) -> Self {
        Self {
            ssid,
            method: EapMethod::Peap,
            inner: Phase2::Mschapv2,
            ca: CaChoice::System,
            fields: Default::default(),
            active: IDENTITY,
            reveal: false,
            remember: true,
            more: false,
            busy: false,
            error: None,
        }
    }

    /// The fields shown now, in order.
    pub fn visible(&self) -> Vec<usize> {
        let mut shown = vec![IDENTITY, PASSWORD];
        if self.ca == CaChoice::System {
            shown.push(DOMAIN);
        }
        if self.more {
            shown.push(ANONYMOUS);
        }
        shown
    }

    /// Whether Connect works: a user name and a password, and with the
    /// system's authorities the domain of the network's certificate
    /// (without it any public certificate would pass, a look-alike
    /// network's too).
    pub fn ready(&self) -> bool {
        !self.busy
            && !self.fields[IDENTITY].text().trim().is_empty()
            && !self.fields[PASSWORD].is_empty()
            && (self.ca != CaChoice::System || boswas_services::profile::narrowing_domain(self.fields[DOMAIN].text().trim()))
    }

    pub fn choose(&mut self, choice: Choice) {
        if self.busy {
            return;
        }
        match choice {
            Choice::Method(method) => self.method = method,
            Choice::Inner(inner) => self.inner = inner,
            Choice::Certificate(ca) => {
                self.ca = ca;
                if !self.visible().contains(&self.active) {
                    self.active = PASSWORD;
                }
            }
        }
    }

    pub fn focus(&mut self, index: usize) {
        if !self.busy && self.visible().contains(&index) {
            self.active = index;
        }
    }

    pub fn next_field(&mut self, back: bool) -> bool {
        let shown = self.visible();
        let at = shown.iter().position(|index| *index == self.active).unwrap_or(0);
        let next = if back { at.checked_sub(1) } else { Some(at + 1).filter(|next| *next < shown.len()) };
        match next {
            Some(next) => {
                self.active = shown[next];
                true
            }
            None => false,
        }
    }

    pub fn field(&mut self) -> Option<&mut TextField> {
        if self.busy {
            return None;
        }
        self.fields.get_mut(self.active)
    }

    /// What to send; the password field is emptied (its copy wipes itself).
    pub fn login(&mut self) -> EnterpriseLogin {
        let text = |field: &TextField| field.text().trim().chars().take(256).collect::<String>();
        EnterpriseLogin {
            method: self.method,
            phase2: self.inner,
            identity: text(&self.fields[IDENTITY]),
            password: Secret::new(std::mem::take(&mut *self.fields[PASSWORD].take())),
            anonymous_identity: if self.more { text(&self.fields[ANONYMOUS]) } else { String::new() },
            domain: if self.ca == CaChoice::System { text(&self.fields[DOMAIN]) } else { String::new() },
            ca: self.ca,
            remember: self.remember,
        }
    }

    /// The network said no: show why and let the person try again.
    pub fn failed(&mut self, error: &str) {
        self.busy = false;
        self.error = Some(clip(error, 240));
        self.active = PASSWORD;
    }

    pub fn height(&self) -> f32 {
        let fields = FIELD_ROW * self.visible().len() as f32;
        let certificate = 26.0 + 40.0 + if self.ca == CaChoice::DoNotValidate { 44.0 } else { 0.0 };
        let more = if self.more { 2.0 * 66.0 } else { 0.0 };
        let notice = if self.error.is_some() || self.busy { 44.0 } else { 0.0 };
        100.0 + notice + fields + certificate + more + CHECK_ROW + 46.0 + 72.0
    }
}

/// A row of buttons of which one is chosen.
fn segmented(f: &mut Frame, x: f32, y: f32, w: f32, options: &[(&str, Choice)], chosen: Choice, enabled: bool) {
    let gap = 6.0;
    let width = (w - gap * (options.len() as f32 - 1.0)) / options.len() as f32;
    for (index, (label, choice)) in options.iter().enumerate() {
        let rect = Rect::new(x + index as f32 * (width + gap), y, width, 32.0);
        let kind = if *choice == chosen { ButtonKind::Accent } else { ButtonKind::Standard };
        f.button(rect, label, kind, enabled, Action::Dialog(Act::Choose(*choice)));
    }
}

pub fn draw_enterprise(f: &mut Frame, dialog: &EnterpriseDialog, panel: Rect) {
    let theme = f.theme();
    let x = panel.x + 24.0;
    let w = panel.w - 48.0;
    let mut y = head(
        f,
        panel,
        &["network-wireless-signal-excellent-symbolic", "network-wireless-symbolic"],
        &format!("Sign in to {}", dialog.ssid),
        "This network signs you in with your organisation's user name and password (802.1X).",
    );
    if dialog.busy {
        f.text_left("Connecting…", Rect::new(x, y, w, 22.0), &ramp("body", theme.text));
        y += 44.0;
    } else if let Some(error) = &dialog.error {
        f.text_wrapped(error, x, y, w, 2, &ramp("body", theme.danger));
        y += 44.0;
    }
    let enabled = !dialog.busy;
    let placeholders = ["User name", "Password", "Domain, such as radius.example.com (required)", "Anonymous identity (optional)"];
    let field = |f: &mut Frame, index: usize, y: f32| {
        field_box(f, Rect::new(x, y, w, 32.0), &dialog.fields[index], placeholders[index], enabled && dialog.active == index, index == PASSWORD, dialog.reveal, index);
    };
    field(f, IDENTITY, y);
    y += FIELD_ROW;
    field(f, PASSWORD, y);
    y += FIELD_ROW;
    f.text_left("Check the network's certificate", Rect::new(x, y, w, 20.0), &ramp("body-strong", theme.text));
    y += 26.0;
    segmented(
        f,
        x,
        y,
        w,
        &[("With trusted authorities", Choice::Certificate(CaChoice::System)), ("Don't check", Choice::Certificate(CaChoice::DoNotValidate))],
        Choice::Certificate(dialog.ca),
        enabled,
    );
    y += 40.0;
    if dialog.ca == CaChoice::System {
        field(f, DOMAIN, y);
        y += FIELD_ROW;
    } else {
        f.text_wrapped(
            "Not checking is unsafe: anybody nearby who names a network the same can read your password.",
            x,
            y,
            w,
            2,
            &ramp("caption", theme.danger),
        );
        y += 44.0;
    }
    if dialog.more {
        f.text_left("Sign-in method", Rect::new(x, y, w, 20.0), &ramp("caption", theme.text_secondary));
        segmented(f, x, y + 24.0, w, &[("PEAP", Choice::Method(EapMethod::Peap)), ("TTLS", Choice::Method(EapMethod::Ttls))], Choice::Method(dialog.method), enabled);
        y += 66.0;
        f.text_left("Inside the tunnel", Rect::new(x, y, w, 20.0), &ramp("caption", theme.text_secondary));
        segmented(
            f,
            x,
            y + 24.0,
            w,
            &[("MSCHAPv2", Choice::Inner(Phase2::Mschapv2)), ("PAP", Choice::Inner(Phase2::Pap)), ("GTC", Choice::Inner(Phase2::Gtc))],
            Choice::Inner(dialog.inner),
            enabled,
        );
        y += 66.0;
        field(f, ANONYMOUS, y);
        y += FIELD_ROW;
    }
    checkbox(f, Rect::new(x - 4.0, y, w + 8.0, CHECK_ROW), "Remember my sign-in info", dialog.remember, enabled, Action::Dialog(Act::Check));
    y += CHECK_ROW + 4.0;
    let more = if dialog.more { "Fewer options" } else { "More options" };
    let more_w = f.res.text.measure(more, &ramp("body", theme.text)).0 + 24.0;
    f.button(Rect::new(x - 8.0, y, more_w, 28.0), more, ButtonKind::Subtle, enabled, Action::Dialog(Act::More));
    let files = "Certificates and smart cards: Settings";
    let files_w = f.res.text.measure(files, &ramp("body", theme.text)).0 + 24.0;
    f.button(Rect::new(panel.right() - 24.0 - files_w + 8.0, y, files_w, 28.0), files, ButtonKind::Subtle, enabled, Action::Dialog(Act::OpenSettings));
    dialogs::footer(f, panel, "Connect", "Cancel", dialog.ready(), true);
}

#[cfg(test)]
mod tests {
    use boswas_services::SecretField;

    use super::*;

    fn request(kind: SecretKind, fields: Vec<SecretField>) -> SecretRequest {
        SecretRequest { id: 4, kind, connection: "Office".into(), vpn_type: String::new(), message: String::new(), fields, remember: Some(false), retry: false }
    }

    fn field(key: &str, secret: bool, value: &str, optional: bool) -> SecretField {
        SecretField { key: key.into(), label: key.into(), secret, value: value.into(), optional }
    }

    #[test]
    fn the_prompt_starts_where_typing_is_needed_and_wipes_secrets() {
        let mut dialog = SecretDialog::new(request(SecretKind::WifiEnterprise, vec![field("identity", false, "asha", false), field("password", true, "never shown", false)]));
        assert_eq!(dialog.fields[0].text(), "asha", "a known user name is filled in");
        assert!(dialog.fields[1].is_empty(), "a secret is never filled in");
        assert_eq!(dialog.active, 1);
        assert!(!dialog.ready());
        dialog.field().unwrap().insert("s3cret");
        assert!(dialog.ready());
        let answer = dialog.answer();
        assert_eq!(answer.len(), 2);
        assert_eq!((answer[0].0.as_str(), answer[0].1.expose()), ("identity", "asha"));
        assert_eq!(answer[1].1.expose(), "s3cret");
        assert!(dialog.fields[1].is_empty(), "the password is wiped from the field");
        assert_eq!(dialog.fields[0].text(), "asha");
        // Tab goes through the fields.
        dialog.active = 0;
        assert!(dialog.next_field(false));
        assert!(!dialog.next_field(false));
        assert!(dialog.next_field(true));
        assert!(!dialog.next_field(true));
    }

    #[test]
    fn signing_in_shows_progress_and_failures_keep_the_prompt_open() {
        let mut dialog = SecretDialog::new(request(SecretKind::Vpn, vec![field("username", false, "asha", false), field("password", true, "", false), field("code", true, "", true)]));
        dialog.field().unwrap().insert("pw");
        assert!(dialog.ready(), "the optional code may stay empty");
        let answer = dialog.answer();
        assert_eq!(answer.len(), 2, "an empty optional field is not sent");
        assert!(!dialog.progress(SecretProgress::Working("Signing in…".into())));
        assert!(!dialog.ready() && dialog.field().is_none(), "nothing is typed while signing in");
        assert!(!dialog.progress(SecretProgress::Failed("Login failed.\u{1b}".into())));
        assert_eq!(dialog.error.as_deref(), Some("Login failed."));
        assert_eq!(dialog.active, 1);
        assert!(dialog.progress(SecretProgress::Done));
    }

    #[test]
    fn the_enterprise_sign_in_builds_what_the_services_take() {
        let mut dialog = EnterpriseDialog::new("Office".into());
        assert!(!dialog.ready());
        dialog.field().unwrap().insert("asha@example.com ");
        assert!(dialog.next_field(false));
        dialog.field().unwrap().insert("pw");
        assert!(dialog.next_field(false));
        assert_eq!(dialog.active, DOMAIN);
        // The system's authorities sign certificates for anybody: Connect
        // waits for the domain the network's certificate must be for.
        assert!(!dialog.ready(), "no domain");
        dialog.field().unwrap().insert("com");
        assert!(!dialog.ready(), "a top-level domain matches every certificate under it");
        dialog.field().unwrap().clear();
        dialog.field().unwrap().insert("radius.example.com");
        assert!(!dialog.next_field(false), "the anonymous identity is under More options");
        assert!(dialog.ready());
        let login = dialog.login();
        assert_eq!((login.identity.as_str(), login.password.expose(), login.domain.as_str()), ("asha@example.com", "pw", "radius.example.com"));
        assert_eq!((login.method, login.phase2, login.ca, login.remember), (EapMethod::Peap, Phase2::Mschapv2, CaChoice::System, true));
        assert!(dialog.fields[PASSWORD].is_empty(), "the password is wiped");

        // Not checking the certificate drops the domain; more options add
        // the method, the inner sign-in and the anonymous identity.
        dialog.active = DOMAIN;
        dialog.choose(Choice::Certificate(CaChoice::DoNotValidate));
        assert_eq!(dialog.active, PASSWORD, "the domain field went away");
        dialog.more = true;
        dialog.choose(Choice::Method(EapMethod::Ttls));
        dialog.choose(Choice::Inner(Phase2::Pap));
        assert_eq!(dialog.visible(), [IDENTITY, PASSWORD, ANONYMOUS]);
        dialog.fields[PASSWORD].insert("pw2");
        dialog.fields[ANONYMOUS].insert("anonymous@example.com");
        let login = dialog.login();
        assert_eq!((login.method, login.phase2, login.ca), (EapMethod::Ttls, Phase2::Pap, CaChoice::DoNotValidate));
        assert_eq!((login.domain.as_str(), login.anonymous_identity.as_str()), ("", "anonymous@example.com"));
        dialog.busy = true;
        dialog.choose(Choice::Method(EapMethod::Peap));
        assert_eq!(dialog.method, EapMethod::Ttls, "nothing changes while connecting");
        dialog.failed("The passphrase is missing or wrong.");
        assert!(!dialog.busy && dialog.error.is_some());
        assert!(dialog.height() > EnterpriseDialog::new("x".into()).height());
    }
}
