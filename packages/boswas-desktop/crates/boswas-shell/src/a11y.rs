//! The shell's accessibility tree, for screen readers (Orca) over AT-SPI,
//! through AccessKit.
//!
//! Every shell surface is a window of the AT-SPI application
//! `boswas-shell`, with one AccessKit adapter each (`accesskit_unix`): the
//! taskbar, Start, quick settings, the notification centre, menus, dialogs,
//! the lock screen and the login screen alike. A layer-shell surface is no
//! toplevel window, but to AT-SPI it is one like any other: the adapter
//! makes its root a `window` of the application and says when it has the
//! keyboard (`window:activate`), which is how Orca follows the focus into it.
//!
//! The tree is made from what a surface draws, as it is drawn: each control
//! registered with [`crate::ui::Frame`] becomes a node with its role, its name
//! (what the surface noted for it, its tooltip, or the text drawn inside
//! it), its state (checked, expanded, selected, disabled), its place and its
//! default action; text drawn outside any control becomes labels, and text
//! boxes expose their text and caret (a password as bullets only, also
//! while it is shown on screen). The control the keyboard is on is the
//! focused node, and a click asked for by the screen reader activates the
//! control as a click would, except on controls that reveal a secret or
//! give consent ([`guarded`]): any program of the person can ask what a
//! screen reader asks, so there the request only moves the keyboard and
//! the person presses Enter. Toasts, the
//! on-screen displays and what the compositor announces (the window
//! switcher's selection) are live regions: Orca reads them as they appear.
//!
//! Nothing is collected or sent until a screen reader turns accessibility
//! on (AT-SPI's `IsEnabled`); then every surface is drawn once more to make
//! its tree, and after that a surface's tree is sent again only when it
//! changed.

use std::{
    collections::hash_map::DefaultHasher,
    hash::{Hash, Hasher},
};

use accesskit::{
    Action as AxAction, ActionHandler, ActionRequest, ActivationHandler, DeactivationHandler, Live, Node, NodeId, Rect as AxRect, Role as AxRole,
    TextPosition, TextSelection, Toggled, TreeId, TreeInfo, TreeUpdate,
};
use smithay_client_toolkit::reexports::calloop::channel::Sender;

use crate::{action::Action, ui::Hit, ui::Rect};

/// The root node of every surface's tree.
const ROOT: NodeId = NodeId(1);
/// The live region of announcements (the taskbar's tree carries it).
const ANNOUNCER: NodeId = NodeId(2);

/// What a control is, for the screen reader.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Button,
    /// A button that stays pressed (a quick settings tile).
    Toggle,
    Switch,
    Slider,
    MenuItem,
    Tab,
    ListItem,
}

/// What a surface noted about the control it registered last.
#[derive(Clone, Debug, PartialEq)]
pub enum Note {
    Name(String),
    Kind(Kind),
    Checked(bool),
    Expanded(bool),
    Selected(bool),
    /// A slider's value, 0.0 to 1.0.
    Value(f32),
}

/// A text box as drawn.
#[derive(Clone, Debug, PartialEq)]
pub struct Field {
    pub rect: Rect,
    /// The text, or for a secret one bullet per character (at most what a
    /// hidden one shows), also while the person has it shown on screen.
    pub text: String,
    /// The caret, in characters.
    pub cursor: usize,
    pub placeholder: String,
    pub focused: bool,
    /// A password or passphrase (whether or not it is shown on screen).
    pub secret: bool,
}

/// A control drawn without a hit (a disabled button or slider).
#[derive(Clone, Debug, PartialEq)]
pub struct Inert {
    pub rect: Rect,
    pub kind: Kind,
    pub name: String,
}

/// What one drawing pass collected for the tree.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Collect {
    /// Collecting at all (a screen reader is listening).
    pub on: bool,
    /// Text as drawn: where, and what.
    pub texts: Vec<(Rect, String)>,
    /// Notes about controls, by their index among the surface's hits.
    pub notes: Vec<(usize, Note)>,
    pub fields: Vec<Field>,
    pub inert: Vec<Inert>,
}

impl Collect {
    pub fn text(&mut self, rect: Rect, text: &str) {
        let text = text.trim();
        if self.on && !text.is_empty() {
            self.texts.push((rect, text.to_owned()));
        }
    }

    pub fn note(&mut self, hit: Option<usize>, note: Note) {
        if let (true, Some(index)) = (self.on, hit) {
            self.notes.push((index, note));
        }
    }
}

/// What a surface is as a window of the tree.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub title: String,
    pub container: Option<AxRole>,
    pub live: bool,
}

/// The window a surface of `role` is (`None`: it is none: the invisible
/// surface behind a menu, the dimming behind a dialog).
pub fn describe(role: crate::Role, st: &crate::state::State) -> Option<Look> {
    use crate::{
        dialogs::Dialog,
        state::{Flyout, Mode},
        Role,
    };
    let look = |title: &str, container: Option<AxRole>, live: bool| Some(Look { title: title.to_owned(), container, live });
    match role {
        Role::Dismiss | Role::Smoke => None,
        Role::Wallpaper => look("Desktop", None, false),
        Role::Taskbar => look("Taskbar", None, false),
        Role::Flyout => look(
            match st.flyout? {
                Flyout::Start => "Start",
                Flyout::Quick => "Quick settings",
                Flyout::Notifications => "Notifications and calendar",
                Flyout::TrayOverflow => "Hidden icons",
                Flyout::Clipboard => "Clipboard history",
                Flyout::Emoji => "Emoji and symbols",
                Flyout::Widgets => "Widgets",
                Flyout::Projection => "Project",
            },
            None,
            false,
        ),
        Role::Menu(_) => look("Menu", Some(AxRole::Menu), false),
        Role::Toasts => look("Notifications", None, true),
        Role::Osd => look("Status", None, true),
        Role::Tooltip => look("Tooltip", Some(AxRole::Tooltip), false),
        Role::Preview => look("Window previews", None, false),
        Role::Dialog => look(
            &match st.dialog.as_ref()? {
                Dialog::Auth(_) => "Authentication required".to_owned(),
                Dialog::Confirm { .. } => "Confirm".to_owned(),
                Dialog::Run(_) => "Run".to_owned(),
                Dialog::Screen { .. } => "Share the screen".to_owned(),
                // The connection dialogs are read by the question they ask.
                Dialog::Secret(secret) => secret.title(),
                Dialog::Enterprise(sign_in) => format!("Sign in to {}", sign_in.ssid),
                Dialog::Pairing(pairing) => pairing.title(),
                Dialog::Chooser(_) => "Choose a screen to share".to_owned(),
            },
            Some(AxRole::Dialog),
            false,
        ),
        Role::Capture => look("Screen capture", None, false),
        Role::Auth => look(if st.mode == Mode::Greeter { "Sign in" } else { "Lock screen" }, None, false),
        Role::Rename => look("Rename", None, false),
        Role::Security => look("Security options", None, false),
        Role::Keyboard => look("On-screen keyboard", None, false),
    }
}

/// A surface, as its tree is made from it.
pub struct Snapshot<'a> {
    /// What the window is called ("Start", "Quick settings", ...).
    pub title: String,
    /// Its kind of window: a menu's items sit in a menu, a dialog's in a
    /// dialog.
    pub container: Option<AxRole>,
    /// Everything in it is read as it appears (toasts, on-screen displays).
    pub live: bool,
    pub size: (f32, f32),
    pub hits: &'a [Hit],
    pub collect: &'a Collect,
    /// The control the keyboard is on (the shell's focus).
    pub focus: Option<&'a Action>,
    /// The latest announcement, for the taskbar's tree.
    pub announcement: Option<&'a str>,
}

/// A tree as made: its nodes, the focused node, and which control each
/// node stands for.
#[derive(Clone, Debug, PartialEq)]
pub struct Tree {
    pub nodes: Vec<(NodeId, Node)>,
    pub focus: NodeId,
    pub controls: Vec<(NodeId, Action)>,
    /// The node of each focused text box.
    pub fields: Vec<NodeId>,
}

impl Tree {
    #[cfg(test)]
    pub fn node(&self, id: NodeId) -> Option<&Node> {
        self.nodes.iter().find(|(n, _)| *n == id).map(|(_, node)| node)
    }

    /// The control a node stands for.
    pub fn action(&self, id: NodeId) -> Option<&Action> {
        self.controls.iter().find(|(n, _)| *n == id).map(|(_, a)| a)
    }

    /// The node of a control.
    #[cfg(test)]
    pub fn id_of(&self, action: &Action) -> Option<NodeId> {
        self.controls.iter().find(|(_, a)| a == action).map(|(n, _)| *n)
    }

    /// The nodes under the root, in reading order, with the container's
    /// children in its place.
    #[cfg(test)]
    pub fn reading_order(&self) -> Vec<NodeId> {
        let mut out = Vec::new();
        let mut stack: Vec<NodeId> = self.node(ROOT).map(|root| root.children().iter().rev().copied().collect()).unwrap_or_default();
        while let Some(id) = stack.pop() {
            out.push(id);
            if let Some(node) = self.node(id) {
                stack.extend(node.children().iter().rev().copied());
            }
        }
        out
    }

    fn update(&self) -> TreeUpdate {
        TreeUpdate {
            nodes: self.nodes.clone(),
            tree: Some(TreeInfo {
                root: ROOT,
                toolkit_name: Some("Boswas shell".into()),
                toolkit_version: Some(env!("CARGO_PKG_VERSION").into()),
            }),
            tree_id: TreeId::ROOT,
            focus: self.focus,
        }
    }
}

fn ax_rect(rect: &Rect) -> AxRect {
    AxRect::new(f64::from(rect.x), f64::from(rect.y), f64::from(rect.x + rect.w), f64::from(rect.y + rect.h))
}

