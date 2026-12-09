//! The taskbar's agent mark (ADR-0096): shown while an AI agent works
//! through Boswas, so the person sees it and can turn agents off with one
//! click.
//!
//! An agent is working when one of these says so, all of them files of the
//! person that the shell checks once a second:
//!
//! - `$XDG_RUNTIME_DIR/boswas/agent-working`: `boswas mcp` (the Agent
//!   Connector) names the tool it is running, and its process, while a call
//!   runs;
//! - `$XDG_STATE_HOME/boswas/agent-calls.jsonl`: the connector's record of
//!   finished calls, changed in the last minute;
//! - `$XDG_RUNTIME_DIR/boswas/agent-desktop/state.json`: the agent's private
//!   desktop (`boswas desktop`), while its compositor runs.
//!
//! An agent that uses none of these (one that only edits files and runs
//! commands in a terminal) does not show. Clicking the mark runs
//! `boswas agents off` and `boswas desktop stop`.

use std::io::{Read, Seek, SeekFrom};
use std::path::Path;
use std::time::{Duration, SystemTime};

use serde_json::Value;

/// How long after its last finished call an agent still counts as working.
pub const RECENT: Duration = Duration::from_secs(60);
/// The most of the call record's end that is read for the last call.
const TAIL: u64 = 16 * 1024;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Activity {
    /// The connector's tool running now.
    pub working: Option<String>,
    /// The tool of the last call, finished within [`RECENT`].
    pub recent: Option<String>,
    /// The agent's private desktop runs.
    pub desktop: bool,
}

impl Activity {
    pub fn active(&self) -> bool {
        self.working.is_some() || self.recent.is_some() || self.desktop
    }

    /// Reads the three signals. `runtime` is `$XDG_RUNTIME_DIR`, `state` the
    /// Boswas state folder (`~/.local/state/boswas`), `proc` normally `/proc`.
    pub fn read(runtime: Option<&Path>, state: Option<&Path>, proc: &Path, now: SystemTime) -> Self {
        let alive = |doc: &Value| {
            doc.get("pid").and_then(Value::as_u64).filter(|pid| *pid > 1).is_some_and(|pid| proc.join(pid.to_string()).exists())
        };
        let mut activity = Activity::default();
        if let Some(runtime) = runtime {
            let boswas = runtime.join("boswas");
            if let Some(doc) = read_json(&boswas.join("agent-working")).filter(alive) {
                activity.working = Some(tool_name(&doc));
            }
            activity.desktop = read_json(&boswas.join("agent-desktop/state.json")).is_some_and(|doc| alive(&doc));
        }
        if let Some(state) = state {
            let calls = state.join("agent-calls.jsonl");
            let fresh = std::fs::metadata(&calls)
                .and_then(|m| m.modified())
                .is_ok_and(|changed| now.duration_since(changed).unwrap_or_default() <= RECENT);
            if fresh {
                activity.recent = Some(last_tool(&calls).unwrap_or_else(|| "a tool".into()));
            }
        }
        activity
    }

    /// What the mark says when the pointer rests on it.
    pub fn tip(&self) -> String {
        let mut lines = Vec::new();
        if let Some(tool) = &self.working {
            lines.push(format!("An AI agent is using {tool} now"));
        } else if let Some(tool) = &self.recent {
            lines.push(format!("An AI agent used {tool} in the last minute"));
        }
        if self.desktop {
            lines.push("An AI agent's private desktop is running".into());
        }
        if lines.is_empty() {
            return String::new();
        }
        lines.push("Click to turn AI agents off".into());
        lines.join("\n")
    }
}

fn read_json(path: &Path) -> Option<Value> {
    let mut text = String::new();
    std::fs::File::open(path).ok()?.take(64 * 1024).read_to_string(&mut text).ok()?;
    serde_json::from_str(&text).ok()
}

/// A tool's name as the mark shows it: printable, at most 40 characters.
fn tool_name(doc: &Value) -> String {
    let name: String = doc
        .get("tool")
        .and_then(Value::as_str)
        .unwrap_or("a tool")
        .chars()
        .filter(|c| !c.is_control())
        .take(40)
        .collect();
    if name.is_empty() { "a tool".into() } else { name }
}

/// The tool of the call record's last complete line.
fn last_tool(path: &Path) -> Option<String> {
    let mut file = std::fs::File::open(path).ok()?;
    let length = file.metadata().ok()?.len();
    file.seek(SeekFrom::Start(length.saturating_sub(TAIL))).ok()?;
    let mut bytes = Vec::new();
    file.take(TAIL).read_to_end(&mut bytes).ok()?;
    let text = String::from_utf8_lossy(&bytes);
    let line = text.lines().rev().find(|l| !l.trim().is_empty())?;
    serde_json::from_str::<Value>(line).ok().map(|doc| tool_name(&doc))
}

