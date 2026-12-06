# Installing Boswas OS v3 alpha

> Alpha software for pilot devices only. Installing **erases the selected disk**.

## 1. Write the ISO to a USB stick

Verify the checksum first:

```sh
cd build/output
sha256sum -c Boswas-OS-v3-alpha-amd64.sha256
```

Write it with any raw image writer. On Linux:

```sh
sudo dd if=Boswas-OS-v3-alpha-amd64.iso of=/dev/sdX bs=4M conv=fsync status=progress
```

On Windows, use a raw writer such as Rufus in "DD image" mode.

## 2. Firmware settings

- Boot in **UEFI** mode. Leave **Secure Boot enabled**: the ISO's shim, GRUB
  and kernel are signed.
- Enable the TPM 2.0 if the firmware has a switch for it: with it the
  disk is unlocked at start-up without a passphrase (ADR-0070).

## 3. Boot menu

| Entry | Purpose |
|-------|---------|
| Boswas OS v3 Alpha - Live session | Try the desktop without installing (starts automatically after 10 s) |
| ... (safe graphics) | Live session with `nomodeset` for problematic GPUs. The desktop is then rendered in software on the firmware's display mode (slower; not yet boot-tested with the native desktop) |
| Install Boswas OS | Graphical Debian Installer (live mode) |
| Advanced install options | Text and expert installers, rescue mode |
| Utilities | UEFI firmware settings, verify the boot medium |

Live session login: user `boswas`, password `live`. The live session signs
that user in automatically; the password unlocks the screen after it locks
(Super+L, or ten minutes without input). Nothing is saved.

If the desktop cannot start on a machine (no usable graphics driver), a
text login appears instead. Try the *safe graphics* entry.

## 4. Installer flow

The installer copies the tested Boswas OS image to disk. Boswas policy is
preseeded. **You** always provide:

1. Language, location, keyboard.
2. Hostname: defaults to `boswas-device`; use the asset tag where required.
3. The **local administrator** account (full name, user name, password). The
   root account is locked. This account administers the device through
   `sudo`. Use a strong password (12+ characters).
4. The **disk**. It is partitioned automatically as an EFI system partition,
   an unencrypted `/boot`, and **LVM inside LUKS2** for root and swap.
5. Confirmation that the disk will be erased, then the **encryption
   passphrase**. On a device with a TPM 2.0 it is needed once more, at the
   first start; without a TPM it is needed at every start.
