//! The input method: the program that turns key strokes into the text of
//! languages a keyboard layout alone cannot type (fcitx5 on the image).
//!
//! **Who starts it.** The compositor, and nobody else: the input-method
//! protocol is offered only to the process started here (`Trust::InputMethod`,
//! state.rs), so a copy somebody starts from a terminal, a desktop entry or
//! D-Bus activation is an ordinary program that is handed no key. The
//! program is the one `[input_method] command` names, which only the system
//! files may set; whether it runs is `[input_method] enabled`, which the
//! person sets in Settings (off as shipped: an input method reads what is
//! typed, so it runs only for a person who asked for it). A `reload-config`
//! starts and stops it in the running session.
//!
//! **Where it never is.** On the login screen no input method is started.
//! While the session is locked it gets no key: its keyboard grab is taken
//! away when the session locks, a grab it takes while locked is taken away
//! before the next key (`input.rs`), and what it types itself through the
//! virtual keyboard is dropped (`handlers/mod.rs`). For a password field
//! (a text field whose program says its text is hidden, or that it is for a
//! password or a PIN) it is not turned on at all: the program's request to
//! use the input method is held back, so the input method is told nothing
//! about the field and the keys go to the program as they do without an
//! input method ([`Field`]). And it holds the keyboard only while a text
//! field of the window that has the keyboard is turned on for it: a grab
//! it keeps or takes at any other time is taken away before the next key
//! ([`Boswas::input_method_may_read`]), so none of this depends on the
//! input method's manners.
//!
//! **When it ends by itself.** It is started again at once; when it ends
//! again right after it started, after a pause; and after three such ends
//! in a row no more, until the person turns it off and on or signs in again
//! (`supervise.rs`). A program that is not installed is said once and not
//! tried again.

use std::{
    collections::HashMap,
    os::unix::net::UnixStream,
    process::Child,
    sync::Arc,
    time::{Duration, Instant},
};

use smithay::{
    desktop::{utils::bbox_from_surface_tree, PopupKind},
    reexports::{
        wayland_protocols::wp::text_input::zv3::server::zwp_text_input_v3::{self, ContentHint, ContentPurpose, ZwpTextInputV3},
        wayland_server::{
            backend::{ClientId, DisconnectReason, ObjectId},
            Client, DataInit, Dispatch, DisplayHandle, Resource, WEnum,
        },
    },
    utils::{Logical, Point, Rectangle, Size},
    wayland::{
        input_method::PopupSurface as InputMethodPopup,
        text_input::{TextInputManagerState, TextInputUserData},
    },
};
use tracing::{info, warn};

use crate::{
    state::{root_surface, Boswas, ClientState, Trust},
    supervise::{Next, Supervisor},
};

/// Where programs that stand in for the input method's own tools are: the
/// folder is first on the input method's `PATH`. fcitx5's "Configure" (in
/// its menu on the taskbar) runs `fcitx5-config-qt`; the one here opens
/// Settings at the input methods instead of a configuration program that
/// is not on the image.
pub const TOOLS_DIR: &str = "/usr/libexec/boswas/input-method";

/// How long a stopped input method may take to end before it is killed.
const STOP_GRACE: Duration = Duration::from_secs(5);

/// The input method's process and what the compositor knows about the text
/// fields of the applications.
pub struct InputMethod {
    child: Option<Child>,
    /// Its Wayland connection, to cut it off the moment it is turned off.
    client: Option<ClientId>,
    /// Stopped input methods not yet reaped, and when they were asked to end.
    stopping: Vec<(Child, Instant)>,
    supervisor: Supervisor,
    /// Why it is not started (again) though it is turned on: the program is
    /// not there, or it kept ending. Cleared when it is turned on anew.
    halted: Option<String>,
    /// The text fields of the applications, by their text-input object.
    fields: HashMap<ObjectId, Field>,
}

impl Default for InputMethod {
    fn default() -> Self {
        Self {
            child: None,
            client: None,
            stopping: Vec::new(),
            supervisor: Supervisor::limited(),
            halted: None,
            fields: HashMap::new(),
        }
    }
}

impl InputMethod {
    pub fn running(&self) -> bool {
        self.child.is_some()
    }

