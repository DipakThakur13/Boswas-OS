# Boswas UI

The design system of the native Boswas desktop: one token file, and what is
generated from it or built on it.

| Path | What it is |
|------|------------|
| `tokens.json` | The single source of truth: the palette, the dark and light themes, strokes, fills and materials, the icons' materials, radii, spacing, type, elevation, motion and the fixed sizes of the shell |
| `tools/build_kde_colors.py` | Generates the KDE colour schemes from the tokens, and holds the terminal palette of the Boswas scheme (Python 3 standard library) |
| `color-schemes/BoswasPrism.colors`, `color-schemes/BoswasPrismLight.colors` | The generated KDE schemes, Boswas Onyx and Boswas Light (committed; do not edit by hand; the files keep their names from before ADR-0106) |
| `tests/test_tokens.py` | Unit tests (standard library only) |
| `qt/` | `boswas_fluent`, the PySide6 toolkit that gives the Boswas applications this look ([qt/README.md](qt/README.md), ADR-0039) |

Boswas UI is the **interface** design. The mark has its own colours
(`brand` in the token file, and
[`../branding/README.md`](../branding/README.md)); since Platinum Lilac
they are colours of the same palette.

## The design language

`"name": "Boswas UI"`, `"version": 5`, `"palette": "Platinum Lilac"`, and a
`design` field that says what version 5 is (ADR-0106): two schemes and one
signature hue.

| | Light | Onyx (the dark scheme, the default) |
|---|-------|------|
| Background | Frost White `#FAF9FC` | Obsidian `#0C0C0E` |
| Surfaces, cards | Pure White `#FFFFFF` | Graphite `#171719` |
| Raised surfaces | Pure White | Gunmetal `#303034` |
| Borders, chrome, dividers | Silver Grey `#E5E5E7` | Gunmetal (borders); the chrome is Obsidian |
| Text | Carbon Black `#18181B` | Pearl White `#FAFAFA` |
| The accent, a fill | Pastel Indigo `#C6A1FF` with Carbon Black on it | the same |
| A soft selection | Platinum Lilac `#E8DAFE` with Carbon Black | the accent at 22 % over the surface, with the text colour |
| Lilac as ink: a link, the focus ring, an indicator | `lilac.700` `#6540B8` | Pastel Indigo |

The settings and the code keep `scheme = "dark"` and `"light"`; "Onyx" is
the name people read for the dark one.

The look is quiet: hairline borders (Silver Grey on Light is black at 10 %
over white), soft and shallow shadows, no gradient but the glass's own
light, nothing that glows. The layout and behaviour of the shell are as
before (a centred, floating taskbar, Start, quick settings, a notification
centre); nothing is square: 8 px controls and rows, 12 px cards and
windows, 16 px flyouts, 20 px panels; pill buttons, toggles, tiles and
chips; round icon buttons. The type is Inter, for the interface and for
display headings (Orbitron is no longer used). The icons are the Boswas
pack ([`../icons`](../icons/README.md)), the mark the twin arcs
([`../branding`](../branding/README.md)).

No font, icon, logo or wallpaper of Microsoft is in this repository.

## tokens.json

### The palette (`color`)

Sixteen families. A reference is `family.shade`, for example `lilac.300`.

