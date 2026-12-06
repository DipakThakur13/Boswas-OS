//! Which monitor to share: the question xdg-desktop-portal-wlr asks
//! through its chooser program.
//!
//! The portal back end runs `boswas-shell --choose-output` and writes the
//! names of the monitors it can share to its standard input; that program
//! asks the running shell through this service, on the session bus, and
//! prints the answer. The shell draws the question itself (an overlay, as
//! only the shell can). The answer reveals nothing: the program that then
//! captures the monitor still has to pass the compositor's own question
//! (ADR-0037), which is asked of every program.
//!
//! One question at a time; another while one is open is answered "none" at
//! once. A question nobody answers is answered "none" after
//! [`QUESTION_TIMEOUT`].

use std::time::{Duration, Instant};

use async_channel::{Receiver, Sender};
use zbus::{fdo::RequestNameFlags, Connection};

use crate::{
    runtime::{idle, owner_rule, subscribe, wake, Backoff, Bus, BusKind, CallResult, Ctx, Exec, IdleEnd, Service, Wake},
    Command, Event,
};

pub const NAME: &str = "org.boswas.ScreenChooser";
pub const PATH: &str = "/org/boswas/ScreenChooser";
pub const INTERFACE: &str = "org.boswas.ScreenChooser1";
/// The portal gives up on a chooser after a while too.
const QUESTION_TIMEOUT: Duration = Duration::from_secs(120);
const MAX_OUTPUTS: usize = 16;

pub(crate) struct Chooser {
    ctx: Ctx,
    ex: Exec,
    open: Option<Open>,
    next_id: u64,
}

struct Open {
    id: u64,
    outputs: Vec<String>,
    reply: Sender<String>,
    started: Instant,
}

enum Msg {
    Ask { outputs: Vec<String>, reply: Sender<String> },
    Owner { owner: String },
    Lost,
}

/// An output name as the compositor gives them (`HDMI-A-1`, `eDP-1`,
/// `HEADLESS-2`).
pub fn plausible_output(name: &str) -> bool {
    !name.is_empty() && name.len() <= 64 && name.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
}

struct Server {
    inbox: Sender<Msg>,
}

#[zbus::interface(name = "org.boswas.ScreenChooser1")]
impl Server {
    /// The output to share, or "" when the person chose none.
    async fn choose_output(&self, outputs: Vec<String>) -> String {
        let outputs: Vec<String> = outputs.into_iter().filter(|name| plausible_output(name)).take(MAX_OUTPUTS).collect();
        if outputs.is_empty() {
            return String::new();
        }
        let (reply, answer) = async_channel::bounded(1);
        if self.inbox.send(Msg::Ask { outputs, reply }).await.is_err() {
            return String::new();
        }
        answer.recv().await.unwrap_or_default()
    }
}

impl Service for Chooser {
    fn new(ctx: Ctx, ex: Exec) -> Self {
        Self { ctx, ex, open: None, next_id: 1 }
    }

    async fn run(&mut self, commands: Receiver<Command>) {
        let mut backoff = Backoff::new(Duration::from_secs(30));
        loop {
            match Bus::connect(BusKind::Session, &self.ctx.env, &self.ex).await {
                Ok(bus) => {
                    backoff.reset();
                    match self.serve(&bus.conn, &commands).await {
                        Ok(true) => return,
                        Ok(false) => {}
                        Err(error) => tracing::debug!(%error, "chooser: the session bus stopped answering"),
                    }
                }
                Err(error) => tracing::debug!(%error, "chooser: no session bus"),
            }
            self.close(String::new());
            if let IdleEnd::Closed = idle(&commands, backoff.next(), |_| false).await {
                return;
            }
        }
    }

    async fn shutdown(&mut self) {
        self.close(String::new());
    }
}