fn hashed(parts: impl Hash) -> u64 {
    let mut hasher = DefaultHasher::new();
    parts.hash(&mut hasher);
    // Clear of the fixed nodes.
    hasher.finish() | (1 << 63)
}

/// Whether a hit stands for a control (not a background that only takes
/// clicks).
fn is_control(hit: &Hit) -> bool {
    !matches!(hit.action, Action::None | Action::Dismiss | Action::Desktop) && hit.rect.w > 0.0 && hit.rect.h > 0.0
}

/// The role a control has by what it does, when its surface noted none.
fn kind_of(action: &Action) -> Kind {
    use crate::{emoji, quick, start, taskbar};
    match action {
        Action::Menu { .. } => Kind::MenuItem,
        Action::Quick(quick::Act::Brightness | quick::Act::Volume) => Kind::Slider,
        Action::Quick(quick::Act::WifiToggle | quick::Act::BluetoothToggle | quick::Act::Airplane | quick::Act::NightLight | quick::Act::Dnd | quick::Act::Mute) => {
            Kind::Toggle
        }
        Action::Emoji(emoji::Act::Tab(_)) => Kind::Tab,
        Action::Start(start::Act::App(_) | start::Act::Recommended(_) | start::Act::All(_) | start::Act::RecentFile(_) | start::Act::Result(_)) => Kind::ListItem,
        Action::Taskbar(taskbar::Act::Task(_)) => Kind::Button,
        _ => Kind::Button,
    }
}

/// A name for a control that shows none (an icon without a tooltip).
fn fallback_name(action: &Action) -> Option<&'static str> {
    use crate::{lock, notify, quick, start, taskbar};
    Some(match action {
        Action::Taskbar(taskbar::Act::Start) => "Start",
        Action::Taskbar(taskbar::Act::Search) => "Search",
        Action::Taskbar(taskbar::Act::TaskView) => "Task View",
        Action::Taskbar(taskbar::Act::Widgets) => "Widgets",
        Action::Taskbar(taskbar::Act::TrayOverflow) => "Show hidden icons",
        Action::Taskbar(taskbar::Act::Status) => "Quick settings",
        Action::Taskbar(taskbar::Act::Clock) => "Clock and notifications",
        Action::Taskbar(taskbar::Act::ShowDesktop) => "Show desktop",
        Action::Taskbar(taskbar::Act::Layout) => "Keyboard layout",
        Action::Taskbar(taskbar::Act::Keyboard) => "On-screen keyboard",
        Action::Taskbar(taskbar::Act::StopCapture) => "Stop sharing the screen",
        Action::Taskbar(taskbar::Act::StopAgents) => "Turn AI agents off",
        Action::Quick(quick::Act::Brightness) => "Brightness",
        Action::Quick(quick::Act::Volume) => "Volume",
        Action::Quick(quick::Act::Mute) => "Mute",
        Action::Quick(quick::Act::Back) => "Back",
        Action::Start(start::Act::Power) => "Power",
        Action::Start(start::Act::User) => "Account",
        Action::Start(start::Act::SearchBox) => "Search",
        Action::Notify(notify::Act::ClearAll) => "Clear all notifications",
        Action::Notify(notify::Act::PreviousMonth) => "Previous month",
        Action::Notify(notify::Act::NextMonth) => "Next month",
        Action::Lock(lock::Act::Power) => "Power",
        Action::Lock(lock::Act::Reveal) | Action::Dialog(crate::dialogs::Act::Reveal) | Action::Quick(quick::Act::Reveal) => "Show password",
        Action::Lock(lock::Act::Submit) => "Submit",
        _ => return None,
    })
}

fn role_of(kind: Kind) -> AxRole {
    match kind {
        Kind::Button => AxRole::Button,
        Kind::Toggle => AxRole::Button,
        Kind::Switch => AxRole::Switch,
        Kind::Slider => AxRole::Slider,
        Kind::MenuItem => AxRole::MenuItem,
        Kind::Tab => AxRole::Tab,
        Kind::ListItem => AxRole::ListItem,
    }
}

fn area(rect: &Rect) -> f32 {
    rect.w * rect.h
}

fn inside(outer: &Rect, inner: &Rect) -> bool {
    let (cx, cy) = inner.center();
    outer.contains((cx, cy))
}

/// Character counts for AccessKit's text runs: the byte length of each
/// character, and where each word starts (in characters; a word runs to
/// the next, its trailing spaces included). Words are left out of a run
/// longer than their counts can say.
fn runs(text: &str) -> (Vec<u8>, Vec<u8>) {
    let lengths: Vec<u8> = text.chars().map(|c| c.len_utf8() as u8).collect();
    if lengths.len() > usize::from(u8::MAX) {
        return (lengths, Vec::new());
    }
    let mut starts = Vec::new();
    let mut previous_space = true;
    for (index, c) in text.chars().enumerate() {
        let space = c.is_whitespace();
        if !space && previous_space {
            starts.push(index as u8);
        }
        previous_space = space;
    }
    (lengths, starts)
}

