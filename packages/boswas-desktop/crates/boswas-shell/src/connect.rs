//! What the desktop does with the connection prompts: NetworkManager's
//! secret requests, the enterprise Wi-Fi sign-in, Bluetooth pairing, the
//! screen-sharing chooser, and the toast when a Bluetooth device the
//! person paired or connected to is connected.
//!
//! A request is shown only on the desktop, unlocked, with no other dialog
//! open; otherwise it is turned down at once (as the authentication agent
//! does), so that nothing waits behind the lock screen. Locking closes
//! them all.

use std::collections::HashSet;

use boswas_services::{Command, Event, PairingKind};

use crate::{
    btagent::PairingDialog,
    chooser::{ChooserDialog, Monitor},
    dialogs::{Act, Dialog},
    netprompt::{EnterpriseDialog, SecretDialog},
    state::Mode,
    Role, Shell,
};

/// What the connection prompts remember between events.
#[derive(Default)]
pub struct Connect {
    /// Bluetooth devices (by address) seen connecting, or agreed to in a
    /// pairing dialog: when they are connected a toast says so.
    watched: HashSet<String>,
}

impl Shell {
    /// Whether a prompt may be shown now.
    fn may_prompt(&self) -> bool {
        self.st.mode == Mode::Desktop && !self.st.locked && self.st.dialog.is_none()
    }

    /// The services' events for the connection prompts (called with every
    /// event after the state took it).
    pub fn connect_event(&mut self, event: &Event) {
        match event {
            Event::SecretRequest(request) => {
                if self.may_prompt() {
                    self.open_dialog(Dialog::Secret(SecretDialog::new(request.clone())));
                } else {
                    self.service(Command::SecretCancel { id: request.id });
                }
            }
            Event::SecretProgress { id, progress } => {
                let close = match self.st.dialog.as_mut() {
                    Some(Dialog::Secret(secret)) if secret.request.id == *id => secret.progress(progress.clone()),
                    _ => return,
                };
                if close {
                    self.close_dialog();
                } else {
                    self.mark(Role::Dialog);
                }
            }
            Event::PairingRequest(request) => {
                if let Some(Dialog::Pairing(pairing)) = self.st.dialog.as_mut() {
                    if pairing.request.id == request.id {
                        pairing.update(request.clone());
                        return self.mark(Role::Dialog);
                    }
                }
                if self.may_prompt() {
                    self.open_dialog(Dialog::Pairing(PairingDialog::new(request.clone())));
                } else if !matches!(request.kind, PairingKind::ShowPin(_) | PairingKind::ShowPasskey { .. }) {
                    self.service(Command::PairingRespond { id: request.id, accept: false, code: None });
                }
            }
            Event::PairingClosed { id } => {
                if matches!(&self.st.dialog, Some(Dialog::Pairing(pairing)) if pairing.request.id == *id) {
                    self.close_dialog();
                }
            }
            Event::ChooseOutput { id, outputs } => {
                if self.may_prompt() {
                    let monitors = self.monitors(outputs);
                    self.open_dialog(Dialog::Chooser(ChooserDialog::new(*id, monitors)));
                } else {
                    self.service(Command::ChooseOutputAnswer { id: *id, output: None });
                }
            }
            Event::ChooseOutputClosed { id } => {
                if matches!(&self.st.dialog, Some(Dialog::Chooser(chooser)) if chooser.id == *id) {
                    self.close_dialog();
                }
            }
            Event::Network(state) => {
                // The enterprise sign-in waits for the network to connect
                // or to say why not.
                let Some(Dialog::Enterprise(sign_in)) = self.st.dialog.as_mut() else { return };
                if !sign_in.busy {
                    return;
                }
                if state.wifi_connected.as_deref() == Some(sign_in.ssid.as_str()) {
                    self.close_dialog();
                } else if let Some(error) = &state.error {
                    sign_in.failed(error);
                    self.mark(Role::Dialog);
                }
            }
            Event::Bluetooth(state) => {
                let mut connected = Vec::new();
                for device in &state.devices {
                    if device.connecting {
                        self.connect.watched.insert(device.address.clone());
                    } else if device.connected && self.connect.watched.remove(&device.address) {
                        connected.push(device.name.clone());
                    }
                }
                self.connect.watched.retain(|address| state.devices.iter().any(|device| &device.address == address && !device.connected));
                for name in connected {
                    self.notice(&format!("{name} is connected"), "Bluetooth", None);
                }
            }
            _ => {}
        }
    }

    /// The monitors the portal offered, described as the compositor
    /// describes them to the shell (name, model, mode, place in the layout).
    fn monitors(&self, names: &[String]) -> Vec<Monitor> {
        let infos: Vec<_> = self.output_state.outputs().filter_map(|output| self.output_state.info(&output)).collect();
        names
            .iter()
            .map(|name| {
                let info = infos.iter().find(|info| info.name.as_deref() == Some(name.as_str()));
                let mode = info.and_then(|info| info.modes.iter().find(|mode| mode.current).map(|mode| mode.dimensions));
                let area = info
                    .map(|info| {
                        let (x, y) = info.logical_position.unwrap_or((0, 0));
                        let (w, h) = info.logical_size.or(mode).unwrap_or((1920, 1080));
                        (x, y, w, h)
                    })
                    .unwrap_or((0, 0, 1920, 1080));
                let model = info
                    .map(|info| if info.model.is_empty() || info.model == "Unknown" { info.description.clone().unwrap_or_default() } else { info.model.clone() })
                    .unwrap_or_default();
                Monitor { name: name.clone(), model: model.chars().filter(|c| !c.is_control()).take(48).collect(), pixels: mode.unwrap_or((area.2, area.3)), area }
            })
            .collect()
    }