    /// The keyboard went to another surface: Smithay turned the input
    /// method off, and the program that has the keyboard now asks anew for
    /// the field it has the cursor in.
    pub fn focus_changed(&mut self) {
        for field in self.fields.values_mut() {
            field.passed_on = false;
        }
    }
}

/// The `PATH` the input method gets: the session's (or the usual one) with
/// [`TOOLS_DIR`] first.
pub fn tools_path(session: Option<&std::ffi::OsStr>) -> std::ffi::OsString {
    let mut path = std::ffi::OsString::from(TOOLS_DIR);
    path.push(":");
    match session.filter(|path| !path.is_empty()) {
        Some(session) => path.push(session),
        None => path.push("/usr/local/bin:/usr/bin:/bin"),
    }
    path
}

/// Whether a text field holds a secret: its program says the text is hidden
/// (what Qt says of a password field), or that the field is for a password
/// or a PIN (what GTK says).
pub fn is_secret(hint: ContentHint, purpose: ContentPurpose) -> bool {
    hint.contains(ContentHint::HiddenText) || matches!(purpose, ContentPurpose::Password | ContentPurpose::Pin)
}

/// One text field of an application (a text-input object), as far as the
/// input method is concerned.
///
/// The text-input protocol is double-buffered: `enable`, `disable` and
/// `set_content_type` take effect with the next `commit`. `enable` and
/// `disable` are held back here until that commit, when it is known whether
/// the field holds a secret. A field that does is never passed on as
/// enabled: the input method is not activated for it, takes no keyboard
/// grab and is told nothing of it.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct Field {
    /// The program wants the input method here (its last committed
    /// `enable` or `disable`).
    wanted: bool,
    /// The committed content type says the text is a secret.
    secret: bool,
    /// The field was passed on as enabled.
    passed_on: bool,
    pending_wanted: Option<bool>,
    pending_secret: Option<bool>,
}

impl Field {
    pub fn enable(&mut self, on: bool) {
        self.pending_wanted = Some(on);
    }

    pub fn content_type(&mut self, secret: bool) {
        self.pending_secret = Some(secret);
    }

    /// The program committed: what to pass on before the commit itself.
    /// `Some(true)`: `enable`; `Some(false)`: `disable`; `None`: neither.
    pub fn commit(&mut self) -> Option<bool> {
        let asked = self.pending_wanted.take();
        if let Some(on) = asked {
            self.wanted = on;
            if on {
                // `enable` starts the field's state anew: no content type
                // unless this commit sets one.
                self.secret = false;
            }
        }
        if let Some(secret) = self.pending_secret.take() {
            self.secret = secret;
        }
        let target = self.wanted && !self.secret;
        let before = match target {
            true if asked == Some(true) || !self.passed_on => Some(true),
            false if self.passed_on => Some(false),
            _ => None,
        };
        self.passed_on = target;
        before
    }
}

/// Where the input method's popup (its candidate window) goes: under the
/// text cursor, left edges together; above it where there is no room below;
/// moved left where it would leave the right edge; and never outside `area`
/// where it fits at all. All in the same coordinates.
pub fn popup_place(caret: Rectangle<i32, Logical>, size: Size<i32, Logical>, area: Rectangle<i32, Logical>) -> Point<i32, Logical> {
    const GAP: i32 = 2;
    let (left, top) = (area.loc.x, area.loc.y);
    let (right, bottom) = (area.loc.x + area.size.w, area.loc.y + area.size.h);
    let below = caret.loc.y + caret.size.h + GAP;
    let above = caret.loc.y - GAP - size.h;
    let y = if below + size.h <= bottom || above < top { below } else { above };
    let x = caret.loc.x.min(right - size.w).max(left);
    Point::from((x, y.min(bottom - size.h).max(top)))
}

impl Boswas {
    /// Whether the input method is to run: the person turned it on, the
    /// system files name a program, and this is not the login screen.
    pub fn input_method_wanted(&self) -> bool {
        let settings = &self.config.input_method;
        settings.enabled && !settings.command.is_empty() && !self.config.is_login_screen()
    }

    /// Whether there is an input method program to turn on here.
    fn input_method_available(&self) -> bool {
        !self.config.is_login_screen() && self.config.input_method.command.first().is_some_and(|program| is_program(program))
    }