| Family | Role | Shades |
|--------|------|--------|
| `lilac` | The signature hue and the default accent. 50, 100 and 300 are the palette sheet's Lilac Mist, Platinum Lilac and Pastel Indigo; the others are derived from them, because the three are too light to be text or a line on white | 50 `#F2EAFF`, 100 `#E8DAFE`, 200 `#D7BEFF`, 300 `#C6A1FF`, 400 `#B088F8`, 500 `#9B6FF2`, 600 `#7F52DB`, 700 `#6540B8`, 800 `#4B2E8C`, 900 `#32205E` |
| `frost` | The neutrals of Light. 50 Frost White, 200 Silver Grey, 950 Carbon Black; derived: 100 (a surface under the pointer), 300 (a stronger border), 500 (muted text), 600 (secondary text) | 50 `#FAF9FC`, 100 `#F1F0F4`, 200 `#E5E5E7`, 300 `#D2D2D7`, 500 `#66666F`, 600 `#52525B`, 950 `#18181B` |
| `onyx` | The neutrals of Onyx. 950 Obsidian, 900 Graphite, 700 Gunmetal, 50 Pearl White; derived: 800 (between Graphite and Gunmetal), 600 (a raised surface under the pointer), 300 (muted text), 200 (secondary text) | 50 `#FAFAFA`, 200 `#D4D4D8`, 300 `#ACACB4`, 600 `#3E3E44`, 700 `#303034`, 800 `#222225`, 900 `#171719`, 950 `#0C0C0E` |
| `green` | The accent before Platinum Lilac; one of the accents a person can choose; the terminal's green | 300 `#86EFAC`, 400 `#4ADE80`, 500 `#18924A`, 600 `#15803D`, 700 `#166534` |
| `iris` | An accent a person can choose | 300 `#B7AAFF`, 400 `#9B8AFF`, 500 `#7C5CFF`, 600 `#6443E6`, 700 `#4C31BD` |
| `azure` | Information, links; an accent | 300 `#8FC2FF`, 400 `#5CA3FF`, 500 `#2F7FF0`, 600 `#1E63D0`, 700 `#164CA6` |
| `mint` | Success; an accent | 300 `#7FE5BF`, 400 `#45D3A0`, 500 `#17A877`, 600 `#0E8A60`, 700 `#0A6B4B` |
| `sun` | Warning; an accent | 300 `#FFDA8C`, 400 `#FFC24F`, 500 `#FFA91F`, 600 `#E3860A`, 700 `#B86605`, 800 `#8A4A00` |
| `coral` | Danger, errors; an accent | 300 `#FFA1AD`, 400 `#FF7788`, 500 `#EE4B66`, 600 `#CC3353`, 700 `#A22441` |
| `sky` | An accent; a terminal colour | 300 `#8FDDF7`, 400 `#57C8F2`, 500 `#1A9FD9`, 600 `#0E80B8`, 700 `#0A6491` |
| `orchid` | An accent; visited links | 300 `#F0A8E9`, 400 `#E27DD8`, 500 `#C44FBA`, 600 `#A2399A`, 700 `#7E2A78` |
| `slate` | An accent | 300 `#9BA2B9`, 400 `#747B95`, 500 `#565C76`, 600 `#3E435B`, 700 `#2C3044` |
| `graphite`, `neutral` | The greys of the look before Platinum Lilac. No theme role names them any more; they stay for what still reads them | as before |
| `ink`, `cloud` | Greys of earlier releases, kept for what still reads them | as before |

Plus `white` and `black`. Colours are upper-case `#RRGGBB`. The retired
teal accent of earlier releases is rejected by the tests.

### Themes (`semantic`)

Each theme maps roles to palette references:

| Role | Dark (Onyx) | Light |
|------|------|-------|
| `background` | `onyx.950` | `frost.50` |
| `surface` | `onyx.900` | `white` |
| `surface-raised` | `onyx.700` | `white` |
| `surface-hover` | `onyx.600` | `frost.100` |
| `chrome` (the taskbar) | `onyx.950` | `frost.200` |
| `border` | `onyx.700` | `frost.200` |
| `text` | `onyx.50` | `frost.950` |
| `text-secondary` | `onyx.200` | `frost.600` |
| `text-muted` | `onyx.300` | `frost.500` |
| `accent` / `accent-hover` / `accent-pressed` | `lilac.300` / `lilac.400` / `lilac.500` (the Qt toolkit computes the pressed fill, below) | the same |
| `on-accent` | `frost.950` (Carbon Black) | the same |
| `accent-text` (new in version 5) | `lilac.300` | `lilac.700` |
| `focus` | `lilac.300` | `lilac.700` |
| `success`, `warning`, `danger`, `info` | `mint.400`, `sun.400`, `coral.400`, `azure.400` | `mint.600`, `sun.800`, `coral.600`, `azure.600` |