/// Makes the tree of a surface.
pub fn build(snapshot: &Snapshot) -> Tree {
    let mut nodes: Vec<(NodeId, Node)> = Vec::new();
    let mut controls: Vec<(NodeId, Action)> = Vec::new();
    let mut fields = Vec::new();
    let mut items: Vec<(f32, f32, NodeId)> = Vec::new();
    let mut selected_items: Vec<NodeId> = Vec::new();
    let mut used = std::collections::HashSet::new();
    let mut fresh = |seed: u64| {
        let mut id = seed;
        while !used.insert(id) {
            id = id.wrapping_add(1) | (1 << 63);
        }
        NodeId(id)
    };

    // Which control each text was drawn in: the smallest that holds it. A
    // pointer area under a text box is the box.
    let under_field = |hit: &Hit| !hit.focusable && snapshot.collect.fields.iter().any(|f| inside(&f.rect, &hit.rect));
    let controls_at: Vec<usize> = (0..snapshot.hits.len()).filter(|&i| is_control(&snapshot.hits[i]) && !under_field(&snapshot.hits[i])).collect();
    let owner = |rect: &Rect| -> Option<usize> {
        controls_at.iter().copied().filter(|&i| inside(&snapshot.hits[i].rect, rect)).min_by(|&a, &b| area(&snapshot.hits[a].rect).total_cmp(&area(&snapshot.hits[b].rect)))
    };
    let mut texts_of: Vec<Vec<&str>> = vec![Vec::new(); snapshot.hits.len()];
    let mut loose: Vec<&(Rect, String)> = Vec::new();
    for entry in &snapshot.collect.texts {
        // Text inside a text box is the box's own.
        if snapshot.collect.fields.iter().any(|f| inside(&f.rect, &entry.0)) {
            continue;
        }
        match owner(&entry.0) {
            Some(index) => {
                if !texts_of[index].contains(&entry.1.as_str()) {
                    texts_of[index].push(&entry.1);
                }
            }
            None => loose.push(entry),
        }
    }

    // The controls.
    let mut seen_actions: Vec<&Action> = Vec::new();
    for &index in &controls_at {
        let hit = &snapshot.hits[index];
        // A control registered twice (a row and its button area) is one.
        if seen_actions.contains(&&hit.action) {
            continue;
        }
        seen_actions.push(&hit.action);
        let notes = snapshot.collect.notes.iter().filter(|(i, _)| *i == index).map(|(_, n)| n);
        let mut kind = kind_of(&hit.action);
        let mut name: Option<String> = None;
        let (mut checked, mut expanded, mut selected, mut value) = (None, None, None, None);
        for note in notes {
            match note {
                Note::Name(text) => name = Some(text.clone()),
                Note::Kind(k) => kind = *k,
                Note::Checked(on) => checked = Some(*on),
                Note::Expanded(on) => expanded = Some(*on),
                Note::Selected(on) => selected = Some(*on),
                Note::Value(v) => value = Some(*v),
            }
        }
        let drawn = texts_of[index].join(", ");
        // One or two letters (an icon drawn as an initial) say less than a
        // tooltip.
        let short = drawn.chars().count() <= 2 && hit.tooltip.is_some();
        let name = name
            .or_else(|| (!drawn.is_empty() && !short).then(|| drawn.clone()))
            .or_else(|| hit.tooltip.clone())
            .or_else(|| (!drawn.is_empty()).then(|| drawn.clone()))
            .or_else(|| fallback_name(&hit.action).map(str::to_owned))
            .or_else(|| {
                // A switch or slider whose label is drawn beside it: the
                // nearest loose text on its row, to its left.
                let (cx, cy) = hit.rect.center();
                loose
                    .iter()
                    .filter(|(r, _)| r.right() <= hit.rect.x + 1.0 && cy >= r.y && cy <= r.bottom())
                    .max_by(|a, b| a.0.right().total_cmp(&b.0.right()))
                    .or_else(|| {
                        // Or the label under an icon (the control cut short
                        // by a scrolled view).
                        loose.iter().find(|(r, _)| {
                            let (tx, _) = r.center();
                            (tx - cx).abs() < hit.rect.w / 2.0 && r.y >= hit.rect.bottom() - 2.0 && r.y <= hit.rect.bottom() + 8.0
                        })
                    })
                    .map(|(_, text)| text.clone())
            });
        let mut node = Node::new(role_of(kind));
        if let Some(name) = &name {
            node.set_label(name.clone());
        }
        // The tooltip says more than the drawn text (a taskbar button's
        // window title).
        if let Some(tip) = &hit.tooltip {
            if name.as_deref() != Some(tip.as_str()) {
                node.set_description(tip.clone());
            }
        }
        node.set_bounds(ax_rect(&hit.rect));
        // A key of the on-screen keyboard is named and says whether it is
        // held, but it offers no press: a key is typed by the pointer or a
        // finger on it and by nothing a program can send (osk.rs).
        if !matches!(hit.action, Action::Osk(_)) {
            node.add_action(AxAction::Click);
        }
        if hit.focusable {
            node.add_action(AxAction::Focus);
        }
        match kind {
            Kind::Toggle | Kind::Switch => {
                node.set_toggled(if checked.unwrap_or(false) { Toggled::True } else { Toggled::False });
            }
            Kind::Slider => {
                node.set_min_numeric_value(0.0);
                node.set_max_numeric_value(100.0);
                node.set_numeric_value_step(1.0);
                node.set_numeric_value((f64::from(value.unwrap_or(0.0)) * 100.0).round());
            }
            _ => {
                if let Some(on) = checked {
                    node.set_toggled(if on { Toggled::True } else { Toggled::False });
                }
            }
        }
        if let Some(on) = expanded {
            node.set_expanded(on);
        }
        if let Some(on) = selected {
            node.set_selected(on);
        }
        let id = fresh(hashed(("control", format!("{:?}", hit.action))));
        if selected == Some(true) {
            selected_items.push(id);
        }
        if snapshot.live {
            node.set_live(Live::Polite);
        }
        controls.push((id, hit.action.clone()));
        items.push((hit.rect.y, hit.rect.x, id));
        nodes.push((id, node));
    }

    // Controls drawn without a hit.
    for inert in &snapshot.collect.inert {
        let mut node = Node::new(role_of(inert.kind));
        node.set_label(inert.name.clone());
        node.set_bounds(ax_rect(&inert.rect));
        node.set_disabled();
        let id = fresh(hashed(("inert", &inert.name, inert.rect.x.to_bits(), inert.rect.y.to_bits())));
        items.push((inert.rect.y, inert.rect.x, id));
        nodes.push((id, node));
    }

    // Text boxes, with their text and caret.
    for (index, field) in snapshot.collect.fields.iter().enumerate() {
        let role = if field.secret { AxRole::PasswordInput } else { AxRole::TextInput };
        let mut node = Node::new(role);
        if !field.placeholder.is_empty() {
            node.set_label(field.placeholder.clone());
            node.set_placeholder(field.placeholder.clone());
        }
        node.set_value(field.text.clone());
        node.set_bounds(ax_rect(&field.rect));
        node.add_action(AxAction::Focus);
        let id = fresh(hashed(("field", index, &field.placeholder)));
        let run_id = fresh(hashed(("run", index, &field.placeholder)));
        let mut run = Node::new(AxRole::TextRun);
        let (lengths, words) = runs(&field.text);
        let count = lengths.len();
        run.set_value(field.text.clone());
        run.set_character_lengths(lengths);
        run.set_word_starts(words);
        run.set_bounds(ax_rect(&field.rect));
        node.set_children(vec![run_id]);
        let caret = TextPosition { node: run_id, character_index: field.cursor.min(count) };
        node.set_text_selection(TextSelection { anchor: caret, focus: caret });
        if field.focused {
            fields.push(id);
        }
        items.push((field.rect.y, field.rect.x, id));
        nodes.push((id, node));
        nodes.push((run_id, run));
    }

    // Text outside any control: labels (but not a control's name again).
    let named: Vec<String> = nodes.iter().filter_map(|(_, n)| n.label().map(str::to_owned)).collect();
    for (index, (rect, text)) in loose.iter().enumerate() {
        if named.iter().any(|name| name == text) {
            continue;
        }
        let mut node = Node::new(AxRole::Label);
        node.set_value(text.clone());
        node.set_bounds(ax_rect(rect));
        if snapshot.live {
            node.set_live(Live::Polite);
        }
        let id = fresh(hashed(("text", index, text)));
        items.push((rect.y, rect.x, id));
        nodes.push((id, node));
    }

    // Reading order: as drawn, top to bottom, then left to right (rows of
    // nearly the same height count as one).
    items.sort_by(|a, b| {
        if (a.0 - b.0).abs() < 4.0 {
            a.1.total_cmp(&b.1)
        } else {
            a.0.total_cmp(&b.0)
        }
    });
    let mut children: Vec<NodeId> = items.iter().map(|(_, _, id)| *id).collect();

    if let Some(text) = snapshot.announcement {
        let mut node = Node::new(AxRole::Status);
        node.set_label(text.to_owned());
        node.set_live(Live::Polite);
        nodes.push((ANNOUNCER, node));
        children.push(ANNOUNCER);
    }

    let mut root = Node::new(AxRole::Window);
    root.set_label(snapshot.title.clone());
    root.set_bounds(AxRect::new(0.0, 0.0, f64::from(snapshot.size.0), f64::from(snapshot.size.1)));
    match snapshot.container {
        Some(role) => {
            let container_id = NodeId(3);
            let mut container = Node::new(role);
            container.set_label(snapshot.title.clone());
            container.set_children(children);
            container.set_bounds(AxRect::new(0.0, 0.0, f64::from(snapshot.size.0), f64::from(snapshot.size.1)));
            nodes.push((container_id, container));
            root.set_children(vec![container_id]);
        }
        None => root.set_children(children),
    }
    nodes.insert(0, (ROOT, root));

    // The keyboard is on the shell's focused control, else on a focused
    // text box, else (in a menu) on the item its keys select.
    let focus = snapshot
        .focus
        .and_then(|action| controls.iter().find(|(_, a)| a == action).map(|(id, _)| *id))
        .or_else(|| fields.first().copied())
        .or_else(|| {
            let in_menu = snapshot.container == Some(AxRole::Menu);
            selected_items.iter().copied().find(|_| in_menu)
        })
        .unwrap_or(ROOT);
    Tree { nodes, focus, controls, fields }
}

// -------------------------------------------------------------------------
// The adapters
// -------------------------------------------------------------------------

/// What the AccessKit threads ask of the shell's event loop.
#[derive(Debug)]
pub enum Request {
    /// A screen reader is listening: the surface's tree is wanted.
    Activate(u64),
    /// Nobody listens any more.
    Deactivate(u64),
    /// The screen reader asks a control of the surface to act.
    Action(u64, ActionRequest),
}

struct Activation(u64, Sender<Request>);

impl ActivationHandler for Activation {
    fn request_initial_tree(&mut self) -> Option<TreeUpdate> {
        // The tree is made on the event loop, from the next drawing.
        let _ = self.1.send(Request::Activate(self.0));
        None
    }
}

struct Deactivation(u64, Sender<Request>);

impl DeactivationHandler for Deactivation {
    fn deactivate_accessibility(&mut self) {
        let _ = self.1.send(Request::Deactivate(self.0));
    }
}

struct Actions(u64, Sender<Request>);

impl ActionHandler for Actions {
    fn do_action(&mut self, request: ActionRequest) {
        let _ = self.1.send(Request::Action(self.0, request));
    }
}

struct Window {
    key: u64,
    adapter: accesskit_unix::Adapter,
    bounds: (f32, f32, f32, f32),
    keyboard: bool,
    active: bool,
}

/// The adapters of the shell's surfaces.
pub struct A11y {
    sender: Option<Sender<Request>>,
    windows: Vec<Window>,
    /// The tree each surface sent last.
    trees: Vec<(u64, Tree)>,
    /// The latest announcement.
    announcement: Option<String>,
    /// The surface the keyboard is on.
    keyboard: Option<u64>,
    /// A [`guarded`] control a screen reader's request put the keyboard
    /// on: a key does not press it until the person moves the keyboard
    /// there themselves.
    placed: Option<Action>,
}

impl A11y {
    /// No adapter is made before [`A11y::start`] (the unit tests of the
    /// surfaces run without one).
    pub fn new() -> Self {
        Self { sender: None, windows: Vec::new(), trees: Vec::new(), announcement: None, keyboard: None, placed: None }
    }

    /// A screen reader's request put the keyboard on `action`.
    pub fn placed_on(&mut self, action: &Action) {
        self.placed = guarded(action).then(|| action.clone());
    }

    /// The person moved the keyboard (Tab, the arrows): what it is on now
    /// they chose.
    pub fn moved_by_keyboard(&mut self) {
        self.placed = None;
    }

    /// Whether Enter (or Space) may press the focused `action`: not when it
    /// is a guarded control that a screen reader's request, which any
    /// program of the person can send, put the keyboard on. Otherwise that
    /// program could put it on "Allow" and wait for the next Enter typed
    /// for something else.
    pub fn may_press(&self, action: &Action) -> bool {
        self.placed.as_ref() != Some(action)
    }

    pub fn start(&mut self, sender: Sender<Request>) {
        self.sender = Some(sender);
    }

    /// Whether a screen reader listens (trees are collected).
    pub fn active(&self) -> bool {
        self.windows.iter().any(|w| w.active)
    }

    /// The adapter of a surface, made at its first drawing.
    fn window(&mut self, key: u64) -> Option<&mut Window> {
        let sender = self.sender.clone()?;
        if !self.windows.iter().any(|w| w.key == key) {
            let adapter = accesskit_unix::Adapter::new(Activation(key, sender.clone()), Actions(key, sender.clone()), Deactivation(key, sender));
            self.windows.push(Window { key, adapter, bounds: (0.0, 0.0, 0.0, 0.0), keyboard: false, active: false });
        }
        let keyboard = self.keyboard;
        let window = self.windows.iter_mut().find(|w| w.key == key)?;
        if window.keyboard != (keyboard == Some(key)) {
            window.keyboard = keyboard == Some(key);
            window.adapter.update_window_focus_state(window.keyboard);
        }
        Some(window)
    }

    /// A surface exists (it is drawn): its adapter is made, so a screen
    /// reader that starts later finds it.
    pub fn ensure(&mut self, key: u64) {
        let _ = self.window(key);
    }

