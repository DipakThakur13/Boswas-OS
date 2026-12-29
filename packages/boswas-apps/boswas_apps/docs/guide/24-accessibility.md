id: accessibility
title: Accessibility
group: Settings and devices
icon: preferences-desktop-accessibility
summary: Larger text, the magnifier, contrast themes, colour filters, the screen reader and keyboard aids.
keywords: text size, large text, zoom, magnifier, high contrast, colour blind, color filter, screen reader, narrator, orca, sticky keys, slow keys, pointer size, reduce motion, animations, vision, hearing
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

Every part of the desktop can be used without a mouse; see [Keyboard shortcuts](topic:shortcuts), which also
explains how to change a shortcut.

## Not there yet

Braille displays need the `brltty` package from the Boswas Store. Contrast themes do not yet reach programs
that are not Boswas's own, such as Firefox. There is no on-screen keyboard yet.
