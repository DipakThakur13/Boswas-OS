//! Signing in with a work or school account at the login screen, and an
//! expired password at the login and lock screens.
//!
//! * **Other user** takes `name@domain` and `DOMAIN\name` (SSSD knows both)
//!   and `.\name` for an account of this device, as Windows does; a name the
//!   password database knows is passed on as it knows it (SSSD's
//!   `name@domain`). On a device that joined a domain the line under the
//!   fields says which ("Sign in to: corp.example.com"); boswas-sysops writes
//!   the domain to `/var/lib/boswas/identity/domain.conf` when it joins.
//! * **The domain's people who signed in here before** are listed after the
//!   accounts of the device: realmd gives a domain account the home folder
//!   `/home/name@domain`, which pam_mkhomedir creates at the first sign-in;
//!   the most recently changed come first.
//! * **An expired password** (greetd's NEW_AUTHTOK_REQD at the login screen,
//!   PAM's at the lock screen): the person types a new password twice; it is
//!   changed with pam_chauthtok through `/etc/pam.d/boswas-password`, which
//!   reaches SSSD only (the domain applies its own rules), and the sign-in or
//!   unlock goes on with the new password. Accounts of the device change an
//!   expired password with an administrator's help: changing it needs root.

use std::path::Path;

use boswas_ui::{glass::Kind as GlassKind, tokens::tokens, Rgba};
use zeroize::Zeroizing;

use crate::{
    action::Action,
    glyph::Glyph,
    lock::Act,
    ui::{ramp, Echo, Frame, Rect, TextField},
};

/// What boswas-sysops writes when the device joins a domain.
pub const DOMAIN_FILE: &str = "/var/lib/boswas/identity/domain.conf";
/// The PAM service that changes an expired password of a work or school account (boswas-identity).
pub const PASSWORD_SERVICE: &str = "boswas-password";
/// Domain accounts listed at the login screen, at most.
pub const MAX_DOMAIN_USERS: usize = 6;
/// The longest new password accepted.
pub const MAX_PASSWORD_BYTES: usize = 512;
/// The line under the fields of the login screen for a listed account.
pub const GREETER_HINT: &str = "Sign in to Boswas OS";

/// The domain of domain.conf's text (`DOMAIN="corp.example.com"`), if it is a domain name.
pub fn joined_domain(text: &str) -> Option<String> {
    text.lines().find_map(|line| {
        let value = line.trim().strip_prefix("DOMAIN=\"")?.strip_suffix('"')?.to_ascii_lowercase();
        let valid = value.len() <= 253
            && value.contains('.')
            && value.split('.').all(|label| {
                !label.is_empty() && label.len() <= 63 && !label.starts_with('-') && !label.ends_with('-')
                    && label.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
            });
        valid.then_some(value)
    })
}

/// The domain this device joined, if any.
pub fn read_joined_domain() -> Option<String> {
    std::fs::read_to_string(DOMAIN_FILE).ok().and_then(|text| joined_domain(&text))
}

/// The name PAM and greetd get for what was typed in "User name": `.\name`
/// is an account of this device; a name the password database knows is
/// passed as it knows it (`DOMAIN\name` becomes SSSD's `name@domain`);
/// anything else as typed.
pub fn login_name(typed: &str, lookup: impl Fn(&str) -> Option<String>) -> String {
    let typed = typed.trim();
    let typed = typed.strip_prefix(".\\").unwrap_or(typed);
    if typed.is_empty() || typed.len() > 256 || typed.chars().any(char::is_control) {
        return typed.to_owned();
    }
    lookup(typed).unwrap_or_else(|| typed.to_owned())
}

