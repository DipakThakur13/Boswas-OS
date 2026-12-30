id: devices
title: Displays, sound and devices
group: Settings and devices
icon: preferences-desktop-peripherals
summary: Monitors and scaling, speakers and microphones, printers, mice, touchpads, keyboards and USB devices.
keywords: monitor, screen, resolution, scale, night light, brightness, projector, sound, volume, microphone, speaker, printer, print, mouse, touchpad, keyboard layout, input method, hindi, transliteration, type in another language, usb, camera, webcam, smart card, drivers
---
## Displays

[System > Display](settings:display) shows your monitors as a picture.

- **Arrange** them by dragging, so that the pointer crosses between them where they really stand.
- Per monitor: resolution, refresh rate, **scale** (the size of everything; the recommended one is marked) and
  orientation.
- A change that could leave you without a picture asks "Keep these display settings?" and goes back by itself
  after fifteen seconds.
- **Brightness** and **night light** (with a strength and a schedule) are there too.
- `Super+P` chooses how a second screen or a projector is used: PC screen only, Duplicate, Extend or Second
  screen only.

If an older application looks blurred or too small on a scaled screen, see "Older apps" on the Display page.

## Sound

[System > Sound](settings:sound) chooses the output (speakers, headphones) and the input (microphone) and their
volumes. The volume slider in quick settings has an arrow that chooses the output quickly.

## Printers and scanners

1. Open [Printers & scanners](settings:printers) and choose "Add a printer".
2. Pick the printer from those found on the network or on USB, or type its address. Most printers need no
  driver.
3. Print a test page from the printer's card.

Each printer's card opens its queue, where you can cancel a document, and sets it as your default printer.
Scanners are listed on the same page; "Open Scanner" starts [Scanner](topic:documents#scanner).

## Mouse, touchpad and keyboard

- [Mouse](settings:mouse): pointer speed, the primary button, the scroll direction and the pointer's size.
- [Touchpad](settings:touchpad): tap to click, the scroll direction, speed and the three- and four-finger
  gestures.
- [Keyboard](settings:keyboard): up to four layouts, key repeat and Num Lock. `Super+Space` switches between
  layouts; the taskbar shows the current one.

## Typing in other languages

A keyboard layout types what is printed on its keys. For a language that needs more, such as Hindi typed by
sound or on the InScript layout, turn on an **input method**:

1. Open [Keyboard](settings:keyboard) and turn on "Input methods", further down the page.
2. Choose "Add an input method", search for the language and pick a method, for example "Hindi: ITRANS (by
  sound)".
3. Click into a text field and press `Ctrl+Space`: what you type now arrives in that language. `Ctrl+Space`
  again goes back to plain typing.

The icon on the taskbar shows which one is in use; a click lists the others. Hindi, Bengali, Tamil, Telugu,
Marathi, Gujarati, Kannada, Malayalam, Punjabi, Odia, Assamese, Urdu, Nepali, Sinhala and some forty more
languages are there. Chinese, Japanese and Korean need a package from the
[Software Center](settings:applications) first (`fcitx5-chinese-addons`, `fcitx5-mozc` or `fcitx5-hangul`, and
`fonts-noto-cjk` for the letters); Settings lists them once they are installed.

> Note: An input method reads what you type into text fields while it is on. It is not given the keys of
> password fields, of the lock screen or of the sign-in screen. A password typed in Terminal is typed like
> any other text.

## USB devices and drives

[USB](settings:usb) lists what is connected. A drive has "Open in Files" and "Eject". Always eject a drive
before you unplug it.

## Cameras and security keys

[Cameras](settings:cameras) lists the cameras and opens Camera. [Security keys & smart
cards](settings:security-keys) shows card readers and tokens and where they are used.

## Missing drivers

[Hardware & Drivers](settings:hardware) lists the devices of the computer and says when one needs firmware that
is not installed, with the package that provides it.
