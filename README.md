<p align="center">
  <img src="linux/launcher/australisvi.svg" alt="AustralisVI" width="140">
</p>

<h1 align="center">AustralisVI</h1>

<p align="center">
  A launcher for <a href="https://github.com/larpcity/larp">larp</a> on Linux: your own copy of an Xbox Series
  title under Proton, with the larp build of your choice, on AMD or NVIDIA, with mouse or controller.
</p>

<p align="center">
  <a href="#what-it-is">What it is</a> &nbsp;&middot;&nbsp;
  <a href="#install">Install</a> &nbsp;&middot;&nbsp;
  <a href="#runners">Runners</a> &nbsp;&middot;&nbsp;
  <a href="#controller">Controller</a> &nbsp;&middot;&nbsp;
  <a href="#cloud-saves">Cloud saves</a> &nbsp;&middot;&nbsp;
  <a href="#steam-and-steamos">Steam</a> &nbsp;&middot;&nbsp;
  <a href="#the-launcher">The launcher</a> &nbsp;&middot;&nbsp;
  <a href="#help">Help</a> &nbsp;&middot;&nbsp;
  <a href="#credits-and-license">Credits</a>
</p>

> [!IMPORTANT]
> No game files, code or assets are in this repository. You need your own legally obtained copy of the title.
> This project is not affiliated with or endorsed by the title's developer or publisher, nor by Microsoft, AMD,
> NVIDIA or Valve.

## What it is

