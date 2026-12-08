# Hardware Compatibility List (HCL)

Boswas OS supports **company-approved hardware**. This document defines the
requirements and how a model becomes "supported". Unknown hardware is not
blocked. It is simply unsupported until it has been tested.

## Requirements

| Requirement | Managed device (production) | v1 alpha |
|-------------|-----------------------------|----------|
| CPU architecture | x86_64 / amd64 | Required (only build target) |
| Firmware | UEFI, Secure Boot capable | UEFI recommended; BIOS boots but reports WARN |
| Secure Boot | Enabled, Microsoft UEFI CA trusted (for shim) | Reported; required (posture FAIL when off) only where the organisation's signed policy says so (ADR-0070) |
| TPM | TPM 2.0 enabled | Not required. With a TPM 2.0 it unlocks the encrypted disk at start-up (clevis, PCR 7); without one the passphrase is asked for at every start (ADR-0070). Tested with a software TPM 2.0 in QEMU (ADR-0072), not on a real TPM |
| Memory | 16 GB recommended, 8 GB minimum | 4 GB boots the live system |
| Storage | SSD/NVMe, 128 GB+ | 32 GB minimum for installation |
| Graphics | Intel or AMD integrated/discrete (open drivers): a kernel mode-setting (KMS) driver with GBM and EGL / OpenGL ES 2 through Mesa, which the Boswas compositor needs | NVIDIA with the open `nouveau` driver (untested with the compositor); NVIDIA's own driver is not on the image, and Boswas sets its kernel mode setting on where it is installed (ADR-0071; untested). Without a GPU driver the desktop is drawn in software with pixman, as in a VM (ADR-0045) |
| Wi-Fi / Bluetooth | Intel, Realtek, Qualcomm Atheros, MediaTek, Broadcom (brcmfmac) | Firmware included |
| Audio | Intel SOF / HDA, AMD | Firmware included |

## Firmware

Two places, both from Debian's `non-free-firmware` area (redistributable,
the same as on Debian's official media):

**1. The installer medium (`/firmware`)** carries **every** Debian firmware
package with the index the installer reads (`Contents-firmware`, DEP-11
modalias patterns). The installer is a separate system with its own kernel.
It loads missing firmware from there before any network exists, and installs
the packages it used on the target. This fixes the reported prompt for
`rtl_nic/rtl8125b-2.fw` (Realtek RTL8125B 2.5 GbE, package
`firmware-realtek`).

**2. The live and installed system** has these packages installed:

- **CPU:** `intel-microcode`, `amd64-microcode`
- **Graphics:** `firmware-intel-graphics`, `firmware-amd-graphics`
- **Wi-Fi / Bluetooth:** `firmware-iwlwifi`, `firmware-realtek`,
  `firmware-atheros`, `firmware-mediatek`, `firmware-brcm80211`,
  `bluez-firmware`, `firmware-libertas`, `firmware-zd1211`
- **Wired Ethernet:** `firmware-realtek` (RTL8125/8126/8168/8153),
  `firmware-misc-nonfree` (tg3), `firmware-bnx2`, `firmware-bnx2x`,
  `firmware-intel-misc` (e100, ice)
- **Audio:** `firmware-sof-signed`, `firmware-intel-sound`,
  `firmware-cirrus` (CS35L41 laptop speaker amplifiers)
- **Other:** `firmware-intel-misc`, `firmware-misc-nonfree`, and
  `firmware-linux-free`

