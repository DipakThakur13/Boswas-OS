# Boswas brand assets

The brand (the twin arcs, Platinum Lilac, ADR-0106): two lilac arches that
rise and fall like two hills, one behind the other, and the wordmark
"BOSWAS OS" in Inter capitals, widely tracked. They are used where the
product is named: the boot screen, the boot menu, the installer banner,
About pages, the Start button and application icons.

## The mark

Two arches, drawn from first principles by `tools/build_mark.py` (no
tracing, no artwork in between), each a filled outline (the format has no
strokes), in a 256 by 256 view box, y down.

**An arch** is a crescent: thin at its feet, thickest at its crown. It
leans a little to the right: it rises slowly and falls faster, its crown
is right of the middle (at 0.575 of its width) and its right foot stands
higher than its left. It is two cubic curves between the same two feet,
160 apart: the outer edge from the left foot over the crown to the right
foot, and the inner edge back. The **front arch** is the whole arch. The
**back arch** is the same arch 72 to the left, as far as it shows: the
front arch covers its right side. The left feet of both stand on one
line, and both crowns are equally high.

| Cut | Outer edge, from the left foot (x right, y up) | Inner edge | Right foot higher by | Crown thickness |
|-----|------|------|------|------|
| The mark | by (48, 124) and (128, 142) to (160, 16) | by (48, 70) and (100, 128) | 16 | 23 |
| The simplified mark | by (48, 136) and (128, 154) to (160, 18) | by (54, 50) and (100, 120) | 18 | 41 |

The ink is centred in the view box: the feet are 12 from the left and the
right edge, and the crowns as far from the top as the left feet from the
bottom (76.91 in the mark, 72.28 in the simplified one). In the view box
the mark's curves are:

    back arch   M 12 179.09  C 49.24 82.88 105.74 50.49 144.15 99.64  L 131.08 110.32
                C 87.85 78.94 48.75 125.5 12 179.09  Z
    front arch  M 84 179.09  C 132 55.09 212 37.09 244 163.09
                C 184 51.09 132 109.09 84 179.09  Z

**Where the back arch ends.** In the colour mark its two edges end on the
middle line of the front arch's band (the curve halfway between the front
arch's two edges), joined by a straight cut: the cut lies hidden under the
front arch, and nothing of the back arch shows in the hollow under it.
Where both arches have one colour or are small, a hidden end would make
one shape of the two: there the back arch stops short of the front arch
and leaves a **gap** of constant width along its outer edge (5 in the
one-colour mark, 8 in the simplified mark), so that the two still read as
one arch in front of the other.

**The simplified mark** (`-flat`), for 47 pixels and less: taller and
thicker crescents (the crown is two pixels thick at 16 pixels, where the
mark's would be little more than one) and the gap. Use it for the Start
button, favicons and small icons.

**Colours** (`brand` in `desktop/ui/tokens.json`, read by the generators):

| Name | Hex | Use |
|------|-----|-----|
| Platinum Lilac | `#E8DAFE` | The back arch on dark |
| Pastel Indigo | `#C6A1FF` | The front arch on dark; the back arch on light; the accent of the interface |
| Deep lilac | `#9B6FF2` | The front arch on light (`lilac.500`) |
| Lilac Mist | `#F2EAFF` | The lightest lilac: mist on light backgrounds |
| Obsidian | `#0C0C0E` | Dark backgrounds: the boot screen, the app icon's tile |
| Graphite, Gunmetal | `#171719`, `#303034` | Dark surfaces and their edges |
| Pearl White | `#FAFAFA` | The wordmark and text on dark |
| Frost White | `#FAF9FC` | Light backgrounds |
| Silver Grey | `#E5E5E7` | Borders on light |
| Carbon Black | `#18181B` | The wordmark and text on light; the ink on every lilac fill |
| OS grey | `#ACACB4`, `#66666F` | "OS" in the wordmark and captions, on dark and on light (`os-grey`, `os-grey-light`) |

The front arch is always the deeper of the two. On dark backgrounds the
back arch is Platinum Lilac and the front arch Pastel Indigo
(`boswas-os-mark.svg`); on light ones the back arch is Pastel Indigo and
the front arch deep lilac (`-light.svg`). `-mono.svg` is both arches in
white, with the gap, for recolouring. The fills are flat: the boot screen's
rasteriser and the icon generator read flat colours. `boot-black`,
`terminal-green`, `gold` and `silver` in the token file are colours of the
marks before this one. The brand's art does not use them (a test holds
that); they stay in the file until nothing else in the tree reads them
(`deep-green` and `signal-grey` have left it).