    /// The tree of a surface after it was drawn.
    pub fn update(&mut self, key: u64, origin: (f32, f32), snapshot: &Snapshot) {
        let tree = build(snapshot);
        let bounds = (origin.0, origin.1, snapshot.size.0, snapshot.size.1);
        let sent = self.trees.iter().position(|(k, _)| *k == key);
        let same = sent.is_some_and(|index| self.trees[index].1 == tree);
        let Some(window) = self.window(key) else {
            return;
        };
        if window.bounds != bounds {
            window.bounds = bounds;
            let rect = AxRect::new(f64::from(origin.0), f64::from(origin.1), f64::from(origin.0 + snapshot.size.0), f64::from(origin.1 + snapshot.size.1));
            window.adapter.set_root_window_bounds(rect, rect);
        }
        if same {
            return;
        }
        let update = tree.update();
        window.adapter.update_if_active(|| update);
        match sent {
            Some(index) => self.trees[index].1 = tree,
            None => self.trees.push((key, tree)),
        }
    }

    /// Forgets the adapters of surfaces that are gone.
    pub fn retain(&mut self, alive: &[u64]) {
        self.windows.retain(|w| alive.contains(&w.key));
        self.trees.retain(|(key, _)| alive.contains(key));
        if self.keyboard.is_some_and(|key| !alive.contains(&key)) {
            self.keyboard = None;
        }
    }

    /// The keyboard entered a surface (or left the shell).
    pub fn keyboard_on(&mut self, key: Option<u64>) {
        self.keyboard = key;
        for window in &mut self.windows {
            let on = key == Some(window.key);
            if window.keyboard != on {
                window.keyboard = on;
                window.adapter.update_window_focus_state(on);
            }
        }
    }

    /// A screen reader started (or stopped) listening to a surface's
    /// window.
    pub fn activated(&mut self, key: u64, on: bool) {
        if let Some(window) = self.windows.iter_mut().find(|w| w.key == key) {
            window.active = on;
        }
        // The adapter starts from nothing: the whole tree goes again.
        self.trees.retain(|(k, _)| *k != key);
    }

    /// The control a node of a surface stands for.
    pub fn control(&self, key: u64, node: NodeId) -> Option<Action> {
        self.tree(key)?.action(node).cloned()
    }

    /// The tree a surface sent last.
    pub fn tree(&self, key: u64) -> Option<&Tree> {
        self.trees.iter().find(|(k, _)| *k == key).map(|(_, tree)| tree)
    }

    /// Whether a node of a surface is one of its text boxes.
    pub fn is_field(&self, key: u64, node: NodeId) -> bool {
        self.tree(key).is_some_and(|t| t.nodes.iter().any(|(id, n)| *id == node && matches!(n.role(), AxRole::TextInput | AxRole::PasswordInput)))
    }

    /// Something to be read out now (the compositor's announcements).
    pub fn announce(&mut self, text: &str) {
        self.announcement = Some(text.chars().take(500).collect());
    }

    pub fn announcement(&self) -> Option<&str> {
        self.announcement.as_deref()
    }
}

impl Default for A11y {
    fn default() -> Self {
        Self::new()
    }
}

impl crate::Shell {
    /// What the AccessKit threads ask.
    pub fn a11y_request(&mut self, request: Request) {
        match request {
            Request::Activate(key) | Request::Deactivate(key) => {
                self.a11y.activated(key, matches!(request, Request::Activate(_)));
                // Drawn again: the drawing collects the tree (or stops).
                if let Some(surface) = self.surfaces.iter_mut().find(|s| s.a11y_id == key) {
                    surface.touch();
                }
            }
            Request::Action(key, request) => {
                let Some(index) = self.surfaces.iter().position(|s| s.a11y_id == key) else {
                    return;
                };
                let role = self.surfaces[index].role;
                match act(&self.a11y, key, &request) {
                    Some(Act::Activate(action)) => self.activate(action, index),
                    Some(Act::Focus(action)) => {
                        self.a11y.placed_on(&action);
                        self.st.focus = Some(action);
                        self.mark(role);
                    }
                    Some(Act::FocusField) => {
                        self.st.focus = None;
                        self.mark(role);
                    }
                    None => {}
                }
            }
        }
    }
}

/// What the screen reader asked a control to do, as the shell does it.
#[derive(Debug, PartialEq)]
pub enum Act {
    Activate(Action),
    Focus(Action),
    /// Focus the surface's text box (the keyboard focus leaves controls).
    FocusField,
}

/// Whether a control reveals a secret or gives consent: "Show password",
/// a dialog's default button (Allow a screen capture, Allow or Pair a
/// Bluetooth device, Share a screen, Authenticate, Connect, Sign in), the
/// lock screen's submit button (what was typed so far would be sent),
/// "Remember my sign-in info", how a network's certificate is checked,
/// and which monitor is shared.
///
/// A screen reader's request is no proof that a person asked: any program
/// of the person can switch AT-SPI on (`org.a11y.Status.IsEnabled`) and
/// call `DoAction` and `GrabFocus`. On these controls a request only puts
/// the keyboard there (and Enter does not press them until the person
/// moved there themselves, [`A11y::may_press`]); a person with a screen
/// reader reaches them with Tab and presses Enter, as everyone does.
pub fn guarded(action: &Action) -> bool {
    use crate::{dialogs::Act as Dialog, lock, netprompt::Choice, quick};
    matches!(
        action,
        Action::Lock(lock::Act::Reveal | lock::Act::Submit)
            | Action::Quick(quick::Act::Reveal)
            | Action::Dialog(Dialog::Reveal | Dialog::Primary | Dialog::Check | Dialog::Choose(Choice::Certificate(_)) | Dialog::Output(_))
    )
}

