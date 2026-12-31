# Boswas icon themes

Two icon packs, each as a pair of themes with the same icons:

| Pack | Themes | Palette | Generator | Draws |
|------|--------|---------|-----------|-------|
| **Boswas Prism** (the default of the native Boswas desktop) | `Boswas-Prism/`, `Boswas-Prism-Light/` | Platinum Lilac, `desktop/ui/tokens.json` | `tools/build_prism.py` | Boswas programs and generic application names, places, devices, mimetypes, symbolic status and action icons |
| **Boswas** (the earlier pack, under its names) | `Boswas/`, `Boswas-Light/` | The same | `tools/build_icons.py`, with the drawings of `tools/build_prism.py` | A part of what Prism draws: Boswas programs, generic application names and Windows mimetypes |

There is one set of drawings: `tools/build_prism.py` draws every icon, and
`tools/build_icons.py` writes the ones the earlier pack names. Every icon
Boswas ships is in the one style of ADR-0106; nothing under `desktop/icons`
is drawn by hand, kept from an older look or stored in another format. The
theme names and the icon file names of both packs are an interface (the toolkit,
the shell, the compositor, the presets and the package tests use them) and
do not change when a design does. Everything a pack does not draw comes from
Breeze (and Adwaita, hicolor) through `Inherits`.

**Other vendors' applications keep their own icons.** Neither pack draws,
is named after, or stands in for a program that is not Boswas's (Firefox,
Chromium, Thunderbird, LibreOffice, GIMP, VLC, Steam, the KDE and GNOME
programs ...): such a program shows the icon its own package installs. See
*Other applications' icons*.

## Boswas Prism

The look is the redesign of ADR-0106, "Platinum Lilac": the owner's sheet of
eight system icons (Files, Settings, Terminal, Software, Browser, Photos,
Calculator, Music) is the reference, and the pack is drawn after it. The
names of the themes and of the icons are those of the pack before (the
many-coloured Prism of ADR-0047 and ADR-0052); only the drawings changed.

| Theme | Directory | Inherits | Used with |
|-------|-----------|----------|-----------|
| Boswas Prism | `Boswas-Prism/` | `hicolor,breeze-dark,breeze,Adwaita` | Dark panels (Onyx, the default): light symbolic icons |
| Boswas Prism Light | `Boswas-Prism-Light/` | `hicolor,breeze,Adwaita` | Light panels: dark symbolic icons |

### Files

| Path | What it is |
|------|------------|
| `tools/build_prism.py` | The generator: one function per design; reads every colour from `desktop/ui/tokens.json` and copies the Boswas OS mark from `desktop/branding/boswas-os-mark-flat.svg` |
| `Boswas-Prism/scalable/{apps,places,devices,mimetypes,status,actions}/*.svg` | Generated icons (committed; do not edit by hand) |
| `Boswas-Prism-Light/scalable/{status,actions}/*.svg` | Generated symbolic icons in the dark ink (committed) |
| `Boswas-Prism/index.theme`, `Boswas-Prism-Light/index.theme` | Theme descriptions |
| `install.sh` | Installs a pack into a `DESTDIR` (`install.sh DESTDIR prism`) |
| `tools/contact_sheet.py` | Renders a review sheet (`--prism`) |
| `tests/test_prism.py` | Unit tests (standard library only) |

`Boswas-Prism-Light/` holds its `index.theme` and its own symbolic icons.
The coloured icons are the same in both themes: `install.sh` copies them
from `Boswas-Prism/` into both, as real files (no symlinks).

### Design rules

Every drawing is Boswas's own, and there is no vendor logo anywhere (the web
browser is a planet with a ring, the Windows family a plain application
window).

* **Grid.** 256x256 viewBox, scalable SVG; the pack ships no other size.
  Checked at 256, 128, 64, 48, 32, 24, 22 and 16 px on dark and on light
  backgrounds, with Qt's SVG renderer and with resvg.
* **Single objects, no tile.** Applications, places, devices and mimetypes
  are objects with their own silhouette (a folder, a gear, a bag, a planet,
  a note), not glyphs on a tile. The one object that is a tile is the
  Boswas OS application icon (see *The mark*).
* **Four materials.** An object is made of **lilac** (Lilac Mist to Pastel
  Indigo), **brushed silver** (Silver Grey and darker greys), **carbon**
  (Carbon Black: screens, bodies, ink) and **white** (paper, keys), and of
  nothing else. A symbol on a lilac, silver or white face is carbon; on a
  carbon face it is white, and the part that carries the meaning lilac (the
  cursor of the terminal).
* **A colour that carries a meaning** is the only other hue, and only in
  the icons the tests list (`MEANING` in `tests/test_prism.py`): the coral
  end of the gauge's scale in System Monitor (`utilities-system-monitor`,
  `boswas-task-manager`: the limit) and the mint badge of
  `boswas-compat-status` (it works). No other coloured icon needs one: the
  full trash tells by the paper in it, not by a colour. The symbolic icons
  are one colour; the toolkit and the shell tint them where a state needs a
  colour (a low battery, recording).
* **Softly lit, a little raised.** A face is filled with a gradient that is
  a little lighter at its top (a little to the left: the same direction in
  every icon) and has its own colour below. A material has five tones,
  `pale`, `light`, `from`, `to` and `deep`: a face runs from `from` to `to`,
  a lighter part from `light` to `from`, the palest from `pale` to `light`,
  a part behind or in shade from `to` to `deep`. Its top edge carries a
  highlight (the part again in white, 50 %, that fades out a few units
  below its top), its bottom edge a shade that fades out upwards. A brushed
  face (silver) runs evenly from top to bottom and has fine level streaks
  of light, uneven as brushing is and the same across an object. A satin
  face (carbon) runs evenly from Gunmetal at its top to Carbon Black: a
  dark face needs the whole range to keep its shape on a dark panel.
* **The wave.** A large lilac face has two tones of lilac, parted by a
  smooth curve that rises to the right: the front of the folder (a lighter
  band along its top), the bag (two waves across its lower part), discs,
  shields, bubbles, displays, the padlock, the bell. The wave is a second
  shape on the face, lit as the face is; it has no outline.
* **Outline.** Every part has a thin outline: 3 units (2.5 for small parts
  and lines), which is three quarters of a pixel at 64 px and a hairline at
  24 and 16 px, where a wider one would be a border. It is Carbon Black on lilac, silver and
  white. A carbon part's outline is lighter than the part and lightest at
  its top (`edge`, `rim`): Carbon Black on Carbon Black would be lost, and
  on a dark panel the whole part would. A line (a handle, an arc, a hand)
  gets its outline from a wider line under it, a shape with softened
  corners from a wider stroke under it.
* **Shadow.** Every object stands on a low soft shadow: its first shape is
  an ellipse filled with a radial gradient in the shadow colour, 34 % at
  the centre and fading out at the edge, at most 20 units high and inside
  the canvas. A part that lies on another casts a faint shade on it. No
  filters.
* **Fill.** An object's bounding box (the contact shadow aside) is 92 % of
  the canvas on its longer side, 94 % for round objects (discs, gears) and
  88 % for objects that fill a square box (the chip, the calendar, the grid
  of tiles, the network socket). At 24 px, the size of a taskbar icon, an
  object is about 22 px on its longer side. The drawings are made on the
  256 grid at whatever size is easiest to draw; `fit()` in the generator
  then scales each object uniformly (strokes and gradients with it), centres
  it across, and centres the object and its contact shadow together in
  height, never closer than 2 units to the edge.
* **Palette.** Every colour is a token of `desktop/ui/tokens.json`: a
  palette colour (`color`), chosen through the roles of the pack (`icon`,
  see *Materials*). The generator holds no colour value of its own. The only
  other colours are those of the Boswas OS mark.
* **Corner radii.** 20 for bodies (pages, windows, devices), 12 for inner
  parts (screens, small windows), 6 for small parts (keys); the reference
  objects have their own (the terminal 30, the calculator 34).
* **Places.** The folder is the reference drawing of Files: a brushed
  silver back with a tab, a white sheet, a lilac front with a lighter band
  along its top. The special folders show a carbon emblem on the front. The
  trash is a brushed silver bin; the full one has no lid and holds a white
  and a lilac sheet of crumpled paper.
* **Devices.** Silver and carbon objects; displays are lilac with a wave,
  status lights lilac.
* **Mimetypes.** A white page with a folded corner and a symbol in carbon
  and lilac: the lines of a text carbon, the part that tells the type lilac
  (a heading, an arrow, mountains, a play triangle). Windows files show a
  small application window with a lilac badge: shield (program), download
  arrow (installer package), shortcut arrow.
