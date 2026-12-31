//! The main output: kernel mode setting with dumb buffers.
//!
//! No GPU acceleration and no libdrm: the boot screen needs a frame buffer it
//! can write to and nothing more, which every KMS driver offers ("dumb
//! buffers"), including `simpledrm` on the firmware frame buffer. Each
//! connected display gets one XRGB8888 buffer; a frame copies the damaged
//! rows into it and tells the driver which rectangles changed.
//!
//! The display configuration found at start (normally the kernel's text
//! console) is remembered and put back when the boot screen is hidden or
//! quits, as Plymouth does.
//!
//! A display keeps the mode it already shows (no mode switch, no flicker),
//! and the animation is paced to that mode's refresh rate. A display that
//! shows nothing yet gets its native size at the highest refresh rate it
//! offers there, the mode the desktop will set (see [`native_fastest`]), so
//! a display of 120 or 144 Hz is not started at the 60 Hz its preferred
//! mode often has; should the driver refuse that mode, the preferred one is
//! set instead.
//!
//! A buffer is filled before it is put on its display, and filled again
//! right after: some drivers move a buffer to video memory when it is first
//! shown and what was written into it before is then gone (seen with
//! `bochs` after it replaced the firmware frame buffer). See [`frame_rects`].

use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::{AsFd, BorrowedFd};
use std::path::{Path, PathBuf};

use drm::buffer::{Buffer, DrmFourcc};
use drm::control::dumbbuffer::{DumbBuffer, DumbMapping};
use drm::control::{connector, crtc, framebuffer, ClipRect, Device as ControlDevice, Mode, ModeFlags, ModeTypeFlags};
use drm::{Device, DriverCapability};

use crate::gfx::{Canvas, Rect};

use super::{copy_xrgb, Output};

/// Directory of DRM device nodes.
pub const DRI_DIR: &str = "/dev/dri";

struct Card(File);

impl AsFd for Card {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}

impl Device for Card {}
impl ControlDevice for Card {}

/// One display driven by the boot screen.
struct Head {
    crtc: crtc::Handle,
    connector: connector::Handle,
    mode: Mode,
    /// The mode to set if the driver refuses `mode`: the display's
    /// preferred one, of the same size, where `mode` is a faster one.
    fallback: Option<Mode>,
    framebuffer: framebuffer::Handle,
    buffer: DumbBuffer,
    mapping: DumbMapping<'static>,
    stride: usize,
    size: (u32, u32),
    /// What the CRTC showed before the boot screen took it.
    previous: Option<crtc::Info>,
    /// Whether this head currently shows our frame buffer.
    shown: bool,
}

/// A DRM device with every connected display showing the boot screen.
pub struct DrmOutput {
    // Field order matters: the heads (and their mappings) go before the card.
    heads: Vec<Head>,
    card: Card,
    path: PathBuf,
    restore_on_drop: bool,
}

impl std::fmt::Debug for DrmOutput {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("DrmOutput").field("path", &self.path).field("heads", &self.sizes()).finish()
    }
}

/// The number of a card node: `card12` is 12. `renderD128`, `by-path` and
/// other entries of the directory are not cards.
pub fn card_number(name: &std::ffi::OsStr) -> Option<u32> {
    let digits = name.to_str()?.strip_prefix("card")?;
    if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    digits.parse().ok()
}

/// `card0`, `card1`, ... in numeric order. A directory that does not exist
/// has no cards; one that cannot be read (the sandbox denies a directory
/// that was created again after it was entered) is an error.
pub fn card_paths(dir: &Path) -> io::Result<Vec<PathBuf>> {
    let entries = match std::fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(e),
    };
    let mut cards: Vec<(u32, PathBuf)> =
        entries.flatten().filter_map(|entry| Some((card_number(&entry.file_name())?, entry.path()))).collect();
    cards.sort();
    Ok(cards.into_iter().map(|(_, path)| path).collect())
}

/// The rectangles of a frame to copy into a head's buffer: the ones that
/// changed, or the whole screen when the buffer has just been put on its
/// display (`first_shown`), because that step can discard what the buffer
/// held.
fn frame_rects(screen: Rect, damage: &[Rect], first_shown: bool) -> Vec<Rect> {
    if first_shown {
        return vec![screen];
    }
    damage.iter().map(|rect| rect.intersect(&screen)).filter(|rect| !rect.is_empty()).collect()
}

