id: privacy
title: Privacy and permissions
group: Security and privacy
icon: preferences-system-privacy
summary: What Boswas OS collects (nothing), what applications may do, and how to clear your traces.
keywords: privacy, telemetry, diagnostics, tracking, permissions, camera access, microphone, screen sharing, recent files, history, clear, location
---
## What Boswas OS sends

Boswas OS sends no diagnostic data. It has no usage statistics and no crash reporting.
[Privacy & security > Diagnostics & feedback](settings:privacy) says so, and shows what the device agent may send
to an organisation that manages the device: an inventory of the device and its applications, without user names
or serial numbers. Program output, logs, your files, keystrokes and screen contents are never sent.

What the desktop remembers to be useful stays on the device: how often you start an application, your pins, the
recent commands of Run. Search in Start is local; only "Search DuckDuckGo for …" opens the web.

## Seeing your screen

No program can capture the screen without your consent. See
[When another program wants to see your screen](topic:clipboard#when-another-program-wants-to-see-your-screen).

## App permissions

Sandboxed (Flatpak) applications ask before they use the camera, the microphone, your location or the screen.
[Privacy & security > App permissions](settings:app-permissions) lists what each was allowed or denied; "Revoke"
forgets a decision, so the application asks again.

Applications installed in the ordinary way are not sandboxed: they can do what you can do. Install only what
you trust.

## Activity history

[Privacy & security > Activity history](settings:recent-files) clears the lists of recently used files that
applications keep: Text Editor's recent files, Document Viewer's recent documents, Media Player's recently
played items and Archive Manager's recent archives. The files themselves are not touched.

## The clipboard and the lock screen

- The clipboard history is kept in memory only; [System > Clipboard](settings:clipboard) turns it off or clears
  it.
- The lock screen shows no notifications. Its weather card can be turned off in
  [Lock screen](settings:lock-screen); the lock screen itself never goes online.

## Weather and location

Weather never uses your location. It asks the forecast service only for the places you added.
