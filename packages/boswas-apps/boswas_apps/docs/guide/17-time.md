id: time
title: Clock, Calendar and Weather
group: Applications
icon: office-calendar
summary: Alarms and timers, your calendar with reminders, and the forecast for the places you choose.
keywords: alarm, timer, stopwatch, world clock, focus, calendar, event, reminder, appointment, ics, weather, forecast, temperature
apps: com.boswas.Clock#clock, com.boswas.Calendar#calendar, com.boswas.Weather#weather
---
## Clock

Clock has alarms, timers, a stopwatch, a world clock and focus sessions.

- `Ctrl+N` adds an alarm, a timer or a city on the page that is open.
- On the stopwatch, `Space` starts and pauses, `L` records a lap and `R` resets.
- `Ctrl+Z` takes back a deletion.

Alarms and timers ring as notifications even while Clock is closed.

> Important: An alarm does not wake a device that sleeps or is shut down. What became due in the meantime is
> summed up in one notification when the device is back. Timers and the stopwatch count on through sleep.

## Calendar

Calendar keeps your events on this computer.

- **Views:** day, work week, week, month and agenda (`Ctrl+Alt+1` to `5`). `Ctrl+T` goes to today.
- **New event:** click a day or drag across hours and type a title; `Ctrl+N` opens the full dialog with repeats,
  reminders and the calendar it belongs to.
- **Change:** drag an event to move it; `Delete` removes it; `Ctrl+Z` and `Ctrl+Y` undo and redo.
- **Search:** `Ctrl+F` searches titles, places and notes.
- **Import and export:** `Ctrl+O` imports an `.ics` file and `Ctrl+S` exports one.

Reminders appear as notifications even while Calendar is closed. The next events also show on the
[widgets board](topic:quick-settings#widgets).

> Note: Calendar has no accounts and does not synchronise. For a work calendar on a server, use Thunderbird; see
> [Office, mail and the web](topic:office).

## Weather

Weather shows the current conditions, the next 24 hours, details such as wind and humidity, and ten days for the
places you add. It never uses your location: you choose the places.

- `Ctrl+F` opens Manage places to add a place. The first one, or the one you mark, is your home place.
- `F5` fetches the forecast again. Without a network Weather shows the last forecast and says how old it is.
- The settings (`Ctrl+,`) choose the units.

The home place's weather also appears on the taskbar's widgets button and on the lock screen. Turn the lock
screen's part off in [Privacy & security > Lock screen](settings:lock-screen). Forecasts come from Open-Meteo.