AustralisVI is a personal fork of [SlaktarnVI](https://github.com/Slaktarn700/SlaktarnVI) by Slaktarn. It keeps
SlaktarnVI's own larp build and its launcher (presets, setup, logs, the in-game settings menu) and adds:

| | |
|---|---|
| **Runners** | PLAY starts AustralisVI's own larp build, or another one you have: a [LarpCity](https://github.com/larpcity/larp/releases) release, a built [larp-amd-linux](https://github.com/StarMrGamer/larp-amd-linux) checkout, any larp folder with larp's Linux scripts. Each keeps its own Proton folder and caches; all of them play the same saves. |
| **NVIDIA** | AustralisVI's own build runs on AMD Radeon only, but other runners need not: on an NVIDIA PC the launcher installs and runs for them, recognises the NVIDIA card (also beside a Radeon built into the processor) and leaves DLSS to the runner. |
| **Controller** | The whole launcher works with a pad: Xbox, PlayStation, or Steam Input's virtual one. Full screen in SteamOS's Game Mode. |
| **Series S mode** | One switch to have the game run as an Xbox Series S: its lighter picture and smaller memory budgets, for cards of 6 to 12 GB. With every runner. |
| **Cloud saves** | Your saves in Google Drive, OneDrive, Dropbox, Nextcloud… through rclone: downloaded before PLAY when another PC played since, uploaded when the game ends, with a history to go back to. |
| **Its own look** | The icon's night sky and moving aurorae behind everything, the pages in a sidebar, no launcher music. |

**Planned:** a *play straight away* mode for Game Mode.

## Requirements

| | AustralisVI's own build | Another runner |
|---|---|---|
| **System** | Linux: Arch or CachyOS, Fedora, Debian or Ubuntu; SteamOS (see [Steam and SteamOS](#steam-and-steamos)) | the same |
| **Graphics** | AMD Radeon, resizable BAR on ("Above 4G Decoding" and "Re-Size BAR" in the BIOS; the launcher checks it on PCs without an NVIDIA or Intel card, and on those for a dedicated AMD card) | what that runner supports: LarpCity runs on AMD and NVIDIA |
| **Memory** | about 12 GB of RAM free when the game starts | the same, at least |
| **Proton** | Proton Experimental from Steam; for FSR 4 frame generation on RX 9000 cards also GE-Proton 11-16 or newer | the one its scripts pick: LarpCity wants GE-Proton 11-16 or newer, or Proton Experimental |
| **Tools** | built by the installer | `umu-run`, `winetricks` and `cabextract` (see [Runners](#runners)) |
| **Game** | your own copy, version 1.0.2.1: the folder with its executable and its `.rpf` files | the same |

## Install

AustralisVI has no AppImage release yet, so it is installed from source. Open a terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Aurora-StFM/AustralisVI/main/install.sh | bash
```

It checks the PC first and asks before it installs anything. Then it:

1. installs the tools your system lacks (git, curl, Python; on AMD also clang, lld and llvm for the build)
2. clones this repository into `~/AustralisVI`
3. sets up the launcher's Qt (PySide6): your system's if it has one, else in `linux/.venv`
4. **on an AMD PC:** installs Rust in your home folder, builds AustralisVI's own larp from source, and fetches
   Microsoft's shader compiler and AMD FSR, each checked by its SHA-256. The first build takes a while.
   **On a PC without an AMD card** this step is left out: the launcher is installed alone, for other runners.
5. asks where your game is and adds AustralisVI to your applications menu.

The same command updates it later, as does the launcher's **TOOLS, Update AustralisVI** (a `git pull` and a new
build of what changed). An update leaves alone a clone with changes of your own in it. Update does not start a
first build: where AustralisVI's own larp was never built (on an NVIDIA PC, say), it updates the launcher alone.

<details>
<summary>Installer options</summary>

| Option | Does |
|---|---|
| `--game <folder>` | Your game's folder, without the question |
| `--dir <folder>` | Where the source goes (default `~/AustralisVI`) |
| `--yes` | Yes to every question |
| `--check` | Says what is there and what is missing, changes nothing |
| `--launcher-only` | The launcher alone, for other runners: AustralisVI's own build is left out |
| `--no-fsr` | Leaves AMD FSR out |
| `--no-menu`, `--no-launch` | No menu entry; do not start the launcher at the end |

</details>

<details>
<summary>By hand, for example on Fedora with NVIDIA</summary>

```bash
sudo dnf install git python3-pyside6
git clone https://github.com/Aurora-StFM/AustralisVI ~/AustralisVI
~/AustralisVI/linux/menu-entry.sh     # AustralisVI in the applications menu, with its icon
```

Start it from the menu (or `~/AustralisVI/linux/valhalla.sh`). `menu-entry.sh` points the entry at the clone it is
in: run it again after moving the clone, or with `--remove` to take it out.

The launcher starts its Python with `-I`, which ignores packages pip put in your home folder: use your
distribution's PySide6 (`python3-pyside6`) or the installer's `linux/.venv`. Update with `git pull` in
`~/AustralisVI`. For the card's memory on NVIDIA the launcher asks `nvidia-smi` (Fedora with RPM Fusion's
driver: `xorg-x11-drv-nvidia-cuda`).

</details>

## Play

Start **AustralisVI** from your applications menu, pick a preset (the one it suggests for your card, or
**Smooth**) and press **PLAY**.

The first start of a runner builds the game's pipelines before the menu, which takes a while (LarpCity: up to
30 to 60 minutes); a box on screen shows how far it is. This happens once, and again after an update that changes
the shader translation. Later starts are quick.

## Runners

**SYSTEM, Runner** chooses which larp PLAY starts:

- **AustralisVI (built in):** this repository's own build, started by `linux/run.sh` with Proton Experimental.
  AMD only. Its settings, saves and caches are in `~/.local/share/larp-linux` (the same folder SlaktarnVI uses,
  so an existing SlaktarnVI setup is taken over as it is).
- **Another larp folder:** one with larp's Linux scripts, `linux/run.sh` and `linux/common.sh`: a LarpCity
  release (with `bin/larp.exe`) or a source checkout that was built. The launcher finds them in `~`, `~/Games`,
  `~/Downloads`, `~/Applications`, `~/Projects` and VILauncher's projects; **Add folder** takes one from
  anywhere.
- **VODKA:** an extracted [VODKA](https://github.com/skuza-oss/vodka/releases) Linux archive
  (`vodka-linux-x86_64.tar.gz`: `vodka.exe` beside its `linux/` folder) or a built checkout. Found in the same
  places. Its scripts are VODKA's own, so the launcher gives it its folders one by one (`LARP_LINUX_DATA`,
  `LARP_LINUX_CACHE`, `WINEPREFIX`, its log as `LARP_LOG_FILE`) and Series S after `--`. Its **Set up** downloads
  and checks Microsoft's shader compiler (`curl`, `cabextract`; no winetricks) and then prepares its shaders
  (`--prepare balanced`), which also makes its Proton prefix. VODKA comes without NVIDIA's DLSS DLL: on an
  NVIDIA PC the launcher gives it a `dlss` folder beside `vodka.exe`, or a LarpCity release's `bin/dlss`, as
  `LARP_DLSS_PATH`. Its output size is given as `LARP_RESOLUTION` (VODKA takes it from its launcher alone, not
  from settings.ini or F10): GRAPHICS, **Output resolution**, by default the size of your screen's shape (1920x1200
  on a 16:10 screen, 1920x1080 on 16:9, 3440x1440 on 21:9), so the picture is not stretched. Its scripts pick the newest GE-Proton (11-16 or later), else Proton Experimental; its own
  Tauri launcher is not used. Saves and the F10 settings page work as for LarpCity.

**TOOLS, Graphics DLLs** downloads the optional DLLs larp builds load from a folder: NVIDIA DLSS, DLSS Ray
Reconstruction, Reflex 2 Frame Warp, Streamline (DLSS frame generation, Reflex), the MFG-Unlocker, the DLSS INT8
accelerator, AMD FSR, Intel XeSS and SDL3. It is VODKA's launcher's list: the same releases (NVIDIA's, AMD's,
Intel's, libsdl's and the projects' own), and every file and pinned archive is checked against VODKA's SHA-256
before it is put in place. **Get them** takes the ones for this PC's card. They are kept in
`~/.local/share/australisvi/dlls/` and given to every runner that has none of its own (`LARP_DLSS_PATH`,
`LARP_STREAMLINE_DIR`, `LARP_FSR_PATH`, `LARP_XESS_PATH`, `LARP_SDL_PATH`, `LARP_MFG_UNLOCKER`,
`LARP_DLSS_INT8_DIR`): a LarpCity release's own `bin/dlss` or `bin/fsr` is used before them, and a switch you set
for the runner wins over both. The INT8 accelerator is only used once you set `LARP_DLSS_INT8` in the runner's
switches. VODKA's Windows-only ones (the Agility SDK, DLSS 5 neural rendering) are not offered.

Such a runner is started with **its own** `run.sh`, so it starts Proton its own way (with `umu-run`) and keeps up
with its project's changes. AustralisVI gives it:

- **a folder of its own**, `~/.local/share/australisvi/runners/<name>`, for its Proton prefix, caches and
  `play.log`: builds that translate shaders differently must not share caches.
- **the shared saves:** its `data/7952987A/saves` (the game's save containers) and `data/7952987A/storage` are
  links to the built-in one's in `~/.local/share/larp-linux/data/7952987A/`, so your progress follows you from
  runner to runner. Linked when the launcher opens and before each game. Saves a runner made by itself before
  are never deleted: moved into the shared folder when that has none yet (the newest runner's first), else
  renamed and kept beside the link.
- **the launcher's settings** as larp's `LARP_*` switches: window mode, frame cap, FSR on or off, frame
  generation, controls, button icons, mouse and the stats box (and Series S as `--console series-s`, as larp's
  `series-s.cmd` does on Windows). Not the resolution (larp's docs warn
  that `LARP_RESOLUTION` crashes Series X builds), and with an NVIDIA card not the upscaler, so the runner picks
  DLSS where it has it. Its own settings menu (F10 in LarpCity) has the rest.
- **its own settings, on GRAPHICS:** once a LarpCity runner has started once, it has a `settings.ini` that its F10
  menu shows and writes (upscaler with DLSS, FSR or DittoSR, upscaler mode, frame generation up to 6x, Reflex,
  texture detail, frame-rate cap, resolution and the rest). GRAPHICS then shows that file's options in place of
  the launcher's resolution, frame cap and FidelityFX, and writes a change back into it, so the launcher and F10
  always show the same. For those, the launcher passes no `LARP_*` switch, and run.sh's own defaults for them
  (60 fps, DLSS balanced, Reflex boost...) are kept out, since a switch set in the environment locks that option
  in F10. A switch you type for the runner on SYSTEM still wins, and shows as fixed.
- **your own switches** for it, typed in SYSTEM (for example `LARP_LINUX_GPU=nvidia`).
- **a clean environment:** variables that another launcher or an AppImage may have left (`PYTHONHOME`,
  `PYTHONPATH` and the like, which break Proton's Python) are taken out, and `~/.local/bin` comes first on `PATH`.

**Set up** (PLAY offers it too) runs the runner's `setup.sh` once: its Proton prefix and Microsoft's
`d3dcompiler_47` for ray tracing, with winetricks given that Proton's Wine.

A runner needs `umu-run`, `winetricks` and `cabextract`. On Arch and Fedora they are packages (`umu-launcher`,
`winetricks`, `cabextract`). On SteamOS, whose system is read-only, put them in `~/.local/bin`:

```bash
mkdir -p ~/.local/bin && cd /tmp
# umu-run: umu-launcher's zipapp (needs only python3)
curl -L "$(curl -s https://api.github.com/repos/Open-Wine-Components/umu-launcher/releases/latest \
  | grep -o 'https://[^"]*zipapp\.tar' | head -1)" | tar -x
cp "$(find /tmp -maxdepth 3 -name umu-run -type f 2>/dev/null | head -1)" ~/.local/bin/
# winetricks: one shell script
curl -Lo ~/.local/bin/winetricks https://raw.githubusercontent.com/Winetricks/winetricks/master/src/winetricks
chmod +x ~/.local/bin/umu-run ~/.local/bin/winetricks
# cabextract: from a distrobox (here one called devbox, Arch), exported to the host
distrobox enter devbox -- sudo pacman -S --needed cabextract
distrobox enter devbox -- distrobox-export --bin /usr/bin/cabextract --export-path ~/.local/bin
```

## Cloud saves

**SYSTEM, Cloud saves** keeps your saves in an [rclone](https://rclone.org) remote, so every PC you play on has
the same progress. Set the remote up once per PC with rclone (`rclone config`) or a program for it such as Rclone
Manager, then choose it there, and the folder in it (typed, or **Browse…**, which also makes a new one); the
saves go into `saves/7952987A/` in that folder. What is synced is the game's `saves/` folder and its `storage/`
folder without `storage/settings/` (the game's own picture settings, which stay each PC's). A remote set up on one PC can be copied to another with rclone's config file
(`rclone config file` says where it is; it holds the remote's login).

| When | What happens |
|---|---|
| **PLAY** | If another PC uploaded a newer save since, it is downloaded first (this PC's is backed up). If this PC's is newer (an earlier upload failed), it goes up. Then the cloud is told this PC plays. |
| **The game ends** | This PC's save is uploaded if it changed; the cloud's before it moves into its history. |
| **Both changed** (played on two PCs without syncing between) | You are asked which to keep, with when and where each is from. The other one is not lost: it goes into the history. |
| **Another PC is still playing** | PLAY says so (it started and has not uploaded since) and asks before starting here. |
| **No network** | PLAY asks, and the game can start anyway; the save is uploaded at the next sync that reaches the cloud. |

**Download saves** and **Upload saves** do one of them by hand, whatever the PCs did (asking first when that
replaces a newer save; the replaced one is kept). **Restore…** brings back one of the cloud's last 10 saves (the current one goes into the history, so that can be
undone too); this PC's saves replaced by a download are also kept, in `~/.local/share/larp-linux/cloud-backups`.
Nothing is synced while the game runs. What goes up is the title's save folder (shared by all runners) without
its `settings/` folder: the game's picture and options stay each PC's own. Choosing another folder starts
afresh there; the one before is left as it is.

rclone itself is not part of AustralisVI: install your distribution's `rclone` package, or on SteamOS put the
`rclone` program from [rclone's downloads](https://rclone.org/downloads/) (Linux, amd64) in `~/.local/bin`.
Google Drive needs a client ID of your own since rclone's shared one is being retired; rclone's
[Google Drive page](https://rclone.org/drive/#making-your-own-client-id) says how.

## Controller

The launcher works with a game controller as well as with the mouse:

| Button | Does |
|---|---|
| D-pad / left stick | Moves to the nearest control that way (repeats while held) |
| A (Cross) | Presses a button or switch, opens a list; in a list, picks |
| B (Circle) | Closes a list or a message, else back to PLAY |
| LB / RB (L1 / R1) | The page before / after |
| Start (Options) | PLAY |
| Right stick | Scrolls the page |

While a pad is in use the focused control has a ring and the buttons are named at the bottom, in PlayStation's
names for a PlayStation pad; a mouse click hides them. While the game runs, the launcher leaves the pad alone.

It reads Linux's joystick devices (`/dev/input/js*`) itself, with each device's own button map from the kernel,
so it needs nothing installed: an Xbox pad, a DualSense and Steam Input's virtual pad (which is what the Steam
Deck's controls are under Steam) all work. When Steam Input's virtual pad is there, it listens to that one only (see below).

## Steam and SteamOS

**Adding it to Steam:** TOOLS, **Add to Steam**, in Desktop Mode. It puts AustralisVI in every Steam account's
library on this PC as a non-Steam game, with its own artwork (the pictures in
[linux/launcher/steam-art](linux/launcher/steam-art/README.md)), and leaves your other non-Steam games as they are.
Steam has to be closed for it (it writes its list of non-Steam games when it closes): the button asks, closes
Steam and starts it again. Pressed again later (**Update in Steam**) it brings the shortcut and the artwork up to
date, also one you added by hand. By hand works too: Steam, **Games, Add a Non-Steam Game to My Library**, and
tick AustralisVI (from your applications menu; `linux/menu-entry.sh` puts it there if the installer did not). In its **Properties**:

- **Compatibility:** leave it on *Default*. AustralisVI is a Linux program that starts Proton itself; a forced
  Proton or Steam Linux Runtime would wrap it in another layer.
- **Controller:** keep **Steam Input on**, with a gamepad layout (gyro as you like). Steam then silences its
  virtual pad while its menus (the Steam menu, Quick Access) are open, so pressing buttons there does not reach
  the game or the launcher. With Steam Input off, the game reads the controller directly and also sees what you
  press in Steam's menus; Steam cannot stop that. Choose PlayStation button icons in CONTROLS to keep them.

In Game Mode the launcher opens full screen.

**On SteamOS**, run AustralisVI on the host, not inside a distrobox: Proton needs 32-bit libraries, which SteamOS
has and a plain Arch container does not (`/lib/ld-linux.so.2: could not open`), and `umu-run` starts its own
container, which does not nest well in distrobox's.

## The launcher

| Page | What is there |
|---|---|
| **PLAY** | The presets, the one suggested for your card, what is missing, PLAY and STOP |
| **GRAPHICS** | Resolution, full screen, frame cap, upscaler and its quality, FSR 4, frame generation and its type, **Series S mode** |
| **PERFORMANCE** | The stats box and its style, the hardware log |
| **SYSTEM** | The runner, cloud saves, the game's folder (with **Find it**), and what was found on this PC |
| **TOOLS** | **Add to Steam**, Get the DLLs, Update AustralisVI, Clear caches, the logs, and **Copy a report** |
| **CONTROLS** | Keyboard and mouse, button icons, mouse sensitivity, your own keys |

### Presets

| Preset | Resolution | Upscaler | Frame generation | Cap | For |
|---|---|---|---|---|---|
| **Smooth** | 2560x1440 | AMD FSR Quality | FSR 2x | 60 fps | the tested settings, the default |
| **Uncapped** | 2560x1440 | the title's own | off | none | the most real frames |
| **Low** | 1920x1080 | AMD FSR Performance | off | 30 fps | cards up to 8 GB |
| **Medium** | 1920x1080 | AMD FSR Quality | FSR 2x | 60 fps | cards of 9 to 11 GB |
| **High** | 2560x1440 | AMD FSR Quality | off | 60 fps | cards of 12 to 14 GB |
| **Ultra** | 3840x2160 | AMD FSR Quality | FSR 2x | 60 fps | cards of 15 GB and more |

PLAY suggests one by the card's memory (Smooth from 15 GB). On cards of 8 GB and less every preset is 1080p, and
4K needs 15 GB or more (else it is 1440p). A
change on GRAPHICS, or in the game's settings menu, makes it **Custom**; **Back to** returns to the preset.

### In the game (AustralisVI's own build)

| Key | Does |
|---|---|
| **F1** | The settings menu (also F10); F1 or Esc leaves it |
| **F2** | Holds or frees the mouse (also F6) |
| **F3**, **F4**, **F5** | The full, detailed and compact stats box; again hides it (F9 steps through the sizes) |
| **Page Up**, **Page Down** | Mouse sensitivity, more or less (also **[** and **]**) |
| **Alt+Enter** | Windowed or borderless full screen |

The settings menu has five tabs (Graphics, Display, Controls, Interface, System), works with mouse, keys or pad,
and saves to the same files as the launcher: what is changed in one shows in the other. Graphics quality changes
apply at the next start. The game's own controls are in [docs/controls-and-input.md](docs/controls-and-input.md);
other runners have their own keys (LarpCity: F10 settings, F9 stats).

## Help

| What you see | What to do |
|---|---|
| `Fatal Python error: Failed to import encodings module` | A launcher that started this one (VILauncher's AppImage, for example) left `PYTHONHOME` set. Start AustralisVI from its menu entry or a terminal of its own. |
| `/lib/ld-linux.so.2: could not open` | Proton runs where there are no 32-bit libraries: on SteamOS, run it on the host, not in a distrobox. |
| A runner says `umu-run` or `winetricks` is missing | Install them (see [Runners](#runners)). On SteamOS, check that `~/.local/bin` is on `PATH` in a terminal; the launcher adds it itself. |
| winetricks: `wineserver not found` | Use **Set up** in the launcher, which gives winetricks the runner's Proton Wine. |
| winetricks: `Cannot find cabextract` | Install `cabextract` (on SteamOS from a distrobox, see [Runners](#runners)). |
| "Proton's folder is not complete" | Move the named folder away and press PLAY again; its `first-start.log` says why Proton stopped. |
| Buttons pressed in Steam's menus reach the game | Turn Steam Input on for the shortcut (see [Steam and SteamOS](#steam-and-steamos)). |
| Cloud saves: the remote is not in the list | The launcher asks `rclone listremotes`, with rclone's own config file: run that in a terminal; a program that keeps its own config elsewhere needs its remote added to rclone's (or the file copied there). |
| Cloud saves: "could not be synced" | No network, or the remote's login expired: `rclone lsd <remote>:` in a terminal says which (and `rclone config reconnect <remote>:` renews a login). |
| The suggested preset reads the wrong card | `nvidia-smi --query-gpu=name,memory.total --format=csv` should show your NVIDIA card; without `nvidia-smi` the memory is not known. |
| "not enough free memory" | Close other programs: about 12 GB of RAM must be free. |
| The first start waits at the menu | The pipelines are being built; the box on screen shows how far. |
| Something looks wrong after an update | TOOLS, **Clear caches**. |
| It ends without a word | Started from VS Code or another Electron program it can inherit a realtime limit of 0: start it from its own terminal or the menu. |
| The mouse is stuck | F2, F1 or Alt+Tab. |

To report a problem, open an [issue](https://github.com/Aurora-StFM/AustralisVI/issues) with what you did and
**Copy a report** from TOOLS (read it first; your folder names are left out). The logs: `larp.log` and
`launcher.log` in `~/.local/share/larp-linux/logs/` for the built-in runner, `play.log` and `run-output.log` in
`~/.local/share/australisvi/runners/<name>/` for another. Please post no game files or links to them.

<details>
<summary><b>For developers</b></summary>

```bash
./linux/setup-build.sh                                              # AustralisVI's own larp, release build
LARP_HOME=~/australisvi-test GAME_DIR=<game folder> ./linux/run.sh  # start it without the launcher
python3 -I linux/launcher/valhalla.py --selftest                    # the launcher's checks, no window
cd linux/launcher && QT_QPA_PLATFORM=offscreen python3 -I test_runners.py   # also test_padnav.py, test_cloud.py, test_valhalla.py
python3 -I linux/launcher/cloudsave.py                              # cloud saves against rclone itself
./linux/appimage/build.sh <downloads folder>                        # an AppImage (see the script for its inputs)
```

The launcher is `linux/launcher/`: `valhalla.py` (the window), `runners.py` (other larp builds), `gamepad.py`
(controllers), `padnav.py` (moving the focus with a pad), `cloudsave.py` (cloud saves) and `steamshortcut.py`
(Steam's shortcut and artwork). larp's own tests are Windows programs too
(`cargo xwin test --no-run`) and run under Proton's Wine.

</details>

## Credits and license

GPL-3.0-or-later ([LICENSE](LICENSE)).

- **[SlaktarnVI](https://github.com/Slaktarn700/SlaktarnVI)** by Slaktarn, which AustralisVI is a fork of (at
  its release 2026-12-08.4): the Valhalla launcher, the larp build for Linux and AMD, the in-game settings menu
  and stats boxes, the installer and the AppImage. Its release notes, measurements and tested PC are kept in
  [docs/slaktarnvi-history.md](docs/slaktarnvi-history.md). Its contributors include
  [lyricalfrog3](https://github.com/lyricalfrog3) (FSR 4 on every card, the RX 6700 XT measurements).
- **[larp](https://github.com/larpcity/larp)** by gamingwithhomie and its contributors, on the original larp by
  CNF; its README is in [docs/README-larp.md](docs/README-larp.md).
- **Earlier work** SlaktarnVI was built on: [VIctory-xmem](https://github.com/lobomfz/VIctory-xmem) by lobomfz
  and [VIctory](https://github.com/Marvisak/VIctory) by Marvisak, with their contributors, credited in this
  repository's history.
- **Runners** are their projects' own: [LarpCity's releases](https://github.com/larpcity/larp/releases) and
  [larp-amd-linux](https://github.com/StarMrGamer/larp-amd-linux) by StarMrGamer.
