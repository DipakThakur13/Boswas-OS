id: install
title: Live session and installing
group: Help
icon: boswas-install
summary: Try Boswas OS from a USB stick without changing the computer, and install it when you decide to.
keywords: live usb, try, install, installer, setup, usb stick, boot, encryption, dual boot, iso
---
## The live session

Boswas OS starts from a USB stick as a **live session**: a complete desktop, signed in as "Boswas OS Live".

- **Nothing installs on its own.** No installer opens by itself.
- **The computer's disks are not touched.** The live session does not mount, change or write them.
- **Changes are temporary.** Files and settings of a live session live in memory and are gone when you shut
  down. Save what you want to keep to a USB drive or a network place.

Settings and Terminal say "Live session" so that you always know which one you are in.

## Installing

Installing is a deliberate choice:

1. In the live session, open Start and choose **Install Boswas OS** (or
  [System > Install Boswas OS](settings:install)). It explains the steps and offers "Restart to Install…".
2. In the boot menu, choose **Install Boswas OS**.
3. Follow the installer: language, keyboard, the disk, the encryption passphrase and your account.

> Important: Installing erases the disk you choose. The installer writes only after its own confirmation
> steps. Back up what is on that disk first.

The installed system encrypts its disk, creates an administrator account for you and keeps the root account
locked.

## After installing

1. Sign in and connect to a network.
2. Install the waiting updates in [Boswas Update](settings:updates).
3. Back up the recovery key of the disk in [Device encryption](settings:device-encryption).
4. Make the desktop yours in [Personalization](topic:personalization).