/// The domain accounts that signed in on this device before, from the home
/// folders `(name, modified)`: `name@domain` of the joined domain, most
/// recently changed first, without accounts already listed, with their full
/// names where the password database knows them.
pub fn domain_users(
    homes: &[(String, i64)],
    domain: &str,
    listed: &[(String, String)],
    full_name: impl Fn(&str) -> Option<String>,
) -> Vec<(String, String)> {
    let suffix = format!("@{}", domain.to_ascii_lowercase());
    let mut found: Vec<&(String, i64)> = homes
        .iter()
        .filter(|(name, _)| {
            let lower = name.to_ascii_lowercase();
            lower.ends_with(&suffix) && lower.len() > suffix.len() && !name.contains('/') && !name.chars().any(char::is_control)
        })
        .filter(|(name, _)| !listed.iter().any(|(login, _)| login.eq_ignore_ascii_case(name)))
        .collect();
    found.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    found
        .into_iter()
        .take(MAX_DOMAIN_USERS)
        .map(|(name, _)| (name.clone(), full_name(name).filter(|full| full != name).unwrap_or_default()))
        .collect()
}

/// The domain accounts of [`domain_users`] from `/home` and the password database.
pub fn read_domain_users(domain: &str, listed: &[(String, String)]) -> Vec<(String, String)> {
    let homes: Vec<(String, i64)> = std::fs::read_dir(Path::new("/home"))
        .map(|entries| {
            entries
                .flatten()
                .filter_map(|entry| {
                    let name = entry.file_name().into_string().ok()?;
                    let modified = entry.metadata().ok()?.modified().ok()?;
                    let seconds = modified.duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
                    Some((name, seconds))
                })
                .collect()
        })
        .unwrap_or_default();
    domain_users(&homes, domain, listed, |name| crate::pam::lookup_user(name).map(|(_, full)| full))
}

/// The line under the fields of "Other user" on a device that joined `domain`.
pub fn sign_in_hint(domain: &str) -> String {
    let short = domain.split('.').next().unwrap_or(domain).to_uppercase();
    format!("Sign in to: {domain} (name@{domain} or {short}\\name)")
}

/// The form of an expired password: the new password, twice.
pub struct ChangeView {
    /// The password that has expired (pam_chauthtok asks for it first); wiped when the view goes.
    pub old: Zeroizing<String>,
    pub new: TextField,
    pub confirm: TextField,
    /// 0: keys go to `new`, 1: to `confirm`.
    pub focus: usize,
}

impl ChangeView {
    pub fn new(old: Zeroizing<String>) -> Self {
        Self { old, new: TextField::default(), confirm: TextField::default(), focus: 0 }
    }

    /// The field keys go to.
    pub fn field(&mut self) -> &mut TextField {
        if self.focus == 0 {
            &mut self.new
        } else {
            &mut self.confirm
        }
    }

    pub fn next_field(&mut self) {
        self.focus = (self.focus + 1) % 2;
    }

    /// Why the new password cannot be used yet, if it cannot.
    pub fn problem(&self) -> Option<&'static str> {
        if self.new.is_empty() {
            Some("Type a new password.")
        } else if self.new.text().len() > MAX_PASSWORD_BYTES || self.new.text().contains('\0') {
            Some("This password is too long.")
        } else if self.new.text() != self.confirm.text() {
            Some("The two new passwords are not the same.")
        } else if self.new.text() == self.old.as_str() {
            Some("Choose a password other than the one that expired.")
        } else {
            None
        }
    }

    /// (the expired password, the new one) for the change; the fields are wiped.
    pub fn take(&mut self) -> (Zeroizing<String>, Zeroizing<String>) {
        let new = self.new.take();
        self.confirm.clear();
        (self.old.clone(), new)
    }
}

