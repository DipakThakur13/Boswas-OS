# Certifying a laptop model

This is the test plan for adding a computer model to the supported models in
[hardware-compatibility.md](hardware-compatibility.md). It is run by hand on
real hardware: a virtual machine proves none of it (see
[What a virtual machine cannot prove](#what-a-virtual-machine-cannot-prove)).
One run takes about two working days, most of it the suspend and battery
tests.

The result is one of:

| Result | Meaning |
|--------|---------|
| **Certified** | Every required step passed |
| **Certified with limits** | The required steps passed; named optional features do not work (for example the fingerprint reader or a MIPI camera). The limits go into the Notes column |
| **Not certified** | A required step failed. The record is still submitted, so the failure is known |

Required steps are marked **(required)**.

## What you need

- The computer in the configuration that will be deployed (same CPU, GPU,
  Wi-Fi card, panel and disk), with its firmware updated to the vendor's
  latest release before testing.
- The release ISO and its checksum and signature files. Verify them as
  [installation.md](installation.md) and
  [release-signing.md](../security/release-signing.md) describe, and write
  the ISO to a USB stick of at least 8 GB.
- A second USB stick (FAT or exFAT) to carry the reports off the computer.
- Networks: wired Ethernet with DHCP, a WPA2/WPA3-Personal Wi-Fi network, and
  a WPA2-Enterprise (802.1X) Wi-Fi network with PEAP-MSCHAPv2 and EAP-TLS
  and its CA certificate and domain.
- An external monitor for each video port type (HDMI, USB-C/DisplayPort),
  ideally one with a refresh rate above 60 Hz, and the USB-C or Thunderbolt
  dock that will be deployed with the model.
- A wired headset (3.5 mm jack or USB), a Bluetooth headset, a Bluetooth
  mouse or keyboard that pairs with a PIN or passkey, a USB stick with a
  few files.
- The vendor's battery life figure for the model, and a watt meter if one is
  at hand.

Write down the model's full name, the machine type or SKU, the firmware
version, and the build ID of the ISO (`boswas info` shows it).

## 1. Firmware settings (required)

In the firmware setup:

1. Boot mode **UEFI only** (CSM or legacy boot off).
2. **Secure Boot on**, with the Microsoft keys. On some models the
   Microsoft "third-party UEFI CA" must be allowed separately (for example
   "Allow Microsoft 3rd Party UEFI CA" on Lenovo): the ISO starts through
   Debian's shim, which that CA signs.
3. **TPM 2.0** on (firmware TPM: Intel PTT or AMD fTPM).
4. Storage controller in **AHCI/NVMe** mode, not Intel RST or VMD RAID:
   Linux does not see the disks behind VMD on many models.
5. Leave "Fast boot" at the vendor's default; note it.

Photograph or write down every setting you changed.

## 2. Live USB (required)

1. Start from the USB stick (the one-time boot menu key: F12, F9, F11 or
   Esc depending on the vendor). **Pass:** the Boswas boot menu appears with
   Secure Boot still on.
2. Choose the live session. **Pass:** the boot screen, then the Boswas
   desktop without a login. Time it from the menu to the desktop.
3. Open Start and a Boswas application (Files, Settings). **Pass:** both open
   and respond.
4. In a terminal run:

   ```sh
   sudo boswas hwreport --checklist -o /media/boswas/<second stick>
   ```

   `--checklist` asks, in the terminal, the twelve checks software cannot
   make (keyboard backlight; brightness, volume, microphone-mute,
   airplane-mode and the other function keys; touchpad; lid; speakers and
   headphones; microphone; camera; external displays). Answer `y`, `n`
   (with a one-line note) or `s` as you try each; it refuses to run
   without a terminal. The command writes three new files, mode 0600:
   `boswas-hwreport-<model>-<time>.json`, `.md` and `.html` (it never
   overwrites a file and refuses a directory that is a symbolic link).
   They contain no host name, user or network names, IP or MAC addresses,
   serial numbers or UUIDs; do not add `--include-serials` for a
   submission.

   Run as root, the report reads the kernel messages (missing firmware)
   and the posture checks that need root. `sudo` leaves out the session's
   environment, so that report lacks the compositor's view of the displays
   (the mode, refresh rate and scale in use); run `boswas hwreport >
   displays.md` once more without `sudo` to see them.
5. Read the report's **Findings**. A **blocker** must be resolved before the
   model can be certified (for example missing Wi-Fi firmware, a GPU without
   a driver, legacy BIOS mode). A **warning** goes into the record. The
   command's exit status is 0 whatever it found: the findings decide.

**Pass:** the report shows UEFI, Secure Boot on, TPM 2.0, a GPU driver, the
desktop drawing with OpenGL ES (`Desktop draws with`), a Wi-Fi adapter with
its driver and no missing firmware.

## 3. Encrypted installation (required)

1. Unplug the Ethernet cable (the installation must work offline).
2. From the boot menu choose **Install Boswas OS** and choose the internal
   NVMe disk; the installer partitions it with LVM inside LUKS2.
3. **Pass:** the installer shows the 48-digit recovery key once, with its
   key ID ("Write down your recovery key"), and asks whether it was
   written down: "No" shows it again, "Yes" goes on. Write it down; it is
   needed in step 5.
4. **Pass:** the installation completes and the computer restarts. Time it
   (68 minutes in the reference VM without acceleration with the round-8
   image, most of it copying and two regenerations of a 142 MB initramfs;
   builds since 3b308d6 make a smaller initramfs with only the computer's
   own graphics drivers, ADR-0073, not yet timed).

## 4. First starts and status (required)

1. First start: the Boswas boot screen asks once for the passphrase chosen
   in the installer. **Pass:** it accepts the built-in keyboard's input, the
   login screen follows, and signing in gives the desktop.
2. Restart. **Pass:** no passphrase prompt: the TPM unlocks the disk.
3. In a terminal run `sudo boswas status` (some checks need root).
   **Pass:** PASS for Secure Boot, TPM, disk encryption, firewall,
   AppArmor and audit logging (the reference VM reported COMPLIANT with 18
   passes).
4. Time a cold start from power on to the login screen, and from signing in
   to the desktop.

## 5. Recovery key (required)

1. Turn Secure Boot off in the firmware and start. **Pass:** the boot screen
   asks for the recovery key ("Enter the recovery key") and shows its
   "Recovery key ID" (the eight characters written in step 3) and why.
2. Type a wrong key, then the real one. **Pass:** the wrong key is
   refused with a message; the real one unlocks the disk; after signing
   in, the desktop shows the notice that the recovery key was used. (On
   the round-8 image, `BOS-3.0~alpha1-20261206T190105Z`, the notice did
   not appear: Debian's Qt refused the notification call. It is fixed in
   the tree since 3b308d6 (ADR-0073), not yet confirmed on an image. On a
   build from before that commit record it as a known failure, not a
   hardware one; on a later build a missing notice is a failure to
   report.)
3. Turn Secure Boot on again and start. If the TPM still refuses, use
   Settings > Privacy & security > Device encryption > **Seal again** (or
   `pkexec /usr/libexec/boswas/sysops tpm-reseal`) and restart. **Pass:**
   no prompt.

## 6. Graphics and displays (required)

1. **Pass:** the compositor's log says "drawing with OpenGL ES"
   (`journalctl -b -t boswas-session | grep 'drawing with'`) and window
   corners are round.
2. **Pass:** Settings > System > Display recommends a scale that suits the
   built-in panel, and the panel runs at its highest refresh rate.
3. Connect an external monitor to each video port, then through the dock.
   **Pass:** each shows the desktop at its native resolution and refresh
   rate; arranging, mirroring and disconnecting work; windows move back to
   the built-in panel when it is unplugged.
4. Brightness keys and night light. **Pass:** both change the panel.
5. Smoothness: start a session with
   `BOSWAS_LOG=info,boswas_compositor::stats=debug` and move a window and
   open Start. **Pass:** about one frame per refresh, a few milliseconds each.

## 7. Network (required)

1. Wired Ethernet (built in, and through the dock). **Pass:** connects; the
   cable can be unplugged and plugged in again.
2. Wi-Fi WPA2/WPA3-Personal from quick settings. **Pass:** connects;
   reconnects after a restart and after sleep.
3. Wi-Fi 802.1X: PEAP-MSCHAPv2 with the CA certificate and domain, then
   EAP-TLS with a client certificate. **Pass:** both connect; a wrong domain
   is refused.
4. The airplane mode key. **Pass:** Wi-Fi and Bluetooth go off and on.

## 8. Bluetooth, sound and camera (required)

1. Pair the Bluetooth headset and the PIN/passkey keyboard or mouse.
   **Pass:** both pair and work; the headset plays sound and its microphone
   records.
2. Speakers, the headphone jack (sound moves when plugged in), the built-in
   microphone, HDMI or DisplayPort audio. **Pass:** each plays or records.
3. Camera app. **Pass:** a picture, and the privacy light comes on.

## 9. Input (required)

Keyboard, all function keys, keyboard backlight, touchpad (tap, two-finger
scroll, gestures), touch screen and pen where present. **Pass:** as in the
`--checklist` answers; record each failure.

## 10. Suspend and resume, 20 times (required)

1. Close and open the lid five times, waiting at least a minute asleep each
   time. **Pass:** each time the computer sleeps (power light) and wakes to
   the lock screen; Wi-Fi reconnects; sound and the external monitor come
   back.
2. Fifteen more cycles, unattended:

   ```sh
   for i in $(seq 15); do sudo rtcwake -m mem -s 60; sleep 30; done
   journalctl -b -k | grep -c 'PM: suspend exit'
   ```

   **Pass:** the count is at least 15 (plus the lid cycles), and nothing
   crashed (`journalctl -b -p err`).
3. Sleep drain: charge to 100 %, sleep for 8 hours on battery. **Pass:** at
   most 10 % lost. `boswas hwreport` shows whether the model offers deep
   sleep or only s2idle; s2idle-only models drain more.

## 11. Battery life (required)

With Wi-Fi on, the display at 200 nits (about 50 % brightness) and the
default power profile, loop a web page reload every minute (or a local
1080p video) from 100 % until the computer sleeps on low battery. **Pass:**
within 20 % of the vendor's figure for the same kind of load. Record the
time, the battery's health from the report, and the power drawn if you have
a meter.

## 12. Dock, storage and firmware updates

1. The dock (required if the model is deployed with one): charging, its
   Ethernet, displays and USB ports; unplug and plug it while running and
   while asleep.
2. USB stick: opens in Files and ejects.
3. `fwupdmgr get-devices` lists the system firmware where the vendor
   publishes to LVFS (optional; note it).
4. Ten restarts and ten shut-downs: **Pass:** each completes.

## Recording the result

Fill in one record per model and run:

| Field | Value |
|-------|-------|
| Model, machine type / SKU | |
| CPU, GPU, Wi-Fi card, panel, disk | from the report |
| Firmware version and settings changed | |
| Boswas OS build ID | `boswas info` |
| Report files | the `.json` and `.md` of step 2 (no serial numbers) |
| Steps 1 to 12 | passed / failed (what happened) / not tested (why) |
| Times | menu to live desktop; install; power on to login; login to desktop; resume |
| Battery | hours under the step 11 load; vendor figure; health % |
| Limits | what does not work (for the Notes column) |
| Result | Certified / Certified with limits / Not certified |
| Tester and date | |

## Submitting a model

1. Add a row to **Supported models** in
   [hardware-compatibility.md](hardware-compatibility.md): Vendor, Model (with
   the machine type), CPU / GPU, Status (the result above), Tested build (the
   build ID), Notes (the limits, and firmware settings that must be set).
2. Add the record and the hwreport's `.json` and `.md` under
   `docs/reports/hardware/<vendor>-<model>/` in the same change. Check that
   they contain no serial numbers, MAC addresses or user names.
3. Update the **Validation matrix** in hardware-compatibility.md where the run
   tested something for the first time on physical hardware.
4. The platform team reviews the change. A certification holds for the
   tested Boswas OS release series and firmware; repeat steps 2 to 6 and 10
   after a major Boswas OS release, a new firmware with a changed Secure Boot
   or TPM behaviour, or a hardware revision of the model.

## What a virtual machine cannot prove

The reference VM (QEMU with OVMF Secure Boot and a software TPM) tests the
image, the installer, encryption and TPM unlock logic, the boot screen and
the desktop drawn in software; ADR-0072 records what it showed for the
round-8 image, and the boot test's `tpm` scenario is written to automate
that part (it has not run end to end yet). It cannot show:

- real GPU drivers, OpenGL ES rendering, panel scaling, refresh rates above
  60 Hz, external monitors, docks and hot-plugging;
- Wi-Fi, Bluetooth, sound, camera and fingerprint hardware, their drivers and
  firmware;
- firmware Secure Boot and TPM behaviour of a real vendor (key databases,
  firmware updates that change PCR 7, TPM ownership quirks);
- suspend, resume, the lid, battery life and thermal behaviour;
- the keyboard's function keys and backlight, touchpads and touch screens.
