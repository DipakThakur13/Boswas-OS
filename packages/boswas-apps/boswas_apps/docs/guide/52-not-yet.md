id: not-yet
title: What is not there yet
group: Help
icon: dialog-information-symbolic
summary: An honest list of what Boswas OS v3 Alpha does not do, so that you do not look for it.
keywords: missing, limitations, known issues, gaps, alpha, unsupported, roadmap, not supported, cannot
---
Boswas OS v3 is an alpha release. Its desktop is new and has been tested mostly in virtual machines, not yet on
a wide range of real computers. Expect rough edges, and keep a backup of what matters.

## The desktop

- The taskbar is at the bottom edge only.
- Desktop icons show on the main monitor only, and cannot be dragged into other programs.
- Start does not list recent files and does not search inside your files; use `Ctrl+F` in Files.
- Notifications are not shown on the lock screen, on purpose.
- A single window cannot be shared in a video meeting; a whole monitor can.
- There is no "Cast to a wireless display".

## Typing and languages

- There is no input method for languages such as Hindi, Chinese, Japanese or Korean, and no on-screen keyboard.
- The desktop's own text is in English.

## Settings

- The proxy is shown but cannot be edited.
- Updates cannot be paused, and there is no automatic sleep after a time without input.
- There is no "reset this device"; reinstalling starts again.
- Settings for drawing tablets are missing.

## Applications

- Document Viewer cannot write notes into a PDF.
- Calendar does not synchronise with a server; Thunderbird does.
- Boswas AI works in Terminal and has no window of its own.
- The desktop applications of Microsoft 365, Outlook, Teams and Acrobat are not available; LibreOffice,
  Thunderbird and web apps stand in.
- Google Play is not available for Android apps.

## Displays and graphics

- HDR is not used: an HDR monitor shows standard colours.
- NVIDIA's own driver is not included and has not been tried.
- The glass look shows the windows behind it only on computers with a graphics chip; in a virtual machine it
  shows the wallpaper.

## Accessibility

- Braille displays need extra software, and the screen reader has not been tried on many devices.
- Contrast themes do not reach programs that are not Boswas's own.
- Menus have no underlined access keys.

## Security

- The disk cannot be unlocked with a PIN together with the TPM.
- Only the system disk is encrypted by the installer.
- Signing in with Microsoft Entra ID works only through Entra Domain Services, without multi-factor
  authentication at sign-in.
