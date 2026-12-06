//! The connection prompts drawn for checking and for people to look at:
//! the network sign-in (Wi-Fi, 802.1X, VPN with a one-time code, an
//! OpenConnect sign-in that failed), the enterprise Wi-Fi sign-in, every
//! kind of Bluetooth pairing question, the screen chooser with two
//! monitors, and quick settings with the VPN tile and page; in both
//! schemes, at 100 and 200 %.
//!
//! `BOSWAS_SHELL_PICTURES=DIR cargo test -p boswas-shell -- --ignored
//! connect_pictures` writes them (icons from the themes in `XDG_DATA_DIRS`).

use std::time::{Duration, Instant};

use boswas_services::{CaChoice, PairingKind, PairingRequest, SecretField, SecretKind, SecretProgress, SecretRequest, VpnConnection};
use boswas_ui::{tokens::tokens, Scheme, Theme};

use crate::{
    action::Action,
    btagent::PairingDialog,
    chooser::{ChooserDialog, Monitor},
    dialogs::{self, Act, Dialog},
    netprompt::{EnterpriseDialog, SecretDialog},
    quick,
    state::State,
    taskbar,
    ui::{testing, Rect, Resources},
    PAD,
};

fn field(key: &str, label: &str, secret: bool, value: &str, optional: bool) -> SecretField {
    SecretField { key: key.into(), label: label.into(), secret, value: value.into(), optional }
}

fn secret(kind: SecretKind, connection: &str, vpn_type: &str, message: &str, fields: Vec<SecretField>, remember: Option<bool>, retry: bool) -> SecretRequest {
    SecretRequest { id: 1, kind, connection: connection.into(), vpn_type: vpn_type.into(), message: message.into(), fields, remember, retry }
}

fn pairing(kind: PairingKind, solicited: bool) -> PairingRequest {
    PairingRequest { id: 2, address: "AA:BB:CC:00:00:01".into(), name: "Studio Keyboard".into(), icon: "input-keyboard".into(), kind, solicited }
}

/// Every connection dialog, by name, as people meet them.
fn dialogs() -> Vec<(&'static str, Dialog)> {
    let mut wifi = SecretDialog::new(secret(
        SecretKind::Wifi,
        "Home",
        "",
        "",
        vec![field("psk", "Password", true, "", false)],
        Some(true),
        true,
    ));
    wifi.fields[0].insert("correct horse");
    let mut eap = SecretDialog::new(secret(
        SecretKind::WifiEnterprise,
        "Boswas-Corp",
        "",
        "",
        vec![field("identity", "User name", false, "asha@boswas.example", false), field("password", "Password", true, "", false)],
        Some(false),
        false,
    ));
    eap.fields[1].insert("s3cret");
    let mut code = SecretDialog::new(secret(
        SecretKind::Vpn,
        "Head office",
        "OpenVPN",
        "Enter the 6-digit code from your authenticator app.",
        vec![field("challenge-response", "Response", true, "", false)],
        None,
        false,
    ));
    code.fields[0].insert("482");
    let mut openconnect = SecretDialog::new(secret(
        SecretKind::Vpn,
        "Campus VPN",
        "OpenConnect",
        "",
        vec![field("username", "User name", false, "asha", false), field("password", "Password", true, "", false), field("code", "Second password or code (if you have one)", true, "", true)],
        None,
        false,
    ));
    openconnect.progress(SecretProgress::Failed("The VPN server did not accept the sign-in: Login failed.".into()));
    let wired = SecretDialog::new(secret(
        SecretKind::Wired,
        "Office wired",
        "",
        "",
        vec![field("identity", "User name", false, "", false), field("private-key-password", "Private key password", true, "", false)],
        Some(true),
        false,
    ));
    let mut sign_in = EnterpriseDialog::new("Boswas-Corp".into());
    sign_in.fields[0].insert("asha@boswas.example");
    sign_in.fields[1].insert("s3cret");
    sign_in.active = 2;
    let mut unsafe_sign_in = EnterpriseDialog::new("Guest-802.1X".into());
    unsafe_sign_in.ca = CaChoice::DoNotValidate;
    unsafe_sign_in.more = true;
    unsafe_sign_in.fields[0].insert("visitor");
    unsafe_sign_in.failed("Could not join the network. Check the passphrase.");
    let mut pin = PairingDialog::new(pairing(PairingKind::EnterPin, true));
    pin.field.insert("0000");
    let mut confirm = PairingDialog::new(pairing(PairingKind::Confirm(482_913), true));
    confirm.opened = Instant::now() - Duration::from_secs(1);
    let show = PairingDialog::new(pairing(PairingKind::ShowPasskey { passkey: 305_712, entered: 3 }, true));
    let stranger = PairingDialog::new(PairingRequest { name: "Free Headphones".into(), icon: "audio-headphones".into(), ..pairing(PairingKind::Authorize, false) });
    let service = PairingDialog::new(PairingRequest { name: "Phone".into(), icon: "phone".into(), ..pairing(PairingKind::Service("contacts and messages".into()), true) });
    let monitors = vec![
        Monitor { name: "eDP-1".into(), model: "Built-in display".into(), pixels: (2560, 1600), area: (0, 0, 1280, 800) },
        Monitor { name: "HDMI-A-1".into(), model: "Studio 27".into(), pixels: (3840, 2160), area: (1280, 0, 1920, 1080) },
    ];
    let mut chooser = ChooserDialog::new(7, monitors);
    chooser.choose(1);
    vec![
        ("secret-wifi", Dialog::Secret(wifi)),
        ("secret-8021x", Dialog::Secret(eap)),
        ("secret-wired-tls", Dialog::Secret(wired)),
        ("secret-vpn-code", Dialog::Secret(code)),
        ("secret-openconnect-failed", Dialog::Secret(openconnect)),
        ("enterprise-sign-in", Dialog::Enterprise(sign_in)),
        ("enterprise-unchecked-more", Dialog::Enterprise(unsafe_sign_in)),
        ("pair-pin", Dialog::Pairing(pin)),
        ("pair-compare", Dialog::Pairing(confirm)),
        ("pair-show-passkey", Dialog::Pairing(show)),
        ("pair-unsolicited", Dialog::Pairing(stranger)),
        ("pair-service", Dialog::Pairing(service)),
        ("share-screen-chooser", Dialog::Chooser(chooser)),
    ]
}

