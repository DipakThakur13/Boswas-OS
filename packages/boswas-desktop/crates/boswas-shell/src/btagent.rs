//! The Bluetooth pairing dialog: what the session's pairing agent asks
//! (a PIN or passkey to type, a code to type on the device, a number to
//! compare, a device that wants to pair or to use a service).
//!
//! Agreeing is never the default where nothing is typed: like the screen
//! capture question, "Pair" or "Allow" works only after the dialog has been
//! on screen for [`dialogs::SCREEN_GUARD`], and Enter alone answers only
//! where a code was typed.

use std::time::Instant;

use boswas_services::{PairingKind, PairingRequest, Secret};

use crate::{
    action::Action,
    dialogs::{self, Act},
    ui::{ramp, Echo, Frame, Rect, TextField},
};

pub const WIDTH: f32 = 440.0;

pub struct PairingDialog {
    pub request: PairingRequest,
    pub field: TextField,
    pub opened: Instant,
}

impl PairingDialog {
    pub fn new(request: PairingRequest) -> Self {
        Self { request, field: TextField::default(), opened: Instant::now() }
    }

    /// Takes a newer state of the same request (a passkey shown on the
    /// device as keys are typed there).
    pub fn update(&mut self, request: PairingRequest) {
        if request.id == self.request.id {
            self.request = request;
        }
    }

    /// The person types something.
    pub fn typed(&self) -> bool {
        matches!(self.request.kind, PairingKind::EnterPin | PairingKind::EnterPasskey)
    }

    /// The device shows nothing to agree to: only Cancel.
    pub fn shows_only(&self) -> bool {
        matches!(self.request.kind, PairingKind::ShowPin(_) | PairingKind::ShowPasskey { .. })
    }

    /// Whether the agreeing button works now.
    pub fn ready(&self) -> bool {
        match &self.request.kind {
            PairingKind::EnterPin => {
                let pin = self.field.text().trim();
                !pin.is_empty() && pin.len() <= 16 && pin.chars().all(|c| c.is_ascii_alphanumeric())
            }
            PairingKind::EnterPasskey => {
                let passkey = self.field.text().trim();
                !passkey.is_empty() && passkey.len() <= 6 && passkey.chars().all(|c| c.is_ascii_digit())
            }
            PairingKind::ShowPin(_) | PairingKind::ShowPasskey { .. } => false,
            PairingKind::Confirm(_) | PairingKind::Authorize | PairingKind::Service(_) => self.opened.elapsed() >= dialogs::SCREEN_GUARD,
        }
    }

    /// The typed code for the agent (the field is wiped).
    pub fn code(&mut self) -> Option<Secret> {
        self.typed().then(|| Secret::new(std::mem::take(&mut *self.field.take()).trim().to_owned()))
    }

    pub fn height(&self) -> f32 {
        let body = match &self.request.kind {
            PairingKind::EnterPin | PairingKind::EnterPasskey => 92.0,
            PairingKind::ShowPin(_) | PairingKind::ShowPasskey { .. } | PairingKind::Confirm(_) => 110.0,
            PairingKind::Authorize | PairingKind::Service(_) => 64.0,
        };
        let warning = if self.request.solicited { 0.0 } else { 40.0 };
        112.0 + body + warning + 72.0
    }

    pub(crate) fn title(&self) -> String {
        let name = &self.request.name;
        match &self.request.kind {
            PairingKind::Service(_) => format!("Allow {name}?"),
            PairingKind::Authorize => format!("Pair with {name}?"),
            _ => format!("Pair with {name}"),
        }
    }

    fn text(&self) -> String {
        let name = &self.request.name;
        match &self.request.kind {
            PairingKind::EnterPin => "Type the PIN for the device. Many devices use 0000 or 1234, or the PIN in their manual.".into(),
            PairingKind::EnterPasskey => format!("Type the 6-digit code that {name} shows."),
            PairingKind::ShowPin(_) | PairingKind::ShowPasskey { .. } => format!("Type this code on {name}, then press Enter on it."),
            PairingKind::Confirm(_) => format!("Does {name} show this code? Pair only if it is the same."),
            PairingKind::Authorize => format!("{name} wants to pair with this device."),
            PairingKind::Service(service) => format!("{name} wants to use {service} on this device."),
        }
    }

    fn primary(&self) -> &'static str {
        match self.request.kind {
            PairingKind::Service(_) | PairingKind::Authorize => "Allow",
            _ => "Pair",
        }
    }
}

/// Six digits in two groups, as devices show them.
pub fn passkey_text(passkey: u32) -> String {
    let digits = format!("{:06}", passkey.min(999_999));
    format!("{} {}", &digits[..3], &digits[3..])
}