impl Chooser {
    async fn serve(&mut self, conn: &Connection, commands: &Receiver<Command>) -> CallResult<bool> {
        let (inbox, messages) = async_channel::unbounded::<Msg>();
        let _owner = subscribe(
            conn,
            &self.ex,
            owner_rule(NAME)?,
            &inbox,
            |message| crate::runtime::owner_change(message).map(|(_, _, owner)| Msg::Owner { owner }),
            || Msg::Lost,
        )
        .await?;
        conn.object_server().at(PATH, Server { inbox: inbox.clone() }).await?;
        claim(conn).await;
        loop {
            let deadline = self.open.as_ref().map(|open| open.started + QUESTION_TIMEOUT);
            match wake(commands, &messages, deadline).await {
                Wake::Closed => return Ok(true),
                Wake::Message(Msg::Lost) => return Ok(false),
                Wake::Message(Msg::Owner { owner }) => {
                    if owner.is_empty() {
                        claim(conn).await;
                    }
                }
                Wake::Message(Msg::Ask { outputs, reply }) => {
                    if self.open.is_some() {
                        let _ = reply.try_send(String::new());
                        continue;
                    }
                    let id = self.next_id;
                    self.next_id += 1;
                    self.ctx.emit(Event::ChooseOutput { id, outputs: outputs.clone() });
                    self.open = Some(Open { id, outputs, reply, started: Instant::now() });
                }
                Wake::Command(Command::ChooseOutputAnswer { id, output }) => {
                    let Some(open) = self.open.as_ref().filter(|open| open.id == id) else { continue };
                    // Only one of the outputs that were offered.
                    let output = output.filter(|name| open.outputs.contains(name)).unwrap_or_default();
                    if let Some(open) = self.open.take() {
                        let _ = open.reply.try_send(output);
                    }
                }
                Wake::Command(_) => {}
                Wake::Timer => {
                    if self.open.as_ref().is_some_and(|open| open.started + QUESTION_TIMEOUT <= Instant::now()) {
                        self.close(String::new());
                    }
                }
            }
            // The caller may have given up while the question was open.
            if self.open.as_ref().is_some_and(|open| open.reply.is_closed()) {
                self.close(String::new());
            }
        }
    }

    /// Ends the open question with `answer` and tells the shell.
    fn close(&mut self, answer: String) {
        if let Some(open) = self.open.take() {
            let _ = open.reply.try_send(answer);
            self.ctx.emit(Event::ChooseOutputClosed { id: open.id });
        }
    }
}

async fn claim(conn: &Connection) {
    match conn.request_name_with_flags(NAME, RequestNameFlags::DoNotQueue.into()).await {
        Ok(_) => tracing::debug!("chooser: serving {NAME}"),
        Err(zbus::Error::NameTaken) => tracing::info!("chooser: another shell answers the question; waiting for it to leave"),
        Err(error) => tracing::warn!(%error, "chooser: could not take the bus name"),
    }
}

/// Asks the running shell which of `outputs` to share and waits for the
/// answer (the chooser program, `boswas-shell --choose-output`). `Ok(None)`
/// when the person chose none; `Err` when no shell answers.
pub fn ask_shell(outputs: &[String], session_bus: Option<&str>) -> Result<Option<String>, String> {
    let names: Vec<String> = outputs.iter().filter(|name| plausible_output(name)).take(MAX_OUTPUTS).cloned().collect();
    if names.is_empty() {
        return Ok(None);
    }
    let builder = match session_bus {
        Some(address) => zbus::blocking::connection::Builder::address(address),
        None => zbus::blocking::connection::Builder::session(),
    }
    .map_err(|error| error.to_string())?;
    let conn = builder.method_timeout(QUESTION_TIMEOUT + Duration::from_secs(5)).build().map_err(|error| error.to_string())?;
    let reply = conn.call_method(Some(NAME), PATH, Some(INTERFACE), "ChooseOutput", &(names.clone(),)).map_err(|error| error.to_string())?;
    let chosen: String = reply.body().deserialize().map_err(|error| error.to_string())?;
    Ok(names.into_iter().find(|name| *name == chosen))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn output_names() {
        for good in ["HDMI-A-1", "eDP-1", "HEADLESS-2", "DP-3.1"] {
            assert!(plausible_output(good), "{good}");
        }
        for bad in ["", "a b", "HDMI\n1", "../x", &"x".repeat(65)] {
            assert!(!plausible_output(bad), "{bad:?}");
        }
    }
}