#[test]
fn every_connection_dialog_fits_and_offers_its_answers() {
    let st = State::for_tests();
    for scheme in [Scheme::Dark, Scheme::Light] {
        for (name, dialog) in dialogs() {
            let (w, h) = dialog.size();
            let (_, hits) = testing::render(w + 2.0 * PAD, h + 2.0 * PAD, 1.0, scheme, None, None, |f| dialogs::draw(f, &st, &dialog, Rect::new(PAD, PAD, w, h)));
            assert!(testing::hits_are_inside(&hits, w + 2.0 * PAD, h + 2.0 * PAD), "{name}: a control is outside the dialog");
            assert!(hits.iter().any(|hit| hit.action == Action::Dialog(Act::Cancel)), "{name}: no way to cancel");
            // The answering button works exactly when there is an answer.
            let answerable = match &dialog {
                Dialog::Secret(secret) => secret.ready(),
                Dialog::Enterprise(sign_in) => sign_in.ready(),
                Dialog::Pairing(pairing) => pairing.ready(),
                Dialog::Chooser(chooser) => chooser.selected.is_some(),
                _ => true,
            };
            assert_eq!(hits.iter().any(|hit| hit.action == Action::Dialog(Act::Primary)), answerable, "{name}: the answering button");
            // Nothing is drawn under the footer's buttons.
            let footer_top = PAD + h - 72.0;
            assert!(
                hits.iter().filter(|hit| !matches!(hit.action, Action::Dialog(Act::Primary | Act::Cancel) | Action::None)).all(|hit| hit.rect.bottom() <= footer_top + 1.0),
                "{name}: a control runs into the footer"
            );
        }
    }
    // Fields are reached by their own actions.
    let (_, Dialog::Secret(eap)) = dialogs().swap_remove(1) else { unreachable!() };
    let dialog = Dialog::Secret(eap);
    let (w, h) = dialog.size();
    let (_, hits) = testing::render(w + 2.0 * PAD, h + 2.0 * PAD, 1.0, Scheme::Dark, None, None, |f| dialogs::draw(f, &st, &dialog, Rect::new(PAD, PAD, w, h)));
    for index in 0..2 {
        assert!(hits.iter().any(|hit| hit.action == Action::Dialog(Act::Input(index))), "field {index}");
    }
    assert!(hits.iter().any(|hit| hit.action == Action::Dialog(Act::Check)), "the remember box");
}

#[test]
fn the_vpn_tile_appears_with_a_vpn_and_opens_its_page() {
    let mut st = State::for_tests();
    let (_, before) = quick::panel_size(&st, (1366.0, 768.0));
    st.sys.network.vpns = vec![VpnConnection { uuid: "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70".into(), name: "Head office".into(), kind: "OpenVPN".into(), active: true, connecting: false }];
    let (pw, ph) = quick::panel_size(&st, (1366.0, 768.0));
    assert!(ph > before, "a row for the VPN tile");
    let panel = Rect::new(PAD, PAD, pw, ph);
    let (_, hits) = testing::render(pw + 2.0 * PAD, ph + 2.0 * PAD, 1.0, Scheme::Dark, None, None, |f| quick::draw(f, &st, panel));
    assert!(hits.iter().any(|hit| hit.action == Action::Quick(quick::Act::VpnToggle)));
    assert!(hits.iter().any(|hit| hit.action == Action::Quick(quick::Act::VpnPage)));
    st.quick.open_page(quick::Page::Vpn);
    let (pw, ph) = quick::panel_size(&st, (1366.0, 768.0));
    let (_, hits) = testing::render(pw + 2.0 * PAD, ph + 2.0 * PAD, 1.0, Scheme::Dark, None, None, |f| quick::draw(f, &st, Rect::new(PAD, PAD, pw, ph)));
    assert!(hits.iter().any(|hit| hit.action == Action::Quick(quick::Act::Vpn(0))));
}