**Clear space**: the thickness of a crown (a tenth of the mark's width) on
every side. **Do not:** set the arches upright or mirror them (they lean
to the right), give both the same colour in a colour version, put the
lighter arch in front, close the hollows, stretch the mark, or set it in
another shape.

**The wordmark** is "BOSWAS" in Inter SemiBold and "OS" in Inter Regular
and a grey, in capitals, tracked +30 %, as the header of the palette sheet
sets the name (`tools/build_wordmarks.py`; Inter is Debian's `fonts-inter`,
SIL OFL 1.1). There is no Orbitron and no cursor after "OS" any more.
**The horizontal lockup** (`login-logo.svg`, and `login-logo-light.svg` for
light backgrounds) stands on one line: the wordmark's baseline is the line
of the arches' left feet. Its capitals are 0.36 of the mark's ink high, and
it stands 0.5 of the ink's height to the right of the mark.

## Generated assets

These assets are committed and must not be edited by hand. Re-run the tool
that generates them instead.

| Asset | Generated by | Content |
|-------|--------------|---------|
| `boswas-os-mark.svg` | `tools/build_mark.py` | The mark for dark backgrounds: Platinum Lilac behind Pastel Indigo |
| `boswas-os-mark-light.svg` | `tools/build_mark.py` | The mark for light backgrounds: Pastel Indigo behind deep lilac |
| `boswas-os-mark-mono.svg` | `tools/build_mark.py` | Both arches in white, the back one with the gap, for recolouring |
| `boswas-os-mark-flat.svg`, `boswas-os-mark-flat-light.svg` | `tools/build_mark.py` | The simplified mark (thicker crescents, the gap), for 47 pixels and less |
| `boswas-app-icon.svg` | `tools/build_mark.py` | The application icon: the mark on an Obsidian tile (128, corners 30, a hairline Platinum Lilac edge). The mark's paths are drawn in the tile's own coordinates |
| `../../control-plane/dashboard/favicon.svg` | `tools/build_mark.py` | The simplified mark on an Obsidian tile (64 by 64, corners 14), with no references (the dashboard's tests forbid `href` and `url()`) |
| `wordmark-boswas-os.svg` | `tools/build_wordmarks.py` | BOSWAS OS for dark backgrounds (Pearl White, "OS" grey) |
| `wordmark-boswas-os-light.svg` | `tools/build_wordmarks.py` | BOSWAS OS for light backgrounds (Carbon Black, "OS" grey) |
| `wordmark-boswas.svg` | `tools/build_wordmarks.py` | BOSWAS, white |
| `wordmark-os.svg` | `tools/build_wordmarks.py` | OS, white |

The tile of the application icon was chosen between Obsidian and three
lilac tiles (Lilac Mist, Platinum Lilac, Pastel Indigo). On Obsidian the
mark keeps its own two colours and its full contrast; on a lilac tile the
arches would need colours that are not the mark's.

**Format of the mark files.** This is a contract: the icon generator
(`../icons/tools/build_prism.py`) and the boot screen's build
(`packages/boswas-bootsplash/build.rs`) read them, and the tests in
`tests/` hold it.

* `viewBox="0 0 256 256"`, width and height 256.
* Two `<path>` elements and nothing else, in the order back arch, front
  arch (the front arch is drawn over the back one). Their attributes are
  `fill` (`#RRGGBB`) and `d`. The path data is absolute `M`, `L`, `C` and
  `Z` only, one outline to a path: from the left foot along the outer edge,
  then back along the inner edge. The front arch is `M C C Z`; the back
  arch is `M C L C Z` in the colour mark (the `L` is the hidden cut) and
  `M C C C Z` where it has the gap (the middle `C` is its end).
* No gradients, transforms, styles, strokes, fill rules, opacity, images
  or text.

The application icon and the favicon have no nested `<svg>` (Qt's SVG
renderer skips one): the generator writes the mark's paths in the tile's
coordinates.

**How the wordmarks are set.** In Inter SemiBold ("BOSWAS") and Regular
("OS"), from Debian's `fonts-inter`, spaced with the font's own kerning
and +0.30 em of tracking, drawn at 1000 units to the em and converted to
outlines, so they need no font at render time. They are cropped to the
ink, from the cap height to the baseline (with the overshoot of the round
letters). The title of each file names the version of Inter it was drawn
from (4.000); with another version installed, `--check` and the test do
not compare.

One-colour art (`wordmark-boswas.svg`, `wordmark-os.svg`, the mono mark) is
white on transparent and is referenced with `<image href=... data-fill="#RRGGBB">`;
the colour mark and the two-colour wordmarks with plain `<image href=...>`. `build/scripts/inline-svg.py` inlines
(and recolours) them, because Qt (KDE icons, the About page) cannot follow
external SVG references, and the Boswas shell's icon loader never follows
them. Composed artwork shows the mark in a square box (the mark's own
view box is square).

## Composed artwork

Composed artwork is written by hand and references the generated assets.
Its colours are palette colours of `desktop/ui/tokens.json`; the tests
check that.

| File | Used for |
|------|----------|
| `boswas-mark.svg` | The `boswas-logo` icon in the hicolor theme: the mark alone, without a tile. The fallback for the taskbar's Start button, which takes `boswas-logo` from the icon theme first (the Boswas icon pack draws its own from the mark) |
| `boswas-about-logo.svg` | The mark on a dark tile (Graphite to Obsidian, a faint lilac light behind the crowns, a Platinum Lilac edge). The picture is installed as `/usr/share/boswas/branding/boswas-about-logo.svg` and nothing in the tree uses it: Control Center > About Boswas OS draws the mark itself (`/usr/share/boswas/branding/boswas-os-mark.svg`) |
| `boot-splash.svg` | Live/installer ISO boot menu (GRUB, 16:9): the mark and the wordmark on Obsidian with a faint lilac light, the version in Inter, a Pastel Indigo rule, and the Graphite panel the menu is drawn in (y 282 to 532) |
| `boswas-os-mark.svg` | The boot screen: `packages/boswas-bootsplash` rasterises the mark at build time ([README](../../packages/boswas-bootsplash/README.md)). The boot screen shows no wordmark (ADR-0038) |
| `login-logo.svg`, `login-logo-light.svg` | The horizontal lockups (see [Boot and login](#boot-and-login)) |
| `../presets/` | The eleven presets: wallpapers (light, dark, lock) and colour schemes for KDE applications. The first, Lilac, is the brand's ([presets README](../presets/README.md)) |
| `../icons/` | The icon pack of the desktop ([icons README](../icons/README.md)) |
| `../../installer/branding/installer-banner.svg` | Debian Installer banner: the mark, the wordmark and "Installer" on one line, on a band from Obsidian to Graphite with a rule from Pastel Indigo to `lilac.700` |
| `../../config/live-build/config/bootloaders/grub-pc/live-theme/theme.txt` | Boot menu: Obsidian, Pearl White text, `onyx.300` entries, the selected entry in Pastel Indigo; the countdown's bar in `lilac.700` on Gunmetal, so that its Pearl White text reads on the filled and on the empty part. The menu's face is Inter SemiBold (`grub-mkfont`, from `fonts-inter`, at build time) |
| `../../control-plane/dashboard/app.css` | The Control Plane dashboard: the same palette (Onyx bars, a Pastel Indigo accent with Carbon Black on it, `lilac.700` as ink on light) |
| `../../packages/boswas-compat-manager/data/boswas-compat-manager.svg` | Compatibility Manager icon (does not carry the mark) |

The package `boswas-branding` installs the mark as
`/usr/share/boswas/branding/boswas-os-mark.svg`, for other components.

## Boot and login

| Source | What it becomes |
|--------|-----------------|
| `boot-splash.svg` | The live and installation medium's boot menu (GRUB) |
| `boswas-os-mark.svg` | The Boswas boot screen, drawn by `boswas-bootsplash` from the mark's geometry ([its README](../../packages/boswas-bootsplash/README.md) says how the arches come in and go). The glyphs come from Debian's `fonts-inter` at build time and are built into the program. Its colours are Boswas UI tokens, and the mark keeps its own colours |
| `login-logo.svg` | The horizontal lockup, inlined to `/usr/share/boswas/branding/boswas-login-logo.svg`. It was the SDDM login screen's logo; the Boswas login screen does not show it, so the file is installed but unused. `login-logo-light.svg` is not installed |

The Plymouth theme (`plymouth/`), the session start-up splash (`splash/`,
KSplash) and the SDDM settings that were here are gone with Plymouth,
Plasma and SDDM: the boot screen is the package `boswas-bootsplash`, and
the login and lock screens are part of `boswas-shell` (package
`boswas-desktop`). The native desktop has no start-up splash.

The live medium boots with `splash`, so a USB boot shows the boot screen.
Installed systems get `quiet splash` and a hidden GRUB menu from
`/etc/default/grub.d/10-boswas.cfg` (boswas-os).

## Desktop pieces

| Source | What it becomes |
|--------|-----------------|
| `../ui/` | Boswas UI: the design tokens, the Prism colour schemes for KDE applications, and the Qt toolkit of the Boswas applications ([ui README](../ui/README.md)) |
| `../terminal/` | The Boswas terminal: `boswas-welcome`, a fast, files-only summary with version, kernel, architecture, live or installed session, and AppArmor and device agent state, plus the prompt (`bashrc`, with which Boswas Terminal starts bash; it sources `~/.bashrc` first). Turn the welcome off per user with `~/.config/boswas/no-welcome` |
| `../defaults/` | System-wide defaults for KDE applications a user installs (the Boswas Prism colour scheme and icon theme, and the Breeze widget style where it is installed), installed in `/usr/share/boswas/kde-settings`, which `boswas-session` appends to `XDG_CONFIG_DIRS`; and a Firefox policy (removes the "Debian packages" search engine) |

Start is part of `boswas-shell`. The Boswas Launcher applet that was
in `../launcher/` (KDE's Kickoff under the Boswas name) is gone with
Plasma.

## Typography

* **Brand lettering** (BOSWAS OS, BOSWAS, OS) is set in **Inter**, in
  capitals: SemiBold for the name, Regular for "OS", tracked +30 %;
  artwork uses the outlined wordmarks.
* **Secondary text** in artwork (versions, "Installer") is set in Inter,
  with Lato as the fallback. The ISO build renders it with `rsvg-convert`
  in the build container, which has both fonts.
* **The desktop UI** (taskbar, Start, window titles, lock and login
  screens with their clock, the boot screen, the Boswas applications)
  uses Inter, with Noto Sans, Lato and DejaVu Sans as fallbacks
  (`type.family` in `../ui/tokens.json`); display headings use Inter too
  (`type.display-family`).
* **The boot menu** is set in Inter SemiBold: `build/scripts/render-branding.sh`
  makes two GRUB fonts (16 and 18 pixels) from `fonts-inter`.
* **Orbitron** (`../fonts/orbitron/`, SIL OFL 1.1) was the display
  typeface of the brand before this one. The brand no longer uses it: no
  wordmark, no artwork and not the boot menu. `boswas-branding` still
  installs its six static weights in `/usr/share/fonts/truetype/orbitron/`,
  unmodified, with the licence, because the package tests and other parts
  of the tree still name the font; it can leave the image when they do not.
  "Orbitron" is a Reserved Font Name, so a modified version must not use
  that name.
* **The Control Plane dashboard** uses the system UI font: its
  Content-Security-Policy and tests allow no web fonts. It sets the name
  as the wordmark does (capitals, semibold, widely tracked).

## Regenerating

```sh
python3 desktop/branding/tools/build_mark.py          # the mark, its variants, the app icon and the favicon
sudo apt-get install python3-fonttools fonts-inter
python3 desktop/branding/tools/build_wordmarks.py     # the wordmarks
```

Both tools take `--check`, which fails if a committed file is stale.
`build_mark.py` uses the Python standard library only, and
`build_wordmarks.py` also needs fontTools and Inter. Both are
deterministic. The tests run with `python3 -B -m unittest discover -s tests`
from this directory. After a change of the mark's construction, run
`desktop/presets/tools/build_presets.py` too: the Lilac wallpaper is drawn
from the same arch, and a test of the presets compares the two.

## What is tested and what is not

The tests hold the mark's format, the two arches and their colours, that
each arch is a crescent that leans to the right, that the ink is centred
and clear of the edges, that the back arch lies under the front one in the
colour mark and stands clear of it by the gap in the one-colour and the
simplified mark, that the generators are deterministic and the committed
files match them, the colours of all brand art against the token palette,
and the boot menu's panel, fonts and contrasts.

The mark was judged on renderings (256, 128, 96, 64, 48, 32, 24 and 16
pixels, on Obsidian and on Frost White), made with Qt's SVG renderer and
with librsvg 2.58. Not checked: the mark on a display, in print, or in a
single ink on paper; the boot menu in GRUB (the fonts are made by
`grub-mkfont` from an OpenType font with PostScript outlines, which was
not run where this was written; the name the theme asks for,
"Inter SemiBold Regular 16", follows from the file's style flags); the
installer banner in the Debian Installer.

## History

The first Boswas OS logo was supplied by Boswas Group as a raster image
only (`source/boswas-os-logo.png`). It was a "b" with a gold stem and dot
and a silver ring and swoosh, on navy. Its wordmarks were set in Orbitron.
Until this mark, `tools/trace_mark.py` vectorised that image with potrace
into the mark files. The traced mark is retired, and so is its tool. The
originals stay in `source/` for reference:

| File | What it is |
|------|------------|
| `source/boswas-os-logo.png` | The first Boswas OS logo, as supplied by Boswas Group |
| `source/boswas-group-logo.png`, `source/boswas-group-wordmark.png` | The Boswas Group logo and wordmark. They were used in artwork before the Boswas OS logo |

The second mark (3.0~alpha1, until December 2026) kept that logo's idea (a
stem, a round bowl and a dot) in the interface's blue palette.

The final logo of that round (concept B4, December 2026) was the Boswas
Group gear and arc holding a command prompt, in boot black, white and
terminal green, with the wordmark in Orbitron. The twin arcs replace it
(Platinum Lilac, ADR-0106): the owner's reference shows two lilac arcs and
the palette's name, and the mark is drawn from that reference's
proportions, a third higher, so that it holds in a square.

## Earlier brand palette

The first logo's navy, gold and silver are no longer the mark's colours.
They are still used in places that were not redrawn: the earlier Boswas
and Boswas Light icon themes, the Compatibility Manager icon and some of
the ten earlier presets (Horizon, Midnight, Pearl). The interface palette
is Platinum Lilac: [`../ui/README.md`](../ui/README.md).

| Token | Hex | Use |
|-------|-----|-----|
| Navy 950 | `#090F1B` | Deep background |
| Navy 900 | `#0B1220` | Headers |
| Navy 800 | `#111A2B` | Window background |
| Gold 300 | `#FBD693` | Highlight, glows |
| Gold 400 | `#EBC786` | Hover, highlights |
| Gold 500 | `#D9B26E` | Accent, selection, focus |
| Gold 600 | `#B5935C` | Shade, alternate selection |
| Silver 200 | `#D4DDEC` | Highlight, rings |
| Silver 400 | `#AEB7C7` | Flat silver |
| Silver 800 | `#3C485C` | Shade, low glows |
| Text | `#E8EEF6` | Primary text and lettering on dark |
| Muted | `#A8B3C7` | Secondary text |

Warnings use orange (KDE `240,150,70`, dashboard `#E0861A`).