* **The mark.** `boswas-logo` (the taskbar's Start button) and its aliases
  are the Boswas OS application icon in the materials of the pack: the mark
  on a carbon tile with round corners, with the rim, highlight and shadow
  every carbon object has. The mark is the branding's cut for small sizes
  (`desktop/branding/boswas-os-mark-flat.svg`, drawn for 47 pixels and
  less), because these icons are mostly drawn small; a large logo (About,
  the login screen) is the branding's own file, not this icon. Its two
  paths (the back arch, the front arch) are copied, path data and fill,
  never redrawn; a group places and scales them. `boswas-install` shows the
  same tile with a lilac download badge. The mark file is a contract with
  `desktop/branding`: the view box `0 0 256 256`, then two `<path>` elements
  and nothing else, each with `d` (absolute commands) and `fill` (`#RRGGBB`)
  only; the generator stops with an error on anything else, and a test
  holds that.
* **Symbolic icons (status, actions).** Line icons: one flat colour,
  strokes of 16 units (1 px at 16 px, 1.5 px at 24 px) with round caps and
  joins and small rounded corners. Filled parts only where they carry
  meaning: a charge level, the source dot of a signal, a starred star, the
  recording dot, the dots of i and ?, the expander triangles. Pearl White
  (`onyx.50`) in `Boswas-Prism` (dark panels) and Carbon Black (`frost.950`)
  in `Boswas-Prism-Light`, the text colours of the two schemes; the two sets
  differ in nothing else. A part that is off (a signal arc, a glyph under
  its slash) is the same colour at 35 % opacity. A charging battery shows a
  bolt that is knocked out of the charge bar where the bar is, and solid
  where it is not (one even-odd path, no mask). Straight lines and box edges
  lie on 8 + 16k units where the drawing allows it, the pixel centres at
  16 px, so that a 1 px line stays sharp there (the caption buttons are
  tested for it).
* **One family with the coloured icons.** A symbolic icon is a control, a
  coloured one an object, and that is told by the line: at any size a
  symbolic line is five times the coloured icon's outline (16 units against
  3), one weight for the whole set (1 px at 16 px, 1.25 px at 20, 1.5 px at
  24). What the two share: round caps and joins everywhere; the corner
  radii (a box of a symbolic icon takes 20, 12 or 6 units by its shorter
  side, the radii of the coloured icons' bodies, inner parts and small
  parts; a pill stays a pill); and the place in the canvas (the ink,
  strokes included, lies within 16 to 240 units, a pixel to spare at 16 px,
  and is centred to half a pixel at 16 px; the tests name the seven icons
  that are not centred and why). A symbolic icon is 12 to 14 px on its
  longer side at 16 px, a coloured one about 15: the difference is kept,
  because scaling the set up by a twelfth would take its lines off the pixel
  centres at 16 px.
* **Self-contained SVG for Qt, resvg and librsvg.** Only `path`, `g` (the
  placed mark), linear and radial gradients in user space (a soft shadow is
  a radial gradient made elliptical by `gradientTransform`), solid fills
  and strokes, `opacity` and `fill-rule`. No `<image>`, external `href`,
  `<script>`, `<text>`, CSS, masks, clip paths, filters, `<use>` or nested
  `<svg>`: a wave is a shape of its own, not a clipped one. Every id is
  prefixed with the file's own name. UTF-8, LF.

### Materials

The colour roles of the pack are the `icon` section of the tokens:

* `icon.materials`: the four materials, each with the tones `pale`,
  `light`, `from`, `to` and `deep`, a `glyph` colour for a symbol drawn on
  it (at least 3:1 against `from` and `to`), an `accent`, the `edge` of its
  outline (carbon: also the `rim`, the lit top of the outline) and its
  `finish` (`soft`, `brushed` or `satin`);
* `icon.hues`: the colours that carry a meaning, with `light`, `from`, `to`,
  `deep`, `glyph` and `accent`. The generator draws with `coral` and `mint`
  only, in the icons named above;
* `icon.light`: the highlight (white, 50 %), the shade under a part and
  where parts overlap (Obsidian, 16 %), the streaks of a brushed face (white,
  at most 20 %), the outline (Carbon Black) and the contact shadow
  (Obsidian, 34 %).

| Material | Tones (`pale`, `light`, `from`, `to`, `deep`) | Symbol | Used for |
|----------|-----------------------------------------------|--------|----------|
| Lilac | `lilac.50` Lilac Mist, `lilac.100` Platinum Lilac, `lilac.200`, `lilac.300` Pastel Indigo, `lilac.400` | Carbon Black | The front of folders, the bag, discs, shields, bubbles, displays, title bars, the planet, badges, keys and lights that carry the meaning |
| Silver (brushed) | `frost.100`, `frost.200` Silver Grey, `frost.300`, `onyx.300`, `frost.500` | Carbon Black | The back of folders, the gear, devices, stands, the trash, the camera, title bars of the Windows family |
| Carbon | `frost.600`, `onyx.600`, `onyx.700` Gunmetal, `frost.950` Carbon Black, `onyx.950` Obsidian | White | The terminal, the calculator, bezels, the chip, the gauge, handles, the note, the tile of the mark; the ink of symbols |
| White | white, white, white, `frost.50` Frost White, `frost.200` | Carbon Black | Paper, pages, keys, window bodies, the cloud, the mouse |

The section also still holds the materials `paper`, `metal` and `glass` and
the hues `azure`, `sky`, `iris`, `sun`, `orchid` and `slate` of the pack
before ADR-0106. The generator no longer draws with them (the tests fail if
a coloured icon does); they stay because other readers of the token file
name them.

The *Colour* column of the table below names the material a design is
mostly drawn in.

### Icons

322 designs, written as 568 files: 360 in `Boswas-Prism/` (84 applications,
19 places, 17 devices, 32 mimetypes, 48 status, 160 actions) and the 208
symbolic icons again in `Boswas-Prism-Light/`. Aliases are separate files
with the same drawing and their own id prefix. This table is printed by
`tools/build_prism.py --table`; the tests check that it matches.

