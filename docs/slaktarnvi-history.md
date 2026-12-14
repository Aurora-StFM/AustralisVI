# SlaktarnVI's history (before AustralisVI)

AustralisVI is a fork of [SlaktarnVI](https://github.com/Slaktarn700/SlaktarnVI) by Slaktarn, taken at its
release **2026-12-08.4**. What follows is SlaktarnVI's own record up to then, as its README had it: its release
notes, its measurements and the PC they were made on. The work and the numbers are Slaktarn's and its
contributors'; AustralisVI's own changes are in this repository's history from the fork on.

<p align="center">
  <img src="assets/glance-3.svg" alt="At a glance: runs on Linux with an AMD Radeon card; about 46 real frames a second, 93 shown, on an RX 9070 XT at 1440p; one command installs and updates it; no game files included, made for version 1.0.2.1." width="100%">
</p>

## Performance (SlaktarnVI 2026-12-07)

<p align="center">
  <img src="assets/fps-2026-12-07c.svg" alt="Frames per second on the tested PC: Smooth preset 46.2 real and 93.4 shown; uncapped about 67 real; the previous release 43.1 real with ray tracing off." width="100%">
</p>

| Settings, 2560x1440, open world | Real frames a second | Shown |
|---|---|---|
| **Smooth**: FSR Quality, FSR frame generation 2x, cap 60 (2026-12-07) | median 46.2, slowest tenth 39.7 | median 93.4 |
| **Uncapped**: the title's own upscaler, no cap (2026-12-06) | median 66.8, slowest tenth 53.4 | the same |
| Previous release, ray tracing off (2026-12-02) | median 43.1 | the same |

Measured on one PC (see Tested system below), with ray tracing on unless said.

## Release notes

**2026-12-08.4**

- The stats box is off until you turn it on (in the launcher, or F3, F4 and F5 in the game); presets no longer
  switch it on.
- The shader box shows only at the start and for big loads (the world's first batch of about 23,000 shaders),
  not in the middle of a scene for a few new ones.
- Launcher: the background appears as soon as the game folder is chosen on a first start; the settings pages'
  soft background is smooth in the AppImage too; "Your own keys" opens the full keys file with every key and its
  comments; the AppImage says only when a newer release is out.
- Tested here: the AppImage, 8 minutes in the game with FSR 4 frame generation, no errors.

**2026-12-08.3**

- **AustralisVI.AppImage:** download one file and run it; nothing to build. See Download above.
- **FSR 4 frame generation on RX 9000 cards, without the ghost:** with FSR 4 and FSR frame generation on, the
  launcher starts the game on GE-Proton 11-16 or newer (when installed) and tells Wine that the program runs on
  Windows 11, which AMD's machine-learning frame generation needs. The trail behind the car while driving is gone.
  Other cards, or without such a GE-Proton, keep FSR 3.1's frame generation. Tested here on an RX 9070 XT with
  GE-Proton 11-17.

**2026-12-08.2**

- Resolutions for every connected monitor: with several monitors, the launcher and the settings menu offer a
  resolution if one of them can show it, not only the primary one (a 1440p monitor beside 1080p ones had no
  2560x1440, issue 62).
- larp's newest Linux test build (v1.2.6-linux-rc.2): the game's samplers are made in a fixed order under Wine,
  so cached pipelines are found again on later starts; a queue fence kept alive while it is waited for; ray
  tracing's index buffers sized from every block; flight controls and IJKL apart from throttle and camera;
  spatial audio falls back to a working output.
- The first start after the update rebuilds the pipeline cache once (here: ready 23 seconds after start).
- Opt-in, Linux only: `LARP_TITLE_TEXTURES_IN_HEAPS=1` keeps the game's textures in long-lived memory, against
  GPU faults when the game reads a texture it already released. Off by default.

**2026-12-08**

- Fewer GPU faults: copies and sparse memory are ordered correctly, invalid barriers are corrected, a memory
  layout error and a race in reading results back are fixed, and the memory allocator no longer frees a block it
  still uses (from larp v1.2.5).
- Less work per frame: empty command lists are no longer sent to the card, repeated draw-state calls are
  skipped, and presenting a frame takes a shorter path.
- Mouse capture belongs to the window that took it, and Raw Input follows the window the game draws in. The F1
  menu, the hidden cursor and F2 work as before.
- A card without features the game needs is refused at the start with a message, instead of a crash later.
- Audio and loading fixes. The shader cache is kept: no rebuild after the update.
- Tested here for 13 minutes in the world on an RX 9070 XT at 3440x1440: no crash, the game's own frames 45 per
  second median (frame generation on).

**2026-12-07.5**

- larp's newest Linux release (v1.2.4-linux): a fix for flickering bands on glass with AMD's Linux driver,
  ray-traced lighting that no longer goes black without Microsoft's shader compiler, a fix for a shader crash on
  RX 9000 cards, shaders that older Protons can read, a faster first build, and fixes in loading, audio, input
  and the shader cache.
- The log's first line names SlaktarnVI and its version, so a log in an issue says which build it came from.
- Tested here for 15 minutes in the world on an RX 9070 XT at 3440x1440: no crash, the game's own frames 47 per
  second median (frame generation on).
- Added the same evening, by lyricalfrog3 (pull request 61): the launcher asks for FSR 4 on every card, not only
  the RX 9000 series. AMD's runtime runs FSR 4 where the card's driver takes it (an RX 6700 XT ran FSR 4.1.1 for
  an hour) and FSR 3.1 elsewhere. If FSR 4 costs your card too much, turn it off on the GRAPHICS page: that gives
  FSR 3.1 as before.

**2026-12-07.4**

- Ultrawide: 3440x1440 (21:9) and 5120x1440 (32:9) in the launcher and the settings menu, offered only on a
  monitor that can show them. The picture fills the screen, the game lays out its interface across the whole
  width, and full-screen videos keep their 16:9 shape with black at the sides (videos on screens in the world
  stay as they are). Normal resolutions are as before.
- The launcher and the settings menu offer only resolutions your monitor can show.
- Cards with 10 to 14 GB (RX 6700 XT and others with 12 GB) get a streaming budget of 3000 MB, so the game no
  longer runs out of the card's memory after a few minutes; the log warns when a card's use passes its budget.
- The settings menu's Console choice now counts; the previous run's hardware log is kept.
- Built-in graphics with memory shared with the PC (such as a Ryzen AI MAX) are no longer reported as missing
  memory (they are not tested here).

**2026-12-07.3**

- The latest larp runtime: faster shader translation and pipeline loading, a faster memory allocator, and many
  stability fixes (from larp's own changes).
- DualSense and DualShock 4: the touchpad, and the light bar, trigger strength and haptics on the Controls tab.
- A mouse freed with F2 stays free when the settings menu closes.
- A Russian translation, and the Polish one brought up to date.

**2026-12-07.2**

- The settings menu on F1, redone: mouse, tabs, presets, plain explanations, Apply and Discard.
- Resolution, window mode, frame cap, upscaler, frame generation, input, button icons and the mouse can be
  changed in the launcher or in the game, and are saved for the next game.
- Three stats boxes on F3, F4 and F5, in the menu's colours: full, detailed (with the lows and the PC's
  sensors) and compact.
- AMD FSR 4 on RX 9000 cards.
- Launcher improvements: the card's name, update notes, and its own music.

**2026-12-07**

- A new runtime, with the title's own ray tracing.
- A simpler setup: no driver or Proton to build.
- Settings start fresh in `~/.local/share/larp-linux`, so the game's folder is asked for once more.
- The keys as before: F1, F2, F3, Page Up and Page Down.
- The pipeline box in the middle of the screen, with "Be patient please." under it.
- A freeze when flipping a car is fixed.

**Known problems**

- Frame generation leaves a ghost behind fast-moving things, such as the car while driving. A fix is being
  looked at; frame generation can be turned off on the GRAPHICS page.
- Graphics quality changes wait for the next start, and High and Ultra are not offered (see the README's settings menu section).
- In testing, the game froze once about half a minute after the frame generator was switched while playing.
  If it happens to you, please report it with the log.
- In testing at 3440x1440, the game stopped once about 12 seconds into the world (the graphics card was lost),
  and not in the runs after it. If it happens to you, please report it with the log.
- The previous release's `VICTORY_*` switches no longer apply; the settings are now `LARP_*`
  ([environment-variables.md](environment-variables.md)).

<details>
<summary><b>Tested system</b></summary>

| Part | Version |
|---|---|
| OS | CachyOS, kernel 7.3.5-2-cachyos |
| GPU | AMD Radeon RX 9070 XT (RDNA 4), 16 GB, resizable BAR on |
| GPU driver | Mesa 26.3.1 (RADV), the system's |
| CPU | AMD Ryzen 7 9800X3D, 8 cores |
| RAM | 32 GB |
| Proton | Proton Experimental `experimental-11.0-20261112` |
| Rust | 1.98.1, target `x86_64-pc-windows-msvc`, built with `cargo-xwin` |
| Python | 3.14 with PySide6 6.12, for the launcher |

</details>