    /// Starts the input method when it is to run and does not.
    pub fn start_input_method(&mut self) {
        if !self.input_method_wanted() || self.input_method.running() || self.input_method.halted.is_some() || self.is_stopping() {
            return;
        }
        let command = self.config.input_method.command.clone();
        let Some(program) = command.first() else {
            return;
        };
        if !is_program(program) {
            warn!("the input method is turned on, but its program ({program}) is not installed; it is not tried again until it is turned off and on, or the next sign-in");
            self.input_method.halted = Some(format!("{program} is not installed"));
            return;
        }
        self.input_method.supervisor.started(Instant::now());
        let path = tools_path(std::env::var_os("PATH").as_deref());
        match self.spawn_input_method(&command, &path) {
            Ok((child, client)) => {
                info!("started the input method: {} (process {})", command.join(" "), child.id());
                self.input_method.child = Some(child);
                self.input_method.client = Some(client);
            }
            Err(err) => {
                warn!("could not start the input method: {err}; it is not tried again until it is turned off and on, or the next sign-in");
                self.input_method.halted = Some(err);
            }
        }
    }

    /// Starts the program as the one client that is offered the
    /// input-method protocol. It inherits one end of a fresh socket pair as
    /// `WAYLAND_SOCKET`, so the privilege is tied to the process started
    /// here; it gets no control connection.
    fn spawn_input_method(&mut self, command: &[String], path: &std::ffi::OsStr) -> Result<(Child, ClientId), String> {
        let (program, args) = command.split_first().ok_or("empty command")?;
        let (ours, theirs) = UnixStream::pair().map_err(|e| e.to_string())?;
        // Let exactly this descriptor survive exec.
        rustix::io::fcntl_setfd(&theirs, rustix::io::FdFlags::empty()).map_err(|e| e.to_string())?;
        use std::os::fd::AsRawFd;
        let mut cmd = std::process::Command::new(program);
        cmd.args(args)
            .env("WAYLAND_SOCKET", theirs.as_raw_fd().to_string())
            .env("WAYLAND_DISPLAY", &self.socket_name)
            .env("XDG_CURRENT_DESKTOP", "Boswas")
            .env("PATH", path)
            .env_remove("BOSWAS_COMPOSITOR_FD")
            .stdin(std::process::Stdio::null());
        self.x11_environment(&mut cmd);
        let child = cmd.spawn().map_err(|e| format!("{program}: {e}"))?;
        drop(theirs);
        let client = self
            .display_handle
            .insert_client(ours, Arc::new(ClientState::new(Trust::InputMethod)))
            .map_err(|e| e.to_string())?;
        Ok((child, client.id()))
    }

    /// Stops the input method: its connection is closed first, so that it
    /// reads nothing from this moment on, then it is asked to end (it saves
    /// its settings) and killed if it does not.
    pub fn stop_input_method(&mut self) {
        let Some(child) = self.input_method.child.take() else {
            return;
        };
        if let Some(client) = self.input_method.client.take() {
            self.display_handle.backend_handle().kill_client(client, DisconnectReason::ConnectionClosed);
        }
        if let Some(pid) = rustix::process::Pid::from_raw(child.id() as i32) {
            let _ = rustix::process::kill_process(pid, rustix::process::Signal::TERM);
        }
        info!("stopped the input method (process {})", child.id());
        self.input_method.stopping.push((child, Instant::now()));
    }

    /// Once a second: collects an input method that ended, starts it again
    /// as [`Supervisor`] says, and stops one that is no longer to run.
    pub fn supervise_input_method(&mut self) {
        self.input_method.stopping.retain_mut(|(child, asked)| match child.try_wait() {
            Ok(None) => {
                if asked.elapsed() >= STOP_GRACE {
                    let _ = child.kill();
                }
                true
            }
            _ => false,
        });
        if let Some(child) = self.input_method.child.as_mut() {
            match child.try_wait() {
                Ok(None) => {
                    if !self.input_method_wanted() {
                        self.stop_input_method();
                    }
                    return;
                }
                ended => {
                    let how = match ended {
                        Ok(Some(status)) => status.to_string(),
                        Ok(None) => String::new(),
                        Err(err) => err.to_string(),
                    };
                    warn!("the input method ended by itself ({how})");
                    self.input_method.child = None;
                    self.input_method.client = None;
                }
            }
        }
        if !self.input_method_wanted() || self.input_method.halted.is_some() || self.is_stopping() {
            return;
        }
        match self.input_method.supervisor.not_running(Instant::now()) {
            Next::Start => self.start_input_method(),
            Next::Wait(Some(pause)) => warn!(
                "the input method ended {} times in a row right after it started; it is tried again in {} s",
                self.input_method.supervisor.failures(),
                pause.as_secs()
            ),
            Next::Wait(None) => {}
            Next::GiveUp(times) => {
                warn!(
                    "the input method ({}) ended {times} times in a row right after it started; it is not started again until it is turned off and on, or the next sign-in",
                    self.config.input_method.command.join(" ")
                );
                self.input_method.halted = Some(format!("it ended {times} times in a row right after it started"));
            }
        }
    }