**The accent is a fill, and it is the same in both schemes**: Pastel
Indigo with Carbon Black on it (8.4:1), deeper under the pointer
(`lilac.400`, 6.5:1) and when pressed. The Qt toolkit computes the pressed fill, for every accent
alike: the hover fill moved 14 % of the way towards `on-accent` (each
channel of sRGB; `#9B78D9` for lilac, 5.1:1), because the shade 500 of a
family can be a deep colour (green's is) and the accent stays a light
fill. `accent-pressed` in the file (`lilac.500`) is the nearest shade, for
a reader without colour arithmetic; whether `boswas-ui` computes it the
same way is said in its own source (`tokens.rs`). It is not held to 3:1 against
the page: on Pure White it has 2.1:1, and it is never a line, a mark or
text there. **The accent as ink** is `accent-text`: a link, an indicator, a
progress bar, the caret; `lilac.700` on Light (7:1 on Pure White, 6.7:1 on
Frost White) and Pastel Indigo on Onyx (9.3:1 on Obsidian). The focus ring
is the same colour. The tests hold the sheet's colours to these roles
(`test_platinum_lilac_is_the_default_look`).

The user can choose another accent (Personalization > Colours): `lilac`
(the default), `green`, `iris`, `azure`, `sky`, `mint`, `sun`, `coral`,
`orchid` or `slate`. Each accent role that names a shade of lilac then
takes the same shade of that hue (300 and 400 for the fill and its hover;
700 or 300 for the ink and the focus ring), moved just far enough where text would
otherwise miss 4.5:1 (the Rust `boswas-ui` and the Qt toolkit do this the
same way). On glass the shell holds the accent's ink to 3:1 and draws no
small text in it.

### Contrast themes (`contrast`)

Accessibility > Contrast themes, like Windows' and with Boswas's own names
and colours. Each theme is a set of system colours: `background` and `text`,
`hyperlink`, `disabled-text`, `selected-text` on `selected-background` (the
selection, the hover outline and the accent) and `button-text` on
`button-face`; `scheme` says whose icons go with it.

| Theme | Scheme | Background | Text | Hyperlink | Disabled | Selected | Button |
|-------|--------|------------|------|-----------|----------|----------|--------|
| `lagoon` (Lagoon) | dark | `#1A1F24` | `#FFFFFF` | `#7DE3F0` | `#A9B0B6` | `#0E252C` on `#8CE0EC` | `#FFFFFF` on `#1A1F24` |
| `dune` (Dune) | light | `#FDF8EC` | `#2B2721` | `#145468` | `#57534B` | `#FFF6E6` on `#8A3A0C` | `#2B2721` on `#FDF8EC` |
| `dusk` (Dusk) | dark | `#262B33` | `#FFFFFF` | `#7AE8DA` | `#B3B9BF` | `#1A2530` on `#A8C6E4` | `#B9F5EF` on `#262B33` |
| `starlight` (Starlight) | dark | `#000000` | `#FFFFFF` | `#9C9CFF` | `#A8A8A8` | `#220E3A` on `#DABAFF` | `#FFEA4D` on `#000000` |

Every text has at least 7:1 against what it is drawn on (WCAG 2.1 AAA,
1.4.6) and the selected background at least 3:1 against the background;
`tests/test_tokens.py`, the Rust `boswas-ui` and the Qt toolkit's tests
measure it. The compositor's `[accessibility] contrast_theme` chooses one;
`boswas-ui` (`Theme::contrast`, `Theme::chosen`) and `boswas_fluent`
(`Theme(..., contrast=...)`) make their roles from the system colours (all
surfaces the background, all text the text, muted text the disabled text,
outlines and focus the text, the accent the selected background), glass is
off, and hover is an outline in the selected background instead of a
translucent layer.

### Strokes, fills and materials

| Token | What it is |
|-------|------------|
| `stroke` | One-pixel outlines, as an opacity of white (dark theme) or black (light theme) over whatever lies beneath: `control`, `surface`, `divider`, `window` |
| `fill` | The state layers of controls, in the same way: `control`, `control-hover`, `control-pressed`, `subtle-hover`, `subtle-pressed`, `disabled`. "Subtle" controls have no fill at rest |
| `material` | `mica`, `acrylic`, `chrome` and `smoke`: a `tint`, a `tint-opacity` and a `blur` radius each. Mica is for window chrome and long-lived surfaces, acrylic for flyouts and menus, chrome for the taskbar; smoke dims what lies behind a dialog. `glass`: Boswas glass, the material of the Qt applications, the shell and the compositor's own surfaces (below) |

Mica, acrylic and chrome are drawn from the desktop wallpaper: blurred by
`blur` logical pixels and covered with the tint (ADR-0036). Since
ADR-0063 the shell's and the compositor's surfaces are Boswas glass
instead; what is left of the others: the active window's title bar is
`mica` over the wallpaper, the lock screen's weather card `acrylic`, the
snap layouts' fallback without glass the `acrylic` tint, and `smoke`
still dims what lies behind a dialog.

`material.glass` is what the Qt toolkit ([qt/README.md](qt/README.md#glass-glass)),
the shell and the compositor's own surfaces (`boswas-ui`'s `glass.rs`)
draw with:

| Key | What it is |
|-----|------------|
| `tint`, `tint-opacity` | The window backdrop: the desktop background covered with this tint. Each scheme (`dark`, `light`) gives its own `tint-opacity` (0.62 and 0.6), a minimum that the toolkit raises where a picture would leave text under 4.5:1 |
| `blur`, `saturation`, `noise` | The backdrop's blur (80 logical pixels, a Gaussian of sigma blur/2 as the shell's materials), how much its colours are saturated (1.15: Platinum Lilac is quieter than the look before it, which had 1.3) and the opacity of its grain (0.012), so that wide soft areas do not band |
| `pane-tint`, `card-tint`, `flyout-tint` | The tints of the glass that lies on the backdrop: navigation panes (`@background`), cards and rows (`@surface`), flyouts, menus and dialogs (`@surface`) |
| `taskbar-tint`, `taskbar` | The shell's taskbar (ADR-0063): `@chrome` at 0.72, one value for both schemes (the tests pin the keys of each scheme's table), raised for legibility like the backdrop. It is neither a window backdrop nor a flyout and keeps the chrome colour below Start |
| `dark` / `light`: `pane`, `card`, `flyout` | Their opacities (dark 0.34, 0.6, 0.88; light 0.4, 0.74, 0.9): the more a surface stands over content, the more opaque |
| `dark` / `light`: `highlight`, `highlight-hover`, `glow`, `shadow` | The white top hairline of glass (stronger under the pointer; dark 0.1 and 0.18), the white inner glow below the top edge (dark 0.03) and the black of the lower hairline: all fainter than before ADR-0106 |