<!-- BEGIN PRISM ICON TABLE -->
| Context | Design | Colour | Drawing | Theme icon names |
|---|---|---|---|---|
| apps | Settings | silver | Brushed silver gear with a lilac ring and a carbon centre. | `preferences-system`, `boswas-control-center` |
| apps | Hardware | carbon | Carbon processor chip with silver pins and a lilac disc with an "i". | `boswas-hardware` |
| apps | Terminal | carbon | Carbon slab with round corners, a white prompt chevron and a lilac cursor. | `utilities-terminal`, `boswas-terminal` |
| apps | File Manager | lilac | Brushed silver folder holding a white sheet, its lilac front with a lighter wave along its top. | `system-file-manager`, `boswas-files` |
| apps | System Monitor | carbon | Carbon gauge with a lilac scale that ends in a coral limit, and a white needle. | `utilities-system-monitor`, `boswas-task-manager` |
| apps | Web Browser | lilac | Lilac planet with a white cap and a carbon ring (Boswas's own web view; not another vendor's browser). | `web-browser` |
| apps | Calculator | carbon | Carbon calculator with a white display, three white keys and one lilac key. | `accessories-calculator`, `boswas-calculator` |
| apps | Text Editor | white | White page with carbon text lines and a lilac pencil writing on it. | `accessories-text-editor`, `boswas-text-editor` |
| apps | Image Viewer | white | Two frames: a white one with lilac mountains and a carbon sun, in front of a silver one. | `boswas-photos`, `preferences-desktop-wallpaper` |
| apps | Document Viewer | lilac | Open book on a lilac cover, a deeper lilac bookmark ribbon. | `boswas-document-viewer` |
| apps | Archive Manager | silver | Brushed silver box with a lilac lid and a carbon zip running down its front. | `utilities-file-archiver`, `boswas-archive-manager` |
| apps | Screenshot | white | A picture (lilac mountains, a carbon sun) inside four carbon selection corners. | `boswas-snipping-tool` |
| apps | Help | lilac | Lilac disc with a wave and a carbon question mark. | `help-browser` |
| apps | Report a Bug | lilac | Lilac beetle with a carbon head, legs, antennae and spots. | `tools-report-bug` |
| apps | Emoji | lilac | Lilac face with carbon eyes and a smile. | `preferences-desktop-emoticons` |
| apps | Network | lilac | Lilac wireless arcs above a carbon dot. | `preferences-system-network` |
| apps | Bluetooth | lilac | Lilac capsule with a wave and a carbon Bluetooth rune. | `preferences-system-bluetooth` |
| apps | Audio | silver | Brushed silver loudspeaker with lilac sound waves. | `preferences-desktop-sound` |
| apps | Display | carbon | Screen: a carbon bezel around a lilac display, on a silver stand. | `preferences-desktop-display`, `preferences-desktop-display-randr` |
| apps | Power | silver | Brushed silver battery with a lilac charge and a carbon lightning bolt. | `preferences-system-power-management` |
| apps | Users | lilac | Two people: a lilac one in front of a silver one. | `preferences-system-users`, `system-users` |
| apps | Storage | silver | Two stacked brushed silver drives with carbon slots and lilac status lights. | `boswas-storage` |
| apps | Personalization | white | White paint palette with dots in the four materials: lilac, silver, carbon and a deeper lilac. | `preferences-desktop-theme-global` |
| apps | Privacy | lilac | Lilac padlock with a wave, a silver shackle and a carbon keyhole. | `preferences-system-privacy`, `preferences-desktop-user-password` |
| apps | Devices | white | White mouse with a lilac scroll wheel. | `preferences-desktop-peripherals`, `preferences-desktop-mouse` |
| apps | Updates | lilac | Two lilac arrows circling a silver download arrow. | `system-software-update` |
| apps | Notifications | lilac | Lilac bell with a wave, a silver knob and a carbon clapper. | `preferences-desktop-notification-bell` |
| apps | Accessibility | lilac | Lilac disc with a wave and a carbon figure with outstretched arms. | `preferences-desktop-accessibility` |
| apps | Keyboard | silver | Brushed silver keyboard with white keys and a lilac space bar. | `preferences-desktop-keyboard` |
| apps | Language and Region | lilac | Lilac speech bubble with a carbon letter A in front of a silver one. | `preferences-desktop-locale` |
| apps | Firewall | silver | Brushed silver brick wall with carbon joints and one lilac brick. | `preferences-security-firewall` |
| apps | Fonts | white | White card with a large carbon A and a small lilac a. | `preferences-desktop-font` |
| apps | Window Management | white | Two overlapping windows: a silver title bar behind, a lilac one in front. | `preferences-system-windows`, `preferences-system-windows-actions` |
| apps | Calendar | white | White calendar page with a lilac header, silver binder rings and one lilac day. | `office-calendar`, `x-office-calendar`, `boswas-calendar` |
| apps | Clock | lilac | Clock: a white face in a lilac rim, carbon hands and a deeper lilac second hand. | `preferences-system-time`, `boswas-clock` |
| apps | Media Player | carbon | Two beamed notes: carbon stems and beam, lilac heads. | `multimedia-player`, `applications-multimedia`, `boswas-media-player` |
| apps | Camera | silver | Brushed silver camera with a lens (a silver ring, carbon glass, a lilac ring), a lilac shutter button. | `camera-photo`, `boswas-camera` |
| apps | Boswas OS | mark | The Boswas OS application icon: the mark (the twin arcs, in the branding's cut for small sizes) on a carbon tile. | `boswas-logo`, `boswas-os`, `start-here`, `start-here-kde`, `start-here-kde-plasma`, `distributor-logo` |
| apps | Boswas Store | lilac | Lilac shopping bag with two waves across its lower part, carbon handles and a carbon download arrow. | `boswas-store` |
| apps | Compatibility Manager | silver | Application window with a silver title bar, the Settings gear in front. | `boswas-compat-manager` |
| apps | Device Agent | carbon | Laptop whose lilac display shows a carbon heartbeat. | `boswas-device-agent` |
| apps | Security Center | lilac | Lilac shield with a wave and a carbon check mark. | `boswas-security-center` |
| apps | Update Center | lilac | Lilac arrow circling a carbon dot (a ring and a dot). | `boswas-update-center` |
| apps | Software Center | lilac | Lilac box with a wave, a white tile and a carbon disc rising out of it. | `boswas-software-center` |
| apps | Install Boswas OS | mark | The Boswas OS application icon (the mark on its carbon tile) with a lilac badge and a download arrow. | `boswas-install` |
| apps | Windows Application | white | Application window with a silver title bar, a lilac sandbox shield. | `boswas-windows-application` |
| apps | Windows Installer | white | Application window with a silver title bar, a lilac badge with a download arrow. | `boswas-windows-installer` |
| apps | Compatibility Status | white | Application window with a silver title bar, a mint badge with a white check mark: it works. | `boswas-compat-status` |
| apps | Repair Application | white | Application window with a silver title bar, a brushed silver wrench in front. | `boswas-repair` |
| apps | Application Sandbox | lilac | Lilac shield with a wave, enclosing an application window. | `boswas-sandbox` |
| apps | Application Policy | silver | Brushed silver clipboard holding a sheet with an application window, a lilac clip. | `boswas-app-policy` |
| apps | Weather | white | White cloud in front of a lilac sun. | `boswas-weather` |
| apps | Boswas Launcher | lilac | Three-by-three grid of lilac application tiles, the centre one carbon. | `boswas-launcher`, `boswas-shell` |
| apps | Lock Screen | carbon | Screen with a lilac display and a white padlock in front of it. | `boswas-lock` |
| apps | Scanner | silver | Flatbed scanner: a silver body, a carbon lid lifted at the back, a lilac scan light, a sheet going in. | `boswas-scanner` |
| apps | Boswas Docs | carbon | Open book on a carbon cover: lines of text on the left page, a lilac question mark on the right. | `boswas-docs` |
| apps | Boswas AI | lilac | The mark of Boswas AI (ADR-0105): four lilac pills laced into a knot of eight lobes, a light pair on a deeper. | `boswas-assistant` |
| apps | Web App | white | Application window with a lilac title bar, a small planet in front (a website as an app). | `boswas-web-app` |
| apps | Reminders | white | White note with three lines, each behind a lilac check box; the first is ticked. | `boswas-reminders` |
| places | Folder | lilac | Folder: brushed silver back with a tab, a white sheet, a lilac front with a lighter wave along its top. | `folder` |
| places | Open Folder | lilac | Open folder: the lilac front leans forward. | `folder-open` |
| places | Home | lilac | Folder with a carbon house. | `user-home` |
| places | Desktop | lilac | Folder with a carbon screen on its stand. | `user-desktop` |
| places | Documents | lilac | Folder with carbon text lines. | `folder-documents` |
| places | Downloads | lilac | Folder with a carbon download arrow. | `folder-download`, `folder-downloads` |
| places | Music | lilac | Folder with a carbon note. | `folder-music`, `folder-sound` |
| places | Pictures | lilac | Folder with carbon mountains and a sun. | `folder-pictures`, `folder-images` |
| places | Videos | lilac | Folder with a carbon play triangle. | `folder-videos`, `folder-video` |
| places | Templates | lilac | Folder with a carbon page layout. | `folder-templates` |
| places | Public | lilac | Folder with three connected carbon share nodes. | `folder-publicshare` |
| places | Network | lilac | Folder with a small carbon network of three nodes. | `network-workgroup` |
| places | Remote Folder | lilac | Folder with a carbon globe. | `folder-remote` |
| places | Trash | silver | Waste bin: brushed silver, with a lid and a handle. | `user-trash` |
| places | Trash (Full) | silver | Waste bin without its lid, crumpled paper in it: a white sheet and a lilac one. | `user-trash-full` |
| devices | Computer | silver | Desktop computer: a screen on its stand beside a silver tower with a lilac power light. | `computer` |
| devices | Laptop | carbon | Laptop: an open carbon lid with a lilac display, a silver base. | `computer-laptop` |
| devices | Display | carbon | Screen: a carbon bezel around a lilac display, on a silver stand. | `video-display` |
| devices | Internal Drive | silver | Internal drive: a silver slab with a deeper front strip, a carbon slot and a lilac status light. | `drive-harddisk` |
| devices | Removable Drive | carbon | External drive: a rounded carbon slab with a white eject symbol and a lilac light. | `drive-removable-media` |
| devices | USB Stick | lilac | USB stick: a silver plug with two carbon contacts, a lilac body with a wave. | `drive-removable-media-usb` |
| devices | Memory Card | carbon | Memory card: a carbon card with a cut corner, silver contacts and a white label with a lilac line. | `media-flash` |
| devices | Disc | silver | Disc: brushed silver with a lilac centre ring, a hole and two lilac reflections. | `media-optical` |
| devices | Phone | carbon | Phone: a carbon body with a lilac display. | `phone` |
| devices | Printer | silver | Printer: paper in the feeder, a silver body with a carbon slot, a printed page in the tray, a lilac light. | `printer` |
| devices | Headphones | carbon | Headphones: a carbon head band and ear cups with lilac cushions. | `audio-headphones` |
| devices | Loudspeaker | carbon | Loudspeaker: a carbon cabinet with a silver tweeter and woofer, a lilac dust cap. | `audio-card` |
| devices | Keyboard | silver | Keyboard: a silver body, two rows of white keys and a lilac space bar. | `input-keyboard` |
| devices | Mouse | white | Mouse: a white body with a button split and a lilac scroll wheel. | `input-mouse` |
| devices | Webcam | carbon | Webcam: a round carbon head on a silver foot, a lens with a lilac ring. | `camera-web` |
| devices | Wired Network | silver | Network socket: a silver plate, a carbon port with lilac contacts. | `network-wired` |
| devices | Wireless Network | silver | Wireless router: a silver body with two carbon antennas, lilac lights and lilac radio waves. | `network-wireless` |
| mimetypes | Text | white | Page with carbon text lines. | `text-plain`, `text-x-generic` |
| mimetypes | Web Page | white | Page with carbon angle brackets and a lilac slash. | `text-html` |
| mimetypes | Script | white | Page with a carbon prompt chevron and a lilac cursor line. | `text-x-script` |
| mimetypes | Image | white | Page with lilac mountains and a carbon sun. | `image-x-generic` |
| mimetypes | Audio | white | Page with two beamed notes: carbon stems, lilac heads. | `audio-x-generic` |
| mimetypes | Video | white | Page with a carbon film frame and a lilac play triangle. | `video-x-generic` |
| mimetypes | PDF Document | white | Page with a lilac heading block and carbon text lines. | `application-pdf` |
| mimetypes | Archive | white | Page with a carbon zip fastener and a lilac pull. | `application-x-archive`, `application-zip`, `application-x-tar`, `application-x-7z-compressed`, `application-x-compressed-tar` |
| mimetypes | Package | white | Page with a lilac parcel, its edges in carbon. | `package-x-generic` |
| mimetypes | Software Package | white | Page with a lilac arrow into an open carbon box. | `application-x-deb` |
| mimetypes | Android Package | white | Page with a carbon phone and a lilac download arrow. | `application-vnd.android.package-archive` |
| mimetypes | Program | white | Page with a lilac gear and a carbon hub. | `application-x-executable` |
| mimetypes | Library | white | Page with three stacked layers: the top one lilac, the others carbon lines. | `application-x-sharedlib` |
| mimetypes | Document | white | Page with a lilac heading and carbon text lines. | `x-office-document` |
| mimetypes | Spreadsheet | white | Page with a carbon table grid, its head row lilac. | `x-office-spreadsheet` |
| mimetypes | Presentation | white | Page with a bar chart: two carbon bars and a taller lilac one. | `x-office-presentation` |
| mimetypes | Font | white | Page with the letters "Aa" drawn as strokes: a carbon A, a lilac a. | `font-x-generic` |
| mimetypes | JSON Data | white | Page with carbon curly braces and two lilac dots. | `application-json` |
| mimetypes | Unknown File | white | Page with a carbon question mark. | `unknown`, `application-octet-stream` |
| mimetypes | Windows Program | white | Page with an application window and a lilac sandbox shield. | `application-x-ms-dos-executable`, `application-x-msdownload`, `application-vnd.microsoft.portable-executable`, `application-x-ms-ne-executable` |
| mimetypes | Windows Installer Package | white | Page with an application window and a lilac badge with a download arrow. | `application-x-msi` |
| mimetypes | Windows Shortcut | white | Page with an application window and a lilac badge with a shortcut arrow. | `application-x-ms-shortcut` |
| mimetypes | Folder | lilac | Folder: brushed silver back with a tab, a white sheet, a lilac front with a lighter wave along its top. | `inode-directory` |
| status | Wireless Signal: None | symbolic | Wireless fan (dot and three arcs), all parts dimmed. | `network-wireless-signal-none-symbolic` |
| status | Wireless Signal: Weak | symbolic | Wireless fan (dot and three arcs), only the dot lit. | `network-wireless-signal-weak-symbolic` |
| status | Wireless Signal: Ok | symbolic | Wireless fan (dot and three arcs), dot and one arc lit. | `network-wireless-signal-ok-symbolic` |
| status | Wireless Signal: Good | symbolic | Wireless fan (dot and three arcs), dot and two arcs lit. | `network-wireless-signal-good-symbolic` |
| status | Wireless Signal: Excellent | symbolic | Wireless fan (dot and three arcs), all parts lit. | `network-wireless-signal-excellent-symbolic` |
| status | Wireless Off | symbolic | Wireless fan dimmed under a slash. | `network-wireless-offline-symbolic` |
| status | Wired Network | symbolic | Three connected network sockets. | `network-wired-symbolic` |
| status | Network Offline | symbolic | Network sockets dimmed under a slash. | `network-offline-symbolic` |
| status | Volume: Muted | symbolic | Speaker with a cross. | `audio-volume-muted-symbolic` |
| status | Volume: Low | symbolic | Speaker with three sound waves, one lit. | `audio-volume-low-symbolic` |
| status | Volume: Medium | symbolic | Speaker with three sound waves, two lit. | `audio-volume-medium-symbolic` |
| status | Volume: High | symbolic | Speaker with three sound waves, all lit. | `audio-volume-high-symbolic` |
| status | Battery: Empty | symbolic | Battery, empty. | `battery-empty-symbolic` |
| status | Battery: Caution | symbolic | Battery, nearly empty. | `battery-caution-symbolic` |
| status | Battery: Low | symbolic | Battery, a quarter full. | `battery-low-symbolic` |
| status | Battery: Good | symbolic | Battery, mostly full. | `battery-good-symbolic` |
| status | Battery: Full | symbolic | Battery, full. | `battery-full-symbolic` |
| status | Battery: Empty, Charging | symbolic | Battery, empty, with a charging bolt. | `battery-empty-charging-symbolic` |
| status | Battery: Caution, Charging | symbolic | Battery, nearly empty, with a charging bolt. | `battery-caution-charging-symbolic` |
| status | Battery: Low, Charging | symbolic | Battery, a quarter full, with a charging bolt. | `battery-low-charging-symbolic` |
| status | Battery: Good, Charging | symbolic | Battery, mostly full, with a charging bolt. | `battery-good-charging-symbolic` |
| status | Battery: Full, Charging | symbolic | Battery, full, with a charging bolt. | `battery-full-charging-symbolic` |
| status | Bluetooth On | symbolic | Bluetooth rune. | `bluetooth-active-symbolic` |
| status | Bluetooth Off | symbolic | Bluetooth rune dimmed under a slash. | `bluetooth-disabled-symbolic` |
| status | Notifications | symbolic | Bell. | `notification-symbolic` |
| status | Notifications Off | symbolic | Bell dimmed under a slash. | `notification-disabled-symbolic` |
| status | Warning | symbolic | Triangle with an exclamation mark. | `dialog-warning-symbolic` |
| status | Error | symbolic | Ring with a cross. | `dialog-error-symbolic` |
| status | Information | symbolic | Ring with the letter i. | `dialog-information-symbolic` |
| status | Password | symbolic | Key. | `dialog-password-symbolic` |
| status | Secure | symbolic | Shield with a check mark. | `security-high-symbolic` |
| status | Caps Lock | symbolic | Up arrow with a bar below. | `caps-lock-symbolic` |
| status | User | symbolic | Person: head and shoulders. | `avatar-default-symbolic` |
| status | Brightness | symbolic | Sun with eight rays. | `display-brightness-symbolic` |
| status | Night Light | symbolic | Crescent moon with two stars. | `night-light-symbolic` |
| status | Airplane Mode | symbolic | Airplane seen from above. | `airplane-mode-symbolic` |
| status | Wireless Network | symbolic | Wireless fan (dot and three arcs), all parts lit. | `network-wireless-symbolic` |
| status | VPN | symbolic | Shield with a keyhole. | `network-vpn-symbolic` |
| status | Microphone | symbolic | Microphone. | `audio-input-microphone-symbolic` |
| status | Microphone Off | symbolic | Microphone dimmed under a slash. | `microphone-sensitivity-muted-symbolic` |
| status | Headphones | symbolic | Headphones. | `audio-headphones-symbolic` |
| status | No Battery | symbolic | Battery outline under a slash. | `battery-missing-symbolic` |
| status | Question | symbolic | Ring with a question mark. | `dialog-question-symbolic` |
| status | Power Saver | symbolic | Leaf: the power saver profile. | `power-profile-power-saver-symbolic` |
| status | Balanced | symbolic | Gauge with its needle in the middle: the balanced profile. | `power-profile-balanced-symbolic` |
| status | Performance | symbolic | Lightning bolt: the performance profile. | `power-profile-performance-symbolic` |
| status | Update Available | symbolic | Ring with an arrow pointing up. | `software-update-available-symbolic` |
| status | Default | symbolic | Ring with a check mark. | `emblem-default-symbolic` |
| actions | Close Window | symbolic | Cross. | `window-close-symbolic` |
| actions | Maximize Window | symbolic | Square. | `window-maximize-symbolic` |
| actions | Minimize Window | symbolic | Horizontal line. | `window-minimize-symbolic` |
| actions | Restore Window | symbolic | Square in front of a second one. | `window-restore-symbolic` |
| actions | Search | symbolic | Magnifying glass. | `system-search-symbolic` |
| actions | All Applications | symbolic | Three-by-three grid of small filled squares. | `view-app-grid-symbolic` |
| actions | Lock Screen | symbolic | Padlock. | `system-lock-screen-symbolic` |
| actions | Shut Down | symbolic | Power symbol: broken ring with a vertical line. | `system-shutdown-symbolic` |
| actions | Restart | symbolic | Circular arrow. | `system-reboot-symbolic` |
| actions | Log Out | symbolic | Door frame with an arrow leaving it. | `system-log-out-symbolic` |
| actions | Sleep | symbolic | Crescent moon. | `system-suspend-symbolic` |
| actions | Next | symbolic | Chevron pointing right. | `go-next-symbolic` |
| actions | Previous | symbolic | Chevron pointing left. | `go-previous-symbolic` |
| actions | Up | symbolic | Chevron pointing up. | `go-up-symbolic` |
| actions | Down | symbolic | Chevron pointing down. | `go-down-symbolic` |
| actions | Menu | symbolic | Three horizontal lines. | `open-menu-symbolic` |
| actions | Add | symbolic | Plus. | `list-add-symbolic` |
| actions | Remove | symbolic | Minus. | `list-remove-symbolic` |
| actions | Delete | symbolic | Waste bin. | `edit-delete-symbolic` |
| actions | Done | symbolic | Check mark. | `emblem-ok-symbolic` |
| actions | Refresh | symbolic | Two arrows chasing each other around a circle. | `view-refresh-symbolic` |
| actions | Open | symbolic | Open folder. | `document-open-symbolic` |
| actions | Settings | symbolic | Gear. | `preferences-system-symbolic` |
| actions | Expand | symbolic | Filled triangle pointing down. | `pan-down-symbolic` |
| actions | Collapse | symbolic | Filled triangle pointing up. | `pan-up-symbolic` |
| actions | Show | symbolic | Eye. | `eye-open-symbolic` |
| actions | Hide | symbolic | Eye dimmed under a slash. | `eye-closed-symbolic` |
| actions | Play | symbolic | Triangle pointing right. | `media-playback-start-symbolic` |
| actions | Pause | symbolic | Two upright bars. | `media-playback-pause-symbolic` |
| actions | Stop | symbolic | Square. | `media-playback-stop-symbolic` |
| actions | Record | symbolic | Filled disc. | `media-record-symbolic` |
| actions | Next Track | symbolic | Triangle pointing right against a bar. | `media-skip-forward-symbolic` |
| actions | Previous Track | symbolic | Triangle pointing left against a bar. | `media-skip-backward-symbolic` |
| actions | Fast Forward | symbolic | Two triangles pointing right. | `media-seek-forward-symbolic` |
| actions | Rewind | symbolic | Two triangles pointing left. | `media-seek-backward-symbolic` |
| actions | Eject | symbolic | Triangle pointing up above a bar. | `media-eject-symbolic` |
| actions | Shuffle | symbolic | Two arrows crossing each other. | `media-playlist-shuffle-symbolic` |
| actions | Repeat | symbolic | Two arrows following each other around a loop. | `media-playlist-repeat-symbolic` |
| actions | Task View | symbolic | Two overlapping windows. | `view-task-symbolic` |
| actions | Selected | symbolic | Check mark. | `object-select-symbolic` |
| actions | Copy | symbolic | Sheet in front of a second one. | `edit-copy-symbolic` |
| actions | Cut | symbolic | Scissors. | `edit-cut-symbolic` |
| actions | Paste | symbolic | Clipboard. | `edit-paste-symbolic` |
| actions | Undo | symbolic | Arrow turning back to the left. | `edit-undo-symbolic` |
| actions | Redo | symbolic | Arrow turning forward to the right. | `edit-redo-symbolic` |
| actions | Clear | symbolic | Backspace key: a tag pointing left with a cross. | `edit-clear-symbolic` |
| actions | Find | symbolic | Magnifying glass. | `edit-find-symbolic` |
| actions | New Document | symbolic | Sheet with a folded corner. | `document-new-symbolic` |
| actions | Save | symbolic | Floppy disk. | `document-save-symbolic` |
| actions | Print | symbolic | Printer with paper in and out. | `document-print-symbolic` |
| actions | Edit | symbolic | Pencil. | `document-edit-symbolic` |
| actions | Folder | symbolic | Folder outline. | `folder-symbolic` |
| actions | New Folder | symbolic | Folder outline with a plus. | `folder-new-symbolic` |
| actions | Home | symbolic | House. | `go-home-symbolic` |
| actions | Home Folder | symbolic | House. | `user-home-symbolic` |
| actions | Trash | symbolic | Waste bin. | `user-trash-symbolic` |
| actions | Downloads | symbolic | Arrow pointing down into a tray. | `folder-download-symbolic` |
| actions | Upload | symbolic | Arrow pointing up out of a tray. | `document-send-symbolic` |
| actions | List View | symbolic | Three lines with bullets. | `view-list-symbolic` |
| actions | Grid View | symbolic | Two-by-two grid of squares. | `view-grid-symbolic` |
| actions | Zoom In | symbolic | Magnifying glass with a plus. | `zoom-in-symbolic` |
| actions | Zoom Out | symbolic | Magnifying glass with a minus. | `zoom-out-symbolic` |
| actions | Full Screen | symbolic | Four corners pointing outwards. | `view-fullscreen-symbolic` |
| actions | Leave Full Screen | symbolic | Four corners pointing inwards. | `view-restore-symbolic` |
| actions | Pin | symbolic | Pushpin. | `view-pin-symbolic` |
| actions | More | symbolic | Three dots in a column. | `view-more-symbolic` |
| actions | More Options | symbolic | Three dots in a row. | `view-more-horizontal-symbolic` |
| actions | Help | symbolic | Ring with a question mark. | `help-browser-symbolic` |
| actions | About | symbolic | Ring with the letter i. | `help-about-symbolic` |
| actions | Favourite | symbolic | Five-pointed star, filled. | `starred-symbolic` |
| actions | Not a Favourite | symbolic | Five-pointed star, outlined. | `non-starred-symbolic` |
| actions | Location | symbolic | Map pin. | `mark-location-symbolic` |
| actions | Bookmarks | symbolic | Ribbon. | `user-bookmarks-symbolic` |
| actions | Side Pane | symbolic | Window with a side pane. | `sidebar-show-symbolic` |
| actions | Sort Ascending | symbolic | Three lines growing longer downwards. | `view-sort-ascending-symbolic` |
| actions | Sort Descending | symbolic | Three lines growing shorter downwards. | `view-sort-descending-symbolic` |
| actions | Mail | symbolic | Envelope. | `mail-unread-symbolic` |
| actions | Unlocked | symbolic | Padlock with an open shackle. | `changes-allow-symbolic` |
| actions | Locked | symbolic | Padlock. | `changes-prevent-symbolic` |
| actions | New Tab | symbolic | Plus. | `tab-new-symbolic` |
| actions | Camera | symbolic | Photo camera. | `camera-photo-symbolic` |
| actions | Video Camera | symbolic | Video camera. | `camera-video-symbolic` |
| actions | Picture | symbolic | Framed picture: hills and a sun. | `image-x-generic-symbolic` |
| actions | Clock | symbolic | Clock face with two hands. | `preferences-system-time-symbolic` |
| actions | Calendar | symbolic | Calendar sheet with two rings. | `x-office-calendar-symbolic` |
| actions | Accessibility | symbolic | Person with open arms in a ring. | `preferences-desktop-accessibility-symbolic` |
| actions | Keyboard | symbolic | Keyboard. | `input-keyboard-symbolic` |
| actions | Mouse | symbolic | Mouse. | `input-mouse-symbolic` |
| actions | Display | symbolic | Monitor on a stand. | `video-display-symbolic` |
| actions | Drive | symbolic | Drive with an activity light. | `drive-harddisk-symbolic` |
| actions | Removable Drive | symbolic | USB stick. | `drive-removable-media-symbolic` |
| actions | Recent | symbolic | Clock hands inside an arrow turning back. | `document-open-recent-symbolic` |
| actions | Rotate Right | symbolic | Sheet with an arrow turning clockwise. | `object-rotate-right-symbolic` |
| actions | Rotate Left | symbolic | Sheet with an arrow turning anticlockwise. | `object-rotate-left-symbolic` |
| actions | Flip Horizontally | symbolic | Two triangles mirrored at an upright line, one filled. | `object-flip-horizontal-symbolic` |
| actions | Flip Vertically | symbolic | Two triangles mirrored at a level line, one filled. | `object-flip-vertical-symbolic` |
| actions | Zoom to Fit | symbolic | Picture inside four corners. | `zoom-fit-best-symbolic` |
| actions | Actual Size | symbolic | The figures 1:1. | `zoom-original-symbolic` |
| actions | Save As | symbolic | Floppy disk with a pencil. | `document-save-as-symbolic` |
| actions | Select All | symbolic | Square inside four corners. | `edit-select-all-symbolic` |
| actions | Touchpad | symbolic | Touchpad with its two buttons. | `input-touchpad-symbolic` |
| actions | Success | symbolic | Ring with a check mark. | `dialog-positive-symbolic` |
| actions | Extract | symbolic | Arrow rising out of an open box. | `archive-extract-symbolic` |
| actions | Add to Archive | symbolic | Arrow going down into an open box. | `archive-insert-symbolic` |
| actions | Properties | symbolic | Sheet with the letter i. | `document-properties-symbolic` |
| actions | Preview | symbolic | Sheet under a magnifying glass. | `document-preview-symbolic` |
| actions | Text Document | symbolic | Sheet with three lines of text. | `text-x-generic-symbolic` |
| actions | Log | symbolic | Sheet with three lines of text. | `text-x-log-symbolic` |
| actions | Log Viewer | symbolic | Sheet with three lines of text. | `utilities-log-viewer-symbolic` |
| actions | Clear History | symbolic | Arrow turning back around a cross. | `edit-clear-history-symbolic` |
| actions | Cancel | symbolic | Ring with a cross. | `process-stop-symbolic` |
| actions | Run | symbolic | Ring with a play triangle. | `system-run-symbolic` |
| actions | Install | symbolic | Arrow pointing down into a tray. | `run-install-symbolic` |
| actions | Install Software | symbolic | Arrow pointing down into a tray. | `system-software-install-symbolic` |
| actions | Details View | symbolic | Three rows, each with a short and a long cell. | `view-list-details-symbolic` |
| actions | Light | symbolic | Sun with eight rays. | `weather-clear-symbolic` |
| actions | Dark | symbolic | Crescent moon. | `weather-clear-night-symbolic` |
| actions | Keep on Top | symbolic | Pushpin. | `window-pin-symbolic` |
| actions | Flash | symbolic | Lightning bolt. | `camera-flash-symbolic` |
| actions | Switch Camera | symbolic | Camera with two arrows turning inside it. | `camera-switch-symbolic` |
| actions | Timer | symbolic | Stopwatch: a dial with a crown and one hand. | `timer-symbolic` |
| actions | Stopwatch | symbolic | Stopwatch: a dial with a crown and one hand. | `stopwatch-symbolic` |
| actions | Countdown | symbolic | Hourglass. | `hourglass-symbolic` |
| actions | Alarm | symbolic | Alarm clock: a dial with two bells and two feet. | `alarm-symbolic` |
| actions | World | symbolic | Globe with the equator and one meridian. | `globe-symbolic` |
| actions | Focus | symbolic | Target: two rings around a dot. | `focus-symbolic` |
| actions | Flag | symbolic | Flag on a pole. | `flag-symbolic` |
| actions | Torch | symbolic | Hand torch, lit. | `torch-symbolic` |
| actions | Repeat One | symbolic | The repeat loop around the figure 1. | `media-playlist-repeat-song-symbolic` |
| actions | Playlist | symbolic | Three lines of a list and a play triangle. | `playlist-symbolic` |
| actions | Music | symbolic | Two joined notes. | `audio-x-generic-symbolic` |
| actions | Video | symbolic | Frame of film with a play triangle. | `video-x-generic-symbolic` |
| actions | Mini Player | symbolic | Window with a smaller, filled one in its corner. | `view-dual-symbolic` |
| actions | Performance | symbolic | Frame with a pulse line: activity over time. | `utilities-system-monitor-symbolic` |
| actions | Services | symbolic | Three sheets lying on each other. | `view-layers-symbolic` |
| actions | Game Controller | symbolic | Game controller. | `input-gaming-symbolic` |
| actions | Tablet | symbolic | Drawing tablet with a pen resting on it. | `input-tablet-symbolic` |
| actions | Partly Cloudy | symbolic | Sun with rays behind a cloud to its lower right. | `weather-few-clouds-symbolic` |
| actions | Partly Cloudy at Night | symbolic | Crescent moon behind a cloud to its lower right. | `weather-few-clouds-night-symbolic` |
| actions | Overcast | symbolic | Filled cloud. | `weather-overcast-symbolic` |
| actions | Cloudy | symbolic | Cloud outline. | `weather-clouds-symbolic` |
| actions | Fog | symbolic | Cloud over two lines of mist. | `weather-fog-symbolic` |
| actions | Drizzle | symbolic | Cloud with three short drops under it. | `weather-showers-scattered-symbolic` |
| actions | Rain | symbolic | Cloud with three lines of rain under it. | `weather-showers-symbolic` |
| actions | Snow | symbolic | Cloud with three snowflakes under it. | `weather-snow-symbolic` |
| actions | Thunderstorm | symbolic | Cloud with a lightning bolt under it. | `weather-storm-symbolic` |
| actions | Wind | symbolic | Three lines of wind, two ending in a curl. | `weather-windy-symbolic` |
| actions | Humidity | symbolic | Water drop with a highlight. | `weather-humidity-symbolic` |
| actions | Pressure | symbolic | Gauge with its needle in the middle. | `weather-pressure-symbolic` |
| actions | Sunrise | symbolic | Half a sun on the horizon, an arrow up under it. | `daytime-sunrise-symbolic` |
| actions | Sunset | symbolic | Half a sun on the horizon, an arrow down under it. | `daytime-sunset-symbolic` |
| actions | Temperature | symbolic | Thermometer with its bulb filled. | `temperature-symbolic` |
| actions | New Snip | symbolic | Viewfinder corners around a dot. | `screenshot-symbolic` |
| actions | Pen | symbolic | Pencil, tip to the lower left. | `draw-freehand-symbolic` |
| actions | Highlighter | symbolic | Highlighter with a chisel tip over a line. | `draw-highlight-symbolic` |
| actions | Eraser | symbolic | Eraser block on a line. | `draw-eraser-symbolic` |
| actions | Crop | symbolic | Two crossing right angles. | `transform-crop-symbolic` |
| actions | Arrow | symbolic | Diagonal arrow pointing up and to the right. | `draw-arrow-symbolic` |
| actions | Rectangle | symbolic | Rounded rectangle outline. | `draw-rectangle-symbolic` |
| actions | Text | symbolic | Capital T. | `draw-text-symbolic` |
<!-- END PRISM ICON TABLE -->

Notes on names:

* **Only Boswas and generic names.** An application icon is named
  `boswas-*` (a Boswas program or a Boswas settings page: `boswas-hardware`
  is the Hardware and Drivers page) or is a generic name of the icon naming
  specification and the desktops (`utilities-terminal`, `web-browser`,
  `accessories-calculator`, `system-file-manager`, `multimedia-player`,
  `office-calendar`, the `preferences-*` names, ...): what the
  specification gives the desktop itself, and what a desktop entry without
  an icon of its own asks the theme for. The distributor logo slots
  (`start-here`, `start-here-kde`, `start-here-kde-plasma`,
  `distributor-logo`) show the Boswas OS application icon.
* **Every Boswas application has a name of its own.** Beside the generic
  name its desktop entry asks for today, each application of
  `packages/boswas-apps` has a `boswas-*` name with the same drawing:
  `boswas-calculator`, `boswas-text-editor`, `boswas-task-manager`,
  `boswas-archive-manager`, `boswas-calendar`, `boswas-clock`,
  `boswas-media-player`, `boswas-camera`; `boswas-reminders` has a drawing
  of its own. `boswas-control-center` and `preferences-system` are one
  drawing, the Settings gear of the reference sheet.
* **Native desktop.** `boswas-launcher` (`boswas-shell`), `boswas-lock`,
  `boswas-files` and `boswas-terminal` are the names of the native shell;
  `boswas-photos`, `boswas-document-viewer`, `boswas-snipping-tool` and
  `boswas-weather` are the names the Boswas applications ask for.
  The shell loads the symbolic icons by the names in the table, from
  `scalable/status` and `scalable/actions`.
* **Folders.** `folder-downloads`, `folder-images`, `folder-video` and
  `folder-sound` are the names KDE's file manager asks for;
  `inode-directory` is the folder as a mimetype.
* **Windows programs.** The program page is installed under all four names
  that shared-mime-info and KDE use for `.exe` files. These are file types
  (a MIME type is named by who registered the format), not programs.

### Other applications' icons

The pack draws Boswas's own applications and the system's places, devices,
file types, statuses and actions. It never draws another vendor's
application:

* **No name of another program.** No file of either theme, no alias in the
  generator's lists and no link is named after a program that is not
  Boswas's: not its icon name (`firefox-esr`, `chromium`, `thunderbird`,
  `libreoffice-writer`, `gimp`, `vlc`, `steam`, `htop`, `gvim`, `wine`),
  not a reverse-DNS desktop file id (`org.mozilla.firefox`,
  `org.kde.dolphin`, `org.gnome.Nautilus`), not a name with a vendor's or a
  desktop's word in it. The tests hold three things: the pack holds exactly
  the names written in `REQUIRED` (a new name, an alias as much as a
  design, fails until it is added there); no name is in `THIRD_PARTY` or
  holds a word of `VENDOR_WORDS`; and there are no links.