    /// The configuration was read again: `enabled` may have changed.
    /// Turning it on is a new start, whatever happened before.
    pub fn input_method_setting_changed(&mut self, was_enabled: bool) {
        if self.config.input_method.enabled && !was_enabled {
            self.input_method.halted = None;
            self.input_method.supervisor = Supervisor::limited();
        }
        if self.input_method_wanted() {
            self.start_input_method();
        } else {
            self.stop_input_method();
        }
    }

    /// Whether the input method may be handed the keys now: the session is
    /// not locked, and a text field of the program that has the keyboard is
    /// turned on for it (so not a password field, and not a window without
    /// a text field in use).
    pub fn input_method_may_read(&self) -> bool {
        if self.lock.locked {
            return false;
        }
        let Some(focus) = self.keyboard_surface() else {
            return false;
        };
        let focus = focus.id();
        self.input_method.fields.iter().any(|(id, field)| field.passed_on && id.same_client_as(&focus))
    }

    /// The `input-method` answer of the control socket (for Settings).
    pub fn input_method_json(&self) -> serde_json::Value {
        serde_json::json!({
            // There is a program to turn on: the system files name one, it
            // is installed, and this is not the login screen.
            "available": self.input_method_available(),
            "enabled": self.config.input_method.enabled,
            "running": self.input_method.running(),
            // Turned on and not running: why.
            "problem": self.input_method.halted,
        })
    }

    // ---------------------------------------------------------------------
    // The candidate window
    // ---------------------------------------------------------------------

    /// Puts the input method's popup where [`popup_place`] says, on the
    /// output of the window it belongs to and clear of the panels (it is
    /// drawn with the window, under the taskbar).
    pub fn place_input_popup(&mut self, popup: &InputMethodPopup) {
        let Some(parent) = popup.get_parent().map(|parent| parent.surface.clone()) else {
            return;
        };
        let caret = popup.text_input_rectangle();
        let below = caret.loc + Point::from((0, caret.size.h));
        let size = bbox_from_surface_tree(popup.wl_surface(), (0, 0)).size;
        let window = self.window_for_surface(&root_surface(&parent));
        let placed = window.and_then(|window| {
            // The parent surface's origin on the desktop.
            let origin = self.window_origin(&window)? + Point::from((0, window.titlebar_height()));
            let output = self.output_for_rect(self.window_rect(&window)?)?;
            let area = self.usable_area(&output);
            let caret = Rectangle::new(caret.loc + origin, caret.size);
            Some(popup_place(caret, size, area) - origin)
        });
        let location = placed.unwrap_or(below);
        if popup.location() != location {
            popup.set_location(location);
            self.schedule_redraw();
        }
    }

    /// A surface was committed: when it is the input method's popup, its
    /// size may have changed (more or fewer candidates).
    pub fn input_popup_committed(&mut self, surface: &smithay::reexports::wayland_server::protocol::wl_surface::WlSurface) {
        if let Some(PopupKind::InputMethod(popup)) = self.popups.find_popup(surface) {
            self.place_input_popup(&popup);
        }
    }
}

/// Whether a command's first word is a program that can be run.
fn is_program(program: &str) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(program).is_ok_and(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
}

// ---------------------------------------------------------------------------
// Text fields: what of them reaches the input method
// ---------------------------------------------------------------------------

/// Smithay's own handling of a text-input request.
fn pass_on(
    state: &mut Boswas,
    client: &Client,
    resource: &ZwpTextInputV3,
    request: zwp_text_input_v3::Request,
    data: &TextInputUserData,
    dh: &DisplayHandle,
    data_init: &mut DataInit<'_, Boswas>,
) {
    <TextInputManagerState as Dispatch<ZwpTextInputV3, TextInputUserData, Boswas>>::request(state, client, resource, request, data, dh, data_init);
}

