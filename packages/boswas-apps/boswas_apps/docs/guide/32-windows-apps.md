id: windows-apps
title: Windows and Android apps
group: Software
icon: boswas-compat-manager
summary: Run Windows programs in a sandbox with the Compatibility Manager, and Android apps where you turn them on.
keywords: windows program, exe, msi, wine, run with boswas, compatibility, sandbox, android, apk, waydroid, f-droid
apps: com.boswas.CompatibilityManager
---
## Windows programs

Many Windows programs (64-bit and 32-bit) run on Boswas OS through the **Boswas Compatibility Manager**. Each
program gets a sandbox of its own, so it cannot reach the rest of your files or the system.

1. In Files, double-click the program's installer (an `.exe` or `.msi` file) and choose "Run with Boswas", or
  right-click it and choose "Install with Boswas Compatibility Manager".
2. Follow the installer. The program then appears in Start like any other application.

The Compatibility Manager lists your Windows programs with their state, shows their logs, and can repair,
update or remove one. Not every Windows program works; programs that need their own drivers or copy protection
often do not.

> Note: Your organisation can limit which Windows programs may be installed. The Compatibility Manager then
> says so.

## Android apps

Android apps are optional. [Apps > Android](settings:android) installs and starts the Android runtime, installs
an app from an APK file after showing what it asks for, and offers F-Droid as a source of apps.

- Google Play is not available.
- Apps made only for ARM processors do not run.
- The runtime needs a graphics chip with open drivers to be fast.