* **A program's own icon wins.** An application that is not a Boswas
  program keeps the icon it installs into `hicolor`, even where Breeze draws
  its own version of it (Breeze draws VLC, GIMP, LibreOffice, Kate, Okular,
  Wine and many more). That is why `hicolor` comes first in `Inherits`: the
  icon theme specification looks a name up in the theme, then in each theme
  it inherits in the order listed (depth first), then in `hicolor`, and
  takes it from the first theme that has it. So a name resolves to the
  Boswas Prism drawing, else the application's own icon, else Breeze Dark
  (Breeze on light panels), else Adwaita. The generic action and status
  icons that Prism does not draw still come from Breeze, because
  applications do not install those into `hicolor`. GTK follows this order.
  Qt's own icon loader (`QIconLoader`, checked with Qt 6.12) and KDE's
  `KIconLoader` always search `hicolor` last, whatever its place in
  `Inherits`: in Qt programs Breeze's drawing still wins for the names
  Breeze draws.
* **Generic names.** A program whose desktop entry asks for a generic name
  (`Icon=utilities-terminal`, `Icon=accessories-calculator`) has no icon of
  its own: it asks the theme for the desktop's, and gets Boswas's drawing
  of that name, as it would get Breeze's. What the pack cannot prevent: a
  package that installs its own picture into `hicolor` under a generic name
  the pack draws would be hidden by the pack's drawing, because the theme
  comes before `hicolor`. No package of the image does (checked against
  the package lists: Firefox ESR, Thunderbird, Chromium, LibreOffice,
  pavucontrol-qt, htop, Vim, Wine, CUPS, Orca and Fcitx all use names of
  their own or names the pack does not draw); this is by reading, not by
  looking at an installed system.