/// What clicking the mark runs: agents off, then the private desktop
/// stopped.
pub fn off_commands() -> [Vec<String>; 2] {
    [
        vec!["boswas".into(), "agents".into(), "off".into()],
        vec!["boswas".into(), "desktop".into(), "stop".into()],
    ]
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    struct Dirs {
        _tmp: tempdir::Dir,
        runtime: std::path::PathBuf,
        state: std::path::PathBuf,
        proc: std::path::PathBuf,
    }

    mod tempdir {
        pub struct Dir(pub std::path::PathBuf);
        impl Drop for Dir {
            fn drop(&mut self) {
                let _ = std::fs::remove_dir_all(&self.0);
            }
        }
    }

    fn dirs(name: &str) -> Dirs {
        let base = std::env::temp_dir().join(format!("boswas-shell-agents-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let (runtime, state, proc) = (base.join("run"), base.join("state"), base.join("proc"));
        for d in [&runtime.join("boswas/agent-desktop"), &state, &proc.join("4242")] {
            fs::create_dir_all(d).unwrap();
        }
        Dirs { _tmp: tempdir::Dir(base), runtime, state, proc }
    }

    fn read(d: &Dirs, now: SystemTime) -> Activity {
        Activity::read(Some(&d.runtime), Some(&d.state), &d.proc, now)
    }

    #[test]
    fn nothing_shows_without_an_agent() {
        let d = dirs("none");
        let a = read(&d, SystemTime::now());
        assert!(!a.active());
        assert_eq!(a.tip(), "");
        assert!(!Activity::read(None, None, &d.proc, SystemTime::now()).active());
    }

    #[test]
    fn a_running_call_shows_while_its_process_lives() {
        let d = dirs("working");
        let file = d.runtime.join("boswas/agent-working");
        fs::write(&file, r#"{"tool": "admin_operation", "pid": 4242}"#).unwrap();
        let a = read(&d, SystemTime::now());
        assert_eq!(a.working.as_deref(), Some("admin_operation"));
        assert!(a.tip().starts_with("An AI agent is using admin_operation now"));
        assert!(a.tip().ends_with("Click to turn AI agents off"));
        // A connector that died mid-call leaves its file behind.
        fs::write(&file, r#"{"tool": "admin_operation", "pid": 4243}"#).unwrap();
        assert!(!read(&d, SystemTime::now()).active());
    }

    #[test]
    fn a_finished_call_shows_for_a_minute() {
        let d = dirs("recent");
        let calls = d.state.join("agent-calls.jsonl");
        fs::write(&calls, "{\"tool\": \"system_status\"}\n{\"tool\": \"read_log\"}\n").unwrap();
        let now = SystemTime::now();
        assert_eq!(read(&d, now).recent.as_deref(), Some("read_log"));
        assert!(!read(&d, now + RECENT + Duration::from_secs(5)).active());
    }

    #[test]
    fn the_private_desktop_shows_while_it_runs() {
        let d = dirs("desktop");
        let state = d.runtime.join("boswas/agent-desktop/state.json");
        fs::write(&state, r#"{"pid": 4242, "display": "boswas-agent-1"}"#).unwrap();
        let a = read(&d, SystemTime::now());
        assert!(a.desktop);
        assert_eq!(a.tip(), "An AI agent's private desktop is running\nClick to turn AI agents off");
        fs::write(&state, r#"{"pid": 1}"#).unwrap();
        assert!(!read(&d, SystemTime::now()).desktop);
    }

    #[test]
    fn names_from_the_files_are_kept_short_and_printable() {
        let d = dirs("names");
        fs::write(d.runtime.join("boswas/agent-working"), format!("{{\"tool\": \"a\\nb{}\", \"pid\": 4242}}", "x".repeat(99))).unwrap();
        let tool = read(&d, SystemTime::now()).working.unwrap();
        assert!(!tool.contains('\n'));
        assert_eq!(tool.chars().count(), 40);
    }

    #[test]
    fn the_off_switch_turns_agents_off_and_stops_their_desktop() {
        let [off, stop] = off_commands();
        assert_eq!(off, ["boswas", "agents", "off"]);
        assert_eq!(stop, ["boswas", "desktop", "stop"]);
    }
}
