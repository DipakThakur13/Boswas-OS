id: troubleshooting
title: Troubleshooting
group: Help
icon: tools-report-bug
summary: What to try when the network, sound, a program or the desktop itself does not work.
keywords: problem, not working, fix, error, no internet, no sound, frozen, hang, crash, black screen, recovery, boot, reinstall, log, help, support
---
## The built-in checks

[System > Troubleshoot](settings:troubleshoot) has four checks: Internet connection, Sound, Bluetooth and
Display. Each runs with a button, changes nothing, and reports every step as Fine, a Problem or a Note, with
what helps.

## Common problems

| Problem | What to try |
|---|---|
| No internet | Check the Wi-Fi tile in quick settings (`Super+A`) and that Airplane mode is off; then run the Internet connection check |
| No sound | Check the volume and the chosen output in quick settings; then [System > Sound](settings:sound) and the Sound check |
| A program does not respond | Close its window, or end it in Task Manager (`Ctrl+Shift+Esc`). See [Task Manager](topic:task-manager) |
| The screen is too small, too large or blurred | Set the scale and resolution in [System > Display](settings:display) |
| A second monitor shows nothing | Press `Super+P` and choose Extend or Duplicate |
| A Bluetooth device does not connect | Remove it in [Bluetooth](settings:bluetooth) and pair it again |
| A USB drive does not appear | Unplug it and plug it in again; look in [USB](settings:usb) whether the device is seen |
| A printer does not print | Open its queue in [Printers & scanners](settings:printers) and print a test page |
| The disk is full | Free space in [System > Storage](settings:storage) |
| You forgot your password | An administrator of the device can reset it in [Accounts](settings:users) |
| A setting you changed made things worse | Display changes go back by themselves after fifteen seconds; "Reset to Boswas Default" in [Themes](settings:themes) restores the look |

## When a part of the desktop stops

If the taskbar or Start stops working, the desktop starts that part again by itself, usually within a second.
Your open windows are not affected. If the whole screen seems stuck, try `Ctrl+Alt+Del`, which works even when
other shortcuts do not, and choose Sign out or the power button.

## When the desktop does not start

A start of the device always ends at a way to sign in. If the graphical sign-in cannot be shown, a text sign-in
appears with a line that says so. Sign in there with your name and password; a note then says how to start the
desktop (`boswas-session`) and where its messages are (`journalctl -b -t boswas-session`).

## Starting into the firmware or the boot menu

[System > Recovery](settings:recovery) restarts the device into its firmware settings or into the boot menu,
where the device supports that. There is no "reset this device": to start again from nothing, reinstall Boswas
OS; see [Live session and installing](topic:install).

## The disk asks for a recovery key

See [Device encryption](topic:security#device-encryption). The unlock screen shows the key's ID, which your IT
department needs to find the key.

## Getting help from someone

When you ask for help, these say exactly what you have:

- [System > About](settings:about): the version and the hardware; "Copy" puts it on the clipboard.
- `boswas diagnostics` in Terminal: a report with the version, the security checks and the recent warnings of
  the system log. Passwords, keys, your user name and the device's name are left out. It is only shown; read it,
  then save it with `boswas diagnostics --save` and give the file to whoever helps you. Nothing is sent by
  itself.
- `boswas hwreport` in Terminal: a report on the hardware and its drivers.

On a device your organisation manages, contact your IT department first.
