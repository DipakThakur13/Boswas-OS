id: accessibility
title: Accessibility
group: Settings and devices
icon: preferences-desktop-accessibility
summary: Larger text, the magnifier, contrast themes, colour filters, the screen reader, keyboard aids and the on-screen keyboard.
keywords: text size, large text, zoom, magnifier, high contrast, colour blind, color filter, screen reader, narrator, orca, sticky keys, slow keys, pointer size, reduce motion, animations, vision, hearing, on-screen keyboard, touch keyboard, virtual keyboard, touch screen, tablet
---
Press `Super+U` to open [Accessibility](settings:accessibility) in Settings.

## Seeing

- [Text size](settings:text-size): 100 to 225 percent. The desktop and the Boswas applications draw their
  text that much larger.
- **Scale:** to make everything larger, not only text, raise the scale of the monitor in
  [System > Display](settings:display).
- [Magnifier](settings:magnifier): `Super+Plus` starts it and enlarges, `Super+Minus` reduces and
  `Super+Esc` ends it. The view follows the pointer.
- [Contrast themes](settings:contrast-themes): Lagoon, Dune, Dusk and Starlight give every text strong
  contrast and draw outlines and the focus in the text colour.
- [Colour filters](settings:color-filters): greyscale, inverted, and corrections for deuteranopia,
  protanopia and tritanopia. `Super+Ctrl+C` switches the filter when the page allows the shortcut.
- [Mouse pointer](settings:mouse-pointer): a larger pointer.
- [Visual effects](settings:visual-effects): always show scroll bars, turn animations off, turn
  transparency off, and keep notifications on screen for longer.

## Screen reader

Narrator reads the screen aloud. `Super+Ctrl+Enter` turns it on and off, also on the lock and sign-in screens.
[Accessibility > Narrator](settings:narrator) starts it after sign-in and opens its settings: voice, speed, pitch
and what it reads while you type.

> Note: On buttons that show a password or agree to something (Allow, Pair, Share), press `Tab` to reach the
> button and `Enter` to press it. This is on purpose, so that no other program can press such a button for you.

## Keyboard

[Accessibility > Keyboard](settings:accessibility-keyboard) holds:

- **Sticky keys:** press `Shift`, `Ctrl` or `Alt` on its own and it stays down for the next key, so that you
  need not hold two keys at once. Pressed twice, it stays down until pressed again.
- **Filter keys:** slow keys (a key counts only after it was held for a moment) and bounce keys (a second press
  right after the first is ignored).
- **On-screen keyboard:** a keyboard at the bottom of the screen, for typing with the mouse or on a touch
  screen. See below.

Every part of the desktop can be used without a mouse; see [Keyboard shortcuts](topic:shortcuts), which also
explains how to change a shortcut.

## The on-screen keyboard

Turn on **On-screen keyboard** in [Accessibility > Keyboard](settings:accessibility-keyboard) and a keyboard
lies along the bottom of the screen from the moment you sign in. `Super+Ctrl+O` shows and hides it at any time,
whether the switch is on or not. So does the keyboard button beside the clock, which is there while the switch
is on; [Personalization > Taskbar](settings:taskbar) puts the button there without the switch.

- **Typing:** click or touch a key. What you type goes to the window you were typing in, which stays the active
  one. A key you hold repeats. On a touch screen several fingers can hold several keys.
- **The keys** are those of a real keyboard, and show what your keyboard layout types with them. `Fn` shows
  `F1` to `F12`, `Print Screen`, `Insert`, `Home`, `End`, `Page Up`, `Page Down` and the menu key.
- **Shift, Ctrl, Alt, AltGr and Super:** touch one once and it is held for the next key, shown by an outline.
  Touch it a second time and it stays held, shown filled, until you touch it again. A shortcut is typed one key
  after the other: `Ctrl`, then `C`. For `Alt+Tab`, touch `Alt` twice, `Tab` until the window you want is
  marked, and `Alt` once more. `Super` touched twice opens Start.
- **Room on the screen:** maximised windows end above the keyboard, and a taskbar at the bottom stands on it.
  A window that is not maximised stays where it is, so the keyboard can cover part of it: move the window, or
  maximise it.
- **Hiding it:** the key at the lower right, the button beside the clock, or `Super+Ctrl+O`.

When a password or a name is asked for in a box of the desktop itself (to make a change as administrator, to
join a Wi-Fi network, the Run box), the keyboard comes by itself if you use it, and goes again with the box.

The keyboard shows nothing of what you type and keeps none of it. With an
[input method](topic:devices#typing-in-other-languages) turned on, what you type on it is turned into that
language as it is from a real keyboard.

The sign-in screen and the lock screen have the same keyboard, so a device without a keyboard can be signed in
to and unlocked: see [Without a keyboard](topic:sign-in#without-a-keyboard).

## Not there yet

Braille displays need the `brltty` package from the Boswas Store. Contrast themes do not yet reach programs
that are not Boswas's own, such as Firefox. The on-screen keyboard does not open by itself when you touch a
text field in a program.