/// What the choice between a display's modes looks at.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ModeFacts {
    pub size: (u16, u16),
    /// Its refresh rate from its timings ([`mode_refresh`]).
    pub millihertz: Option<u32>,
    /// The display flags it as the mode it prefers.
    pub preferred: bool,
    pub interlaced: bool,
}

impl ModeFacts {
    fn of(mode: &Mode) -> Self {
        Self {
            size: mode.size(),
            millihertz: refresh_of(mode),
            preferred: mode.mode_type().contains(ModeTypeFlags::PREFERRED),
            interlaced: mode.flags().contains(ModeFlags::INTERLACE),
        }
    }

    /// Whether the mode may be chosen for its speed: progressive, with a
    /// refresh rate a display can have (1 to 1000 Hz).
    fn usable(&self) -> bool {
        !self.interlaced && self.millihertz.is_some_and(|rate| (1_000..=1_000_000).contains(&rate))
    }
}

/// The mode a display prefers, else its first: its native size, and on
/// most displays with a high refresh rate its 60 Hz mode.
pub fn preferred_mode(modes: &[ModeFacts]) -> Option<usize> {
    modes.iter().position(|mode| mode.preferred).or(if modes.is_empty() { None } else { Some(0) })
}

/// The mode to set on a display that shows none of its modes yet: its
/// native size (that of the mode it prefers) at the highest refresh rate it
/// offers there; between equal rates the preferred mode, then the first.
/// This is the rule of the desktop's compositor (`default_mode` in
/// boswas-compositor's `backend/udev.rs`), so the hand-over to the login
/// screen needs no second mode switch, and a display of 120 Hz shows the
/// boot screen at 120 frames a second. Only modes the display reports are
/// considered; interlaced modes and timings that make no sense never are.
/// Without a usable mode of the native size: the preferred mode as it is
/// (the compositor looks for another size then; the boot screen does not).
pub fn native_fastest(modes: &[ModeFacts]) -> Option<usize> {
    let preferred = preferred_mode(modes)?;
    let native = modes[preferred].size;
    modes
        .iter()
        .enumerate()
        .filter(|(_, mode)| mode.size == native && mode.usable())
        .min_by_key(|(_, mode)| (std::cmp::Reverse(mode.millihertz), !mode.preferred))
        .map(|(index, _)| index)
        .or(Some(preferred))
}

/// The mode to use on a connector, and the one to fall back on if the
/// driver refuses it: what the display already shows if that is one of its
/// modes (no mode switch, no flicker), else [`native_fastest`], with the
/// preferred mode behind it where that is another one.
fn choose_mode(modes: &[Mode], current: Option<Mode>) -> Option<(Mode, Option<Mode>)> {
    if let Some(current) = current {
        if modes.iter().any(|m| m.size() == current.size() && m.vrefresh() == current.vrefresh()) {
            return Some((current, None));
        }
    }
    let facts: Vec<ModeFacts> = modes.iter().map(ModeFacts::of).collect();
    let chosen = native_fastest(&facts)?;
    let fallback = preferred_mode(&facts).filter(|&index| index != chosen && facts[index].size == facts[chosen].size);
    Some((modes[chosen], fallback.map(|index| modes[index])))
}

/// The refresh rate of a mode in millihertz, from its timings: the pixel
/// clock (kHz) over the pixels of a whole frame, twice that for an
/// interlaced mode (two fields a frame), half for a double-scanned one.
/// `None` when the timings make no sense.
pub fn mode_refresh(clock: u32, htotal: u16, vtotal: u16, flags: ModeFlags, vscan: u16) -> Option<u32> {
    if clock == 0 || htotal == 0 || vtotal == 0 {
        return None;
    }
    let (htotal, vtotal) = (u64::from(htotal), u64::from(vtotal));
    let mut refresh = (u64::from(clock) * 1_000_000 / htotal + vtotal / 2) / vtotal;
    if flags.contains(ModeFlags::INTERLACE) {
        refresh *= 2;
    }
    if flags.contains(ModeFlags::DBLSCAN) {
        refresh /= 2;
    }
    if vscan > 1 {
        refresh /= u64::from(vscan);
    }
    u32::try_from(refresh).ok().filter(|refresh| *refresh > 0)
}

/// [`mode_refresh`] of a mode.
fn refresh_of(mode: &Mode) -> Option<u32> {
    mode_refresh(mode.clock(), mode.hsync().2, mode.vsync().2, mode.flags(), mode.vscan())
}