pub fn draw(f: &mut Frame, dialog: &PairingDialog, panel: Rect) {
    let theme = f.theme();
    let x = panel.x + 24.0;
    let w = panel.w - 48.0;
    let icon = dialog.request.icon.as_str();
    let icons: Vec<&str> = [icon, "bluetooth-active-symbolic"].into_iter().filter(|name| !name.is_empty()).collect();
    f.icon_or_placeholder(&icons, x, panel.y + 26.0, 20.0);
    f.text_left(&dialog.title(), Rect::new(x + 30.0, panel.y + 20.0, w - 30.0, 32.0), &ramp("subtitle", theme.text));
    f.text_left(&dialog.request.address, Rect::new(x + 30.0, panel.y + 50.0, w - 30.0, 18.0), &ramp("caption", theme.text_muted));
    let mut y = panel.y + 78.0;
    y += f.text_wrapped(&dialog.text(), x, y, w, 3, &ramp("body", theme.text)) + 12.0;
    if !dialog.request.solicited {
        f.text_wrapped("Only go on if you started this on the device or in Settings.", x, y, w, 2, &ramp("caption", theme.warning));
        y += 40.0;
    }
    match &dialog.request.kind {
        PairingKind::EnterPin | PairingKind::EnterPasskey => {
            let placeholder = if matches!(dialog.request.kind, PairingKind::EnterPin) { "PIN" } else { "6-digit code" };
            let field = Rect::new(x, y + 8.0, w, 32.0);
            f.area(field, Action::Dialog(Act::Field));
            f.text_box(field, &dialog.field, placeholder, true, Echo::Plain, 10.0, 10.0);
        }
        PairingKind::ShowPin(pin) => code(f, Rect::new(x, y, w, 64.0), pin, None),
        PairingKind::ShowPasskey { passkey, entered } => code(f, Rect::new(x, y, w, 64.0), &passkey_text(*passkey), Some(*entered as usize)),
        PairingKind::Confirm(passkey) => code(f, Rect::new(x, y, w, 64.0), &passkey_text(*passkey), None),
        PairingKind::Authorize | PairingKind::Service(_) => {}
    }
    if dialog.shows_only() {
        dialogs::footer_cancel(f, panel, "Cancel");
    } else {
        // Agreeing without typing is never the default button.
        dialogs::footer(f, panel, dialog.primary(), if dialog.typed() { "Cancel" } else { "Don't allow" }, dialog.ready(), dialog.typed());
    }
}

/// A code in large figures; the first `entered` digits (typed on the
/// device so far) in the accent colour.
fn code(f: &mut Frame, rect: Rect, text: &str, entered: Option<usize>) {
    let theme = f.theme();
    f.card(rect, boswas_ui::tokens::tokens().radius_control);
    let style = ramp("title", theme.text);
    let accent = ramp("title", theme.accent_text);
    let width = f.res.text.measure(text, &style).0;
    let mut cx = rect.x + (rect.w - width) / 2.0;
    let top = rect.y + (rect.h - style.line_height()) / 2.0;
    let mut digits = 0;
    for ch in text.chars() {
        let piece = ch.to_string();
        let typed = entered.is_some_and(|entered| ch.is_ascii_digit() && digits < entered);
        if ch.is_ascii_digit() {
            digits += 1;
        }
        cx += f.text(&piece, cx, top, None, if typed { &accent } else { &style });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(kind: PairingKind) -> PairingRequest {
        PairingRequest { id: 3, address: "AA:BB:CC:00:00:01".into(), name: "Keyboard".into(), icon: "input-keyboard".into(), kind, solicited: true }
    }

    #[test]
    fn codes_are_checked_before_they_are_sent() {
        let mut pin = PairingDialog::new(request(PairingKind::EnterPin));
        assert!(!pin.ready());
        pin.field.insert("12 34");
        assert!(!pin.ready());
        pin.field.clear();
        pin.field.insert("0000");
        assert!(pin.ready());
        assert_eq!(pin.code().unwrap().expose(), "0000");
        assert!(pin.field.is_empty(), "the PIN is wiped");
        let mut passkey = PairingDialog::new(request(PairingKind::EnterPasskey));
        passkey.field.insert("1234567");
        assert!(!passkey.ready());
        passkey.field.backspace();
        assert!(passkey.ready());
    }

    #[test]
    fn agreeing_without_typing_waits_for_the_guard() {
        let mut confirm = PairingDialog::new(request(PairingKind::Confirm(12345)));
        assert!(!confirm.ready(), "not at once");
        confirm.opened = Instant::now() - dialogs::SCREEN_GUARD;
        assert!(confirm.ready());
        assert!(confirm.code().is_none());
        let show = PairingDialog::new(request(PairingKind::ShowPasskey { passkey: 42, entered: 0 }));
        assert!(show.shows_only() && !show.ready());
        assert_eq!(passkey_text(42), "000 042");
        assert_eq!(passkey_text(123456), "123 456");
        let mut shown = show;
        shown.update(PairingRequest { kind: PairingKind::ShowPasskey { passkey: 42, entered: 2 }, ..request(PairingKind::Authorize) });
        assert_eq!(shown.request.kind, PairingKind::ShowPasskey { passkey: 42, entered: 2 });
        shown.update(PairingRequest { id: 9, ..request(PairingKind::Authorize) });
        assert_eq!(shown.request.id, 3, "another request does not replace it");
        let mut stranger = request(PairingKind::Authorize);
        stranger.solicited = false;
        assert!(PairingDialog::new(stranger).height() > PairingDialog::new(request(PairingKind::Authorize)).height());
    }
}