/// Draws the two fields of `change` from `rect` (one field's place) down,
/// with the submit button in the second; returns where the content below goes.
pub fn draw_change(f: &mut Frame, change: &ChangeView, rect: Rect, checking: bool) -> f32 {
    let theme = f.theme();
    let radius = tokens().radius_control;
    let mut y = rect.y;
    for (index, (field, placeholder)) in [(&change.new, "New password"), (&change.confirm, "Confirm new password")].into_iter().enumerate() {
        let field_rect = Rect::new(rect.x, y, rect.w, rect.h);
        f.area(field_rect, Action::Lock(Act::FocusChange(index)));
        if let Some(g) = f.glass() {
            boswas_ui::glass::draw_surface(f.canvas, field_rect.x, field_rect.y, field_rect.w, field_rect.h, radius, &g, GlassKind::Card, g.card, None);
        }
        let shown = if checking && index == 1 { "Changing the password…" } else { placeholder };
        f.text_box(field_rect, field, shown, change.focus == index && !checking, Echo::Secret { shown: false }, 12.0, if index == 1 { 44.0 } else { 12.0 });
        y += rect.h + 8.0;
    }
    let confirm = Rect::new(rect.x, rect.y + rect.h + 8.0, rect.w, rect.h);
    let submit = Rect::new(confirm.right() - 34.0, confirm.y + 4.0, 28.0, 28.0);
    let touch = f.hit(submit, Action::Lock(Act::Submit));
    f.tip("Change the password and sign in");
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
    let note = ramp("caption", Rgba::WHITE.alpha(0.85));
    f.text_centered("Your organisation's password rules apply.", Rect::new(rect.x - 40.0, y, rect.w + 80.0, note.line_height()), &note);
    y + note.line_height() + 12.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        lock::{self, AuthState, Stage},
        state::State,
        ui::testing,
    };
    use boswas_ui::Scheme;

    #[test]
    fn the_joined_domain_is_read_from_the_helpers_note() {
        let text = "# Written by boswas-sysops\nDOMAIN=\"Corp.Example.COM\"\nREALM=\"CORP.EXAMPLE.COM\"\n";
        assert_eq!(joined_domain(text).as_deref(), Some("corp.example.com"));
        for bad in ["", "DOMAIN=\"\"", "DOMAIN=\"localhost\"", "DOMAIN=\"a..b\"", "DOMAIN=\"-a.b\"", "DOMAIN=\"a b.c\"", "DOMAIN=corp.example.com"] {
            assert_eq!(joined_domain(bad), None, "{bad}");
        }
        assert_eq!(sign_in_hint("corp.example.com"), "Sign in to: corp.example.com (name@corp.example.com or CORP\\name)");
    }

    #[test]
    fn typed_names_are_passed_as_the_password_database_knows_them() {
        let sssd = |name: &str| match name {
            "BOSWAS\\alice" | "alice@boswas.test" | "Alice@BOSWAS.TEST" => Some("alice@boswas.test".to_owned()),
            "asha" => Some("asha".to_owned()),
            _ => None,
        };
        assert_eq!(login_name(" BOSWAS\\alice ", sssd), "alice@boswas.test");
        assert_eq!(login_name("Alice@BOSWAS.TEST", sssd), "alice@boswas.test");
        assert_eq!(login_name(".\\asha", sssd), "asha", "a local account, as Windows writes it");
        assert_eq!(login_name("nobody@else.test", sssd), "nobody@else.test", "unknown names go to PAM as typed");
        assert_eq!(login_name("a\nb", sssd), "a\nb", "never looked up");
    }

    #[test]
    fn the_domains_people_who_signed_in_before_are_listed() {
        let homes = vec![
            ("asha".to_owned(), 50),
            ("alice@boswas.test".to_owned(), 100),
            ("bob@boswas.test".to_owned(), 300),
            ("eve@other.test".to_owned(), 999),
            ("@boswas.test".to_owned(), 999),
            ("ravi@BOSWAS.TEST".to_owned(), 200),
        ];
        let listed = vec![("asha".to_owned(), "Asha Rao".to_owned())];
        let names = |name: &str| (name == "alice@boswas.test").then(|| "Alice Lab".to_owned());
        assert_eq!(
            domain_users(&homes, "boswas.test", &listed, names),
            vec![("bob@boswas.test".to_owned(), String::new()), ("ravi@BOSWAS.TEST".to_owned(), String::new()), ("alice@boswas.test".to_owned(), "Alice Lab".to_owned())]
        );
        let many: Vec<(String, i64)> = (0..20).map(|i| (format!("u{i}@boswas.test"), i)).collect();
        assert_eq!(domain_users(&many, "boswas.test", &[], |_| None).len(), MAX_DOMAIN_USERS);
        assert!(domain_users(&homes, "boswas.test", &[("bob@boswas.test".into(), String::new())], |_| None).iter().all(|(n, _)| n != "bob@boswas.test"));
    }

    #[test]
    fn a_new_password_is_typed_twice_and_differs_from_the_old_one() {
        let mut change = ChangeView::new(Zeroizing::new("old-pass".into()));
        assert_eq!(change.problem(), Some("Type a new password."));
        change.field().insert("new-pass-1");
        assert_eq!(change.problem(), Some("The two new passwords are not the same."));
        change.next_field();
        change.field().insert("new-pass-1");
        assert_eq!(change.problem(), None);
        let (old, new) = change.take();
        assert_eq!((old.as_str(), new.as_str()), ("old-pass", "new-pass-1"));
        assert!(change.new.is_empty() && change.confirm.is_empty());
        let mut same = ChangeView::new(Zeroizing::new("x".into()));
        same.new.insert("x");
        same.confirm.insert("x");
        assert_eq!(same.problem(), Some("Choose a password other than the one that expired."));
    }

    fn greeter() -> State {
        let mut st = State::for_tests();
        st.auth.greeter = true;
        st.auth.stage = Stage::SignIn;
        st.auth.users = vec![("asha".into(), "Asha Rao".into()), ("alice@boswas.test".into(), "Alice Lab".into())];
        st.auth.domain = Some("boswas.test".into());
        st
    }

    #[test]
    fn other_user_and_an_expired_password_draw() {
        let mut st = greeter();
        st.auth.other_user();
        assert_eq!(st.auth.hint, sign_in_hint("boswas.test"));
        st.auth.field().insert("BOSWAS\\alice");
        let other = testing::render(1366.0, 768.0, 1.0, Scheme::Dark, None, None, |f| lock::draw(f, &st, true)).0.data().to_vec();
        st.auth.change = Some(ChangeView::new(Zeroizing::new("old".into())));
        st.auth.state = AuthState::Failed(crate::greetd::EXPIRED.into());
        st.auth.field().insert("new");
        assert_eq!(st.auth.change.as_ref().unwrap().new.text(), "new", "keys go to the new password");
        let changing = testing::render(1366.0, 768.0, 1.0, Scheme::Dark, None, None, |f| lock::draw(f, &st, true)).0.data().to_vec();
        assert_ne!(other, changing);
        st.auth.sleep();
        assert!(st.auth.change.is_none(), "going back to the clock forgets the change");
    }

    /// Pictures for people to look at: `BOSWAS_SHELL_PICTURES=DIR cargo test -p boswas-shell -- --ignored other_user_pictures`.
    #[test]
    #[ignore = "writes pictures for people to look at"]
    fn other_user_pictures() {
        let Some(out) = std::env::var_os("BOSWAS_SHELL_PICTURES").map(std::path::PathBuf::from) else {
            return;
        };
        let mut background = crate::wallpaper::Background::default();
        background.load_picture("");
        for scheme in [Scheme::Dark, Scheme::Light] {
            let theme = boswas_ui::Theme::of(scheme);
            let tag = if scheme == Scheme::Dark { "dark" } else { "light" };
            let mut st = greeter();
            st.status.time = "09:41".into();
            st.auth.other_user();
            st.auth.field().insert("BOSWAS\\alice");
            st.auth.editing_user = false;
            st.auth.field().insert("secret");
            let mut pictures: Vec<(&str, State)> = vec![("other-user", st)];
            let mut expired = greeter();
            expired.auth.select(1);
            expired.auth.change = Some(ChangeView::new(Zeroizing::new("old".into())));
            expired.auth.state = AuthState::Failed(crate::greetd::EXPIRED.into());
            expired.auth.field().insert("new-password");
            pictures.push(("password-expired", expired));
            for (name, st) in pictures {
                let (w, h) = (1366.0, 768.0);
                let mut res = crate::ui::Resources::new(theme);
                res.backdrop = background.reduced(theme, w, h).and_then(|reduced| boswas_ui::material::Backdrop::new(&reduced, w, h));
                let (canvas, _) = testing::render_with(res, w, h, 1.0, None, None, |f| {
                    background.paint(f.canvas, theme);
                    lock::draw(f, &st, true);
                });
                std::fs::write(out.join(format!("greeter-{name}-{tag}.png")), boswas_ui::icons::encode_png(canvas.pixmap()).unwrap()).unwrap();
            }
        }
    }
}
