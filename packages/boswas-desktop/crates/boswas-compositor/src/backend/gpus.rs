//! Which graphics device draws, and what the outputs of the others are
//! called (`[graphics]`, udev.rs).
//!
//! One device is the **primary**: it draws every frame, imports the
//! applications' buffers (linux-dmabuf is offered for it) and drives its
//! own monitors. It is the device `[graphics] primary` names, else the one
//! the firmware booted with (`boot_vga`), else the first that works.
//! Every other device with display connectors (the discrete GPU's HDMI
//! port on a hybrid laptop, a USB dock's display adapter, a second card)
//! drives its monitors with frames the primary drew and copied
//! (gpucopy.rs): applications' buffers never have to be read by a second
//! GPU, which is what fails between unrelated drivers.

use std::path::{Path, PathBuf};

/// A graphics device as found on the seat.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Candidate {
    /// `/dev/dri/cardN`.
    pub path: PathBuf,
    /// The device the firmware booted with.
    pub boot: bool,
    /// Its PCI slot (`0000:01:00.0`), when it is a PCI device.
    pub pci: Option<String>,
}

impl Candidate {
    /// `card1` of `/dev/dri/card1`.
    pub fn name(&self) -> String {
        self.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
    }

    /// Whether `[graphics] primary` names this device: by path, by name
    /// (`card1`) or by PCI slot (`0000:01:00.0`, or without the domain).
    pub fn is(&self, wanted: &str) -> bool {
        let wanted = wanted.trim();
        if wanted.is_empty() {
            return false;
        }
        if Path::new(wanted) == self.path || wanted == self.name() {
            return true;
        }
        self.pci.as_deref().is_some_and(|pci| pci == wanted || pci.split_once(':').is_some_and(|(_, rest)| rest == wanted))
    }
}

/// The order in which devices are tried as the primary: the configured
/// one, the boot device, then the others by name.
pub fn primary_order(candidates: &[Candidate], configured: &str) -> Vec<PathBuf> {
    let mut sorted: Vec<&Candidate> = candidates.iter().collect();
    sorted.sort_by_key(|c| (!c.is(configured), !c.boot, c.name()));
    let mut out: Vec<PathBuf> = Vec::new();
    for candidate in sorted {
        if !out.contains(&candidate.path) {
            out.push(candidate.path.clone());
        }
    }
    out
}

/// The PCI slot of a DRM device, from sysfs (`/sys/class/drm/card1/device`
/// links to `.../0000:01:00.0`).
pub fn pci_slot(path: &Path) -> Option<String> {
    let name = path.file_name()?.to_str()?;
    let link = std::fs::read_link(Path::new("/sys/class/drm").join(name).join("device")).ok()?;
    let slot = link.file_name()?.to_str()?.to_owned();
    // dddd:bb:dd.f
    let plausible = slot.len() == 12 && slot.as_bytes()[4] == b':' && slot.as_bytes()[7] == b':' && slot.as_bytes()[10] == b'.';
    plausible.then_some(slot)
}

/// The name of an output on device `device` (`card1`): its connector's
/// name (`HDMI-A-1`), unless an output of another device has that name
/// already; then `card1-HDMI-A-1`. `[outputs.NAME]` settings use it.
pub fn output_name(connector: &str, device: &str, taken: &[String]) -> String {
    if taken.iter().any(|name| name == connector) {
        format!("{device}-{connector}")
    } else {
        connector.to_owned()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gpu(path: &str, boot: bool, pci: Option<&str>) -> Candidate {
        Candidate { path: PathBuf::from(path), boot, pci: pci.map(str::to_owned) }
    }

    #[test]
    fn the_boot_device_is_the_primary_unless_one_is_configured() {
        // A hybrid laptop: the integrated GPU booted, the discrete one is card1.
        let laptop = [gpu("/dev/dri/card1", false, Some("0000:01:00.0")), gpu("/dev/dri/card0", true, Some("0000:00:02.0"))];
        let paths = |order: Vec<PathBuf>| order.into_iter().map(|p| p.display().to_string()).collect::<Vec<_>>();
        assert_eq!(paths(primary_order(&laptop, "")), ["/dev/dri/card0", "/dev/dri/card1"]);
        for configured in ["/dev/dri/card1", "card1", "0000:01:00.0", "01:00.0", " card1 "] {
            assert_eq!(paths(primary_order(&laptop, configured)), ["/dev/dri/card1", "/dev/dri/card0"], "{configured}");
        }
        // A name that matches nothing: the boot device.
        assert_eq!(paths(primary_order(&laptop, "card7")), ["/dev/dri/card0", "/dev/dri/card1"]);
        // No boot device (a USB adapter and a card without the flag): by name.
        let plain = [gpu("/dev/dri/card2", false, None), gpu("/dev/dri/card1", false, None)];
        assert_eq!(paths(primary_order(&plain, "")), ["/dev/dri/card1", "/dev/dri/card2"]);
        // A device listed twice is tried once.
        let twice = [gpu("/dev/dri/card0", true, None), gpu("/dev/dri/card0", true, None)];
        assert_eq!(primary_order(&twice, "").len(), 1);
        assert!(primary_order(&[], "card0").is_empty());
    }

    #[test]
    fn outputs_of_two_devices_never_share_a_name() {
        let taken = vec!["eDP-1".to_owned(), "HDMI-A-1".to_owned()];
        assert_eq!(output_name("DP-2", "card1", &taken), "DP-2");
        assert_eq!(output_name("HDMI-A-1", "card1", &taken), "card1-HDMI-A-1");
        assert_eq!(output_name("eDP-1", "card0", &[]), "eDP-1");
    }
}