**Build gate:** `config/boswas/firmware-required.list` names the firmware
files that must be in **both** places: common Ethernet, Wi-Fi, Bluetooth, GPU
and audio. The build fails if one is missing. `tests/installer/` runs the
installer's own firmware-loading code against the built medium. One
inherited limitation: the installer cannot load Intel SOF audio firmware
(`firmware-sof-signed`'s preinst needs a dpkg tool the installer lacks).
Audio is not needed to install, and the installed system has it.

**After installation:** Control Center → Hardware & Drivers → *Check
firmware* lists firmware the running kernel could not load and the Debian
package that provides it (`/usr/share/boswas/firmware/index.tsv`). It
installs that package through the signed Debian repository with
administrator authentication. Firmware updates arrive as normal package
updates.

In Debian 13 `firmware-misc-nonfree` pulls in `firmware-nvidia-graphics`
(GPU System Processor firmware). That firmware is present, but **proprietary
NVIDIA drivers are not part of Boswas OS v1**. Prefer Intel/AMD graphics for
managed devices. Where an administrator installs Debian's `nvidia-driver`
(non-free) and `libnvidia-egl-gbm1` (contrib), `boswas-desktop`'s
`/usr/lib/modprobe.d/boswas-nvidia-drm.conf` turns the driver's kernel mode
setting on (`modeset=1 fbdev=1`), which the compositor needs; it uses the
GBM path only. Without explicit sync, Xwayland and OpenGL programs may
flicker there. Nothing of this has been tested (ADR-0071).

## Graphics and the native desktop

Since the native desktop (ADR-0026) the display is driven by Boswas
software, so graphics support is no longer inherited from KWin and
Plymouth:

- **Desktop (`boswas-compositor`):** opens the display through DRM/KMS and
  renders with OpenGL ES 2 through GBM and EGL (Mesa). The primary GPU
  (`[graphics] primary`, else the one the firmware booted with) draws
  every frame; displays connected to a second GPU (the discrete GPU's
  outputs on a hybrid laptop, a USB dock's display adapter) show copies
  of those frames, read back and scanned out through memory (ADR-0071):
  this costs a read-back and a copy per frame of such a display, gives it
  no variable refresh rate, and does not offload applications to the
  second GPU. These paths are compile-checked only. Each display has its
  own mode, scale, position and rotation
  (Control Center > System > Display). A display without a scale of its
  own starts at the scale recommended for it (ADR-0055), worked out from
  the size its EDID reports and the resolution it shows: built-in panels
  (`eDP`, `LVDS`, `DSI`) against 110 pixels per inch, external monitors
  against a density that falls with their size (about 118 pixels per inch
  for 24 inches, 93 for 32); 13.3- and 14-inch 1920x1080 panels get 150 %,
  15.6-inch ones 125 %, 1366x768 panels 100 %, 24-inch 1920x1080 and
  27-inch 2560x1440 monitors 100 %, 27- and 32-inch 3840x2160 monitors
  150 %, never so much that less than 1024x720 logical pixels remain.
  Where the EDID gives no size or an implausible one (a zero, a shape
  more than 15 % off the picture's, more than 1.6 m wide, under 10 inches
  for an external monitor, which catches an aspect ratio stored as the
  size, or under 4 inches for a built-in panel), the display stays at
  100 %. The compositor logs the DRM driver of each graphics device. A
  monitor runs at the fastest refresh rate it offers at its native size
  (120, 144, 165 Hz...) unless another mode is chosen; variable refresh
  rate (adaptive sync) can be turned on per monitor where the monitor and
  driver support it (ADR-0048). No HDR: the compositor only reports what
  a monitor's EDID says about it (`outputs`, `hdr`; ADR-0071). The
  proprietary NVIDIA driver is not on the image (see above). Night light
  needs a driver with gamma tables. X11 applications run through
  Xwayland at the displays' own resolution and are told the scale, so
  they are sharp (ADR-0071); the few that ignore that come out small, and
  Settings > System > Display > Older apps enlarges them all again.
- **Software rendering:** where Mesa has no hardware driver (virtual
  machines without 3D acceleration, the firmware frame buffer) the
  compositor draws with pixman instead of Mesa's software OpenGL
  (llvmpipe), which was too slow to move a window smoothly (ADR-0045).
  Windows then have square corners, and the colour filters of
  Accessibility are not available (the magnifier is; ADR-0049).
  `BOSWAS_RENDERER=gles` or `pixman` in
  the session's environment overrides the choice. Under `nomodeset` there
  is no KMS device at all: the compositor cannot start and the text login
  is shown. In a virtual machine, give it 3D acceleration where the
  hypervisor offers it (virtio-gpu with virgl, VMware/VirtualBox 3D) and
  the compositor uses OpenGL ES on the host's GPU. On the virtual
  graphics devices of virtual machines (`virtio_gpu`, `qxl`, `bochs`,
  `vmwgfx`, `vboxvideo`, `cirrus`, `hyperv_drm`) the recommended scale is
  always 100 %, whatever size the virtual display reports.
- **Boot screen (`boswas-bootsplash`):** needs only a KMS device with dumb
  buffers, or a frame buffer (`/dev/fb0`). It follows the switch from the
  firmware frame buffer to the real driver. Without either, boot messages
  and the passphrase prompt appear on the text console. A 24-bit legacy
  frame buffer is not drawn on (the DRM device is used where there is
  one). It draws on the processor, from vector outlines at the display's
  size, one frame per refresh up to 240 a second (ADR-0050); on the build
  machine the first frame took 20 ms at 1920x1080 and 82 ms at 3840x2160,
  and the 1.6 second intro 0.45 s of processor time at 3840x2160 and 240
  frames a second. A slow processor with a large, fast display has not
  been tried. On a 16-bit (RGB565) frame buffer the background is not
  dithered and may show bands.
- **When the desktop cannot start** on a machine (no usable graphics
  device, a driver that fails), the boot ends at a text login, not at an
  empty screen (ADR-0044).
- **Input:** keyboards, mice, touchpads (with gestures), touch screens and
  drawing tablets through libinput. Only keyboard and pointer input has
  been exercised, and only as injected events in tests.
- **Other devices the desktop now talks to:** Wi-Fi and Bluetooth adapters
  (through NetworkManager and BlueZ), sound devices (PipeWire), the
  battery and the backlight, cameras (the Camera application, through Qt
  Multimedia) and removable drives (Files, through UDisks2). None of
  these paths has run on hardware. Since ADR-0067 the image has CUPS
  (driverless printers over the network and USB, drivers for common
  office and label printers), SANE scanners and smart-card readers
  (pcscd, OpenSC); none has met a real printer, scanner, reader or token.
  802.1X adapters and Bluetooth devices that pair with a PIN or passkey
  are handled since ADR-0066, against stand-ins only.
- **If the graphical login cannot start** (no usable graphics device),
  the login falls back to a text login on the first virtual terminal.

None of this has run on physical hardware. The image has been built from
Debian 13 and booted in QEMU (ADR-0072): the matrix below says what has
run where.

## Certification process for a model

A model is added to the list below only after it has been through the
test plan in **[certification.md](certification.md)** on real hardware,
in the configuration that will be deployed. In short:

1. **Firmware:** UEFI only, Secure Boot **on** with the Microsoft keys,
   TPM 2.0 on, storage in AHCI/NVMe mode.
2. **Live USB and the hardware report:** the ISO boots with Secure Boot
   on to the desktop, and `sudo boswas hwreport --checklist -o DIR`
   records the computer (no serial numbers unless asked for); every
   **blocker** among its findings must be resolved.
3. **Encrypted installation**, offline, with the recovery key shown;
   the first start asks for the passphrase, the second needs none, and
   with Secure Boot turned off the boot screen asks for the recovery key,
   which unlocks the disk (ADR-0070).
4. **Status:** `boswas status` reports PASS for Secure Boot, TPM, disk
   encryption, firewall, AppArmor and audit.
5. **Devices:** graphics drawing with OpenGL ES on the built-in panel and
   on every external display and the dock, Ethernet, Wi-Fi including
   802.1X, Bluetooth with PIN or passkey pairing, sound, camera, input,
   function keys.
6. **Suspend and battery:** 20 suspend cycles, at most 10 % lost in 8
   hours asleep, battery life within 20 % of the vendor's figure.
7. **Dock, storage, firmware updates** (`fwupdmgr get-devices`), ten
   restarts and shut-downs.

The result is Certified, Certified with limits, or Not certified, and
the record and the report files are submitted with the row
(certification.md, "Submitting a model").

## Supported models

| Vendor | Model | CPU / GPU | Status | Tested build | Notes |
|--------|-------|-----------|--------|--------------|-------|
| (QEMU, TCG) | q35 + OVMF (Secure Boot, MS keys), virtio disk and network | virtual | Reference VM | see `build/logs/boot-test/` and `docs/reports/` | Used by `./test.sh`; installation tested with and without internet access (the Plasma image) |
| (QEMU 8.2, TCG) | q35 + OVMF Secure Boot (MS keys) + swtpm TPM 2.0 (CRB), standard VGA, NVMe disk, ISO as a USB stick, 4 GB | virtual | Reference VM of round 8 (ADR-0072) | `BOS-3.0~alpha1-20261206T190105Z` | Live USB, offline encrypted installation, TPM unlock and recovery key passed; on this build Files crashes under TCG and the recovery notice is missing (both fixed since in the tree, ADR-0073, not yet booted); no sound, Wi-Fi or Bluetooth device. **A VM proves no physical hardware compatibility** (no real NIC, Wi-Fi, GPU, TPM or firmware request) |
| Dell | G15 5520 | Intel CPU, NVIDIA graphics (hybrid); 15.6" 1920 × 1080 at 125 % | **Tested (Live USB), not certified** | `BOS-3.0~alpha1-20261207T141203Z` | 2026-12-08, the tester's own laptop (ADR-0074): Secure Boot on; live desktop with the live blur on the graphics chip; Chromium, Control Center, Terminal; `boswas hwreport` 0 blockers, 2 findings; keyboard backlight, function keys, airplane mode, touchpad, lid sleep and wake passed. Not tried: installation, sound, microphone, camera, external monitors (likely on the NVIDIA chip), 20 suspend cycles, battery life. Fixed after it, in the tree: glass lines at 125 % (ADR-0075), Chromium's title bar buttons, the report's owner (ADR-0074) |
| none | none | none | No physical model certified yet | none | Add rows as models pass the checklist |

## Validation matrix

What has been validated where. "VM" means QEMU under software emulation
(TCG) on the build host; "Physical" means a real PC. "Round-8 image"
means `BOS-3.0~alpha1-20261206T190105Z`, booted in QEMU 8.2 with OVMF's
Secure Boot firmware (Microsoft keys), swtpm as TPM 2.0, standard VGA,
an NVMe disk and the ISO as a USB stick (ADR-0072); those boots were
driven by hand, not by `./test.sh`.

| Area | VM | Physical |
|------|----|----------|
| UEFI boot, Secure Boot enforced (shim → signed GRUB → signed kernel) | Tested, also with the round-8 image from a USB stick | Tested on a Dell G15 5520 (Live USB, 2026-12-08) |
| Legacy BIOS boot | Boots (reported WARN; the Plasma image, not re-tested with the native desktop) | Not tested |
| Live USB to desktop, no installer started | Tested with the round-8 image: the boot menu, the boot screen, the native desktop without signing in, Start, Calculator; `systemctl is-system-running` "running". Files crashes on start, a fault of QEMU's emulation without KVM (fixed in the tree since, ADR-0073; not yet booted) | Not tested |
| Encrypted installation, reboot into the installed system | Round-8 image: offline on NVMe with LUKS2, the recovery key shown once, the boot screen's passphrase prompt at the first start, the login screen and the desktop (68 minutes for the installation under TCG). With internet: not re-tested since the Plasma image | Not tested |
| Installer firmware loading (rtl8125b and the required list) | The installer's own code against the medium (no hardware); Intel SOF audio cannot be loaded by the installer. The round-8 installation asked for no firmware | Not tested |
| SATA / NVMe storage | virtio, and QEMU's emulated NVMe controller (round-8 image) | Not tested |
| Wired Ethernet / Wi-Fi / Bluetooth drivers | virtio-net only; no Wi-Fi or Bluetooth device | Not tested |
| Intel / AMD / NVIDIA graphics | QEMU standard VGA only (`bochs-drm`; the round-8 image drew with pixman) | Not tested |
| Native desktop on a display (`boswas-compositor`, DRM/KMS, libinput, libseat) | Round-8 image on Debian 13: one virtual display on `bochs-drm`, software rendering (pixman). Earlier: the built packages on another distribution's base system (ADR-0044) | Not tested |
| TPM unlock and the recovery key (ADR-0070) | Round-8 image with swtpm: sealing to PCR 7 at the first start, no prompt from the second start, the recovery key after Secure Boot was turned off, sealing again, rotation, no key in any log | Not tested (no real TPM, no vendor firmware) |
| Boot screen and LUKS2 passphrase prompt (`boswas-bootsplash`) | Round-8 image: the picture drawn from vectors (ADR-0050), the passphrase prompt, the recovery-key prompt with a wrong and the right key, the hand-over to the login screen; a 142 MB initramfs. Since ADR-0073 an installed system's initramfs takes only its own graphics drivers (66 MB for QEMU's VGA, 73 to 116 MB for Intel, AMD and NVIDIA, measured in a chroot); not yet booted | Not tested |
| Login screen (greetd, Boswas greeter), lock on suspend | Round-8 image: login screen and sign-in, the live session's automatic sign-in, the screen reader at the login screen (no sound device). The text-login fallbacks: booted on another base system only (ADR-0044). Lock on suspend: not tested | Not tested |
| Quick settings and Settings against the real services (NetworkManager, BlueZ, PipeWire, UPower, polkit) | Stand-ins only; on the round-8 image the shell registered with NetworkManager as its secret agent, CUPS ran and cups-pk-helper was activatable | Not tested |
| System applications with devices (camera, removable drives, sound) | Not tested (stand-ins only) | Not tested |
| Hardware report (`boswas hwreport`) | Round-8 image: UEFI, Secure Boot, TPM 2.0 through `tpm_crb`, `bochs-drm` with pixman, NVMe, virtio-net, deep sleep reported correctly | Not tested |
| Suspend, resume, lid, battery life | Not possible in a VM | Not tested |
| Low disk space / low memory | Not tested | Not tested |