impl Dispatch<ZwpTextInputV3, TextInputUserData> for Boswas {
    fn request(
        state: &mut Self,
        client: &Client,
        resource: &ZwpTextInputV3,
        request: zwp_text_input_v3::Request,
        data: &TextInputUserData,
        dh: &DisplayHandle,
        data_init: &mut DataInit<'_, Self>,
    ) {
        use zwp_text_input_v3::Request;
        let id = resource.id();
        match request {
            // Held back until the commit says what kind of field it is.
            Request::Enable => state.input_method.fields.entry(id).or_default().enable(true),
            Request::Disable => state.input_method.fields.entry(id).or_default().enable(false),
            Request::SetContentType { hint, purpose } => {
                // Values the protocol does not have are not passed on (they
                // would end the compositor in Smithay's handler).
                let (WEnum::Value(hint), WEnum::Value(purpose)) = (hint, purpose) else {
                    return;
                };
                state.input_method.fields.entry(id).or_default().content_type(is_secret(hint, purpose));
                pass_on(state, client, resource, Request::SetContentType { hint: WEnum::Value(hint), purpose: WEnum::Value(purpose) }, data, dh, data_init);
            }
            Request::SetTextChangeCause { cause } => {
                if let WEnum::Value(cause) = cause {
                    pass_on(state, client, resource, Request::SetTextChangeCause { cause: WEnum::Value(cause) }, data, dh, data_init);
                }
            }
            Request::Commit => {
                match state.input_method.fields.entry(id).or_default().commit() {
                    Some(true) => pass_on(state, client, resource, Request::Enable, data, dh, data_init),
                    Some(false) => pass_on(state, client, resource, Request::Disable, data, dh, data_init),
                    None => {}
                }
                pass_on(state, client, resource, Request::Commit, data, dh, data_init);
            }
            other => pass_on(state, client, resource, other, data, dh, data_init),
        }
    }

    fn destroyed(state: &mut Self, client: ClientId, resource: &ZwpTextInputV3, data: &TextInputUserData) {
        state.input_method.fields.remove(&resource.id());
        <TextInputManagerState as Dispatch<ZwpTextInputV3, TextInputUserData, Boswas>>::destroyed(state, client, resource, data);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new(Point::from((x, y)), Size::from((w, h)))
    }

    #[test]
    fn a_password_field_is_one_whose_text_is_hidden_or_that_is_for_a_password_or_a_pin() {
        let plain = ContentHint::Completion | ContentHint::Spellcheck | ContentHint::AutoCapitalization;
        assert!(!is_secret(plain, ContentPurpose::Normal));
        assert!(!is_secret(ContentHint::empty(), ContentPurpose::Email));
        // Qt's password field: hidden text and sensitive data, purpose normal.
        assert!(is_secret(ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Normal));
        assert!(is_secret(ContentHint::HiddenText, ContentPurpose::Normal));
        // GTK's: the purpose.
        assert!(is_secret(ContentHint::empty(), ContentPurpose::Password));
        assert!(is_secret(plain, ContentPurpose::Pin));
        // "Do not store this" alone is not a password: the input method
        // stays (and is told so).
        assert!(!is_secret(ContentHint::SensitiveData, ContentPurpose::Normal));
        assert!(!is_secret(ContentHint::empty(), ContentPurpose::Terminal));
    }

