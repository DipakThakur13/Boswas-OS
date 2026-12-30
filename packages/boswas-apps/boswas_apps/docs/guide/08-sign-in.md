id: sign-in
title: Signing in, locking and power
group: Get started
icon: boswas-lock
summary: The sign-in and lock screens, switching users, sleep, restart and shut down.
keywords: login, password, lock screen, switch user, sign out, log out, sleep, suspend, hibernate, restart, reboot, shut down, power off, ctrl alt del, on-screen keyboard, touch keyboard, tablet, sign in without a keyboard
---
## Signing in

The sign-in screen first shows the clock. Press a key or click, choose your name and type your password.
"Other user" takes another name, for example a work account written as `name@domain`. The power button there
offers sleep, restart and shut down.

If your password has expired, the screen asks for a new one, typed twice, before it signs you in.

## Without a keyboard

The sign-in screen and the lock screen have the [on-screen keyboard](topic:accessibility#the-on-screen-keyboard)
too, for a touch screen or a pointer.

- **With a finger:** touch the clock, or the password box. The keyboard comes with it.
- **With a pointer:** click to see the sign-in view, then the keyboard button at the lower right of it.
- **If you use the on-screen keyboard** (it is turned on in
  [Accessibility > Keyboard](settings:accessibility-keyboard), or its button is on your taskbar), it comes with
  the lock screen's sign-in view by itself.

Its `Enter` key signs in or unlocks, `Esc` empties the box and then goes back to the clock, and the key at
its lower right takes the keyboard away again. The keys are those of your keyboard layout, and an accent that
your layout types before its letter works the same way.

While you type a password, the letter and digit keys do not light up as you touch them, so that nobody
watching the screen can read the password from the keyboard. Only Backspace, Delete and the arrow keys repeat
while they are held. With the eye button in the password box you can check what you typed.

> Note: `Super+Ctrl+O` does not show the keyboard on these two screens; use its button.

## Locking

Press `Super+L`, or choose Lock in Start's account menu. The screen also locks after ten minutes without input
and when the device sleeps. While it is locked, applications are neither shown nor given input, and no
notifications appear.

To unlock, press a key or click and type your password. The lock screen shows the weather of your home place
under the clock when Weather has a forecast; [Privacy & security > Lock screen](settings:lock-screen) turns that
off and sets after how long the screen locks. Your organisation may set the longest time allowed.

> Note: The screens turn off after five minutes without input and come back with any input. That is separate
> from the lock. Change it in [System > Power & battery](settings:power).

## Security options

`Ctrl+Alt+Del` shows Lock, Switch user, Sign out, Change a password, Task Manager and the power button over the
whole screen. It works even while a remote desktop or a virtual machine has taken the other shortcuts.

## Switching users

Choose Switch user on the `Ctrl+Alt+Del` screen or in Start's account menu. Your session locks and stays
signed in while another person signs in. People who are already signed in are marked "Signed in"; choosing one
goes back to their session, which asks for their password.

## Sleep, restart and shut down

Open Start and click the power button: Sleep, Restart, Shut down, and Hibernate where the device allows it. The
same choices are under "Shut down or sign out" in the menu of the Start button (`Super+X`). Restarting, shutting
down and signing out ask first when windows are open.

## Starting up

While the device starts you see the Boswas mark and a progress ring. If the disk is encrypted and the device
cannot unlock it by itself, the screen asks for your passphrase or for the 48-digit recovery key and shows the
key's ID. See [Security and encryption](topic:security#device-encryption).

If the desktop cannot start, a text sign-in appears instead with a line that says so. See
[Troubleshooting](topic:troubleshooting#when-the-desktop-does-not-start).