With `[appearance] transparency = false` or a high-contrast preset the
toolkit, the shell and the compositor draw every surface opaque. The
Rust programs compile the token file in (ADR-0063): the shell's panels
are the window backdrop, its menus, tooltips, notifications and dialogs
and the compositor's Alt+Tab, window menu and snap layouts the flyout
glass, the taskbar `taskbar-tint` at `taskbar`. Where the compositor
draws with OpenGL ES the backdrop is the live blur of what lies behind
(its brightness kept within a band of the scheme, dark 0 to 0.07 and
light 0.6 to 1 in relative luminance, so that a tint can stay
translucent); with pixman it is the blurred wallpaper, as in the
toolkit.

### The icons' materials (`icon.materials`, `icon.hues`, `icon.light`)

The Boswas icon pack ([`../icons`](../icons/README.md), ADR-0106) draws
single objects without a tile in four **materials**, each a set of palette
references:

| Material | What it is | `from` to `to` |
|----------|------------|----------------|
| `lilac` | The signature hue: folders, faces, the wave across a large face | `lilac.200` to `lilac.300` |
| `silver` | Brushed metal: bodies, rims, tools | `frost.300` to `onyx.300` |
| `carbon` | Screens, dark bodies and ink | `onyx.700` to `frost.950` |
| `white` | Paper and keys | `white` to `frost.50` |

A material names the face (`from` at its lit top to `to`), a lighter part
or the wave (`light`, and `pale` for the palest), a part behind or in shade
(`deep`), a symbol on it (`glyph`), the part that carries the meaning
(`accent`), the outline (`edge`; `rim` for the lit top of a dark part's
outline) and how the face is worked (`finish`: `soft`, `brushed` or
`satin`). `icon.light` is the light they share: the highlight along top
edges, the shade under a part, the streaks of a brushed face, the outline
and the contact shadow.

`icon.hues` are colours that carry a meaning. The pack draws with three of
them and only where the colour says something: `coral` (a limit, an
error), `sun` (a warning) and `mint` (it works). The other hues of that
table (`azure`, `sky`, `iris`, `orchid`, `slate`) and the materials
`paper`, `metal` and `glass` are the families of the pack before ADR-0106:
they are still in the file, and the generator no longer draws with them.
The tests keep every family running from light to deep and every glyph at
3:1 or more against the deeper end of what it is drawn on.

### Shape, type and motion