    #[test]
    fn a_text_field_is_passed_on_and_a_password_field_never_is() {
        // A text field: enable, a content type, commit.
        let mut field = Field::default();
        field.enable(true);
        field.content_type(false);
        assert_eq!(field.commit(), Some(true), "enable goes on with the commit");
        // More commits (the cursor moved): nothing to add.
        assert_eq!(field.commit(), None);
        // The program enables again (it got the focus again): passed on.
        field.enable(true);
        assert_eq!(field.commit(), Some(true));
        field.enable(false);
        assert_eq!(field.commit(), Some(false));
        assert_eq!(field.commit(), None, "disabled stays disabled");

        // A password field: its enable is never passed on, in whatever
        // order the program says it.
        let mut password = Field::default();
        password.content_type(true);
        password.enable(true);
        assert_eq!(password.commit(), None, "the input method hears nothing of it");
        assert_eq!(password.commit(), None);
        password.enable(false);
        assert_eq!(password.commit(), None, "nor of its end");

        // One text-input object for the whole window (Qt): the focus goes
        // from a text field to a password field and back.
        let mut window = Field::default();
        window.enable(true);
        window.content_type(false);
        assert_eq!(window.commit(), Some(true));
        window.enable(true);
        window.content_type(true);
        assert_eq!(window.commit(), Some(false), "the input method is turned off for the password field");
        assert_eq!(window.commit(), None);
        window.enable(true);
        window.content_type(false);
        assert_eq!(window.commit(), Some(true), "and on again for the next text field");
        // A field that becomes a password field while it has the focus
        // (the "show password" button is released).
        window.content_type(true);
        assert_eq!(window.commit(), Some(false));
        window.content_type(false);
        assert_eq!(window.commit(), Some(true));
        // `enable` starts anew: a content type of before does not count.
        window.content_type(true);
        assert_eq!(window.commit(), Some(false));
        window.enable(true);
        assert_eq!(window.commit(), Some(true), "enabled without a content type: an ordinary field");
        // Nothing takes effect before the commit.
        let mut pending = Field::default();
        pending.enable(true);
        assert_eq!(pending, Field { pending_wanted: Some(true), ..Field::default() });
    }

    #[test]
    fn the_candidate_window_goes_under_the_text_cursor_and_stays_on_the_screen() {
        let area = rect(0, 0, 1280, 752);
        let size = Size::from((270, 30));
        // Under the cursor, left edges together, a little away.
        assert_eq!(popup_place(rect(300, 400, 2, 17), size, area), Point::from((300, 419)));
        // No room below (the taskbar begins at 752): above the cursor.
        assert_eq!(popup_place(rect(300, 730, 2, 17), size, area), Point::from((300, 698)));
        // At the right edge: moved left until it fits.
        assert_eq!(popup_place(rect(1200, 400, 2, 17), size, area), Point::from((1010, 419)));
        // The bottom right corner: both.
        assert_eq!(popup_place(rect(1270, 740, 2, 10), size, area), Point::from((1010, 708)));
        // A cursor left of the area (a window half off the screen).
        assert_eq!(popup_place(rect(-40, 100, 2, 17), size, area).x, 0);
        // An area that is not at the origin (a second monitor, a taskbar at
        // the top).
        let second = rect(1280, 48, 1920, 1032);
        assert_eq!(popup_place(rect(1300, 60, 2, 17), size, second), Point::from((1300, 79)));
        assert_eq!(popup_place(rect(3190, 1070, 2, 8), size, second), Point::from((2930, 1038)));
        // Neither below nor above fits (a cursor as tall as the screen):
        // below, and kept inside.
        let tall = popup_place(rect(10, 0, 2, 752), size, area);
        assert_eq!(tall, Point::from((10, 722)));
        // A popup larger than the area starts at its corner.
        assert_eq!(popup_place(rect(600, 300, 2, 17), Size::from((2000, 900)), area), Point::from((0, 0)));
        // Before its first frame the popup has no size: under the cursor.
        assert_eq!(popup_place(rect(300, 400, 2, 17), Size::from((0, 0)), area), Point::from((300, 419)));
    }

    #[test]
    fn the_input_method_finds_boswas_tools_first() {
        assert_eq!(tools_path(Some(std::ffi::OsStr::new("/usr/bin:/bin"))), std::ffi::OsString::from("/usr/libexec/boswas/input-method:/usr/bin:/bin"));
        assert_eq!(tools_path(None), std::ffi::OsString::from("/usr/libexec/boswas/input-method:/usr/local/bin:/usr/bin:/bin"));
        assert_eq!(tools_path(Some(std::ffi::OsStr::new(""))), tools_path(None));
    }

    #[test]
    fn a_program_is_a_file_that_can_be_run() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("im");
        assert!(!is_program(file.to_str().unwrap()), "missing");
        std::fs::write(&file, "#!/bin/sh\n").unwrap();
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(!is_program(file.to_str().unwrap()), "not executable");
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(is_program(file.to_str().unwrap()));
        assert!(!is_program(dir.path().to_str().unwrap()), "a folder");
        assert!(!is_program(""));
    }
}