/// Errors from "tell the driver what changed" that only mean the driver
/// needs no such hint.
fn flush_not_needed(err: &io::Error) -> bool {
    matches!(err.raw_os_error(), Some(libc::ENOSYS) | Some(libc::EINVAL) | Some(libc::ENOTTY) | Some(libc::EOPNOTSUPP))
}

impl DrmOutput {
    /// Open the first DRM device that has a connected display.
    pub fn open_any() -> io::Result<DrmOutput> {
        let cards = card_paths(Path::new(DRI_DIR))?;
        let mut last = io::Error::new(io::ErrorKind::NotFound, "no DRM device");
        for path in cards {
            match DrmOutput::open(&path) {
                Ok(out) => return Ok(out),
                Err(e) => last = e,
            }
        }
        Err(last)
    }

    /// Open one DRM device and show a (still empty) buffer on every
    /// connected display.
    pub fn open(path: &Path) -> io::Result<DrmOutput> {
        DrmOutput::from_file(OpenOptions::new().read(true).write(true).open(path)?, path)
    }

    /// Use a DRM device that is already open (`path` is for messages only)
    /// and show a (still empty) buffer on every connected display.
    pub fn from_file(file: File, path: &Path) -> io::Result<DrmOutput> {
        let card = Card(file);
        if card.get_driver_capability(DriverCapability::DumbBuffer)? == 0 {
            return Err(io::Error::new(io::ErrorKind::Unsupported, "the device has no dumb buffers"));
        }
        // Opening the device normally makes us the master already; asking
        // again is harmless and covers a device another program just left.
        let _ = card.acquire_master_lock();
        let mut out = DrmOutput { heads: Vec::new(), card, path: path.to_path_buf(), restore_on_drop: true };
        out.setup_heads()?;
        Ok(out)
    }

    fn setup_heads(&mut self) -> io::Result<()> {
        let card = &self.card;
        let resources = card.resource_handles()?;
        let mut taken: Vec<crtc::Handle> = Vec::new();
        let mut heads = Vec::new();
        let mut last_error = None;

        // Use the kernel's cached connector state first; probe only when
        // that finds nothing, because probing can take a noticeable time.
        for force_probe in [false, true] {
            for &handle in resources.connectors() {
                let Ok(info) = card.get_connector(handle, force_probe) else { continue };
                if info.state() == connector::State::Disconnected || info.modes().is_empty() {
                    continue;
                }
                // The CRTC already feeding this connector, else any CRTC it can use.
                let current = info
                    .current_encoder()
                    .and_then(|e| card.get_encoder(e).ok())
                    .and_then(|e| e.crtc())
                    .filter(|c| !taken.contains(c));
                let crtc_handle = current.or_else(|| {
                    info.encoders()
                        .iter()
                        .filter_map(|&e| card.get_encoder(e).ok())
                        .flat_map(|e| resources.filter_crtcs(e.possible_crtcs()))
                        .find(|c| !taken.contains(c))
                });
                let Some(crtc_handle) = crtc_handle else { continue };
                let previous = card.get_crtc(crtc_handle).ok();
                let current_mode = previous.as_ref().and_then(|p| p.mode());
                let Some((mode, fallback)) = choose_mode(info.modes(), current_mode) else { continue };
                match Self::create_head(card, crtc_handle, handle, mode, fallback, previous) {
                    Ok(head) => {
                        taken.push(crtc_handle);
                        heads.push(head);
                    }
                    Err(e) => last_error = Some(e),
                }
            }
            if !heads.is_empty() {
                break;
            }
        }
        if heads.is_empty() {
            return Err(last_error.unwrap_or_else(|| io::Error::new(io::ErrorKind::NotFound, "no connected display")));
        }
        self.heads = heads;
        Ok(())
    }