6. Final confirmation before changes are written.
7. At the end, the **recovery key** (ADR-0070), on two screens of the
   step "Finish the installation":
   - **"Write down your recovery key"**: what the key is for, then the
     key itself, 48 digits in eight groups of six joined by dashes, and
     its "Recovery key ID" (eight characters, such as `5A1C454E`). Write
     it down or photograph it and keep it away from the device; anyone
     who has it can unlock the disk. Choose **Continue**.
   - **"Have you written down the recovery key?"**, with **No** chosen.
     **No** shows the key again; choose **Yes** and **Continue** once it
     is safe.

   It is the way in when the TPM refuses to unlock the disk (after a
   firmware update, a change to Secure Boot, or with the disk in another
   computer) or the passphrase is forgotten. The installer shows it only
   here and clears it from its answers afterwards; in the test
   installations of round 8 (in QEMU) it reached none of the installer's
   logs, debconf's database or the journal, and the installer's log
   records only its ID. When the installer runs with `DEBCONF_DEBUG` set,
   the key is not shown, and Settings > Privacy & security > Device
   encryption > "Back up recovery key" shows it after the installation
   (an administrator's password every time). On a device that an
   organisation enrols, the device agent also escrows it to the
   organisation's Control Plane.

**How long it takes.** In QEMU without hardware acceleration the offline
installation of the round-8 image took 68 minutes: about 25 copying the
system, and two regenerations of a 142 MB initramfs of about 10 minutes
each. Since then (ADR-0073) the installer removes the live system's own
packages and builds an initramfs with only this computer's graphics
drivers (66 MB for QEMU's standard VGA, 73 to 116 MB for Intel, AMD and
NVIDIA graphics, measured outside the installer); no image with that
change has been installed yet, so the new time is not known. A computer
is faster; how much has not been measured.

### First and second start

**First start.** The Boswas boot screen shows **"Unlock your disk"** with
the name of the encrypted volume (such as `nvme0n1p3_crypt`) and "Press
Enter to unlock". Type the encryption passphrase you chose in the
installer (one dot per character; Escape switches between the boot screen
and the text console) and press Enter. Then log in at the Boswas login
screen: press a key, choose the administrator account from the list (or
type another user name) and enter its password. During that first start
`boswas-disk-encryption.service` seals the disk's key to the TPM (to this
start's Secure Boot state, PCR 7) and, by default, removes the
installer's passphrase, so that the TPM and the recovery key are the ways
in (`INSTALLER_PASSPHRASE="keep"` in `/etc/boswas/disk-encryption.conf`
keeps it; `TPM_PROTECTOR="off"` keeps the passphrase as the only way to
start the device besides the recovery key). In QEMU this took 43 seconds
after the start, in the background.

**Second start and later.** No prompt: the TPM unlocks the disk and the
login screen appears. `boswas status` then reports PASS for TPM ("TPM 2.0
unlocks the system disk (PCR 7, sha256)") and for disk encryption, naming
the protectors and the recovery key's ID.

This ran on the image in QEMU with OVMF's Secure Boot firmware and a
software TPM (ADR-0072), not yet on a computer: see
[verification](../architecture/verification.md).

On a device without a TPM 2.0, or where the firmware hides it, the
passphrase stays and is asked for at every start; the recovery key works
there too.

### When the boot screen asks for the recovery key

The boot screen shows **"Enter the recovery key"**, the **Recovery key
ID**, and the reason, for example "The TPM did not unlock the disk: the
start-up changed since it was set up." The TPM refuses when what it
measured at start-up differs from the time it was sealed: Secure Boot
turned off or its keys changed, a firmware update, the disk moved to
another computer, or a firmware setting that changes PCR 7.

1. **Find the key with that ID:** your written copy (the ID was shown
   next to it), the `.txt` file saved from Settings, or, on a device your
   organisation manages, the IT department, which looks it up by those
   eight characters in the Control Plane.
2. **Type the 48 digits.** The dashes are added for you; only digits are
   taken. A key that is too short shakes the field; a wrong key says
   "That recovery key did not work. Check its ID and try again." The
   right key opens the disk and the start goes on. (Where the installer's
   passphrase was kept, `INSTALLER_PASSPHRASE="keep"`, the prompt names
   the volume and the key's ID and takes either the passphrase or the
   recovery key.)
3. **After signing in:** if you changed the firmware or Secure Boot on
   purpose, open Settings > Privacy & security > Device encryption and
   choose **Seal again** (or run `pkexec /usr/libexec/boswas/sysops
   tpm-reseal`): the next start needs no key. If you changed nothing, ask
   your IT department before sealing again: the TPM refuses exactly when
   the start-up changed. `boswas status` warns for TPM until a start that
   the TPM unlocks again.
4. **On a managed device** where IT retrieved the key from the Control
   Plane, the device replaces it with a new one afterwards and escrows
   that; the old key no longer works.

After sign-in the desktop says that the device started with its
recovery key; a click on that notice opens Device encryption. On the round-8
image that notice did not appear (Debian's Qt refused the notification
call). It is fixed since (ADR-0073) and was tested with Debian 13's Qt
against a stand-in of the desktop's notification service, but not yet on
an image. Sealing again with `tpm-reseal` was tried in QEMU; the Seal
again button in Settings was not.

## 5. Verify

```sh
boswas-info
boswas-status        # expect PASS for disk encryption, firewall, AppArmor, audit;
                     # with a TPM 2.0, from the second start: PASS for TPM too
sudo boswas-status   # also the checks that need root
```

On the round-8 image in QEMU with Secure Boot and a TPM, the installed
system reported COMPLIANT with 18 passes and no warnings from the second
start on. To record what the computer itself supports (for a pilot or a
model's certification), run `sudo boswas hwreport -o DIR`
([certification.md](certification.md), [cli.md](../administration/cli.md#boswas-hwreport-hardware-report)).

## Network and firmware during installation

- **No internet connection is needed.** The medium contains the complete
  system. The installer uses no network mirror and downloads nothing, so a
  missing network driver, missing firmware, a captive portal or an
  unreachable mirror cannot stop the installation.
- **Firmware comes from the medium.** When a device asks for firmware the
  installer does not have (for example `rtl_nic/rtl8125b-2.fw` for Realtek
  2.5 GbE Ethernet), the installer loads it from the medium's `/firmware`
  pool without asking, and the installed system gets the same firmware
  package. The installer asks for removable media **only** for firmware that
  is not in Debian at all; you can answer **No** and continue, and the
  device will not work until its firmware is provided.
- **After installation** the system has signature-verified Debian package
  sources (`/etc/apt/sources.list.d/debian.sources`: main, non-free-firmware,
  updates and security), whether or not the network was available. Debian
  security updates install automatically once the device is online.
- **Installation report:** `/var/log/boswas/install-report.txt` (build,
  firmware the installer loaded, firmware installed, package sources).
  The installer's own logs are in `/var/log/installer/`.
- **The live system's own packages are removed** (live-boot, live-config,
  live-tools and their parts), before the installer builds the installed
  system's initramfs (ADR-0073).
- **The initramfs holds this computer's graphics drivers only**: the
  installer writes `GRAPHICS_DRIVERS=present` to
  `/etc/boswas/bootsplash.conf`, and the boot screen's initramfs hook then
  takes the drivers of the display controllers present when the
  initramfs is built, plus the firmware frame buffer's (ADR-0073). After
  adding or replacing a graphics card, the passphrase prompt still
  appears, drawn on the firmware frame buffer, until the initramfs is
  built again: `sudo update-initramfs -u` (a kernel update does it too).
  Without the file, or with any other value, every graphics driver is
  taken, as on the live medium.

## If the installation fails

The installer stops at the failing step and shows its reason. Nothing
partitions or formats a disk without your confirmation, and a failure
before the partitioning confirmation leaves the disk unchanged.

| What you see | What it means | What to do |
|--------------|---------------|------------|
| "Some of your hardware needs non-free firmware files …" naming a file | That firmware is not in Debian (Boswas OS ships all Debian firmware) | Choose **No** and continue; report the file and the device (see *Collect logs*) |
| "Network autoconfiguration failed" | No cable, no DHCP, or a network adapter without a driver | Choose **Do not configure the network at this time**. Installing does not need it |
| "No disk drive was detected" / no disk in the list | The storage controller is not supported, or set to RAID/Intel RST mode | In the firmware settings, set SATA mode to **AHCI**; NVMe disks need no setting |
| "Failed to partition the selected disk" / "insufficient space" | The disk is smaller than the minimum (32 GB) | Use a larger disk |
| "Unable to install GRUB" / "grub-install failed" | The EFI system partition could not be written (firmware in legacy/CSM mode, or a write-protected EFI variable store) | Boot the medium in **UEFI** mode (disable CSM), retry **Install the GRUB boot loader** from the installer menu |
| "Installation step failed" (any step) | The step's program returned an error | Press Alt+F4 to read the installer log, go back to the main menu and **retry** the step, or collect the logs |

**Collect logs:** in the installer's main menu (Go Back until it appears)
choose **Save debug logs**. Save to a USB stick, or serve them over the
network to another computer. On a successfully installed system, the logs
are in `/var/log/installer/` and the report in
`/var/log/boswas/install-report.txt`.

**Retry:** a failed step can be retried from the installer's main menu.
Starting over (reboot from the medium) is always safe before the
partitioning confirmation. After it, start over and confirm the same disk:
it is partitioned again from scratch.

## Notes

- Manual partitioning is intentionally not offered on the default path:
  full-disk encryption is policy.
- APT sources point to Debian (deb.debian.org) until the Boswas repository
  exists. Debian security updates install automatically.
- Requirements and tested hardware:
  [hardware-compatibility.md](hardware-compatibility.md).