| Token | Value |
|-------|-------|
| `radius` | control 8 (text boxes of the Qt toolkit, list rows, small controls), card 12, window 12, flyout 16 (menus, flyouts, toasts, dialogs), panel 20 (Start, quick settings, the notification centre, the calendar, the widgets board), tooltip 8, pill 999 (buttons, toggles, tiles, chips, the shell's text boxes; clamped to half the height) |
| `spacing.unit` | 4 (every distance is a multiple) |
| `type.family` | Inter, then Noto Sans, Lato, DejaVu Sans |
| `type.display-family` | Inter (since ADR-0106; Orbitron before): display headings, the lock screen's clock, the big times of Clock; the wordmarks are outlines (see [`../branding`](../branding/README.md)) |
| `type.scale` | 12, 14, 16, 20, 28, 40 |
| `type.ramp` | Size, line height and weight of each step: caption 12/16/400, body 14/20/400, body-strong 14/20/600, body-large 16/22/400, subtitle 20/28/600, title 28/36/600, title-large 40/52/600 |
| `elevation` | Five levels as blur, y offset and opacity, soft and shallow: desktop (none), tooltip (8, 2, 14 %), flyout (24, 8, 18 %), window (40, 12, 24 %), dialog (56, 16, 30 %) |
| `motion` | fast 120 ms, normal 180 ms, slow 240 ms (ADR-0106; 150, 200 and 250 before). `curves`: `decelerate` (0.1, 0.9, 0.2, 1.0), `accelerate` (0.7, 0.0, 1.0, 0.5) and `standard` (0.8, 0.0, 0.2, 1.0), the control points of a cubic Bézier curve. With reduced motion every duration is 0 |

The desktop animates with these: windows open, close, minimise and come
back, desktops slide, flyouts open and close. `[appearance]
reduced_motion` in the compositor's configuration turns it off for the
compositor, the shell and the Qt toolkit.

### The shell's fixed sizes (`shell`)

Logical pixels, shared by the shell and the compositor's window frames:

| Token | Value |
|-------|-------|
| `taskbar-height`, `taskbar-button`, `taskbar-icon` | 48, 40, 24: the taskbar's strip; the bar floats in it, 12 from the output's sides (the flyouts' margin, so their edges line up) and 4 from its top and bottom |
| `taskbar-radius` | 16: the corners of the floating bar |
| `taskbar-indicator`, `taskbar-indicator-active` | 6 by 3, 16 by 3 |
| `start-columns`, `start-columns-narrow`, `start-wide-output` | 8, 6, 1600 by 900: eight columns of pins on outputs at least that large (logical pixels), six on smaller ones |
| `start-cell`, `start-padding` | 96 by 88, 32: a pin's cell and the panel's side padding (Start is 832 wide with eight columns) |
| `start-height-fraction`, `start-max-height` | 0.85, 1200: Start's height as a share of the output's, and its limit |
| `start-rows`, `start-recommended-rows` | 2, 2: rows of pins and of recommendations in the default layout |
| `start-icon`, `start-list-icon` | 36, 24: pins and the grid; the list |
| `flyout-margin`, `quick-settings-width`, `notification-width`, `toast-width` | 12, 364, 364, 364 |
| `titlebar-height`, `caption-button`, `window-border`, `resize-margin` | 32, 46 by 32, 1, 8 |
| `caption-close-hover`, `caption-close-pressed` | `#C42B1C`, `#B02A1F`: the red of the close button, the only interface colours in the file that are not palette references |
| `tooltip-delay-ms` | 500 |

## Who reads the tokens

| Consumer | When | How |
|----------|------|-----|
| `packages/boswas-desktop/crates/boswas-ui` (the shell, the lock and login screens, the compositor's window frames) | Compile time | `include_str!` of `tokens.json`; parsed once at start-up |
| `packages/boswas-bootsplash` (the boot screen) | Build time | `build.rs` resolves the colours, the type ramp and the control radius it needs and embeds them |
| `qt/boswas_fluent` (the Qt toolkit of the Boswas applications) | Run time | Reads `/usr/share/boswas/ui/tokens.json`, or this file from a checkout; `BOSWAS_UI_TOKENS` names another file for tests |
| `../icons/tools/build_prism.py` (the Boswas Prism icon pack) | When the icons are regenerated | Every colour of an icon is a token; the generator holds none of its own |
| `tools/build_kde_colors.py` (colours of KDE applications) | When the schemes are regenerated | See below |
| Other tools on a device | Run time | `boswas-branding` installs the file as `/usr/share/boswas/ui/tokens.json` |

A change to `tokens.json` therefore needs: the colour schemes and the
icons regenerated and committed, and the Rust packages rebuilt. (No
generated file reads `contrast`: the KDE schemes and the icons stay as
they are.) The Qt
applications pick it up with the next `boswas-branding`.

## The KDE colour schemes

KDE applications take their colours from a KDE colour scheme. They are no
longer in the image (ADR-0040) but run when a user installs one. Two
schemes map the tokens onto KDE's colour roles, so their windows match the
shell and the window frames:

| Scheme | File | Installed as |
|--------|------|--------------|
| Boswas Onyx (dark, the default) | `color-schemes/BoswasPrism.colors` | `/usr/share/color-schemes/BoswasPrism.colors` |
| Boswas Light | `color-schemes/BoswasPrismLight.colors` | `/usr/share/color-schemes/BoswasPrismLight.colors` |

The files and the `ColorScheme=` identifiers keep the names they had
before ADR-0106 (a person's settings and the presets name a scheme by
them); the names KDE shows are the new ones.

The selection is the same in both: the accent as a fill, Carbon Black on
Pastel Indigo. The focus decoration and "active" text are the accent as
ink (`@focus`, `@accent-text`). Warnings are
`sun.400` on dark and `sun.800` on light, so they stay readable. The
Boswas applications do not use these schemes: they take the tokens
through the Qt toolkit. No KDE application has been run with the new
schemes; the tests measure their contrast.

The same tool holds the terminal palette of the Boswas scheme (Boswas
Terminal's "Boswas Onyx" and "Boswas Light"): magenta is lilac (Pastel
Indigo on Onyx, `lilac.700` on Light), green stays a green, black and
white are the greys of `onyx` and `frost`. `TERMINAL` is the token
references of the sixteen terminal colours for dark and for light, and
`terminal_colours()`, which resolves them. Boswas Terminal draws with
these colours (it keeps the same table in
`packages/boswas-apps/boswas_apps/terminal/schemes.py`, and its tests
compare the two). The tests here hold every terminal colour to 4.5:1
against its background. Nothing is generated from the table: the Konsole
colour schemes and profiles that used to be written from it are gone
(ADR-0042).

`boswas-branding` also builds the system-wide default `kdeglobals` for KDE
applications from `../defaults/kde-settings/kdeglobals.header` plus
`BoswasPrism.colors`, and installs it in `/usr/share/boswas/kde-settings`,
which `boswas-session` appends to `XDG_CONFIG_DIRS`. A user's own settings
and `/etc/xdg` take precedence; a preset replaces the colours for a user
([presets](../presets/README.md#applying-a-preset)).

Regenerate after changing `tokens.json`:

```sh
python3 desktop/ui/tools/build_kde_colors.py           # rewrite the two schemes
python3 desktop/ui/tools/build_kde_colors.py --check   # exit 1 if they are stale
```

The output is deterministic.

## Tests

```sh
cd desktop/ui && python3 -B -m unittest discover -s tests -v
```

They check that:

- every palette colour is upper-case hex and none is the retired teal;
- every reference in the themes and in the icons' materials and hues resolves;
- the specification values hold (window radius 12, control radius 8, grid 4,
  the type scale, motion between 120 and 250 ms, the desktop, window,
  flyout and dialog elevation levels);
- Platinum Lilac is the default look: the `lilac` ramp is the brief's, the
  palette sheet's colours are the roles of Light and Onyx, text on the
  accent's fill and the accent as ink keep 4.5:1, the focus ring 3:1, and
  every hue a person can choose has the shades the accent's roles take;
- the Fluent geometry holds: flyouts share the window radius and cards the
  control radius, the taskbar is 48 high, the title bar 32 and a caption
  button 46 by 32, every stroke and fill opacity lies between 0 and 0.25,
  and every material's tint resolves;
- glass holds: its tints resolve, both schemes give every level as an
  opacity, blur, saturation and grain stay in range, and the pane, the card
  and the flyout grow more opaque in that order;
- the icons' materials and hues run from light to deep and their glyphs stay readable on them;
- the committed colour schemes are what the generator produces now, and
  it writes nothing else;
- text meets WCAG AA (4.5:1) on every background of both schemes, window
  titles are readable, the terminal colours are readable, and the schemes
  have every group KDE reads.

The toolkit has its own tests in `qt/tests`, among them contrast on every
surface and state layer ([qt/README.md](qt/README.md#contrast)).

`tests/unit/test_units.sh` runs them, and so does the build of
`boswas-branding`.