    /// Opens the sign-in for an enterprise network from quick settings.
    pub fn open_enterprise(&mut self, ssid: &str) {
        if self.st.mode == Mode::Desktop && !self.st.locked {
            self.open_dialog(Dialog::Enterprise(EnterpriseDialog::new(ssid.to_owned())));
        }
    }

    /// The default button of a connection dialog. False when the dialog
    /// is not one of these.
    pub fn connect_primary(&mut self) -> bool {
        match self.st.dialog.as_mut() {
            Some(Dialog::Secret(secret)) => {
                if secret.ready() {
                    let (id, remember) = (secret.request.id, secret.remember);
                    let values = secret.answer();
                    // A sign-in (OpenConnect) answers with its progress;
                    // the rest close when the agent says Done.
                    self.service(Command::SecretRespond { id, values, remember });
                    self.mark(Role::Dialog);
                }
                true
            }
            Some(Dialog::Enterprise(sign_in)) => {
                if sign_in.ready() {
                    let ssid = sign_in.ssid.clone();
                    let login = Box::new(sign_in.login());
                    sign_in.busy = true;
                    sign_in.error = None;
                    sign_in.reveal = false;
                    self.service(Command::WifiConnectEnterprise { ssid, login });
                    self.mark(Role::Dialog);
                }
                true
            }
            Some(Dialog::Pairing(pairing)) => {
                if pairing.ready() {
                    let id = pairing.request.id;
                    let code = pairing.code();
                    self.connect.watched.insert(pairing.request.address.clone());
                    self.service(Command::PairingRespond { id, accept: true, code });
                    self.close_dialog();
                }
                true
            }
            Some(Dialog::Chooser(chooser)) => {
                if let Some(output) = chooser.chosen() {
                    let id = chooser.id;
                    self.service(Command::ChooseOutputAnswer { id, output: Some(output) });
                    self.close_dialog();
                }
                true
            }
            _ => false,
        }
    }

    /// Cancel (or Escape) on a connection dialog: the services are told.
    pub fn connect_cancel(&mut self) {
        match &self.st.dialog {
            Some(Dialog::Secret(secret)) => {
                let id = secret.request.id;
                self.service(Command::SecretCancel { id });
            }
            Some(Dialog::Pairing(pairing)) => {
                let id = pairing.request.id;
                self.service(Command::PairingRespond { id, accept: false, code: None });
            }
            Some(Dialog::Chooser(chooser)) => {
                let id = chooser.id;
                self.service(Command::ChooseOutputAnswer { id, output: None });
            }
            _ => {}
        }
    }

    /// The other controls of the connection dialogs.
    pub fn connect_act(&mut self, act: Act) {
        let mut settings = None;
        let is_choice = matches!(act, Act::Choose(_));
        match (self.st.dialog.as_mut(), act) {
            (Some(Dialog::Secret(secret)), Act::Input(index)) => secret.focus(index),
            (Some(Dialog::Enterprise(sign_in)), Act::Input(index)) => sign_in.focus(index),
            (Some(Dialog::Secret(secret)), Act::Check) if secret.working.is_none() => secret.remember = !secret.remember,
            (Some(Dialog::Enterprise(sign_in)), Act::Check) if !sign_in.busy => sign_in.remember = !sign_in.remember,
            (Some(Dialog::Secret(secret)), Act::Reveal) => secret.reveal = !secret.reveal,
            (Some(Dialog::Enterprise(sign_in)), Act::Reveal) => sign_in.reveal = !sign_in.reveal,
            (Some(Dialog::Enterprise(sign_in)), Act::Choose(choice)) => sign_in.choose(choice),
            (Some(Dialog::Enterprise(sign_in)), Act::More) if !sign_in.busy => {
                sign_in.more = !sign_in.more;
                if !sign_in.visible().contains(&sign_in.active) {
                    sign_in.active = crate::netprompt::PASSWORD;
                }
                // The dialog changes height: it is opened again in place.
                if let Some(Dialog::Enterprise(sign_in)) = self.st.dialog.take() {
                    self.open_dialog(Dialog::Enterprise(sign_in));
                }
                return;
            }
            (Some(Dialog::Enterprise(sign_in)), Act::OpenSettings) if !sign_in.busy => settings = Some("wifi"),
            (Some(Dialog::Chooser(chooser)), Act::Output(index)) => chooser.choose(index),
            _ => {}
        }
        if let Some(page) = settings {
            self.close_dialog();
            let argv = crate::start::settings_command(page);
            self.spawn(&argv);
            return;
        }
        // A choice may show or hide a field: the dialog takes its new size.
        if matches!(self.st.dialog, Some(Dialog::Enterprise(_))) && is_choice {
            if let Some(Dialog::Enterprise(sign_in)) = self.st.dialog.take() {
                self.open_dialog(Dialog::Enterprise(sign_in));
                return;
            }
        }
        self.st.focus = None;
        self.mark(Role::Dialog);
    }

    /// Up and Down in the chooser move through the monitors.
    pub fn connect_arrow(&mut self, down: bool) -> bool {
        if let Some(Dialog::Chooser(chooser)) = self.st.dialog.as_mut() {
            chooser.step(down);
            self.mark(Role::Dialog);
            return true;
        }
        false
    }

    /// The session locks: no connection prompt waits behind it.
    pub fn connect_lock(&mut self) {
        if matches!(self.st.dialog, Some(Dialog::Secret(_) | Dialog::Pairing(_) | Dialog::Chooser(_) | Dialog::Enterprise(_))) {
            self.connect_cancel();
            self.close_dialog();
        }
    }
}