    fn create_head(
        card: &Card,
        crtc: crtc::Handle,
        connector: connector::Handle,
        mode: Mode,
        fallback: Option<Mode>,
        previous: Option<crtc::Info>,
    ) -> io::Result<Head> {
        let (width, height) = mode.size();
        let (width, height) = (width as u32, height as u32);
        if width == 0 || height == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "mode without a size"));
        }
        let buffer = card.create_dumb_buffer((width, height), DrmFourcc::Xrgb8888, 32)?;
        let framebuffer = match card.add_framebuffer(&buffer, 24, 32) {
            Ok(fb) => fb,
            Err(e) => {
                let _ = card.destroy_dumb_buffer(buffer);
                return Err(e);
            }
        };
        // The mapping borrows the buffer description for as long as it lives;
        // giving that description a 'static home (a few bytes, once per
        // display) lets the mapping be stored next to the device.
        let description: &'static mut DumbBuffer = Box::leak(Box::new(buffer));
        let mapping = match card.map_dumb_buffer(description) {
            Ok(m) => m,
            Err(e) => {
                let _ = card.destroy_framebuffer(framebuffer);
                let _ = card.destroy_dumb_buffer(buffer);
                return Err(e);
            }
        };
        let stride = buffer.pitch() as usize;
        if stride < width as usize * 4 || mapping.len() < stride * (height as usize - 1) + width as usize * 4 {
            let _ = card.destroy_framebuffer(framebuffer);
            return Err(io::Error::new(io::ErrorKind::InvalidData, "dumb buffer smaller than the mode"));
        }
        Ok(Head {
            crtc,
            connector,
            mode,
            fallback,
            framebuffer,
            buffer,
            mapping,
            stride,
            size: (width, height),
            previous,
            shown: false,
        })
    }

    /// Put back what each display showed before the boot screen.
    fn restore_previous(&mut self) {
        for head in self.heads.iter_mut().filter(|h| h.shown) {
            head.shown = false;
            if let Some(previous) = &head.previous {
                if previous.framebuffer().is_some() {
                    let _ = self.card.set_crtc(
                        head.crtc,
                        previous.framebuffer(),
                        previous.position(),
                        &[head.connector],
                        previous.mode(),
                    );
                }
            }
        }
    }
}

impl Output for DrmOutput {
    fn name(&self) -> &'static str {
        "drm"
    }

    fn sizes(&self) -> Vec<(u32, u32)> {
        self.heads.iter().map(|h| h.size).collect()
    }

    /// The rate of the mode each head shows (the one the CRTC already had,
    /// as a rule; else its native size at its highest rate), the fastest of
    /// them.
    fn refresh_millihertz(&self) -> Option<u32> {
        self.heads.iter().filter_map(|head| refresh_of(&head.mode)).max()
    }

    fn present(&mut self, index: usize, canvas: &Canvas, damage: &[Rect]) -> io::Result<()> {
        let DrmOutput { heads, card, .. } = self;
        let Some(head) = heads.get_mut(index) else {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "no such head"));
        };
        let screen = Rect::new(0, 0, head.size.0 as i32, head.size.1 as i32);
        let mut first_shown = false;
        if !head.shown {
            // The buffer holds a complete frame before it goes on screen, so
            // no half-drawn picture is ever visible...
            copy_xrgb(canvas, &screen, &mut head.mapping, head.stride);
            let set =
                |mode: Mode| card.set_crtc(head.crtc, Some(head.framebuffer), (0, 0), &[head.connector], Some(mode));
            if let Err(refused) = set(head.mode) {
                // The faster mode of the native size was refused: the mode
                // the display prefers, of the same size, from now on.
                let Some(mode) = head.fallback else { return Err(refused) };
                if set(mode).is_err() {
                    return Err(refused);
                }
                head.mode = mode;
                head.fallback = None;
            }
            head.shown = true;
            // ...and is filled once more below, now that it is on screen.
            first_shown = true;
        }
        let rects = frame_rects(screen, damage, first_shown);
        let mut clips = Vec::with_capacity(rects.len());
        for rect in &rects {
            copy_xrgb(canvas, rect, &mut head.mapping, head.stride);
            clips.push(ClipRect::new(rect.x as u16, rect.y as u16, rect.right() as u16, rect.bottom() as u16));
        }
        if clips.is_empty() {
            return Ok(());
        }
        match card.dirty_framebuffer(head.framebuffer, &clips) {
            Ok(()) => Ok(()),
            Err(e) if flush_not_needed(&e) => Ok(()),
            Err(e) => Err(e),
        }
    }

    fn alive(&mut self) -> bool {
        // Any ioctl on a removed device fails with ENODEV.
        self.card.get_driver_capability(DriverCapability::DumbBuffer).is_ok()
    }

    fn hide(&mut self) {
        self.restore_previous();
        // Also for a device that was opened while the screen was hidden and
        // has shown nothing yet: holding the master role would keep every
        // other program from driving the display.
        let _ = self.card.release_master_lock();
    }

    fn show(&mut self) -> io::Result<()> {
        // The next frame is a full repaint, which puts each buffer back on
        // its display (see `present`).
        self.card.acquire_master_lock()
    }

    fn reclaim(&mut self) -> bool {
        let DrmOutput { heads, card, .. } = self;
        let mut lost = false;
        for head in heads.iter_mut().filter(|head| head.shown) {
            let ours = card.get_crtc(head.crtc).is_ok_and(|info| info.framebuffer() == Some(head.framebuffer));
            if !ours {
                // The next frame sets the CRTC to this buffer again.
                head.shown = false;
                lost = true;
            }
        }
        lost
    }

    fn retain(&mut self) -> bool {
        if !self.heads.iter().any(|h| h.shown) {
            return false;
        }
        // Without the master role this process no longer drives the display,
        // but its frame buffer stays on screen until the next master (the
        // greeter's compositor) shows its own.
        self.card.release_master_lock().is_ok()
    }

    fn taken_over(&mut self) -> bool {
        self.heads.iter().all(|head| match self.card.get_crtc(head.crtc) {
            Ok(info) => info.framebuffer() != Some(head.framebuffer),
            Err(_) => true,
        })
    }

    fn abandon(&mut self) {
        self.restore_on_drop = false;
    }
}

