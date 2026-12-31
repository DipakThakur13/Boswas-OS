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

- The taskbar can be at the bottom or at the top of the screen, not at the left or right edge, and it is at
  the same edge on every monitor.
- Desktop icons show on the main monitor only, and cannot be dragged into other programs.
- Start lists a recent file only when the application that opened it adds it to the list applications share.
  The Boswas applications and Files do; a program that does not, and was not started from Files, leaves no entry.
- Start does not search inside your files or through your folders; use `Ctrl+F` in Files.
- Notifications are not shown on the lock screen, on purpose.
- A single window cannot be shared in a video meeting; a whole monitor can.
- There is no "Cast to a wireless display".

## Typing and languages

- The input methods for Chinese, Japanese and Korean are not installed, nor are fonts for those languages;
  they are packages to add. See [Typing in other languages](topic:devices#typing-in-other-languages).
- An input method does not reach Start's search box, the Run dialog, the name of a desktop icon, or programs
  made for X11 (Windows programs among them).
- The key that switches to the input method is `Ctrl+Space` and cannot be changed in Settings.
- The [on-screen keyboard](topic:accessibility#the-on-screen-keyboard) does not open by itself when a text
  field of a program is touched, and it does not move a window out from under it. On the lock screen and the
  sign-in screen it is shown by its button or by a touch, not by `Super+Ctrl+O`, and the sign-in screen cannot
  be set in Settings to show it from the start.
- The passphrase of an encrypted disk, asked for while the device starts, still needs a real keyboard.
- A touch screen works the taskbar, Start and the other parts of the desktop with one finger; there are no
  gestures with several fingers on them.
- The desktop's own text is in English.

## Settings

- A proxy you set reaches most programs only after you sign in again, and never system services or the package
  manager; a proxy is not found by itself.
- There is no automatic sleep after a time without input.
- There is no "reset this device"; reinstalling starts again.
- Settings for drawing tablets are missing.

## Applications

- Document Viewer writes highlights and notes into a PDF and nothing else: no drawing on a page, no
  underlining, no filling in of forms. What is filled into a form is not shown either.
- Calendar does not synchronise with a server; Thunderbird does.
- Boswas AI does not keep its chats: they are gone when its window closes. It answers in one chat at a time.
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
