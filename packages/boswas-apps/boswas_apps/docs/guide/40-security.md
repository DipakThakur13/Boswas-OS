id: security
title: Security and encryption
group: Security and privacy
icon: boswas-security-center
summary: What protects this device, how the disk is unlocked, and what to do with the recovery key.
keywords: security center, firewall, encryption, bitlocker, tpm, recovery key, secure boot, apparmor, antivirus, password, lock, protected
---
## Boswas Security Center

[Privacy & security > Boswas Security Center](settings:security) shows the protection of the device at a
glance: the firewall, disk encryption, Secure Boot, the screen lock, automatic security updates, the sandbox for
Windows programs and, on a managed device, the device policy. Each item is Secure, Warning, Attention or Not
available, shown with an icon and words, never by colour alone. The command `boswas status` prints the same.

## Device encryption

The system disk of an installed Boswas OS is encrypted. Normally the device's security chip (the TPM) unlocks it
at start-up and you notice nothing. [Privacy & security > Device encryption](settings:device-encryption) shows
the state.

- **The recovery key** is a 48-digit number that unlocks the disk when the TPM will not: after a firmware
  update, a change of Secure Boot, or when the disk is moved to another computer.
- **Back up recovery key…** shows the key once, after an administrator's password, and can save it to a USB
  drive. Keep it somewhere safe that is not this device.
- On a managed device the organisation keeps a copy; give your IT department the key's ID that the unlock
  screen shows.
- **Seal again…** teaches the TPM the new state after a start that needed the recovery key.

> Important: Without the passphrase or the recovery key, nobody can read an encrypted disk, including you.
> Back the key up before you need it.

## Passwords for administrator actions

When a change needs administrator rights, for example installing software, the desktop shows a password dialog
that names what is about to happen. Read it before you type your password. Nothing on Boswas OS gets
administrator rights without that question.

## The screen lock

Lock the screen with `Super+L` whenever you leave the device. It locks by itself after a time you set in
[Privacy & security > Lock screen](settings:lock-screen). See
[Signing in, locking and power](topic:sign-in#locking).

## Security keys and smart cards

Readers and tokens are listed in [Security keys & smart cards](settings:security-keys). Firefox, LibreOffice and
Thunderbird can use them for signing in and signing documents.