struct Shot<'a> {
    out: &'a std::path::Path,
    size: (f32, f32),
    scale: f32,
    scheme: Scheme,
}

impl Shot<'_> {
    fn resources(&self, background: &crate::wallpaper::Background) -> Resources {
        let theme = Theme::of(self.scheme);
        let mut res = Resources::new(theme);
        let (w, h) = self.size;
        res.backdrop = background.reduced(theme, w, h).and_then(|reduced| boswas_ui::material::Backdrop::new(&reduced, w, h));
        res
    }

    /// The desktop with one surface over it at `origin`; `smoke` dims the
    /// desktop as behind a dialog.
    fn compose(&self, st: &State, name: &str, origin: (f32, f32), surface: (f32, f32), smoke: bool, draw: &dyn Fn(&mut crate::ui::Frame)) {
        let (w, h) = self.size;
        let mut background = crate::wallpaper::Background::default();
        background.load_picture("");
        let bar = tokens().shell("taskbar-height");
        let (bar_canvas, _) = testing::render_with(self.resources(&background), w, bar, self.scale, None, None, |f| taskbar::draw(f, st));
        let (top, _) = testing::render_with(self.resources(&background), surface.0, surface.1, self.scale, None, None, |f| {
            f.origin = origin;
            draw(f);
        });
        let theme = Theme::of(self.scheme);
        let (canvas, _) = testing::render(w, h, self.scale, self.scheme, None, None, |f| {
            background.paint(f.canvas, theme);
            f.canvas.draw_pixmap(bar_canvas.pixmap(), 0.0, h - bar, w, bar, 1.0);
            if smoke {
                let smoke = tokens().material(self.scheme, "smoke");
                f.canvas.fill_rect(0.0, 0.0, w, h, smoke.tint.alpha(smoke.tint_opacity));
            }
            f.canvas.draw_pixmap(top.pixmap(), origin.0, origin.1, surface.0, surface.1, 1.0);
        });
        let file = format!("{name}-{}-{}.png", (self.scale * 100.0) as u32, if self.scheme == Scheme::Dark { "dark" } else { "light" });
        std::fs::write(self.out.join(file), boswas_ui::icons::encode_png(canvas.pixmap()).unwrap()).unwrap();
    }
}

#[test]
#[ignore = "writes pictures for people to look at"]
fn connect_pictures() {
    let Some(out) = std::env::var_os("BOSWAS_SHELL_PICTURES").map(std::path::PathBuf::from) else {
        return;
    };
    std::fs::create_dir_all(&out).unwrap();
    let mut st = State::for_tests();
    st.status.time = "09:41".into();
    st.sys.network.vpns = vec![
        VpnConnection { uuid: "6c1f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f70".into(), name: "Head office".into(), kind: "OpenVPN".into(), active: true, connecting: false },
        VpnConnection { uuid: "7d2f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f71".into(), name: "Campus VPN".into(), kind: "OpenConnect".into(), active: false, connecting: false },
        VpnConnection { uuid: "8e3f4a2e-9b0d-4c3e-8f1a-2b3c4d5e6f72".into(), name: "home-wg".into(), kind: "WireGuard".into(), active: false, connecting: false },
    ];
    for scheme in [Scheme::Dark, Scheme::Light] {
        for scale in [1.0, 2.0] {
            let shot = Shot { out: &out, size: (1366.0, 768.0), scale, scheme };
            let (w, h) = shot.size;
            for (name, dialog) in dialogs() {
                let (dw, dh) = dialog.size();
                let (sw, sh) = (dw + 2.0 * PAD, dh + 2.0 * PAD);
                let origin = (((w - dw) / 2.0 - PAD).floor(), ((h - dh) / 2.0 - PAD).floor().max(0.0));
                shot.compose(&st, name, origin, (sw, sh), true, &|f| dialogs::draw(f, &st, &dialog, Rect::new(PAD, PAD, dw, dh)));
            }
            let bar = tokens().shell("taskbar-height");
            for page in [quick::Page::Main, quick::Page::Vpn] {
                let mut q = State::for_tests();
                q.sys.network.vpns = st.sys.network.vpns.clone();
                q.quick.open_page(page);
                let (pw, ph) = quick::panel_size(&q, shot.size);
                let (sw, sh) = (pw + 2.0 * PAD, ph + 2.0 * PAD);
                let name = if page == quick::Page::Main { "quick-vpn-tile" } else { "quick-vpn-page" };
                shot.compose(&q, name, (w - sw, h - bar - sh), (sw, sh), false, &|f| quick::draw(f, &q, Rect::new(PAD, PAD, pw, ph)));
            }
        }
    }
}