impl Drop for DrmOutput {
    fn drop(&mut self) {
        if self.restore_on_drop {
            self.restore_previous();
        }
        for head in self.heads.drain(..) {
            let Head { framebuffer, buffer, mapping, .. } = head;
            drop(mapping);
            let _ = self.card.destroy_framebuffer(framebuffer);
            let _ = self.card.destroy_dumb_buffer(buffer);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn card_nodes_are_listed_in_numeric_order() {
        let dir = std::env::temp_dir().join(format!("boswas-bootsplash-dri-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        for name in ["card10", "card2", "card0", "renderD128", "controlD64", "cardX", "by-path"] {
            std::fs::write(dir.join(name), b"").unwrap();
        }
        let names: Vec<String> =
            card_paths(&dir).unwrap().iter().map(|p| p.file_name().unwrap().to_string_lossy().into_owned()).collect();
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(names, ["card0", "card2", "card10"]);
        assert!(card_paths(Path::new("/nonexistent/dri")).unwrap().is_empty());
        // Anything else that goes wrong is reported, not taken for "no cards".
        assert!(card_paths(Path::new("/dev/null")).is_err());
        assert_eq!(card_number(std::ffi::OsStr::new("card7")), Some(7));
        for other in ["card", "card-1", "card+1", "card0-HDMI-A-1", "renderD128"] {
            assert_eq!(card_number(std::ffi::OsStr::new(other)), None, "{other}");
        }
    }

    #[test]
    fn a_buffer_that_was_just_put_on_its_display_gets_the_whole_frame() {
        let screen = Rect::new(0, 0, 1024, 768);
        let ring = Rect::new(491, 577, 42, 42);
        // An ordinary frame: what changed, cut to the screen, nothing empty.
        assert_eq!(frame_rects(screen, &[ring], false), [ring]);
        assert_eq!(
            frame_rects(screen, &[Rect::new(1000, 700, 100, 100), Rect::new(2000, 0, 5, 5)], false),
            [Rect::new(1000, 700, 24, 68)]
        );
        assert!(frame_rects(screen, &[], false).is_empty());
        // The first frame after the mode was set: everything, whatever the
        // scene reported as changed (the mode-set may have emptied the buffer).
        assert_eq!(frame_rects(screen, &[ring], true), [screen]);
        assert_eq!(frame_rects(screen, &[], true), [screen]);
        assert_eq!(frame_rects(screen, &[screen], true), [screen]);
    }

    #[test]
    fn a_display_that_shows_nothing_yet_gets_its_native_size_at_its_highest_rate() {
        let mode = |w: u16, h: u16, hz: u32, preferred: bool| ModeFacts {
            size: (w, h),
            millihertz: Some(hz * 1000),
            preferred,
            interlaced: false,
        };
        // A 165 Hz monitor: its preferred mode is its 60 Hz one. Its native
        // size at the highest rate, not a smaller size at a higher one.
        let monitor = [
            mode(2560, 1440, 60, true),
            mode(2560, 1440, 144, false),
            mode(2560, 1440, 165, false),
            mode(2560, 1440, 120, false),
            mode(1920, 1080, 240, false),
            mode(1920, 1080, 60, false),
        ];
        assert_eq!(native_fastest(&monitor), Some(2));
        assert_eq!(preferred_mode(&monitor), Some(0), "and its preferred mode is what to fall back on");
        // A laptop panel of 120 Hz that prefers its 120 Hz mode, and an
        // office monitor that has 60 Hz only: the preferred mode itself.
        assert_eq!(native_fastest(&[mode(2880, 1800, 120, true), mode(2880, 1800, 60, false)]), Some(0));
        assert_eq!(native_fastest(&[mode(1920, 1080, 60, true), mode(1280, 720, 60, false)]), Some(0));
        // Between equal rates the preferred mode, then the first.
        assert_eq!(native_fastest(&[mode(1920, 1080, 60, false), mode(1920, 1080, 60, true)]), Some(1));
        assert_eq!(native_fastest(&[mode(1920, 1080, 75, false), mode(1920, 1080, 75, false)]), Some(0));
        // No preferred mode: the first one's size is the native size.
        assert_eq!(native_fastest(&[mode(1024, 768, 60, false), mode(1024, 768, 75, false)]), Some(1));
        // Interlaced modes and timings that make no sense are never chosen
        // for their speed; with nothing usable, the preferred mode as it is.
        let odd = [
            mode(1920, 1080, 60, true),
            ModeFacts { interlaced: true, ..mode(1920, 1080, 120, false) },
            ModeFacts { millihertz: None, ..mode(1920, 1080, 0, false) },
            ModeFacts { millihertz: Some(5_000_000), ..mode(1920, 1080, 0, false) },
        ];
        assert_eq!(native_fastest(&odd), Some(0));
        assert_eq!(native_fastest(&[ModeFacts { millihertz: None, ..mode(800, 600, 0, false) }]), Some(0));
        assert_eq!((native_fastest(&[]), preferred_mode(&[])), (None, None));
    }

    #[test]
    fn the_refresh_rate_comes_from_the_timings_of_the_mode() {
        let none = ModeFlags::empty();
        // CEA 1080p60: 148.5 MHz over 2200 by 1125.
        assert_eq!(mode_refresh(148_500, 2200, 1125, none, 0), Some(60_000));
        // 1080i60: the same frame in two fields.
        assert_eq!(mode_refresh(74_250, 2200, 1125, ModeFlags::INTERLACE, 0), Some(60_000));
        // 1440p at 144 Hz (reduced blanking), and 59.94 Hz.
        assert_eq!(mode_refresh(586_587, 2640, 1543, none, 0), Some(144_000));
        assert_eq!(mode_refresh(148_352, 2200, 1125, none, 0), Some(59_940));
        // A 240 Hz panel.
        assert_eq!(mode_refresh(570_000, 2080, 1142, none, 0).map(|r| (r + 500) / 1000), Some(240));
        // Double scan and vertical scan multiples slow the refresh down.
        assert_eq!(mode_refresh(25_175, 800, 525, ModeFlags::DBLSCAN, 0), Some(29_970));
        assert_eq!(mode_refresh(25_175, 800, 525, none, 2), Some(29_970));
        // Timings without a clock or totals are no refresh rate at all.
        assert_eq!(mode_refresh(0, 2200, 1125, none, 0), None);
        assert_eq!(mode_refresh(148_500, 0, 1125, none, 0), None);
        assert_eq!(mode_refresh(148_500, 2200, 0, none, 0), None);
    }

    #[test]
    fn not_a_drm_device() {
        // /dev/null accepts the open but not the ioctls.
        assert!(DrmOutput::open(Path::new("/dev/null")).is_err());
        assert!(DrmOutput::open(Path::new("/nonexistent/card0")).is_err());
        assert!(DrmOutput::from_file(File::open("/dev/null").unwrap(), Path::new("null")).is_err());
    }

    #[test]
    fn flush_errors_that_mean_no_flush_needed() {
        assert!(flush_not_needed(&io::Error::from_raw_os_error(libc::ENOSYS)));
        assert!(flush_not_needed(&io::Error::from_raw_os_error(libc::EINVAL)));
        assert!(!flush_not_needed(&io::Error::from_raw_os_error(libc::ENODEV)));
        assert!(!flush_not_needed(&io::Error::from_raw_os_error(libc::EIO)));
    }
}