/// The shell's answer to an AccessKit action request.
pub fn act(a11y: &A11y, key: u64, request: &ActionRequest) -> Option<Act> {
    let control = a11y.control(key, request.target_node);
    match (request.action, control) {
        // The on-screen keyboard types for no program on the accessibility
        // bus, whatever it asks.
        (_, Some(Action::Osk(_))) => None,
        (AxAction::Click | AxAction::Focus, Some(action)) if guarded(&action) => Some(Act::Focus(action)),
        (AxAction::Click, Some(action)) => Some(Act::Activate(action)),
        (AxAction::Focus, Some(action)) => Some(Act::Focus(action)),
        (AxAction::Focus, None) if a11y.is_field(key, request.target_node) => Some(Act::FocusField),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{quick, start, taskbar};

    fn hit(x: f32, y: f32, w: f32, h: f32, action: Action) -> Hit {
        Hit { rect: Rect::new(x, y, w, h), action, focusable: true, tooltip: None, drag: false }
    }

    fn snapshot<'a>(hits: &'a [Hit], collect: &'a Collect, focus: Option<&'a Action>) -> Snapshot<'a> {
        Snapshot { title: "Test".into(), container: None, live: false, size: (400.0, 300.0), hits, collect, focus, announcement: None }
    }

    fn label(tree: &Tree, id: NodeId) -> String {
        tree.node(id).and_then(|n| n.label().or(n.value()).map(str::to_owned)).unwrap_or_default()
    }

    #[test]
    fn controls_take_their_drawn_text_their_tooltip_or_a_fallback() {
        let mut tip = hit(0.0, 0.0, 40.0, 40.0, Action::Taskbar(taskbar::Act::Task(0)));
        tip.tooltip = Some("Files".into());
        let hits = vec![
            hit(0.0, 50.0, 100.0, 30.0, Action::Start(start::Act::App(3))),
            tip,
            hit(200.0, 0.0, 40.0, 40.0, Action::Taskbar(taskbar::Act::Start)),
            hit(0.0, 0.0, 400.0, 300.0, Action::None),
        ];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.text(Rect::new(10.0, 55.0, 60.0, 20.0), "Terminal");
        collect.text(Rect::new(10.0, 120.0, 100.0, 20.0), "Pinned");
        let tree = build(&snapshot(&hits, &collect, None));
        let app = tree.id_of(&Action::Start(start::Act::App(3))).unwrap();
        assert_eq!(label(&tree, app), "Terminal");
        assert_eq!(tree.node(app).unwrap().role(), AxRole::ListItem);
        let files = tree.id_of(&Action::Taskbar(taskbar::Act::Task(0))).unwrap();
        assert_eq!(label(&tree, files), "Files");
        assert_eq!(tree.node(files).unwrap().role(), AxRole::Button);
        let start = tree.id_of(&Action::Taskbar(taskbar::Act::Start)).unwrap();
        assert_eq!(label(&tree, start), "Start");
        assert!(tree.id_of(&Action::None).is_none(), "a background is no control");
        // The text outside every control is a label, in reading order.
        let order: Vec<String> = tree.reading_order().iter().map(|id| label(&tree, *id)).collect();
        assert_eq!(order, ["Files", "Start", "Terminal", "Pinned"]);
        assert_eq!(tree.node(ROOT).unwrap().role(), AxRole::Window);
        assert_eq!(tree.node(ROOT).unwrap().label(), Some("Test"));
        assert_eq!(tree.focus, ROOT, "no control has the keyboard");
    }

    #[test]
    fn states_roles_and_values_come_from_the_notes() {
        let hits = vec![
            hit(0.0, 0.0, 80.0, 48.0, Action::Quick(quick::Act::WifiToggle)),
            hit(100.0, 0.0, 80.0, 48.0, Action::Quick(quick::Act::NightLight)),
            hit(0.0, 60.0, 300.0, 32.0, Action::Quick(quick::Act::Volume)),
            hit(320.0, 100.0, 40.0, 20.0, Action::Quick(quick::Act::Settings("power"))),
            hit(0.0, 150.0, 40.0, 40.0, Action::Taskbar(taskbar::Act::Start)),
        ];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.note(Some(0), Note::Checked(true));
        collect.note(Some(0), Note::Name("Wi-Fi".into()));
        collect.note(Some(1), Note::Checked(false));
        collect.note(Some(2), Note::Value(0.42));
        collect.note(Some(3), Note::Kind(Kind::Switch));
        collect.note(Some(3), Note::Checked(true));
        collect.note(Some(4), Note::Expanded(true));
        collect.text(Rect::new(200.0, 100.0, 100.0, 20.0), "Energy saver");
        collect.text(Rect::new(110.0, 10.0, 60.0, 20.0), "Night light");
        let tree = build(&snapshot(&hits, &collect, None));
        let node = |action: Action| tree.node(tree.id_of(&action).unwrap()).unwrap().clone();
        let wifi = node(Action::Quick(quick::Act::WifiToggle));
        assert_eq!((wifi.role(), wifi.label(), wifi.toggled()), (AxRole::Button, Some("Wi-Fi"), Some(Toggled::True)));
        let night = node(Action::Quick(quick::Act::NightLight));
        assert_eq!((night.label(), night.toggled()), (Some("Night light"), Some(Toggled::False)));
        let volume = node(Action::Quick(quick::Act::Volume));
        assert_eq!((volume.role(), volume.label(), volume.numeric_value()), (AxRole::Slider, Some("Volume"), Some(42.0)));
        let switch = node(Action::Quick(quick::Act::Settings("power")));
        assert_eq!((switch.role(), switch.label(), switch.toggled()), (AxRole::Switch, Some("Energy saver"), Some(Toggled::True)), "a switch is named by the label on its row");
        assert_eq!(node(Action::Taskbar(taskbar::Act::Start)).is_expanded(), Some(true));
    }

    #[test]
    fn the_on_screen_keyboard_names_every_key_and_says_what_is_held() {
        use crate::osk::{self, code, Act, Mod, Source};
        let mut st = crate::state::State::for_tests();
        st.osk.keymap = osk::Keymap::from_names("us", "");
        // Shift held for the next key, Ctrl kept, the letter a held down.
        st.osk.press(Source::Pointer, Act::Mod(Mod::Ctrl));
        st.osk.press(Source::Pointer, Act::Mod(Mod::Ctrl));
        st.osk.press(Source::Pointer, Act::Mod(Mod::Shift));
        let (w, h) = (1024.0, osk::height((1024.0, 720.0), 1.0));
        let mut res = crate::ui::Resources::new(boswas_ui::Theme::of(boswas_ui::Scheme::Dark));
        res.access.on = true;
        let mut canvas = boswas_ui::Canvas::new(w, h, 1.0).unwrap();
        let mut hits = Vec::new();
        {
            let mut frame = crate::ui::Frame { canvas: &mut canvas, res: &mut res, pointer: None, pressed: false, hits: &mut hits, focus: None, origin: (0.0, 0.0) };
            osk::draw(&mut frame, &st);
        }
        let look = describe(crate::Role::Keyboard, &st).expect("the keyboard is a window of the tree");
        assert_eq!(look.title, "On-screen keyboard");
        let tree = build(&Snapshot { title: look.title, container: look.container, live: look.live, size: (w, h), hits: &hits, collect: &res.access, focus: None, announcement: None });
        // Every key is in the tree with a name.
        let keys: Vec<&Hit> = hits.iter().filter(|hit| matches!(hit.action, Action::Osk(_))).collect();
        assert_eq!(keys.len(), osk::rows(false).iter().map(Vec::len).sum::<usize>());
        for key in &keys {
            let id = tree.id_of(&key.action).unwrap_or_else(|| panic!("{:?} is not in the tree", key.action));
            assert!(!label(&tree, id).is_empty(), "{:?} has no name", key.action);
            // It cannot be pressed from the accessibility bus: nothing a
            // program sends makes the keyboard type.
            let node = tree.node(id).unwrap();
            assert!(!node.supports_action(AxAction::Click) && !node.supports_action(AxAction::Focus), "{:?} can be pressed by a program", key.action);
        }
        let target_node = tree.id_of(&Action::Osk(Act::Key(code::Q))).unwrap();
        let shift = tree.id_of(&Action::Osk(Act::Mod(Mod::Shift))).unwrap();
        let a11y = A11y { sender: None, windows: Vec::new(), trees: vec![(7, tree.clone())], announcement: None, keyboard: None, placed: None };
        for action in [AxAction::Click, AxAction::Focus] {
            for target_node in [target_node, shift] {
                let request = ActionRequest { action, target_tree: TreeId::ROOT, target_node, data: None };
                assert_eq!(super::act(&a11y, 7, &request), None, "{action:?} on a key does nothing");
            }
        }
        let node = |act: Act| tree.node(tree.id_of(&Action::Osk(act)).unwrap()).unwrap().clone();
        for (act, name) in [
            (Act::Key(code::BACKSPACE), "Backspace"),
            (Act::Key(code::SPACE), "Space"),
            (Act::Key(code::ENTER), "Enter"),
            (Act::Key(code::UP), "Up"),
            (Act::Key(code::ESC), "Escape"),
            (Act::More, "Function keys"),
            (Act::Hide, "Hide the keyboard"),
            (Act::Mod(Mod::Super), "Super"),
        ] {
            assert_eq!(node(act).label(), Some(name));
        }
        // What is held is said: Shift and Ctrl are on, Alt is not.
        assert_eq!(node(Act::Mod(Mod::Shift)).toggled(), Some(Toggled::True));
        assert_eq!(node(Act::Mod(Mod::Ctrl)).toggled(), Some(Toggled::True));
        assert_eq!(node(Act::Mod(Mod::Alt)).toggled(), Some(Toggled::False));
        assert_eq!(node(Act::Key(code::Q)).toggled(), None, "a letter is a key, not a switch");
        // A letter is called by what it types now: with Shift, a capital.
        if st.osk.keymap.is_some() {
            assert_eq!(node(Act::Key(code::Q)).label(), Some("Q"));
            assert_eq!(node(Act::Key(code::DIGIT_1)).label(), Some("!"));
            // The American layout's right Alt key is an Alt key.
            assert_eq!(node(Act::Mod(Mod::AltGr)).label(), Some("Right Alt"));
        }
    }

    #[test]
    fn the_keyboard_focus_is_the_focused_node_and_text_boxes_have_text_and_caret() {
        let hits = vec![hit(0.0, 0.0, 40.0, 40.0, Action::Start(start::Act::Power)), hit(50.0, 0.0, 40.0, 40.0, Action::Start(start::Act::User))];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.fields.push(Field { rect: Rect::new(0.0, 60.0, 300.0, 32.0), text: "fire fox".into(), cursor: 4, placeholder: "Search for apps".into(), focused: true, secret: false });
        collect.text(Rect::new(8.0, 66.0, 50.0, 20.0), "fire fox");
        let focus = Action::Start(start::Act::User);
        let tree = build(&snapshot(&hits, &collect, Some(&focus)));
        assert_eq!(tree.focus, tree.id_of(&focus).unwrap());
        // Without a focused control, the focused text box has the focus.
        let tree = build(&snapshot(&hits, &collect, None));
        let field = tree.fields[0];
        assert_eq!(tree.focus, field);
        let node = tree.node(field).unwrap();
        assert_eq!((node.role(), node.value(), node.label()), (AxRole::TextInput, Some("fire fox"), Some("Search for apps")));
        let caret = node.text_selection().unwrap();
        assert_eq!(caret.focus.character_index, 4);
        let run = tree.node(node.children()[0]).unwrap();
        assert_eq!((run.role(), run.character_lengths().len(), run.word_starts()), (AxRole::TextRun, 8, &[0u8, 5][..]));
        assert!(!tree.reading_order().iter().any(|id| tree.node(*id).unwrap().role() == AxRole::Label), "the box's own text is not a label too");
    }

    #[test]
    fn a_password_is_bullets_and_a_disabled_button_is_still_there() {
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.fields.push(Field { rect: Rect::new(0.0, 0.0, 300.0, 32.0), text: "\u{2022}".repeat(6), cursor: 6, placeholder: "Password".into(), focused: true, secret: true });
        collect.inert.push(Inert { rect: Rect::new(0.0, 40.0, 100.0, 32.0), kind: Kind::Button, name: "Connect".into() });
        let tree = build(&snapshot(&[], &collect, None));
        let node = tree.node(tree.fields[0]).unwrap();
        assert_eq!(node.role(), AxRole::PasswordInput);
        assert_eq!(node.value(), Some("\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}"));
        let button = tree.reading_order().into_iter().find(|id| tree.node(*id).unwrap().role() == AxRole::Button).unwrap();
        assert!(tree.node(button).unwrap().is_disabled());
        assert_eq!(tree.node(button).unwrap().label(), Some("Connect"));
    }

    #[test]
    fn menus_dialogs_live_regions_and_announcements() {
        let hits = vec![hit(0.0, 0.0, 200.0, 32.0, Action::Menu { level: 0, index: 0 }), hit(0.0, 32.0, 200.0, 32.0, Action::Menu { level: 0, index: 1 })];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.text(Rect::new(10.0, 6.0, 80.0, 20.0), "Open");
        collect.text(Rect::new(10.0, 38.0, 80.0, 20.0), "Properties");
        let mut snap = snapshot(&hits, &collect, None);
        snap.container = Some(AxRole::Menu);
        let tree = build(&snap);
        let root = tree.node(ROOT).unwrap();
        let menu = tree.node(root.children()[0]).unwrap();
        assert_eq!(menu.role(), AxRole::Menu);
        assert_eq!(menu.children().len(), 2);
        assert!(menu.children().iter().all(|id| tree.node(*id).unwrap().role() == AxRole::MenuItem));
        assert_eq!(label(&tree, menu.children()[1]), "Properties");

        let mut toast = snapshot(&hits[..1], &collect, None);
        toast.live = true;
        let tree = build(&toast);
        assert!(tree.reading_order().iter().all(|id| tree.node(*id).unwrap().live() == Some(Live::Polite)), "a toast is read as it appears");

        let mut bar = snapshot(&[], &collect, None);
        bar.announcement = Some("Files, window 2 of 3");
        let tree = build(&bar);
        let status = tree.node(ANNOUNCER).unwrap();
        assert_eq!((status.role(), status.label(), status.live()), (AxRole::Status, Some("Files, window 2 of 3"), Some(Live::Polite)));
    }

    #[test]
    fn node_ids_stay_the_same_from_one_drawing_to_the_next() {
        let hits = vec![hit(0.0, 0.0, 40.0, 40.0, Action::Taskbar(taskbar::Act::Task(1))), hit(0.0, 50.0, 40.0, 40.0, Action::Taskbar(taskbar::Act::Task(2)))];
        let collect = Collect { on: true, ..Collect::default() };
        let first = build(&snapshot(&hits, &collect, None));
        let moved: Vec<Hit> = hits.iter().map(|h| Hit { rect: Rect::new(h.rect.x + 10.0, h.rect.y, h.rect.w, h.rect.h), ..h.clone() }).collect();
        let second = build(&snapshot(&moved, &collect, None));
        for action in [Action::Taskbar(taskbar::Act::Task(1)), Action::Taskbar(taskbar::Act::Task(2))] {
            assert_eq!(first.id_of(&action), second.id_of(&action), "the screen reader keeps its place");
        }
    }

    #[test]
    fn the_screen_readers_click_and_focus_reach_the_controls() {
        let hits = vec![hit(0.0, 0.0, 40.0, 40.0, Action::Quick(quick::Act::Dnd))];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.fields.push(Field { rect: Rect::new(0.0, 60.0, 300.0, 32.0), text: String::new(), cursor: 0, placeholder: "Search".into(), focused: false, secret: false });
        let tree = build(&snapshot(&hits, &collect, None));
        let mut a11y = A11y::new();
        // A surface's tree without an adapter: the tree alone decides.
        a11y.trees.push((7, tree.clone()));
        let dnd = tree.id_of(&Action::Quick(quick::Act::Dnd)).unwrap();
        let request = |action, target_node| ActionRequest { action, target_tree: TreeId::ROOT, target_node, data: None };
        assert_eq!(act(&a11y, 7, &request(AxAction::Click, dnd)), Some(Act::Activate(Action::Quick(quick::Act::Dnd))));
        assert_eq!(act(&a11y, 7, &request(AxAction::Focus, dnd)), Some(Act::Focus(Action::Quick(quick::Act::Dnd))));
        let field = tree.reading_order().into_iter().find(|id| tree.node(*id).unwrap().role() == AxRole::TextInput).unwrap();
        assert_eq!(act(&a11y, 7, &request(AxAction::Focus, field)), Some(Act::FocusField));
        assert_eq!(act(&a11y, 7, &request(AxAction::Click, NodeId(99))), None, "an unknown node does nothing");
        assert_eq!(act(&a11y, 8, &request(AxAction::Click, dnd)), None, "nor another surface");
    }

    #[test]
    fn an_initial_gives_way_to_the_tooltip_and_icons_find_the_label_under_them() {
        let mut tray = hit(0.0, 0.0, 28.0, 40.0, Action::Taskbar(taskbar::Act::Tray("u".into())));
        tray.tooltip = Some("Boswas OS is up to date".into());
        let hits = vec![tray, hit(100.0, 0.0, 92.0, 51.0, Action::Start(start::Act::All(4)))];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.text(Rect::new(8.0, 10.0, 10.0, 20.0), "U");
        collect.text(Rect::new(102.0, 52.0, 88.0, 18.0), "LibreOffice Draw");
        let tree = build(&snapshot(&hits, &collect, None));
        assert_eq!(label(&tree, tree.id_of(&Action::Taskbar(taskbar::Act::Tray("u".into()))).unwrap()), "Boswas OS is up to date");
        assert_eq!(label(&tree, tree.id_of(&Action::Start(start::Act::All(4))).unwrap()), "LibreOffice Draw");
        assert_eq!(tree.reading_order().len(), 2, "the label is the icon's name, not a label of its own");
    }

    #[test]
    fn a_search_box_is_one_text_box_with_the_caret() {
        let mut area = hit(0.0, 0.0, 300.0, 36.0, Action::Start(start::Act::SearchBox));
        area.focusable = false;
        let hits = vec![area];
        let mut collect = Collect { on: true, ..Collect::default() };
        collect.fields.push(Field { rect: Rect::new(0.0, 0.0, 300.0, 36.0), text: "term".into(), cursor: 4, placeholder: "Search".into(), focused: true, secret: false });
        collect.text(Rect::new(40.0, 8.0, 30.0, 20.0), "term");
        let tree = build(&snapshot(&hits, &collect, None));
        assert_eq!(tree.reading_order().len(), 2, "the box and its text run: {:?}", tree.reading_order());
        assert_eq!(tree.node(tree.focus).unwrap().role(), AxRole::TextInput);
    }

    /// Draws a real surface with the tree collected, as `main.rs` does.
    fn drawn(size: (f32, f32), role: crate::Role, st: &crate::state::State, draw: impl FnOnce(&mut crate::ui::Frame)) -> Tree {
        let mut res = crate::ui::Resources::new(boswas_ui::Theme::dark());
        res.access.on = true;
        let mut canvas = boswas_ui::Canvas::new(size.0, size.1, 1.0).unwrap();
        let mut hits = Vec::new();
        {
            let mut frame = crate::ui::Frame { canvas: &mut canvas, res: &mut res, pointer: None, pressed: false, hits: &mut hits, focus: st.focus.as_ref(), origin: (0.0, 0.0) };
            draw(&mut frame);
        }
        let collected = std::mem::take(&mut res.access);
        let look = describe(role, st).expect("a window");
        build(&Snapshot { title: look.title, container: look.container, live: look.live, size, hits: &hits, collect: &collected, focus: st.focus.as_ref(), announcement: None })
    }

    fn find<'t>(tree: &'t Tree, role: AxRole, name: &str) -> Option<&'t Node> {
        tree.nodes.iter().map(|(_, n)| n).find(|n| n.role() == role && n.label().is_some_and(|l| l.contains(name)))
    }

    #[test]
    fn the_taskbar_as_a_screen_reader_finds_it() {
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Start);
        let tree = drawn((1366.0, 48.0), crate::Role::Taskbar, &st, |f| crate::taskbar::draw(f, &st));
        assert_eq!(tree.node(ROOT).unwrap().label(), Some("Taskbar"));
        let start = find(&tree, AxRole::Button, "Start").expect("the Start button");
        assert_eq!(start.is_expanded(), Some(true), "Start is open");
        assert!(find(&tree, AxRole::Button, "Task View").is_some());
        assert!(find(&tree, AxRole::Button, "Firefox").is_some(), "the running application by its name");
        assert!(find(&tree, AxRole::Button, "Quick settings").is_some_and(|n| n.is_expanded() == Some(false)));
        assert!(find(&tree, AxRole::Button, "09:41").is_some(), "the clock reads its time");
        assert!(tree.nodes.iter().all(|(_, n)| n.role() != AxRole::Button || n.label().is_some_and(|l| !l.is_empty())), "every button has a name");
    }

    #[test]
    fn quick_settings_as_a_screen_reader_finds_them() {
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Quick);
        let tree = drawn((384.0, 460.0), crate::Role::Flyout, &st, |f| crate::quick::draw(f, &st, Rect::new(12.0, 12.0, 360.0, 436.0)));
        assert_eq!(tree.node(ROOT).unwrap().label(), Some("Quick settings"));
        let toggles: Vec<&Node> = tree.nodes.iter().map(|(_, n)| n).filter(|n| n.toggled().is_some()).collect();
        assert!(toggles.len() >= 4, "the tiles are toggles: {}", toggles.len());
        assert!(toggles.iter().any(|n| n.toggled() == Some(Toggled::True)), "some tile is on");
        assert!(find(&tree, AxRole::Button, "Airplane mode").is_some_and(|n| n.toggled() == Some(Toggled::False)));
        let volume = find(&tree, AxRole::Slider, "Volume").expect("the volume slider");
        assert!(volume.numeric_value().is_some_and(|v| (0.0..=100.0).contains(&v)));
        assert!(find(&tree, AxRole::Slider, "Brightness").is_some());
    }

    #[test]
    fn the_lock_screen_password_box_says_nothing_of_the_password() {
        let mut st = crate::state::State::for_tests();
        st.mode = crate::state::Mode::Lock;
        st.auth.stage = crate::lock::Stage::SignIn;
        st.auth.display_name = "Asha Rao".into();
        st.auth.password.insert("hunter2");
        let tree = drawn((1280.0, 800.0), crate::Role::Auth, &st, |f| crate::lock::draw(f, &st, true));
        assert_eq!(tree.node(ROOT).unwrap().label(), Some("Lock screen"));
        let field = tree.nodes.iter().map(|(_, n)| n).find(|n| n.role() == AxRole::PasswordInput).expect("the password box");
        assert_eq!(field.value(), Some("\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}"));
        assert!(!tree.nodes.iter().any(|(_, n)| n.value().is_some_and(|v| v.contains("hunter2")) || n.label().is_some_and(|l| l.contains("hunter2"))));
        assert_eq!(tree.node(tree.focus).unwrap().role(), AxRole::PasswordInput, "the password box has the keyboard");
    }

    #[test]
    fn the_connection_dialogs_are_read_by_their_question() {
        use crate::dialogs::Dialog;
        use boswas_services::{PairingKind, PairingRequest, SecretKind, SecretRequest};
        let mut st = crate::state::State::for_tests();
        let title = |st: &crate::state::State| describe(crate::Role::Dialog, st).map(|look| (look.title, look.container));
        st.dialog = Some(Dialog::Secret(crate::netprompt::SecretDialog::new(SecretRequest {
            id: 1, kind: SecretKind::Vpn, connection: "Office VPN".into(), vpn_type: String::new(), message: String::new(),
            fields: Vec::new(), remember: None, retry: false,
        })));
        assert_eq!(title(&st), Some(("Connect to Office VPN".to_owned(), Some(AxRole::Dialog))));
        st.dialog = Some(Dialog::Enterprise(crate::netprompt::EnterpriseDialog::new("CorpWiFi".into())));
        assert_eq!(title(&st).unwrap().0, "Sign in to CorpWiFi");
        st.dialog = Some(Dialog::Pairing(crate::btagent::PairingDialog::new(PairingRequest {
            id: 2, address: "AA:BB:CC:00:00:01".into(), name: "Headphones".into(), icon: String::new(),
            kind: PairingKind::Authorize, solicited: true,
        })));
        assert_eq!(title(&st).unwrap().0, "Pair with Headphones?");
        st.dialog = Some(Dialog::Chooser(crate::chooser::ChooserDialog::new(3, Vec::new())));
        assert_eq!(title(&st).unwrap().0, "Choose a screen to share");
    }

    #[test]
    fn start_reads_its_search_box_and_apps() {
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Start);
        st.start.query.insert("fire");
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, Rect::new(12.0, 12.0, 640.0, 680.0)));
        assert_eq!(tree.node(ROOT).unwrap().label(), Some("Start"));
        let search = tree.node(tree.focus).expect("a focused node");
        assert_eq!((search.role(), search.value()), (AxRole::TextInput, Some("fire")));
        // Without a query: the apps, each with its name.
        st.start.query.clear();
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, Rect::new(12.0, 12.0, 640.0, 680.0)));
        let apps: Vec<&str> = tree.nodes.iter().filter(|(_, n)| n.role() == AxRole::ListItem).filter_map(|(_, n)| n.label()).collect();
        assert!(!apps.is_empty() && apps.iter().all(|name| !name.is_empty()), "{apps:?}");
        assert!(find(&tree, AxRole::Button, "Power").is_some());
    }

    #[test]
    fn start_reads_its_recent_files_by_name_place_and_time() {
        use crate::start::Act;
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Start);
        st.recent.entries = crate::recent::sample(7);
        let panel = Rect::new(12.0, 12.0, 640.0, 680.0);
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, panel));
        let files: Vec<&Node> = tree.nodes.iter().map(|(_, n)| n).filter(|n| n.role() == AxRole::ListItem && n.label().is_some_and(|l| l.contains(", file in "))).collect();
        assert_eq!(files.len(), 3, "one application is recommended: the files take the other three places");
        let first = files[0];
        assert!(first.label().unwrap().starts_with("Annual report 2026.pdf, file in Documents/Reports, opened "), "{:?}", first.label());
        assert!(first.label().unwrap().ends_with("minutes ago"), "{:?}", first.label());
        assert_eq!(first.description(), Some("Annual report 2026.pdf\n/home/asha/Documents/Reports"), "the whole folder");
        // A file is a list item like an application, pressed and focused the same way.
        let id = tree.id_of(&Action::Start(Act::RecentFile(0))).expect("the file is a control");
        assert_eq!(tree.node(id).unwrap().label(), first.label());
        let more = find(&tree, AxRole::Button, "More files").expect("the button that shows the rest");
        assert_eq!(more.label(), Some("More files"));
        assert!(tree.nodes.iter().all(|(_, n)| n.role() != AxRole::ListItem || n.label().is_some_and(|l| !l.is_empty())), "every item has a name");
        // The keyboard on a file is the focused node.
        st.focus = Some(Action::Start(Act::RecentFile(1)));
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, panel));
        assert_eq!(Some(tree.focus), tree.id_of(&Action::Start(Act::RecentFile(1))));
        assert!(tree.node(tree.focus).unwrap().label().unwrap().starts_with("beach.jpg, file in Pictures/…/2026/Goa"));
        // Found by the search, a file says that it is one.
        st.focus = None;
        let (apps, usage, entries) = (st.apps.clone(), st.usage.counts.clone(), st.recent.entries.clone());
        st.start.typed("budget", &apps, &usage, &entries);
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, panel));
        let result = find(&tree, AxRole::ListItem, "budget.ods").expect("the file among the results");
        assert_eq!(result.label(), Some("budget.ods, recent file in Documents"));
        // After the applications it has its own heading.
        st.start.reset();
        st.start.typed("fi", &apps, &usage, &entries);
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, panel));
        assert!(find(&tree, AxRole::ListItem, "recent file in Downloads").is_some(), "the file whose name has a word that starts with it");
        assert!(tree.nodes.iter().any(|(_, n)| n.label() == Some("Recent files") || n.value() == Some("Recent files")), "under its own heading");
        // With the setting off nothing of the list is in the tree.
        st.start.reset();
        st.desktop.start.recent_files = false;
        let tree = drawn((664.0, 704.0), crate::Role::Flyout, &st, |f| crate::start::draw(f, &st, panel));
        assert!(!tree.nodes.iter().any(|(_, n)| n.label().is_some_and(|l| l.contains("Annual report"))));
    }

    /// A dialog drawn as the shell draws it, with its tree.
    fn dialog_tree(dialog: crate::dialogs::Dialog) -> Tree {
        let mut st = crate::state::State::for_tests();
        let (w, h) = dialog.size();
        st.dialog = Some(dialog);
        let pad = crate::PAD;
        drawn((w + 2.0 * pad, h + 2.0 * pad), crate::Role::Dialog, &st, |f| crate::dialogs::draw(f, &st, st.dialog.as_ref().unwrap(), Rect::new(pad, pad, w, h)))
    }

    /// Nothing in the tree (names, values, descriptions, text runs) holds
    /// `secret`, and its text box is a password box with bullets.
    fn keeps(tree: &Tree, secret: &str) {
        for (_, node) in &tree.nodes {
            for text in [node.label(), node.value(), node.description(), node.placeholder()].into_iter().flatten() {
                assert!(!text.contains(secret), "the tree says {text:?}");
            }
        }
        let field = tree.nodes.iter().map(|(_, n)| n).find(|n| n.role() == AxRole::PasswordInput).expect("a password box");
        assert_eq!(field.value(), Some("\u{2022}".repeat(secret.chars().count()).as_str()));
    }

    /// What the shell does when a screen reader (or any program on the
    /// session bus) asks a control of `tree` to be clicked.
    fn click(tree: &Tree, action: &Action) -> Option<Act> {
        let mut a11y = A11y::new();
        a11y.trees.push((1, tree.clone()));
        let target_node = tree.id_of(action).unwrap_or_else(|| panic!("{action:?} is not in the tree"));
        act(&a11y, 1, &ActionRequest { action: AxAction::Click, target_tree: TreeId::ROOT, target_node, data: None })
    }

    fn auth_dialog(reveal: bool) -> crate::dialogs::Dialog {
        let mut auth = crate::dialogs::AuthDialog::new(boswas_services::AuthRequest {
            cookie: "c1".into(),
            action_id: "org.boswas.sysops.install".into(),
            message: "Authentication is required to install software".into(),
            icon_name: String::new(),
            users: vec!["root".into()],
        });
        auth.progress(boswas_services::AuthProgress::Prompt { text: "Password: ".into(), echo: false });
        auth.field.insert("Adm1n-pw");
        auth.reveal = reveal;
        crate::dialogs::Dialog::Auth(auth)
    }

    fn secret_dialog() -> crate::netprompt::SecretDialog {
        use boswas_services::{SecretField, SecretKind, SecretRequest};
        let field = |key: &str, secret: bool, value: &str| SecretField { key: key.into(), label: key.into(), secret, value: value.into(), optional: false };
        let mut dialog = crate::netprompt::SecretDialog::new(SecretRequest {
            id: 1, kind: SecretKind::WifiEnterprise, connection: "Office".into(), vpn_type: String::new(), message: String::new(),
            fields: vec![field("identity", false, "asha@example.com"), field("password", true, "")], remember: Some(false), retry: false,
        });
        dialog.fields[1].insert("Wifi-s3cret");
        dialog.active = 1;
        dialog
    }

    fn enterprise_dialog() -> crate::netprompt::EnterpriseDialog {
        let mut dialog = crate::netprompt::EnterpriseDialog::new("Office".into());
        dialog.fields[crate::netprompt::IDENTITY].insert("asha@example.com");
        dialog.fields[crate::netprompt::PASSWORD].insert("Corp-s3cret");
        dialog.fields[crate::netprompt::DOMAIN].insert("radius.example.com");
        dialog.active = crate::netprompt::PASSWORD;
        dialog
    }

    fn pairing_dialog(kind: boswas_services::PairingKind) -> crate::dialogs::Dialog {
        let mut pairing = crate::btagent::PairingDialog::new(boswas_services::PairingRequest {
            id: 2, address: "AA:BB:CC:00:00:01".into(), name: "Headphones".into(), icon: String::new(), kind, solicited: false,
        });
        // Long enough on screen for a person's click to count.
        pairing.opened = std::time::Instant::now() - std::time::Duration::from_secs(2);
        crate::dialogs::Dialog::Pairing(pairing)
    }

    #[test]
    fn the_lock_screens_keyboard_cannot_be_pressed_by_a_program_and_tells_no_password() {
        use crate::osk::{self, code, Act};
        // The lock screen with a password typed, shown with the eye button,
        // the on-screen keyboard under it and the letter h held down.
        let mut st = crate::state::State::for_tests();
        st.mode = crate::state::Mode::Lock;
        st.auth.stage = crate::lock::Stage::SignIn;
        st.auth.keyboard = true;
        st.auth.display_name = "Asha Rao".into();
        st.auth.password.insert("hunter2");
        st.auth.reveal = true;
        st.osk.keymap = osk::Keymap::from_names("us", "");
        st.osk.press(osk::Source::Touch(1), Act::Key(code::A + 5));
        let tree = drawn((1280.0, 800.0), crate::Role::Auth, &st, |f| crate::lock::draw(f, &st, true));
        keeps(&tree, "hunter2");
        // Every key has a name and offers nothing to press or to focus;
        // a held key says nothing about itself.
        let keys: Vec<Action> = osk::rows(false).into_iter().flatten().map(|key| Action::Osk(key.act)).collect();
        let a11y = A11y { sender: None, windows: Vec::new(), trees: vec![(7, tree.clone())], announcement: None, keyboard: None, placed: None };
        for key in &keys {
            let id = tree.id_of(key).unwrap_or_else(|| panic!("{key:?} is not in the tree"));
            let node = tree.node(id).unwrap();
            assert!(!node.supports_action(AxAction::Click) && !node.supports_action(AxAction::Focus), "{key:?} can be pressed by a program");
            for action in [AxAction::Click, AxAction::Focus] {
                let request = ActionRequest { action, target_tree: TreeId::ROOT, target_node: id, data: None };
                assert_eq!(super::act(&a11y, 7, &request), None, "{action:?} on {key:?}");
            }
            if matches!(key, Action::Osk(Act::Key(_))) {
                assert_eq!(node.toggled(), None, "{key:?} tells whether it is down");
            }
        }
        // The button that shows and hides the keyboard is an ordinary
        // button: it types nothing.
        let button = tree.id_of(&Action::Lock(crate::lock::Act::Keyboard)).expect("the keyboard's button");
        assert_eq!(label(&tree, button), "On-screen keyboard");
        assert_eq!(tree.node(button).unwrap().toggled(), Some(Toggled::True));
    }

    #[test]
    fn a_password_shown_on_screen_is_still_bullets_for_the_screen_reader() {
        // The lock screen, its password shown with the eye button.
        let mut st = crate::state::State::for_tests();
        st.mode = crate::state::Mode::Lock;
        st.auth.stage = crate::lock::Stage::SignIn;
        st.auth.display_name = "Asha Rao".into();
        st.auth.password.insert("hunter2");
        st.auth.reveal = true;
        keeps(&drawn((1280.0, 800.0), crate::Role::Auth, &st, |f| crate::lock::draw(f, &st, true)), "hunter2");
        // An administrator's password in the authentication dialog.
        keeps(&dialog_tree(auth_dialog(true)), "Adm1n-pw");
        // NetworkManager's question; the user name stays readable.
        let mut secret = secret_dialog();
        secret.reveal = true;
        let tree = dialog_tree(crate::dialogs::Dialog::Secret(secret));
        keeps(&tree, "Wifi-s3cret");
        assert!(tree.nodes.iter().any(|(_, n)| n.role() == AxRole::TextInput && n.value() == Some("asha@example.com")), "a user name is no secret");
        // The enterprise sign-in.
        let mut sign_in = enterprise_dialog();
        sign_in.reveal = true;
        keeps(&dialog_tree(crate::dialogs::Dialog::Enterprise(sign_in)), "Corp-s3cret");
        // A Wi-Fi passphrase in quick settings.
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Quick);
        st.quick.open_page(crate::quick::Page::Wifi);
        let ap = st.sys.network.access_points.iter().find(|ap| crate::quick::needs_passphrase(ap)).expect("a network with a passphrase").clone();
        st.quick.select_network(&ap);
        st.quick.passphrase.insert("Home-p4ss");
        st.quick.reveal = true;
        let (w, h) = crate::quick::panel_size(&st, (1366.0, 768.0));
        let tree = drawn((w + 2.0 * crate::PAD, h + 2.0 * crate::PAD), crate::Role::Flyout, &st, |f| crate::quick::draw(f, &st, Rect::new(crate::PAD, crate::PAD, w, h)));
        keeps(&tree, "Home-p4ss");
    }

    #[test]
    fn a_screen_readers_click_on_consent_or_reveal_only_moves_the_keyboard() {
        use crate::{
            dialogs::{Act as D, Dialog},
            lock, netprompt, quick,
        };
        use boswas_services::{CaChoice, EapMethod, PairingKind};
        let focus = |action: Action| Some(Act::Focus(action));
        // Screen capture: "Allow" only gets the keyboard; "Don't allow" works.
        let tree = dialog_tree(Dialog::Screen { id: 9, program: "recorder".into(), opened: std::time::Instant::now() - std::time::Duration::from_secs(2) });
        assert_eq!(click(&tree, &Action::Dialog(D::Primary)), focus(Action::Dialog(D::Primary)));
        assert_eq!(click(&tree, &Action::Dialog(D::Cancel)), Some(Act::Activate(Action::Dialog(D::Cancel))));
        // Bluetooth: Allow (pairing, a service) and Pair (a code to compare).
        for kind in [PairingKind::Authorize, PairingKind::Service("audio".into()), PairingKind::Confirm(123_456)] {
            let tree = dialog_tree(pairing_dialog(kind));
            assert_eq!(click(&tree, &Action::Dialog(D::Primary)), focus(Action::Dialog(D::Primary)));
        }
        // The screen chooser: Share, and which monitor.
        let monitor = |name: &str, x: i32| crate::chooser::Monitor { name: name.into(), model: String::new(), pixels: (1920, 1080), area: (x, 0, 1920, 1080) };
        let mut chooser = crate::chooser::ChooserDialog::new(3, vec![monitor("eDP-1", 0), monitor("HDMI-A-1", 1920)]);
        chooser.choose(0);
        let tree = dialog_tree(Dialog::Chooser(chooser));
        assert_eq!(click(&tree, &Action::Dialog(D::Primary)), focus(Action::Dialog(D::Primary)));
        assert_eq!(click(&tree, &Action::Dialog(D::Output(1))), focus(Action::Dialog(D::Output(1))));
        // Authentication: Authenticate, and Show.
        let tree = dialog_tree(auth_dialog(false));
        for action in [Action::Dialog(D::Primary), Action::Dialog(D::Reveal)] {
            assert_eq!(click(&tree, &action), focus(action.clone()));
        }
        assert_eq!(click(&tree, &Action::Dialog(D::Cancel)), Some(Act::Activate(Action::Dialog(D::Cancel))));
        // NetworkManager's question: Connect, Show and Remember.
        let tree = dialog_tree(Dialog::Secret(secret_dialog()));
        for action in [Action::Dialog(D::Primary), Action::Dialog(D::Reveal), Action::Dialog(D::Check)] {
            assert_eq!(click(&tree, &action), focus(action.clone()));
        }
        // The enterprise sign-in: not checking the certificate, Connect;
        // the sign-in method is an ordinary choice.
        let mut sign_in = enterprise_dialog();
        sign_in.more = true;
        let tree = dialog_tree(Dialog::Enterprise(sign_in));
        let unchecked = Action::Dialog(D::Choose(netprompt::Choice::Certificate(CaChoice::DoNotValidate)));
        assert_eq!(click(&tree, &unchecked), focus(unchecked.clone()));
        assert_eq!(click(&tree, &Action::Dialog(D::Primary)), focus(Action::Dialog(D::Primary)));
        let ttls = Action::Dialog(D::Choose(netprompt::Choice::Method(EapMethod::Ttls)));
        assert_eq!(click(&tree, &ttls), Some(Act::Activate(ttls.clone())));
        // The lock screen: Show password, and submitting what was typed.
        let mut st = crate::state::State::for_tests();
        st.mode = crate::state::Mode::Lock;
        st.auth.stage = crate::lock::Stage::SignIn;
        st.auth.password.insert("hunter2");
        let tree = drawn((1280.0, 800.0), crate::Role::Auth, &st, |f| crate::lock::draw(f, &st, true));
        for action in [Action::Lock(lock::Act::Reveal), Action::Lock(lock::Act::Submit)] {
            assert_eq!(click(&tree, &action), focus(action.clone()));
        }
        // Quick settings: the passphrase's Show.
        let mut st = crate::state::State::for_tests();
        st.flyout = Some(crate::state::Flyout::Quick);
        st.quick.open_page(quick::Page::Wifi);
        let ap = st.sys.network.access_points.iter().find(|ap| quick::needs_passphrase(ap)).unwrap().clone();
        st.quick.select_network(&ap);
        let (w, h) = quick::panel_size(&st, (1366.0, 768.0));
        let tree = drawn((w + 2.0 * crate::PAD, h + 2.0 * crate::PAD), crate::Role::Flyout, &st, |f| quick::draw(f, &st, Rect::new(crate::PAD, crate::PAD, w, h)));
        assert_eq!(click(&tree, &Action::Quick(quick::Act::Reveal)), focus(Action::Quick(quick::Act::Reveal)));
    }

    #[test]
    fn enter_presses_a_consent_button_only_where_the_person_moved_the_keyboard() {
        use crate::dialogs::Act as D;
        let (allow, deny) = (Action::Dialog(D::Primary), Action::Dialog(D::Cancel));
        let mut a11y = A11y::new();
        assert!(a11y.may_press(&allow), "reached with Tab: Enter presses it");
        // A request put the keyboard on "Allow": the next Enter (typed for
        // something else, perhaps) does not press it.
        a11y.placed_on(&allow);
        assert!(!a11y.may_press(&allow));
        assert!(a11y.may_press(&deny));
        // The person moves away and back with Tab: now it is theirs.
        a11y.moved_by_keyboard();
        assert!(a11y.may_press(&allow));
        // An ordinary control put under the keyboard by a request is
        // pressed as usual, and it ends the hold on the other.
        a11y.placed_on(&allow);
        a11y.placed_on(&deny);
        assert!(a11y.may_press(&deny) && a11y.may_press(&allow));
    }

    #[test]
    fn word_and_character_runs() {
        assert_eq!(runs("ab  cd"), (vec![1, 1, 1, 1, 1, 1], vec![0, 4]));
        assert_eq!(runs("é x"), (vec![2, 1, 1], vec![0, 2]));
        assert_eq!(runs(" x"), (vec![1, 1], vec![1]));
        assert_eq!(runs(""), (vec![], vec![]));
        assert_eq!(runs(&"a ".repeat(200)).1, Vec::<u8>::new(), "too long for word counts");
    }
}