`tests/test_prism.py` resolves names through the installed `index.theme`
files the way the specification does, next to stand-ins for `hicolor`,
Breeze, Breeze Dark and Adwaita: every name of `THIRD_PARTY` resolves to
the program's own file in `hicolor`.

### Regenerating

The generator needs Python 3 (standard library only) and reads
`desktop/ui/tokens.json` and `desktop/branding/boswas-os-mark-flat.svg`:

```sh
python3 desktop/icons/tools/build_prism.py          # rewrite both Prism themes
python3 desktop/icons/tools/build_prism.py --check  # exit 1 if the committed icons are stale
python3 desktop/icons/tools/build_prism.py --table  # print the table above
```

It is deterministic and removes SVGs it no longer generates. Re-run it after
changing a drawing, a token or the mark, and commit the regenerated files;
the tests fail when they are stale.

### Adding an icon

1. Write a drawing function in `tools/build_prism.py` with a one-line
   docstring describing the drawing. Return a list of elements. Coloured
   icons start with `shadow(...)` (under the object's bottom edge) and are
   built from parts in the four materials; draw at any size on the 256
   grid, `fit()` scales the object to fill the square (add the function to
   `FIT` with `ROUND` or `SQUARE` for a round object or one that fills a
   square box):
   * `obj(d, material, tier)`: a raised part (its face, the highlight along
     its top edge, the shade along its bottom edge, its outline);
     `waves=[wave(d2, material, tier2, d)]` puts a wave across it
     (`wave_rr`, `wave_disc` and `swell` make the shapes);
   * `small(d, material)`: a small part (a key, a light): face and outline;
   * `soft(d, material)`: a shape with softened corners; `bar(d, material,
     width)`: a line with an outline. A carbon line that is not on a face
     has to be a `bar`, or it is lost on a dark panel;
   * `part(...)` (the face alone), `shade(d)` (the shade under an
     overlapping part), `ink(material)` (the colour of a symbol on it), and
     the shared objects (`folder`, `page`, `window`, `screen`, `disc`,
     `badge`, `padlock`, `planet`, `note`, `pencil`).
   A material is `lilac`, `silver`, `carbon` or `white`; a tier is `pale`,
   `light`, `body` or `deep`. Symbolic icons use `y_s` (a 16-unit line),
   `y_f` (a filled part) and `y_fs` (a filled part with rounded corners).
2. Add a row to the list of its context (`APP_ICONS`, `FOLDER_ICONS`,
   `DEVICE_ICONS`, `MIME_ICONS`, `STATUS_ICONS`, `ACTION_ICONS` and the
   other symbolic lists) with the material it is mostly drawn in.
3. Run the generator, render a contact sheet (below) and look at the icon
   at 256, 64, 32, 24 and 16 px next to its neighbours, on dark and on
   light.
4. Paste the new `--table` output between the markers above, add the name
   to `REQUIRED` in `tests/test_prism.py` (an application name that is not
   `boswas-*` also to `GENERIC_APPS`, and only if it is a generic name,
   never another program's), and run the tests.

### Previewing

```sh
python3 desktop/icons/tools/contact_sheet.py /tmp/prism.png --prism
python3 desktop/icons/tools/contact_sheet.py /tmp/prism-apps.png --prism --contexts apps --sizes 256,48,32,16
python3 desktop/icons/tools/contact_sheet.py /tmp/prism-some.png --prism --names boswas-files,boswas-terminal
python3 desktop/icons/tools/contact_sheet.py /tmp/prism-symbolic-light.png --prism --light \
    --contexts status,actions --sizes 64,24,16
```

`--light` puts the sheet on a light background and takes the symbolic icons
from `Boswas-Prism-Light/`; `--names` shows only the named icons (aliases
included), in the order given; `--theme DIR` shows the output of
`build_prism.py --output` instead of the committed themes. The sheet is
rendered with `rsvg-convert`, or, where that is not installed, with Qt
(PySide6), which draws each icon at its exact size; `--renderer` names one.

### Installing

```sh
sh desktop/icons/install.sh "$DESTDIR" prism   # Boswas-Prism and Boswas-Prism-Light
sh desktop/icons/install.sh "$DESTDIR" all     # both packs
```

Files are installed 0644, directories 0755, icons as real files. It builds
no icon cache: `dh_icons` (or `gtk-update-icon-cache` in the package
scripts) does that. Select the theme with `Theme=Boswas-Prism` in the
`[Icons]` group of `kdeglobals`. Without a pack name `install.sh` installs
only the legacy pack, as it always did.

### Tests

`tests/test_prism.py` checks that the pack holds exactly the listed names,
in both installed themes, and that none is another program's; that every
SVG parses, has the 256 viewBox, is self-contained and uses only the
elements above, with every gradient in user space; that every colour is a
token (or the mark's own, in the icons that show the mark); that the four
materials run from pale to deep, keep a symbol readable and that a dark
part's outline is lighter than its face; that a coloured icon is drawn in
the four materials only, another hue appearing only in the icons listed
with the meaning it carries; that no coloured icon has a tile, that every
object stands on a contact shadow that fades out, that every face is lit
from the top, every highlight fades out downwards and every shade under a
part upwards; that every icon has an outline and none is wider than 1 px at
64 px or thinner than a third of that; that every object fills 88 to 94 % of its square on its longer side,
centred, with a low shadow inside the canvas; that the eight icons of the
reference sheet are drawn in the materials the sheet shows; that the logo
icons carry the mark's two paths unchanged, centred on a carbon tile, and
that the generator refuses a mark file that breaks the contract; that
symbolic icons have one colour, lines of 16 units with round caps and
joins, and differ between the themes only in the colour; that their ink
lies inside the canvas and is centred, and that their boxes have the corner
radii of the coloured icons; that the caption buttons are sharp at 16 px; that aliases match their design; that both
`index.theme` files are valid and inherit `hicolor` first; that, resolved
the way the icon theme specification says, an application's own icon wins
over Breeze's drawing of it, the pack's icons win over both and the generic
action icons come from Breeze (Breeze Dark on dark panels); that
`install.sh` installs real files with the right modes; that the table above
is current; and that the committed SVGs match a fresh run of the generator
byte for byte.

What the tests do not see is whether an icon looks right: that is looked
at on contact sheets (see *Previewing*), at every size from 256 to 16 px,
on a dark and on a light background.

## Boswas (the earlier pack)

Two icon themes with the same icons:

| Theme | Directory | Inherits | Used with |
|-------|-----------|----------|-----------|
| Boswas | `Boswas/` | `hicolor,breeze-dark,breeze` | Dark panels |
| Boswas Light | `Boswas-Light/` | `hicolor,breeze` | Light panels, so symbolic tray icons fall back to dark-on-light Breeze |

The pack of the first Boswas look (navy tiles, silver line art, one gold
accent), kept installed under its names because the image's checks and the
package tests name the two themes. Since the redesign of ADR-0106 every icon
pack Boswas ships is drawn in one style, so this pack has **no drawings of
its own**: each of its icons is the Boswas Prism drawing of the same name,
written by `tools/build_icons.py` with the function Prism's generator draws
it with. A file here and the Prism file of the same name differ in the
generator's header line and in nothing else; a test holds that. Change a
drawing in `tools/build_prism.py`, run both generators, and both packs
change.

What is left of the pack is its list of names: Boswas programs, generic
application names, settings categories and the Windows file types (the
names it always had, less the other vendors' ones). It draws no places, no
devices and no symbolic icons: with these themes those come from Breeze
through `Inherits`, and another vendor's application shows its own icon
(`hicolor` comes first, as in Boswas Prism).

So the pack now holds nothing that Boswas Prism does not hold, and a person
who chooses it gets Prism's application icons with Breeze's folders, devices
and symbolic icons. Whether the two themes stay (as themes that only inherit
Boswas Prism) or leave the image is an open decision; until it is taken they
are installed as they are.

### Files

| Path | What it is |
|------|------------|
| `tools/build_icons.py` | The generator: the pack's list of names (`NAMES`); the drawings are `build_prism.py`'s |
| `Boswas/scalable/apps/*.svg`, `Boswas/scalable/mimetypes/*.svg` | Generated icons (committed; do not edit by hand) |
| `Boswas/index.theme`, `Boswas-Light/index.theme` | Theme descriptions |
| `install.sh` | Installs both themes into a `DESTDIR` |
| `tools/contact_sheet.py` | Renders a review sheet of all icons |
| `tests/test_icons.py` | Unit tests (standard library only) |

`Boswas-Light/` holds only its `index.theme`: `install.sh` copies the icons
from `Boswas/` into both themes as real files (no symlinks).

Gone with ADR-0106: the old drawings (the navy tile, the silver glyphs, the
gold accent), their palette, and `tools/legacy-mark.svg`, the traced gold
and silver mark that only this pack's logo icons still drew. The logo icons
are Prism's now (the twin arcs on a carbon tile).

### Icons

59 designs, written as 86 files (aliases are separate files with the same
drawing and their own id prefix). This table is printed by
`tools/build_icons.py --table`; the tests check that it matches.

<!-- BEGIN ICON TABLE -->
| Design | Drawing (Boswas Prism's) | Theme icon names |
|---|---|---|
| Settings | Brushed silver gear with a lilac ring and a carbon centre. | `preferences-system`, `boswas-control-center` |
| Hardware | Carbon processor chip with silver pins and a lilac disc with an "i". | `boswas-hardware` |
| Terminal | Carbon slab with round corners, a white prompt chevron and a lilac cursor. | `utilities-terminal`, `boswas-terminal` |
| File Manager | Brushed silver folder holding a white sheet, its lilac front with a lighter wave along its top. | `system-file-manager`, `boswas-files` |
| System Monitor | Carbon gauge with a lilac scale that ends in a coral limit, and a white needle. | `utilities-system-monitor`, `boswas-task-manager` |
| Web Browser | Lilac planet with a white cap and a carbon ring (Boswas's own web view; not another vendor's browser). | `web-browser` |
| Calculator | Carbon calculator with a white display, three white keys and one lilac key. | `accessories-calculator`, `boswas-calculator` |
| Text Editor | White page with carbon text lines and a lilac pencil writing on it. | `accessories-text-editor`, `boswas-text-editor` |
| Image Viewer | Two frames: a white one with lilac mountains and a carbon sun, in front of a silver one. | `boswas-photos`, `preferences-desktop-wallpaper` |
| Document Viewer | Open book on a lilac cover, a deeper lilac bookmark ribbon. | `boswas-document-viewer` |
| Archive Manager | Brushed silver box with a lilac lid and a carbon zip running down its front. | `utilities-file-archiver`, `boswas-archive-manager` |
| Screenshot | A picture (lilac mountains, a carbon sun) inside four carbon selection corners. | `boswas-snipping-tool` |
| Help | Lilac disc with a wave and a carbon question mark. | `help-browser` |
| Report a Bug | Lilac beetle with a carbon head, legs, antennae and spots. | `tools-report-bug` |
| Emoji | Lilac face with carbon eyes and a smile. | `preferences-desktop-emoticons` |
| Network | Lilac wireless arcs above a carbon dot. | `preferences-system-network` |
| Bluetooth | Lilac capsule with a wave and a carbon Bluetooth rune. | `preferences-system-bluetooth` |
| Audio | Brushed silver loudspeaker with lilac sound waves. | `preferences-desktop-sound` |
| Display | Screen: a carbon bezel around a lilac display, on a silver stand. | `preferences-desktop-display`, `preferences-desktop-display-randr` |
| Power | Brushed silver battery with a lilac charge and a carbon lightning bolt. | `preferences-system-power-management` |
| Users | Two people: a lilac one in front of a silver one. | `preferences-system-users`, `system-users` |
| Storage | Two stacked brushed silver drives with carbon slots and lilac status lights. | `boswas-storage` |
| Personalization | White paint palette with dots in the four materials: lilac, silver, carbon and a deeper lilac. | `preferences-desktop-theme-global` |
| Privacy | Lilac padlock with a wave, a silver shackle and a carbon keyhole. | `preferences-system-privacy`, `preferences-desktop-user-password` |
| Devices | White mouse with a lilac scroll wheel. | `preferences-desktop-peripherals`, `preferences-desktop-mouse` |
| Updates | Two lilac arrows circling a silver download arrow. | `system-software-update` |
| Notifications | Lilac bell with a wave, a silver knob and a carbon clapper. | `preferences-desktop-notification-bell` |
| Accessibility | Lilac disc with a wave and a carbon figure with outstretched arms. | `preferences-desktop-accessibility` |
| Keyboard | Brushed silver keyboard with white keys and a lilac space bar. | `preferences-desktop-keyboard` |
| Language and Region | Lilac speech bubble with a carbon letter A in front of a silver one. | `preferences-desktop-locale` |
| Firewall | Brushed silver brick wall with carbon joints and one lilac brick. | `preferences-security-firewall` |
| Fonts | White card with a large carbon A and a small lilac a. | `preferences-desktop-font` |
| Window Management | Two overlapping windows: a silver title bar behind, a lilac one in front. | `preferences-system-windows`, `preferences-system-windows-actions` |
| Calendar | White calendar page with a lilac header, silver binder rings and one lilac day. | `office-calendar`, `x-office-calendar`, `boswas-calendar` |
| Clock | Clock: a white face in a lilac rim, carbon hands and a deeper lilac second hand. | `preferences-system-time`, `boswas-clock` |
| Media Player | Two beamed notes: carbon stems and beam, lilac heads. | `multimedia-player`, `applications-multimedia`, `boswas-media-player` |
| Camera | Brushed silver camera with a lens (a silver ring, carbon glass, a lilac ring), a lilac shutter button. | `camera-photo`, `boswas-camera` |
| Boswas OS | The Boswas OS application icon: the mark (the twin arcs, in the branding's cut for small sizes) on a carbon tile. | `boswas-logo`, `boswas-os`, `start-here`, `start-here-kde`, `start-here-kde-plasma`, `distributor-logo` |
| Boswas Store | Lilac shopping bag with two waves across its lower part, carbon handles and a carbon download arrow. | `boswas-store` |
| Compatibility Manager | Application window with a silver title bar, the Settings gear in front. | `boswas-compat-manager` |
| Device Agent | Laptop whose lilac display shows a carbon heartbeat. | `boswas-device-agent` |
| Security Center | Lilac shield with a wave and a carbon check mark. | `boswas-security-center` |
| Update Center | Lilac arrow circling a carbon dot (a ring and a dot). | `boswas-update-center` |
| Software Center | Lilac box with a wave, a white tile and a carbon disc rising out of it. | `boswas-software-center` |
| Install Boswas OS | The Boswas OS application icon (the mark on its carbon tile) with a lilac badge and a download arrow. | `boswas-install` |
| Windows Application | Application window with a silver title bar, a lilac sandbox shield. | `boswas-windows-application` |
| Windows Installer | Application window with a silver title bar, a lilac badge with a download arrow. | `boswas-windows-installer` |
| Compatibility Status | Application window with a silver title bar, a mint badge with a white check mark: it works. | `boswas-compat-status` |
| Repair Application | Application window with a silver title bar, a brushed silver wrench in front. | `boswas-repair` |
| Application Sandbox | Lilac shield with a wave, enclosing an application window. | `boswas-sandbox` |
| Application Policy | Brushed silver clipboard holding a sheet with an application window, a lilac clip. | `boswas-app-policy` |
| Scanner | Flatbed scanner: a silver body, a carbon lid lifted at the back, a lilac scan light, a sheet going in. | `boswas-scanner` |
| Weather | White cloud in front of a lilac sun. | `boswas-weather` |
| Reminders | White note with three lines, each behind a lilac check box; the first is ticked. | `boswas-reminders` |
| Boswas Docs | Open book on a carbon cover: lines of text on the left page, a lilac question mark on the right. | `boswas-docs` |
| Boswas AI | The mark of Boswas AI (ADR-0105): four lilac pills laced into a knot of eight lobes, a light pair on a deeper. | `boswas-assistant` |
| Windows Program (mimetype) | Page with an application window and a lilac sandbox shield. | `application-x-ms-dos-executable`, `application-x-msdownload`, `application-vnd.microsoft.portable-executable`, `application-x-ms-ne-executable` |
| Windows Installer Package (mimetype) | Page with an application window and a lilac badge with a download arrow. | `application-x-msi` |
| Windows Shortcut (mimetype) | Page with an application window and a lilac badge with a shortcut arrow. | `application-x-ms-shortcut` |
<!-- END ICON TABLE -->

Notes on names:

* **Only Boswas and generic names** (ADR-0106). Taken out of the pack: the
  names `systemsettings`, `org.kde.konsole`, `org.kde.dolphin`,
  `org.kde.plasma-systemmonitor`, `firefox-esr`, `konqueror`,
  `org.kde.kcalc`, `kwrite`, `org.kde.kwrite`, `kate`, `org.kde.kate`,
  `gvim`, `org.kde.gwenview`, `org.kde.okular`, `ark`, `org.kde.ark`,
  `org.kde.spectacle`, `org.kde.khelpcenter` and `wine-stable`, under which
  it repeated a generic drawing; the six designs that only another
  program's name used (`kfind`, `kwalletmanager`, `partitionmanager`,
  `kmenuedit`, `htop`, `wine`); and four designs carry the Boswas name
  Prism gives them: `boswas-hardware` (was `hwinfo`), `boswas-photos` (was
  `gwenview`), `boswas-document-viewer` (was `okular`) and
  `boswas-snipping-tool` (was `spectacle`).
* **One design fewer than names suggest.** `boswas-control-center` was a
  drawing of its own (three sliders); it is the Settings gear now, as in
  Prism.
* **Windows programs.** Debian's shared-mime-info names `.exe` and `.dll`
  files `application/vnd.microsoft.portable-executable` (a subclass of
  `application/x-msdownload`, whose alias is `application/x-ms-dos-executable`),
  and KDE looks up the icon of the exact type before its generic icon. The
  program page is therefore installed under all four names.

### Regenerating

The generator needs Python 3 (standard library only) and what
`build_prism.py` reads (`desktop/ui/tokens.json`, the mark):

```sh
python3 desktop/icons/tools/build_icons.py          # rewrite desktop/icons/Boswas/scalable
python3 desktop/icons/tools/build_icons.py --check  # exit 1 if the committed icons are stale
python3 desktop/icons/tools/build_icons.py --table  # print the table above
```

It is deterministic and removes SVGs it no longer generates. Run it after
`build_prism.py` whenever a drawing, a token or the mark changed, and commit
the regenerated files; the tests fail when they are stale.

### Adding an icon

Draw it for Boswas Prism (see *Adding an icon* there). If this pack is to
hold it too, add its name to `NAMES` in `tools/build_icons.py` and to the
lists of `tests/test_icons.py`, run the generator and paste the new
`--table` output between the markers above. A name Prism does not draw is
refused.

### Previewing

```sh
python3 desktop/icons/tools/contact_sheet.py /tmp/boswas-icons.png
python3 desktop/icons/tools/contact_sheet.py /tmp/boswas-icons-light.png --light
python3 desktop/icons/tools/contact_sheet.py /tmp/boswas-icons-all.png --aliases
```

Write previews outside the repository (the tool refuses a path inside it).

### Installing

```sh
sh desktop/icons/install.sh "$DESTDIR"          # the same as: install.sh "$DESTDIR" legacy
```

installs `$DESTDIR/usr/share/icons/Boswas/` and
`$DESTDIR/usr/share/icons/Boswas-Light/` (files 0644, directories 0755,
icons copied into both). It builds no icon cache: `dh_icons` (or
`gtk-update-icon-cache` in the package scripts) does that. Select the theme
with `Theme=Boswas` in the `[Icons]` group of `kdeglobals`.

### Tests

```sh
cd desktop/icons && python3 -B -m unittest discover -s tests -v
```

`tests/test_icons.py` checks that the pack holds exactly the listed names,
in both installed themes, and that no application icon is named after
another program; that every icon is the Boswas Prism file of the same name
but for the generator's header line; that nothing of the old look is left
(its colours, its tile, a drawing kept by hand, a picture in another
format, a link); that ids are unique and prefixed; that both `index.theme`
files are valid and inherit `hicolor` first; that `install.sh` installs
real files with the right modes; that the table above is current; and that
the committed SVGs match a fresh run of the generator byte for byte. What
the drawings look like is tested with Boswas Prism.
