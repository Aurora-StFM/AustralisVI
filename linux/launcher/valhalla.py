#!/usr/bin/env python3
"""AustralisVI launcher: a fork of SlaktarnVI's Valhalla launcher, by Slaktarn.

Settings before the game starts (picture, AMD FSR upscaling and frame
generation, controls), a system check, tools and Play / Stop. It starts the
game through run.sh (larp under Proton) with the settings as larp's LARP_*
environment, so every run is the same as the tested ones.

    python3 launcher/valhalla.py            the window
    python3 launcher/valhalla.py --dry-run  print what Play would run
    python3 launcher/valhalla.py --selftest check the settings and presets
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent  # linux/: run.sh, proton-run.sh, keep/
# Caches, saves and settings: beside the scripts, or outside VIctory's source
# tree when they lie in one (the runtime refuses game-derived output inside
# it): ~/.local/share/larp-linux, or LARP_HOME.
STORE = Path(os.environ.get("LARP_HOME") or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "larp-linux")
SETTINGS_FILE = STORE / "launcher.json"
# The user's own keys (larp's controls.ini; run.sh hands it to larp when it is there).
CONTROLS_INI = STORE / "controls.ini"
LOG_DIR = STORE / "logs"
LOG_FILE = LOG_DIR / "larp.log"  # the game's (the run before: valhalla-previous.log)
LAUNCHER_LOG = LOG_DIR / "launcher.log"  # this program's, with what the start scripts say
# The program: this tree's build.
EXE = BASE.parent / "target" / "x86_64-pc-windows-msvc" / "release" / "larp.exe"
if os.environ.get("EXE"):
    EXE = Path(os.environ["EXE"])
FIDELITYFX = BASE / "keep" / "fidelityfx"
# Runners (runners.py): other larp builds PLAY can start, each with a folder of its own here.
sys.path.insert(0, str(HERE))  # (python3 -I leaves the script's own folder out of the path)
import runners  # noqa: E402
import cloudsave  # noqa: E402
import steamshortcut  # noqa: E402
import f10  # noqa: E402
import dlls  # noqa: E402
STEAM_ART = HERE / "steam-art"  # the pictures Add to Steam gives Steam (steam-art/README.md)
RUNNERS_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "australisvi" / "runners"
# Graphics DLLs downloaded on TOOLS (dlls.py), for every runner that has none of its own.
DLLS_HOME = RUNNERS_HOME.parent / "dlls"
BUILTIN_LOG = LOG_FILE


def game_exe(folder: Path) -> Path | None:
    """The game's executable in `folder`, as run.sh picks it: GAME_EXE names it, else the
    biggest one there."""
    if named := os.environ.get("GAME_EXE"):
        return folder / named if (folder / named).is_file() else None
    try:
        found = [p for p in folder.iterdir() if p.suffix.lower() == ".exe" and p.stat().st_size > 4096 << 10]
    except OSError:
        return None
    return max(found, key=lambda p: p.stat().st_size, default=None)


def private(text: str) -> str:
    """`text` without the user's folder, which holds their name."""
    home = str(Path.home())
    for form in (home, home.replace("/", "\\")):
        text = text.replace(form, "~")
    return text


def log(text: str) -> None:
    """A line of the launcher's log (never an error of its own)."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LAUNCHER_LOG, "a", encoding="utf-8") as f:
            for line in private(text).rstrip().splitlines() or [""]:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {line}\n")
    except OSError:
        pass


def begin_log() -> None:
    """At the launcher's start: the log before is kept once, what is here is said, and an
    error of ours is written down before it ends the program."""
    try:
        if LAUNCHER_LOG.exists() and LAUNCHER_LOG.stat().st_size > 1 << 20:
            LAUNCHER_LOG.replace(LAUNCHER_LOG.with_name("launcher-previous.log"))
    except OSError:
        pass
    log("launcher started")
    for what, found, ok in system_info():
        log(f"  {'ok     ' if ok else 'MISSING'} {what}: {found}")

    def failed(kind, value, trace) -> None:
        import traceback
        log("the launcher failed:\n" + "".join(traceback.format_exception(kind, value, trace)))
        sys.__excepthook__(kind, value, trace)
    sys.excepthook = failed


def read_tail(path: Path, size: int = 200_000) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - size))
            return f.read().decode(errors="replace")
    except OSError:
        return ""


def why_it_ended(tail: str) -> str:
    """What to tell the user of a game that ended by itself, from its log's end."""
    said = re.findall(r"^larp-linux: (.*)$", tail, re.M)
    if said:
        return said[-1]
    if m := re.findall(r"VIctory: (unhandled exception .*|host GPU failure.*|fatal.*)", tail):
        return "The game crashed: " + m[-1][:300]
    if m := re.findall(r"ends the program \(code 3\).*", tail):
        return "The Vulkan driver or Proton's Direct3D (vkd3d-proton) crashed, not the game: use Proton Experimental, update Mesa, and press Prepare in Tools."
    code = re.findall(r"^exit (\d+)$", tail, re.M)[-1:]
    said = {"3": "The Vulkan driver or Proton's Direct3D ended the game (code 3). Use Proton Experimental and update Mesa.",
            "53": "Wine could not load the program (code 53).",
            "137": "The system killed the game (code 137): no memory left, or a realtime limit (see README, Something is wrong).",
            "5": "The game crashed (code 5)."}.get(code[0] if code else "")
    lines = [line for line in tail.splitlines() if line.strip() and not re.match(r"(info|fixme|warn):", line)]
    if said:
        return said + " The last lines of its log:\n\n" + "\n".join(line[:200] for line in lines[-6:])
    return "The game ended by itself. The last lines of its log:\n\n" + "\n".join(line[:200] for line in lines[-6:])


def report(s: "Settings") -> str:
    """All a bug report needs, for the clipboard: the PC, the settings, and the logs' ends."""
    out = ["### PC"] + [f"{'ok     ' if ok else 'MISSING'} {what}: {found}" for what, found, ok in system_info()]
    out += ["", "### Settings"] + [f"{k}={v}" for k, v in sorted(asdict(s).items()) if k != "game_dir"]
    out += ["", "### Launcher log (end)", read_tail(LAUNCHER_LOG, 6_000)]
    game = read_tail(LOG_FILE, 12_000)
    head = ""
    try:
        with open(LOG_FILE, "rb") as f:
            head = f.read(6_000).decode(errors="replace")
    except OSError:
        pass
    out += ["", "### Game log (start)", head, "", "### Game log (end)", game]
    return private("\n".join(out))


def fsr_there() -> bool:
    """AMD's upscaler and the loader larp opens it through are in keep/fidelityfx."""
    return all((FIDELITYFX / f).exists() for f in ("amd_fidelityfx_upscaler_dx12.dll", "amd_fidelityfx_loader_dx12.dll"))


def folder_fault(path: Path) -> str:
    """Why a folder of this name is not found by a Windows program (Wine too): empty when it is fine.
    Windows drops a dot or a space at the end of a name (a folder beside it without the dot is
    opened instead), and has no names with these characters; the files then look missing, and the
    game does not start (issue 34 of the public repository)."""
    for part in Path(path).parts:
        if part in ("/", ".", ".."):
            continue
        if part[-1] in ". ":
            end = "dot" if part[-1] == "." else "space"
            return f'the folder name "{part}" ends with a {end}, which Windows programs cannot open: rename it without'
        bad = [c for c in '?*\\<>|"' if c in part]
        if bad:
            return f'the folder name "{part}" has a {bad[0]} in it, which Windows programs cannot open: rename it without'
    return ""


def dll_fault(data: bytes) -> str:
    """What is wrong with a DLL ("": a whole 64-bit x86 one; proton-run.sh checks the same)."""
    try:
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
            return "damaged or no DLL"
        machine, n = struct.unpack_from("<HH", data, pe + 4)
        table = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
        end = max(sum(struct.unpack_from("<II", data, table + 40 * i + 16)) for i in range(n))
    except (ValueError, struct.error):
        return "damaged or no DLL"
    if machine != 0x8664:
        return "for another processor (the x64 folder's is needed)"
    return "not whole (a download or unpacking that stopped?)" if len(data) < end else ""


def shader_compiler() -> tuple[str, bool]:
    """Microsoft's shader compiler, without which the world is black: what is there, and whether it will do."""
    for folder in (BASE / "keep" / "ms-d3d", EXE.parent):
        try:
            data = (folder / "d3dcompiler_47.dll").read_bytes()
        except OSError:
            continue
        if fault := dll_fault(data):
            return f"d3dcompiler_47.dll is {fault}", False
        if "6.3.9600".encode("utf-16-le") in data:
            return "too old (6.3.9600): the world would be black; use a Windows 10 or 11 SDK's", False
        return "found", True
    return "missing: the world would be black (Tools, Get the DLLs; or put d3dcompiler_47.dll in keep/ms-d3d)", False


def resizable_bar(cards: str = "/sys/class/drm") -> tuple[str, bool]:
    """Whether the processor reaches all of the AMD card's memory: without it the game does not start."""
    card = (0, 0)
    for f in Path(cards).glob("card[0-9]*/device/mem_info_vram_total"):
        try:
            if int((f.parent / "vendor").read_text(), 16) != 0x1002:
                continue
            card = max(card, (int(f.read_text()), int((f.parent / "mem_info_vis_vram_total").read_text())))
        except (OSError, ValueError):
            pass
    total, seen = card
    if not total:
        return "no AMD Radeon was found: this build is for AMD cards only", False
    if seen < total:
        return f"off ({seen >> 20} of {total >> 20} MB): turn on Above 4G Decoding and Re-Size BAR in the BIOS", False
    return "on", True


ROOT = BASE.parent  # the clone: install.sh, crates/


def card_name() -> str:
    """The name of the card the game runs on (main_card): NVIDIA's from nvidia-smi, or the AMD card's
    as lspci gives it; or ""."""
    if main_card()[0] == "nvidia":
        return nvidia_gpus()[0][0]
    if not shutil.which("lspci"):
        return ""
    try:
        out = subprocess.run(["lspci"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        if re.search(r"VGA|3D controller|Display controller", line) and re.search(r"AMD|ATI|Radeon", line):
            return line.split(": ", 1)[-1]
    return ""


def recommended_preset(memory_gb: float, name: str) -> tuple[str, str]:
    """The preset for a card of `memory_gb` GB named `name`, and why."""
    if memory_gb <= 0:
        return "Smooth", "the tested settings"
    if memory_gb < 9:
        return "Low", f"a card of {memory_gb:.0f} GB"
    if memory_gb < 12:
        return "Medium", f"a card of {memory_gb:.0f} GB"
    if memory_gb < 15:
        return "High", f"a card of {memory_gb:.0f} GB"
    return "Smooth", f"a card of {memory_gb:.0f} GB, as tested"


def find_game_dirs(roots: list[Path] | None = None, depth: int = 3, budget_s: float = 3.0) -> list[Path]:
    """Folders that look like a copy of the game (its shaders.rpf beside a large .exe), in the usual
    places (home, Games, Downloads, Steam's libraries, other drives), no more than `depth` deep."""
    if roots is None:
        home = Path.home()
        roots = [home / "Games", home / "games", home / "Downloads", home]
        for steam in (home / ".steam" / "steam", home / ".local" / "share" / "Steam"):
            roots.append(steam / "steamapps" / "common")
        user = os.environ.get("USER", "")
        for drives in (Path("/mnt"), Path("/media") / user, Path("/run/media") / user, Path("/media")):
            try:
                roots += sorted(p for p in drives.iterdir() if p.is_dir())
            except OSError:
                pass
    skip = {"node_modules", "proc", "sys", "dev", "snap", "target", "deps"}
    deadline = time.monotonic() + budget_s
    found: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        level = [root]
        for _ in range(depth + 1):
            nxt = []
            for d in level:
                if time.monotonic() > deadline or len(found) >= 5:
                    return found
                try:
                    real = d.resolve()
                except OSError:
                    continue
                if real in seen:
                    continue
                seen.add(real)
                if (d / "shaders.rpf").is_file() and game_exe(d) is not None:
                    found.append(d)
                    continue
                try:
                    nxt += [c for c in d.iterdir() if c.is_dir() and not c.name.startswith(".") and c.name not in skip]
                except OSError:
                    pass
            level = nxt
    return found


def caches() -> list[Path]:
    """What "Clear caches" deletes: larp's caches (its pipelines and the game's streamed files),
    vkd3d's and the driver's. Never the saves (data) or the settings."""
    return [STORE / "cache", STORE / "vkd3d-cache", STORE / "mesa-cache"]


def folder_bytes(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


def last_session(log_path: Path) -> str | None:
    """The last game session in its log, in short: how long, and the median real frame rate."""
    first = last = None
    rates: list[float] = []
    stamp = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)")
    fps = re.compile(r"stats: frame fps=([\d.]+)")
    try:
        with open(log_path, errors="replace") as f:
            for line in f:
                if m := stamp.match(line):
                    last = m.group(1)
                    first = first or last
                if m := fps.search(line):
                    rates.append(float(m.group(1)))
    except OSError:
        return None
    if not rates or not first:
        return None
    from datetime import datetime
    secs = int((datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds())
    rates.sort()
    played = f"{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}" if secs >= 3600 else f"{secs // 60}:{secs % 60:02d}"
    return f"Last time: {played} played, median {rates[len(rates) // 2]:.0f} fps real"


# 3440x1440 (21:9) and 5120x1440 (32:9): larp's native ultrawide output (game build 1.0.2.1), the
# picture as wide as the screen, the interface across its width and the movies kept 16:9 (`larp run`).
RESOLUTIONS = ["1280x720", "1664x936", "1920x1080", "2560x1440", "3440x1440", "5120x1440", "3840x2160"]
ULTRAWIDE = ("3440x1440", "5120x1440")


def monitor_sizes() -> list[tuple[int, int]]:
    """Every connected monitor's size in pixels: Qt's screens once the window's app is up, else
    xrandr's connected outputs; empty where neither answers. (Not the primary one alone: a PC with
    a 1440p monitor beside 1080p ones may have a 1080p one as primary, issue #62.)"""
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.instance():
            sizes = []
            for screen in QGuiApplication.screens():
                ratio, size = screen.devicePixelRatio(), screen.size()
                if size.width() > 0 and size.height() > 0:
                    sizes.append((round(size.width() * ratio), round(size.height() * ratio)))
            if sizes:
                return sizes
    except Exception:
        pass
    try:
        out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return xrandr_sizes(out)


def xrandr_sizes(out: str) -> list[tuple[int, int]]:
    """The sizes of the connected outputs in `xrandr --current`'s text."""
    return [(int(w), int(h)) for w, h in re.findall(r" connected (?:primary )?(\d+)x(\d+)\+", out)]


def resolution_fits(res: str, monitor: tuple[int, int] | None) -> bool:
    """Whether a resolution can be shown on the monitor: not wider or taller than it, an ultrawide one
    only on a monitor at least as wide in shape (a 16:9 one shows on an ultrawide with bars). With the
    monitor unknown: every 16:9 one, no ultrawide one. The game's menu has the same rule."""
    w, h = (int(n) for n in res.split("x"))
    wide = w / h > 16 / 9 + 0.05
    if monitor is None:
        return not wide
    mw, mh = monitor
    return w <= mw and h <= mh and (not wide or mw / mh >= w / h - 0.05)


def fits_a_monitor(res: str, monitors: list[tuple[int, int]]) -> bool:
    """Whether one of the monitors can show the resolution (with none known: as for an unknown one)."""
    return any(resolution_fits(res, m) for m in monitors) if monitors else resolution_fits(res, None)


# VODKA's output sizes (its resolution option, larp-game settings.rs): any of them, 16:10 and 21:9
# included, with its camera, HUD and render pools laid out for that shape (its built-in VI-Ultrawide).
# It takes them only at the start, from LARP_RESOLUTION (not settings.ini, not F10).
VODKA_SIZES = ["3840x2400", "3840x2160", "3440x1440", "2560x1600", "2560x1440", "1920x1200", "1920x1080",
               "1680x1050", "1664x936", "1280x800", "1280x720"]


def screen_size(monitors: list[tuple[int, int]]) -> str | None:
    """The VODKA size of the primary screen's shape: the one 1920 wide (as 1920x1080 for 16:9, the
    1080p class the launcher defaults to elsewhere), else the largest the screen shows."""
    if not monitors:
        return None
    w, h = monitors[0]
    same = [s for s in VODKA_SIZES if abs(int(s.split("x")[0]) / int(s.split("x")[1]) - w / h) < 0.01
            and resolution_fits(s, (w, h))]
    return next((s for s in same if s.startswith("1920x")), same[0] if same else None)


def vodka_resolution(choice: str, monitors: list[tuple[int, int]]) -> str | None:
    """What a VODKA runner is given as LARP_RESOLUTION: "screen", the screen's shape (screen_size);
    "default", nothing (VODKA's own 1920x1080); else the size chosen."""
    if choice == "screen":
        return screen_size(monitors)
    return choice if choice in VODKA_SIZES else None


def available_resolutions(monitors: list[tuple[int, int]]) -> list[str]:
    """The resolutions the launcher offers on these monitors (at least the smallest)."""
    return [r for r in RESOLUTIONS if fits_a_monitor(r, monitors)] or [RESOLUTIONS[0]]


def fitted_resolution(res: str, monitors: list[tuple[int, int]]) -> str:
    """`res` if a monitor can show it, else the largest 16:9 one one can (a preset's 4K on a 1440p
    monitor is 1440p there)."""
    if res in RESOLUTIONS and fits_a_monitor(res, monitors):
        return res
    fits = [r for r in available_resolutions(monitors) if r not in ULTRAWIDE]
    return fits[-1] if fits else RESOLUTIONS[0]
# Name, render scale (of the output) for AMD FSR.
FSR_QUALITY = [
    ("Native AA", 1.0),
    ("Quality", 0.6667),
    ("Balanced", 0.5882),
    ("Performance", 0.5),
    # (No Ultra Performance: the program takes 0.5 to 1.0, and 0.3333 was refused, so the game
    # rendered at its own full size: issue #48 of the public repository.)
]
# Name, frame interval the title is paced at (ms): whole vblanks of 60 Hz, as
# on the console. (16 ms ticks put 30 fps video on a 2-2-2-3 tick cadence:
# Bink's logo video juddered, 2026-11-26.)
# "No limit": larp's highest cap (240), above what the game reaches; no vsync holds it back (the
# title's sync interval counts only at a cap of 0).
FRAME_CAPS = [("30 fps", "30"), ("40 fps", "40"), ("60 fps", "60"), ("120 fps", "120"), ("No limit", "240")]
# Name, larp's generator (LARP_FRAME_GENERATOR) and count (LARP_FRAME_GENERATION): AMD FSR's
# (one generated to each real frame), or larp's own MVFG (two or three); the cap above is the game's
# own frames, the shown ones are that times the count.
FG_KINDS = [("FSR 2x", "fsr", "2x"), ("MVFG 3x", "mvfg", "3x"), ("MVFG 4x", "mvfg", "4x")]


# Name, LARP_PANEL_STYLE, LARP_PERF_OVERLAY, LARP_PANEL_DETAIL: the stats box's size, all in
# SlaktarnVI's look: full, compact (F9's small size) or full with the frame-time graph.
STATS_STYLES = [("SlaktarnVI", "slaktarn", "1", "0"), ("Compact", "slaktarn", "small", "0"),
                ("Detailed", "slaktarn", "1", "1")]


# Name, LARP_PROMPTS: the buttons the game shows in its hints, whatever you play with.
BUTTON_ICONS = [("Xbox", "xbox"), ("Keyboard keys", "keys"), ("PlayStation", "playstation"),
                ("Automatic (by what is connected)", "auto")]

# The keys in short (larp's docs/controls-and-input.md has all of them; controls.ini changes them).
KEY_LIST = [
    ("Mouse", "Click into the game's window to hold the mouse. F2 holds or frees it; F1, F10 and Alt+Tab free it."),
    ("Keys", "F1 the settings menu (mouse or keys; Space applies, F1 or Esc leaves) · F2 holds or frees the mouse · "
             "F3 the stats box, F4 the detailed one, F5 the compact one (each key again hides it) · "
             "Page Up and Down mouse sensitivity · Alt+Enter full screen"),
    ("Also", "F10 the settings menu · F6 the mouse · F9 steps through the box's sizes · [ and ] mouse sensitivity"),
]


@dataclass
class Settings:
    preset: str = "Smooth"
    base_preset: str = "Smooth"  # the preset a Custom set-up came from ("Back to" it)
    resolution: str = "2560x1440"
    vodka_resolution: str = "screen"  # a VODKA runner's output size (vodka_resolution)
    fullscreen: bool = False
    upscaler: str = "fsr"  # "game": the title's own; "fsr": AMD FSR on the host
    fsr_quality: str = "Quality"
    fsr4: bool = True  # FSR 4 where the card's runtime takes it (else FSR 3.1 by itself); LARP_FSR_VERSION=3 when off
    frame_generation: bool = True
    fg_kind: str = FG_KINDS[0][0]
    frame_cap: str = "60 fps"
    stats_overlay: bool = False  # the stats box: off until the player turns it on (F3 in the game too)
    stats_style: str = STATS_STYLES[0][0]  # the box's look (STATS_STYLES)
    hw_log: bool = True
    keyboard_mouse: bool = True  # keyboard and mouse as the game's pad
    button_icons: str = BUTTON_ICONS[0][0]  # the buttons in the game's hints (BUTTON_ICONS)
    mouse_sens: float = 1.0
    mouse_invert_y: bool = False
    game_dir: str = ""  # the game's folder (its own files); empty: game/ beside Valhalla
    series_s: bool = False  # the game sees an Xbox Series S (less memory, its lighter picture), not an X
    cloud_remote: str = ""  # cloud saves: the rclone remote ("" off; cloudsave.py)
    cloud_folder: str = "AustralisVI"  # the folder in it
    runner: str = runners.BUILTIN  # which larp PLAY starts: the built-in one, or another's folder (runners.py)
    runner_folders: list = field(default_factory=list)  # runner folders added by hand
    runner_env: dict = field(default_factory=dict)  # a runner's folder: the player's own switches for it

    def game_path(self) -> Path:
        return Path(self.game_dir).expanduser() if self.game_dir else BASE / "game"

    @staticmethod
    def load() -> "Settings":
        try:
            data = json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            return apply_preset(Settings(), recommended_preset(card_memory_gb(), card_name())[0])
        known = {f.name for f in fields(Settings)}
        s = Settings(**{k: v for k, v in data.items() if k in known})
        # Choices that are no more (a frame cap that was taken out) are the usual ones again, and a
        # preset is what it is now, not what it was when it was chosen.
        for name, choices in (("frame_cap", FRAME_CAPS), ("fsr_quality", FSR_QUALITY),
                              ("fg_kind", [(k[0], k) for k in FG_KINDS]),
                              ("button_icons", BUTTON_ICONS)):
            if getattr(s, name) not in dict(choices):
                setattr(s, name, getattr(Settings(), name))
        if s.resolution not in RESOLUTIONS:
            s.resolution = Settings().resolution
        s = apply_preset(s, s.preset)
        # What the game's own menu changed since: the game's files go first.
        from_game(s)
        return s

    def save(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(asdict(self), indent=2))
        # And into the game's files, which its menu reads and changes (`to_game`).
        to_game(self)


# (The stats box is not a preset's: the player's own choice, kept when the preset changes.)
PRESETS: dict[str, dict] = {
    # larp lights the game with its ray tracing in every preset (it has no switch for it).
    # Smooth, the default: 1440p, AMD FSR Quality and FSR's frame generation, the game capped at 60.
    # Measured on an RX 9070 XT (2026-12-06): about 51 real frames a second, 103 shown.
    "Smooth": dict(resolution="2560x1440", upscaler="fsr", fsr_quality="Quality", fsr4=True,
                   frame_generation=True, fg_kind="FSR 2x", frame_cap="60 fps",
                   fullscreen=True),
    # Uncapped: 1440p, the game's own upscaler, no frame generation and no cap: every frame real.
    # Measured on the same card: about 67 a second (53 to 73), the card 95 % busy.
    "Uncapped": dict(resolution="2560x1440", upscaler="game", fsr_quality="Quality", fsr4=True,
                     frame_generation=False, fg_kind="FSR 2x", frame_cap="No limit",
                     fullscreen=True),
    # Low, Medium, High and Ultra: by the card's memory (recommended_preset). Low: 1080p, FSR
    # Performance, 30 fps, for weaker cards; Ultra: 4K output rendered at 1440p.
    "Low": dict(resolution="1920x1080", upscaler="fsr", fsr_quality="Performance", fsr4=True,
                frame_generation=False, fg_kind="FSR 2x", frame_cap="30 fps",
                fullscreen=True),
    "Medium": dict(resolution="1920x1080", upscaler="fsr", fsr_quality="Quality", fsr4=True,
                   frame_generation=True, fg_kind="FSR 2x", frame_cap="60 fps",
                   fullscreen=True),
    "High": dict(resolution="2560x1440", upscaler="fsr", fsr_quality="Quality", fsr4=True,
                 frame_generation=False, fg_kind="FSR 2x", frame_cap="60 fps",
                 fullscreen=True),
    "Ultra": dict(resolution="3840x2160", upscaler="fsr", fsr_quality="Quality", fsr4=True,
                  frame_generation=True, fg_kind="FSR 2x", frame_cap="60 fps",
                  fullscreen=True),
}


def amd_card_memory_gb(cards: str = "/sys/class/drm") -> float:
    """The memory of the biggest AMD card here; 0: not known."""
    most = 0
    for f in Path(cards).glob("card[0-9]*/device/mem_info_vram_total"):
        try:
            most = max(most, int(f.read_text()))
        except (OSError, ValueError):
            pass
    return most / 1024**3


_NVIDIA: list | None = None


def nvidia_gpus(smi_out: str | None = None) -> list[tuple[str, float]]:
    """The NVIDIA cards here, (name, GB of memory), the biggest first: from NVIDIA's own nvidia-smi
    (with its driver), else their names from lspci with the memory not known (0). Asked once."""
    global _NVIDIA
    asked = smi_out is None  # (a test passes nvidia-smi's output: nothing is kept then)
    if asked and _NVIDIA is not None:
        return _NVIDIA
    found: list[tuple[str, float]] = []
    if asked and nvidia_card() and shutil.which("nvidia-smi"):
        try:
            smi_out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            smi_out = ""
    for line in (smi_out or "").splitlines():
        name, _, mib = line.rpartition(",")
        try:
            found.append((name.strip(), int(mib.strip()) / 1024))
        except ValueError:
            pass
    if not found and asked and nvidia_card() and shutil.which("lspci"):
        try:
            out = subprocess.run(["lspci"], capture_output=True, text=True, timeout=5).stdout
            found = [(line.split(": ", 1)[-1], 0.0) for line in out.splitlines()
                     if re.search(r"VGA|3D controller", line) and "NVIDIA" in line]
        except (OSError, subprocess.SubprocessError):
            pass
    found.sort(key=lambda g: -g[1])
    if asked:
        _NVIDIA = found
    return found


def main_card(amd_gb: float | None = None, nvidia: list[tuple[str, float]] | None = None) -> tuple[str, float]:
    """The card the game runs on, as far as the launcher can tell: ("amd" or "nvidia", GB). An NVIDIA
    card beside an AMD one with less memory of its own (a laptop's Radeon built into the processor,
    whose own memory is a few hundred MB) is the one; AMD's otherwise."""
    amd_gb = amd_card_memory_gb() if amd_gb is None else amd_gb
    nvidia = nvidia_gpus() if nvidia is None else nvidia
    if nvidia and (nvidia[0][1] > amd_gb or amd_gb < 4):
        return "nvidia", nvidia[0][1]
    return "amd", amd_gb


def card_memory_gb() -> float:
    """The memory of the card the game runs on (main_card); 0: not known."""
    return main_card()[1]


def shared_card_memory_gb(cards: str = "/sys/class/drm") -> float:
    """Built-in graphics (an APU such as a Ryzen AI MAX's Radeon 8060S): the memory the card shares
    with the PC (GTT), when the card with the most memory of its own has under 8 GB of it; 0 for a
    card with its own memory, or not known."""
    best: tuple[int, int] | None = None
    for dev in Path(cards).glob("card[0-9]*/device"):
        if "-" in dev.parent.name:
            continue
        try:
            own = int((dev / "mem_info_vram_total").read_text())
            shared = int((dev / "mem_info_gtt_total").read_text())
        except (OSError, ValueError):
            continue
        if best is None or own > best[0]:
            best = (own, shared)
    if best is None or best[0] >= 8 * 1024**3:
        return 0.0
    return best[1] / 1024**3


def preset_values(name: str) -> dict:
    """A preset as it is on this PC: on cards of 8 GB and less the picture is 1080p (1440p's and
    4K's render targets leave the world's textures no room there), and 4K is for cards of 16 GB:
    others, and one whose memory is not known, get 1440p."""
    values = dict(PRESETS.get(name, {}))
    memory = card_memory_gb()
    if values and 0 < memory < 9:
        values["resolution"] = "1920x1080"
    elif values.get("resolution") == "3840x2160" and memory < 15:
        values["resolution"] = "2560x1440"
    return values


def apply_preset(s: Settings, name: str) -> Settings:
    values = preset_values(name)
    if not values:
        s.preset = "Custom"
        return s
    for k, v in values.items():
        setattr(s, k, v)
    s.preset = name
    s.base_preset = name
    return s


def can_fsr4(cards: str = "/sys/class/drm") -> bool:
    """Whether a card here runs FSR 4: an AMD one of the RX 9000 series (as AMD's runtime knows
    them, 0x7550 to 0x75ff). With no card to be read, the setting stands. (FSR 4 on an older card
    left the world black under the interface.)"""
    found = False
    for card in sorted(Path(cards).glob("card[0-9]*")):
        if "-" in card.name:
            continue  # a connector
        try:
            vendor, device = (int((card / "device" / n).read_text(), 16) for n in ("vendor", "device"))
        except (OSError, ValueError):
            continue
        found = True
        if vendor == 0x1002 and 0x7550 <= device <= 0x75FF:
            return True
    return not found


# Linux's own list of AMD cards' names by device and revision (libdrm).
AMDGPU_IDS = Path("/usr/share/libdrm/amdgpu.ids")


def amd_card_ids(cards: str = "/sys/class/drm") -> tuple[int, int] | None:
    """The device id and revision of the AMD card with the most video memory (not a processor's
    built-in graphics beside it), or None."""
    best: tuple[int, int, int] | None = None
    for card in sorted(Path(cards).glob("card[0-9]*")):
        if "-" in card.name:
            continue
        try:
            d = card / "device"
            if int((d / "vendor").read_text(), 16) != 0x1002:
                continue
            ids = int((d / "device").read_text(), 16), int((d / "revision").read_text(), 16)
        except (OSError, ValueError):
            continue
        try:
            vram = int((d / "mem_info_vram_total").read_text())
        except (OSError, ValueError):
            vram = 0
        if best is None or vram > best[0]:
            best = (vram, *ids)
    return None if best is None else (best[1], best[2])


def marketing_name(ids_text: str, device: int, revision: int) -> str | None:
    """The card's name in libdrm's amdgpu.ids (lines `device, revision, name`), or None."""
    for line in ids_text.splitlines():
        parts = [p.strip() for p in line.split(",", 2)]
        if len(parts) == 3 and not line.startswith("#"):
            try:
                if int(parts[0], 16) == device and int(parts[1], 16) == revision:
                    return parts[2]
            except ValueError:
                continue
    return None


def card_display_name() -> str | None:
    """The AMD card's name as its maker sells it (AMD Radeon RX 9070 XT), or None."""
    ids = amd_card_ids()
    if ids is None:
        return None
    try:
        return marketing_name(AMDGPU_IDS.read_text(errors="replace"), *ids)
    except OSError:
        return None


# Started from AustralisVI.AppImage (its runtime names the file): read-only, with the DLLs inside, and
# updated by downloading the new file, not by git. VERSION in it says which release it is.
APPIMAGE = os.environ.get("APPIMAGE") or None
# AustralisVI is a fork of SlaktarnVI: its releases, not upstream's (an upstream AppImage would replace it).
APP = "AustralisVI"
REPO = "Aurora-StFM/AustralisVI"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"


def bundled_version() -> str:
    """The release this AppImage is ("" outside one, or without its VERSION file)."""
    try:
        return (ROOT / "VERSION").read_text().strip()
    except OSError:
        return ""


def release_order(tag: str) -> tuple[int, ...] | None:
    """A release's place in time: "2026-12-08.3" is (2026, 12, 8, 3), "2026-12-08" (2026, 12, 8, 0)."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:\.(\d+))?", tag.strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)) if m else None


def release_note(latest: str, have: str) -> str:
    """What the PLAY page says when GitHub's newest release is `latest` and this AppImage is `have`:
    something only when `latest` is newer (not for an older one marked latest)."""
    new, old = release_order(latest), release_order(have)
    if new is None or old is None or new <= old:
        return ""
    return f"{APP} {latest} is out (this is {have}). Download the new {APP}.AppImage from here or from TOOLS."


def update_note(count_text: str) -> str:
    """What the PLAY page says when `git rev-list --count HEAD..@{u}` gave `count_text`."""
    try:
        n = int(count_text.strip())
    except ValueError:
        return ""
    if n <= 0:
        return ""
    return f"A new version is out ({n} change{'s' if n != 1 else ''}). Update from here or from TOOLS."


def mouse_range(v: float) -> float:
    """A mouse sensitivity within the sliders' range."""
    return min(5.0, max(0.2, v))


def stats_style(s: Settings) -> tuple[str, str, str, str]:
    """The chosen look of STATS_STYLES, the first if the name is no more."""
    return next((t for t in STATS_STYLES if t[0] == s.stats_style), STATS_STYLES[0])


# The settings the game's own menu (F1) changes too, kept in the game's files: the launcher writes
# them there when one changes here, and reads them back when it opens and when the game ends, so a
# change made in either place is the one the next game starts with.
TITLE = "7952987A"
GAME_DATA = STORE / "data" / TITLE
# The title's storage (its options file, cloud folders). Other runners' storage folders link here.
SHARED_SAVES = GAME_DATA / "storage"
# The game's saves (its save containers, beside storage). Other runners' saves folders link here too
# (link_all_saves), and cloud saves syncs both (cloudsave.py).
SHARED_SAVE_FILES = GAME_DATA / "saves"
GAME_SETTINGS = GAME_DATA / "settings.ini"
MENU_FILE = GAME_DATA / "menu_style.ini"
# The menu file's mark that the launcher wrote it: a setting at the menu's default (which the menu
# writes by taking its line out) then reads as that default, not as never set.
SYNCED = "launcher_synced"
# The launcher's FSR quality names as the game's file has them.
FSR_MODES = {"Native AA": "native", "Quality": "quality", "Balanced": "balanced", "Performance": "performance"}


def ini_text(path: Path) -> str:
    """A settings file's text ("" when not there); controls.ini may be UTF-16, as the game reads it."""
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def ini_values(path: Path) -> dict[str, str]:
    """`key = value` lines of a settings file (comments and sections left out), the last line of a key."""
    out: dict[str, str] = {}
    for line in ini_text(path).splitlines():
        line = line.split(";")[0].split("#")[0].strip()
        if "=" in line and not line.startswith("["):
            k, v = line.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip().lower()] = v.strip()
    return out


def set_ini_values(path: Path, values: dict[str, str], section: str | None = None) -> bool:
    """Each `key = value` written into a settings file, its other lines kept: in place of the key's
    line, else after `[section]` (or at the end). False, and nothing written, if the file is there
    but cannot be read or written."""
    text = ini_text(path)
    if path.exists() and not text and path.stat().st_size:
        return False
    lines = text.splitlines()
    left = dict(values)
    for i, line in enumerate(lines):
        key = line.split(";")[0].split("#")[0].split("=", 1)[0].strip().lower()
        if "=" in line.split(";")[0].split("#")[0] and key in left:
            lines[i] = f"{key} = {left.pop(key)}"
    if left:
        new = [f"{k} = {v}" for k, v in left.items()]
        at = next((i + 1 for i, line in enumerate(lines) if section and line.strip().lower() == f"[{section}]"), None)
        if at is None:
            lines += ([f"[{section}]"] if section else []) + new
        else:
            lines[at:at] = new
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
    except OSError:
        return False
    return True


def game_values(s: Settings) -> list[tuple[Path, dict[str, str], str | None]]:
    """The launcher's shared settings as the game's files keep them: (file, values, section)."""
    kind = next((k for k in FG_KINDS if k[0] == s.fg_kind), FG_KINDS[0])
    settings = {
        "resolution": s.resolution,
        "frame_rate": dict(FRAME_CAPS).get(s.frame_cap, "60"),
        "upscaler": "fsr" if s.upscaler == "fsr" else "off",
        "upscaler_mode": FSR_MODES.get(s.fsr_quality, "quality"),
        "frame_generation": kind[2] if s.frame_generation else "off",
        "frame_generator": kind[1],
    }
    menu = {
        "display_mode": "borderless" if s.fullscreen else "windowed",
        "controls": "mnk" if s.keyboard_mouse else "pad",
        "prompts": dict(BUTTON_ICONS).get(s.button_icons, "xbox"),
        # (larp reads it at start unless the command line names a console: run.sh names none.)
        "console": "series-s" if s.series_s else "series-x",
        SYNCED: "1",
    }
    controls = {"sensitivity": f"{mouse_range(s.mouse_sens):g}", "invert_y": "1" if s.mouse_invert_y else "0"}
    return [(GAME_SETTINGS, settings, "picture"), (MENU_FILE, menu, None), (CONTROLS_INI, controls, None)]


# The keys file's values the launcher sets itself (its mouse rows): a file with these alone is not
# the player's own layout.
LAUNCHER_KEYS = {"sensitivity", "invert_y"}


def keys_file_from_example(example: Path | None = None) -> bool:
    """Makes the keys file (CONTROLS_INI) from the built-in example, with every key and its comments,
    when it is missing, or when it holds only the launcher's own mouse values (as earlier launchers
    left it on a first start): those values kept in it. A player's own layout is left alone.
    Whether the file now has the full layout."""
    example = example or ROOT / "docs" / "controls.example.ini"
    have = ini_values(CONTROLS_INI) if CONTROLS_INI.exists() else {}
    if CONTROLS_INI.exists() and set(have) - LAUNCHER_KEYS:
        return True
    try:
        text = example.read_text()
        CONTROLS_INI.parent.mkdir(parents=True, exist_ok=True)
        CONTROLS_INI.write_text(text)
    except OSError:
        return False
    if have:
        set_ini_values(CONTROLS_INI, have)
    return True


def to_game(s: Settings) -> None:
    """The shared settings written into the game's files (`game_values`); the keys file made from the
    example first, so the mouse values do not make a file of their own."""
    for path, values, section in game_values(s):
        if path == CONTROLS_INI:
            keys_file_from_example()
        set_ini_values(path, values, section)


def from_game(s: Settings) -> bool:
    """The shared settings read back from the game's files, where the game's menu may have changed
    them; values the launcher does not offer are left as they are. Whether any changed: then a
    preset they no longer match is Custom."""
    was = asdict(s)
    g = ini_values(GAME_SETTINGS)
    if g.get("resolution") in RESOLUTIONS:
        s.resolution = g["resolution"]
    cap = {v: k for k, v in FRAME_CAPS}.get(g.get("frame_rate", ""))
    if cap:
        s.frame_cap = cap
    if g.get("upscaler") in ("fsr", "off"):
        s.upscaler = "fsr" if g["upscaler"] == "fsr" else "game"
    mode = {v: k for k, v in FSR_MODES.items()}.get(g.get("upscaler_mode", ""))
    if mode:
        s.fsr_quality = mode
    if g.get("frame_generation") == "off":
        s.frame_generation = False
    elif kind := next((k for k in FG_KINDS if (k[1], k[2]) == (g.get("frame_generator"), g.get("frame_generation"))), None):
        s.frame_generation, s.fg_kind = True, kind[0]
    m = ini_values(MENU_FILE)
    if SYNCED in m:
        # The menu takes a setting's line out at its default: windowed, both inputs, automatic icons.
        s.fullscreen = m.get("display_mode", "windowed") == "borderless"
        s.keyboard_mouse = m.get("controls", "auto") != "pad"
        icons = {v: k for k, v in BUTTON_ICONS}.get(m.get("prompts", "auto"))
        if icons:
            s.button_icons = icons
        if m.get("console") in ("series-s", "series-x"):
            s.series_s = m["console"] == "series-s"
    c = ini_values(CONTROLS_INI)
    try:
        if "sensitivity" in c:
            s.mouse_sens = mouse_range(float(c["sensitivity"]))
    except ValueError:
        pass
    if c.get("invert_y") in ("0", "1"):
        s.mouse_invert_y = c["invert_y"] == "1"
    changed = asdict(s) != was
    values = preset_values(s.preset)
    if changed and values and any(getattr(s, k) != v for k, v in values.items()):
        s.preset = "Custom"
    return changed


def launch_env(s: Settings) -> dict[str, str]:
    """The settings as run.sh's environment (larp's own LARP_* switches)."""
    env: dict[str, str] = {
        "LOG": str(LOG_FILE),
        "LARP_EXE": str(EXE),
        "GAME_DIR": str(s.game_path()),
        "LARP_HOME": str(STORE),
        # Resolution, window mode, frame cap, input, button icons, mouse, upscaler and frame
        # generation: the game's files (`to_game`), which its own menu changes too.
        # The numbers in the top left (F3 shows and hides them), in the chosen look.
        "LARP_PERF_OVERLAY": stats_style(s)[2] if s.stats_overlay else "0",
        "LARP_PANEL_STYLE": stats_style(s)[1],
        "LARP_PANEL_DETAIL": stats_style(s)[3],
    }
    # AMD FSR (4 where the card's runtime takes it, else 3.1 by itself) and its frame generation;
    # without AMD's DLLs the title's own upscaler.
    # (Asked whatever the upscaler now: the game's menu can turn FSR on for the next start.)
    if fsr_there():
        # Proton's amdxc64.dll offers AMD's FSR 4 (its amdxcffx64.dll in the prefix) only when
        # asked; the runtime then takes the newest the card runs: 4.1.x where it does, 3.1.6
        # where it does not (a card the driver's DLL refuses is answered with 3.1, as before).
        # Asked on every card: AMD's SDK 2.4 has FSR 4 for RX 7000, RX 6000 and Ryzen AI too,
        # and an RX 6700 XT ran FSR 4.1.1 for an hour (SlaktarnVI issue 12, 2026-12-07).
        if s.fsr4:
            env["FSR4_UPGRADE"] = "1"
            # FSR 4's frame generation (no ghost behind moving things, unlike FSR 3.1's) on an RX 9000
            # card, where a GE-Proton that hands it out is installed and no Proton is named by hand:
            # that Proton, in a folder of its own (one folder switched between two Protons is set up
            # again each time), and larp.exe told it runs on Windows 11 (proton-run.sh).
            ge = None if os.environ.get("PROTON") else ml_fg_proton()
            if ge and ml_frame_generation(s):
                env["PROTON"] = str(ge)
                env["PREFIX"] = str(STORE / "prefix-ge")
                env["LARP_WINE_WIN11"] = "1"
                env["LARP_FSR_FG_VERSION"] = "4.0"
        else:
            # FSR 3.1, by the player's choice: no upgrade asked of Proton.
            env["LARP_FSR_VERSION"] = "3"
    else:
        # No AMD FSR here: the game's own upscaler, whatever the files say.
        env["LARP_UPSCALER"] = "off"
        env["LARP_FRAME_GENERATION"] = "off"
    return env


def builtin_runner() -> runners.Runner:
    return runners.Runner(runners.BUILTIN, f"{APP} (built in)", "builtin")


_FOUND: list[runners.Runner] | None = None


def found_runners(again: bool = False) -> list[runners.Runner]:
    """The larp folders on this PC (runners.find), looked for once, or again when asked."""
    global _FOUND
    if _FOUND is None or again:
        _FOUND = runners.find(own_root=ROOT)
    return _FOUND


def current_runner(s: Settings) -> runners.Runner:
    if s.runner == runners.BUILTIN:
        return builtin_runner()
    # (A folder that is gone, or no runner any more, stays chosen and says why it cannot start.)
    return runners.detect(Path(s.runner)) or runners.Runner(s.runner, Path(s.runner).name, "checkout", Path(s.runner))


def known_runners(s: Settings, look: bool = True) -> list[runners.Runner]:
    """The built-in one, those added by hand, those found, and the chosen one whatever it is."""
    out, seen = [builtin_runner()], {runners.BUILTIN}
    more = [runners.detect(Path(f)) for f in s.runner_folders] + (found_runners() if look else [])
    for r in more + [current_runner(s)]:
        if r is not None and r.key not in seen:
            seen.add(r.key)
            out.append(r)
    return out


def runner_home(r: runners.Runner) -> Path:
    return STORE if r.builtin else runners.home_of(r, RUNNERS_HOME)


def runner_log(r: runners.Runner) -> Path:
    """The game's log: the built-in one's, or the runner's play.log (its run.sh writes it)."""
    return BUILTIN_LOG if r.builtin else runner_home(r) / "play.log"


def use_runner_log(r: runners.Runner) -> None:
    """The game's log the window reads (rates, why it ended, the last session): the runner's."""
    global LOG_FILE
    LOG_FILE = runner_log(r)


def runner_env(s: Settings, r: runners.Runner, base: dict[str, str]) -> dict[str, str]:
    """A runner's environment: `base` without what would break its Python (runners.clean_env), its
    folder as LARP_HOME, the launcher's settings as larp's switches, then the player's own."""
    env = runners.clean_env(base)
    env["LARP_HOME"] = str(runner_home(r))
    if r.vodka:
        # VODKA's scripts know no LARP_HOME: its folders one by one (all in the runner's own folder).
        env.update(runners.vodka_env(runner_home(r)))
    env.update(runners.settings_env(
        fullscreen=s.fullscreen, frame_rate=dict(FRAME_CAPS).get(s.frame_cap, "60"), upscaler=s.upscaler,
        frame_generation=s.frame_generation, keyboard_mouse=s.keyboard_mouse,
        prompts=dict(BUTTON_ICONS).get(s.button_icons, "xbox"), mouse_sens=mouse_range(s.mouse_sens),
        mouse_invert_y=s.mouse_invert_y, stats=s.stats_overlay))
    if (f := runner_f10(r)) is not None:
        # A runner with its own settings file (LarpCity's settings.ini, its F10 menu): the picture is
        # the file's, shown and changed on GRAPHICS; set here, these would lock them in F10. So is any
        # other of the launcher's switches the file has an option for (VODKA's window mode).
        for k in set(F10_OWNS) | {o.env for o in f.options if o.env}:
            env.pop(k, None)
    elif nvidia_card():
        # The launcher's upscaler choice is AMD FSR's; with an NVIDIA card the runner's scripts pick
        # DLSS when they have it (its switches here, or its own F10 menu, can choose otherwise).
        for k in ("LARP_UPSCALER", "LARP_FRAME_GENERATION", "LARP_FRAME_GENERATOR"):
            env.pop(k, None)
    if r.vodka and (res := vodka_resolution(s.vodka_resolution, monitor_sizes())):
        # Its output size, which VODKA takes from here alone (its settings.ini has no such option).
        env["LARP_RESOLUTION"] = res
    # The graphics DLLs downloaded on TOOLS, for what the runner has none of its own of.
    env.update(dlls.env_for(DLLS_HOME, lambda p: runner_has(r, p), windows_paths=not r.vodka))
    env.update(runners.extra_env(s.runner_env.get(r.key, "")))
    if r.vodka and "LARP_DLSS_PATH" not in env and nvidia_card() and (dlss := dlss_folder(s, r)) is not None:
        # VODKA comes without NVIDIA's DLSS DLL and looks for it where LARP_DLSS_PATH says.
        env["LARP_DLSS_PATH"] = str(dlss)
    return env


def runner_has(r: runners.Runner, p: "dlls.Package") -> bool:
    """Whether a runner brings package `p` itself: in its own folder where its larp looks (a LarpCity
    release's bin/dlss, bin/fsr; beside vodka.exe), or linked into its folder by its run.sh (LarpCity's
    dlss/). Then its own is used, not the downloaded one."""
    if r.builtin or r.folder is None or not p.marker:
        return False
    places = [r.exe().parent / p.folder, r.folder / "bin" / p.folder, runner_home(r) / p.folder]
    return any((place / p.marker).is_file() for place in places)


def dlss_folder(s: Settings, r: runners.Runner) -> Path | None:
    """A folder with NVIDIA's DLSS DLL (nvngx_dlss.dll) for a runner that has none of its own: its own
    folder's dlss/, then another runner's (a LarpCity release's bin/dlss, which has it), then a runner
    folder's dlss/ (LarpCity's run.sh links it there)."""
    places = [r.folder / "dlss", r.exe().parent / "dlss"] if r.folder else []
    for other in known_runners(s, look=False):
        if other.folder is not None and other.key != r.key:
            places += [other.folder / "bin" / "dlss", other.folder / "dlss"]
    places += sorted(RUNNERS_HOME.glob("*/dlss"))
    for place in places:
        if (place / "nvngx_dlss.dll").exists():
            return place.resolve()
    return None


# The launcher's own picture settings a runner with a settings file takes from that file instead.
F10_OWNS = ("LARP_FRAME_RATE", "LARP_UPSCALER", "LARP_UPSCALER_SCALE", "LARP_FRAME_GENERATION",
            "LARP_FRAME_GENERATOR", "LARP_RESOLUTION")


def runner_f10_path(r: runners.Runner) -> Path | None:
    """Where a runner keeps the settings its F10 menu writes (LarpCity: data/<title>/settings.ini in
    its LARP_HOME); None for the built-in one, whose settings are the launcher's own (to_game)."""
    return None if r.builtin else runner_home(r) / "data" / TITLE / "settings.ini"


def runner_f10(r: runners.Runner) -> "f10.File | None":
    """That file, read (f10.py); None before the runner's first start made it, or for an older larp
    without one."""
    path = runner_f10_path(r)
    f = f10.read(path) if path is not None and path.is_file() else None
    return f if f is not None and f.options else None


def f10_fixed(s: Settings, r: runners.Runner) -> dict[str, str]:
    """The file's options' variables set anyway, by the player (this runner's switches, or the
    environment the launcher started in): they win over the file, so the launcher shows them locked."""
    own = dict(os.environ)
    own.update(runners.extra_env(s.runner_env.get(r.key, "")))
    return {k: v for k, v in own.items() if k.startswith("LARP_")}


def prepare_f10(s: Settings, r: runners.Runner, env: dict[str, str]) -> list[str]:
    """Before a start with a settings file: run.sh's own defaults for what the file decides are kept
    out (a BASH_ENV script, f10.bash_env), and a frame-rate cap left at the title's default (30) is
    set to the launcher's cap, which run.sh used to force. Returns the variables kept out."""
    f = runner_f10(r)
    if f is None:
        return []
    if f.value("frame_rate") == "default" and "LARP_FRAME_RATE" not in env:
        try:
            f10.write(f.path, "picture", "frame_rate", dict(FRAME_CAPS).get(s.frame_cap, "60"))
        except (OSError, KeyError) as e:
            log(f"{f.path}: frame_rate not set: {e}")
    owned = f10.owned_env(f, env)
    script = runner_home(r) / "australisvi-bash-env.sh"
    try:
        script.write_text(f10.bash_env(owned))
    except OSError as e:
        log(f"{script}: {e}")
        return []
    env["BASH_ENV"] = str(script)
    return owned


def picture_summary(s: Settings) -> list[str]:
    """Resolution, upscaler, frame generation and frame cap, as the PLAY page's chips and status show
    them: the launcher's, or the chosen runner's settings file's."""
    f = runner_f10(current_runner(s))
    if f is None:
        return [s.resolution, f"FSR {s.fsr_quality}" if s.upscaler == "fsr" else "Game upscaler",
                "Frame generation" if s.upscaler == "fsr" and s.frame_generation else "No frame generation",
                s.frame_cap]
    res = f.value("resolution")
    up, mode = f.value("upscaler"), f.value("upscaler_mode")
    names = {"dlss": "DLSS", "fsr": "FSR", "dittosr": "DittoSR"}
    if up in names:
        upscale = names[up] + ("" if mode == "default" else f" {mode}")
    else:
        upscale = "Game upscaler"
    fg, gen = f.value("frame_generation"), f.value("frame_generator")
    frames = ("No frame generation" if fg in ("off", "default") or up not in names
              else f"{({'dlss': 'DLSS', 'fsr': 'FSR', 'mvfg': 'MVFG', 'ditto': 'DittoSR'}).get(gen, 'Frame gen')} {fg}")
    rate = f.value("frame_rate")
    return ["Game's resolution" if res == "default" else res, upscale, frames,
            "30 fps" if rate == "default" else ("No limit" if rate == "240" else f"{rate} fps")]


def launcher_exe() -> tuple[Path, Path]:
    """What a Steam shortcut starts, and where: the AppImage when this runs from one, else the clone's
    linux/valhalla.sh."""
    if APPIMAGE:
        return Path(APPIMAGE), Path(APPIMAGE).parent
    return BASE / "valhalla.sh", BASE


def steam_status() -> str:
    """Whether AustralisVI is in Steam, and its artwork, in a line (from Steam's files: no network)."""
    configs = steamshortcut.userdata_configs()
    pictures = len(steamshortcut.art_files(STEAM_ART))
    art = f"steam-art has {pictures} of {len(steamshortcut.ART)} pictures"
    if not configs:
        return f"No Steam account was found on this PC. ({art}.)"
    found = [steamshortcut.state(c, STEAM_ART) for c in configs]
    there = [f for f in found if f[0] is not None]
    if not there:
        return f"Not in Steam yet. ({art}.)"
    return f"In Steam ({len(there)} of {len(configs)} accounts), with {there[0][1]} pictures of its own. ({art}.)"


def link_all_saves() -> None:
    """Every runner's saves and storage folders as links to the shared ones (runners.link_saves), at the
    start and before each game: the runner with the newest saves first, so that when the shared folder
    has none yet (a LarpCity runner played before AustralisVI shared `saves`), its progress becomes the
    shared one; another's is kept beside its link."""
    def newest(d: Path) -> float:
        files = [p for p in d.rglob("*") if p.is_file()] if d.is_dir() and not d.is_symlink() else []
        return max((p.stat().st_mtime for p in files), default=0.0)

    for name in runners.SAVE_FOLDERS:
        shared = GAME_DATA / name
        homes = sorted(RUNNERS_HOME.glob(f"*/data/{TITLE}"), key=lambda d: -newest(d / name))
        for d in homes:
            note = runners.link_saves(d / name, shared)
            if note:
                log(note)


def cloud_saves(s: Settings) -> cloudsave.CloudSaves | None:
    """The cloud saves as chosen, or None when off or without rclone."""
    exe = cloudsave.find_rclone()
    if not s.cloud_remote or not exe:
        return None
    return cloudsave.CloudSaves(cloudsave.Rclone(exe), s.cloud_remote, s.cloud_folder, TITLE, GAME_DATA, STORE)


def cloud_status(s: Settings) -> str:
    """The cloud saves' state in a line, from this PC's memory of the last sync (no network)."""
    if not s.cloud_remote:
        return "Off: the saves stay on this PC."
    if not cloudsave.find_rclone():
        return "rclone is not installed (or not in ~/.local/bin): the saves stay on this PC."
    c = cloud_saves(s)
    st = c.state()
    if "base" not in st:
        return f"{s.cloud_remote}: not synced from this PC yet (it is, before the next PLAY)."
    when = time.strftime("%d %b %H:%M", time.localtime(st.get("synced", 0)))
    pending = " A newer save here is uploaded at the next PLAY (or with Upload saves)." if st.get("pending") else ""
    return f"{s.cloud_remote}: synced {when}, the save last uploaded by {st.get('from') or 'this PC'}.{pending}"


def history_label(entry: str) -> str:
    """"20261214-201455-SteamTower" as "14 Dec 2026 20:14 (UTC), SteamTower"."""
    try:
        when = time.strptime(entry[:15], "%Y%m%d-%H%M%S")
        rest = entry[16:].replace("-not-kept", " (not kept in a conflict)")
        return time.strftime("%d %b %Y %H:%M (UTC)", when) + f", {rest}"
    except ValueError:
        return entry


def runner_command(s: Settings, r: runners.Runner) -> list[str]:
    """A runner's start: its run.sh with the game's folder, and Series S when chosen (its run.sh hands
    what follows the game to larp.exe, as series-s.cmd does on Windows)."""
    return ["bash"] + runners.run_args(r, s.game_path(), s.series_s)


def runner_ready(r: runners.Runner) -> bool:
    """Whether its one-time setup was done: its Proton folder made (VODKA: Microsoft's shader compiler
    beside vodka.exe; its Proton folder is made at its first start)."""
    if r.vodka:
        return r.compiler().is_file()
    return r.builtin or (runner_home(r) / "pfx" / "system.reg").exists()


def game_pids() -> list[int]:
    """The game's process: comm `main` (VODKA: `vodka.exe`), args with `larp.exe run` or `vodka.exe run`."""
    out = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            comm = (proc / "comm").read_text().strip()
            args = (proc / "cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if comm in ("main", "vodka.exe") and (b"larp.exe" in args or b"vodka.exe" in args) and b" run" in args:
            out.append(int(proc.name))
    return out


def last_fps() -> str | None:
    """The newest frame-rate line of the game's log, in short."""
    return last_fps_of(read_tail(LOG_FILE))


def last_fps_of(tail: str) -> str | None:
    lines = re.findall(r"host: ([\d.]+) fps, ([\d.]+) ms/frame .*?, (\d+) draws/frame", tail)
    if not lines:
        return None
    fps, ms, draws = lines[-1]
    return f"{float(fps):.1f} fps real · {float(ms):.1f} ms a frame · {float(draws):.0f} draws"


STEAM_ROOTS = (".steam/steam", ".steam/root", ".local/share/Steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam",
               ".var/app/com.valvesoftware.Steam/data/Steam", "snap/steam/common/.local/share/Steam")


def proton_dir() -> Path | None:
    """The Proton the scripts run: our patched copy, PROTON, or Steam's Proton Experimental."""
    if os.environ.get("PROTON"):
        own = Path(os.environ["PROTON"])
        return own if (own / "files" / "bin" / "wine").exists() else None
    if os.environ.get("PATCHED", "1") == "1" and (BASE / "proton-patched" / "files" / "bin" / "wineserver").exists():
        return BASE / "proton-patched"
    home = Path.home()
    for steam in (home / root for root in STEAM_ROOTS):
        libraries = [steam]
        try:
            text = (steam / "steamapps" / "libraryfolders.vdf").read_text(errors="replace")
            libraries += [Path(p) for p in re.findall(r'"path"\s+"(.*?)"', text)]
        except OSError:
            pass
        for library in libraries:
            p = library / "steamapps" / "common" / "Proton - Experimental"
            if (p / "files" / "bin" / "wine").exists():
                return p
    return None


# The Proton Experimental the runs were tested with.
TESTED_PROTON = 20261112


# FSR 4's frame generation (AMD's machine-learning one, 4.0.2): it needs a Proton whose amdxc64.dll
# hands it out (`UpdateFfxApiProviderEx`: GE-Proton's, not Valve's Proton Experimental's), and the
# program told it runs on Windows 11 (AMD's requirement; Wine's per-program version for larp.exe).
# GE-Proton 11-11 ended the game 2 to 4 s in, with or without Windows 11; 11-17 ran 4.0.2 for 7 minutes
# with the ghost behind the car gone (2026-12-08, RX 9070 XT); larp's testers name 11-16 and 11-17.
ML_FG_PROTON = (11, 16)


def ge_version(name: str) -> tuple[int, int] | None:
    """GE-Proton's version from its folder name or version file ("GE-Proton11-17"), else None."""
    m = re.search(r"GE-Proton(\d+)-(\d+)", name)
    return (int(m.group(1)), int(m.group(2))) if m else None


def hands_out_ml_fg(proton: Path) -> bool:
    """Whether a Proton's amdxc64.dll can hand out FSR 4's frame generation."""
    dll = proton / "files" / "lib" / "wine" / "x86_64-windows" / "amdxc64.dll"
    try:
        return b"UpdateFfxApiProviderEx" in dll.read_bytes()
    except OSError:
        return False


def ml_fg_proton(roots: list[Path] | None = None) -> Path | None:
    """The newest GE-Proton at least [`ML_FG_PROTON`] in Steam's compatibility tools that hands out
    FSR 4's frame generation, else None."""
    if roots is None:
        roots = [Path.home() / root / "compatibilitytools.d" for root in STEAM_ROOTS]
    found: dict[Path, tuple[int, int]] = {}
    for root in roots:
        try:
            tools = list(root.iterdir())
        except OSError:
            continue
        for tool in tools:
            version = ge_version(tool.name)
            if (version and version >= ML_FG_PROTON and (tool / "files" / "bin" / "wine").exists()
                    and hands_out_ml_fg(tool)):
                found.setdefault(tool.resolve(), version)
    return max(found, key=lambda p: found[p]) if found else None


def ml_frame_generation(s: "Settings", card_has_it: bool | None = None) -> bool:
    """Whether this start asks for FSR 4's frame generation: AMD FSR as the upscaler with FSR 4 on, FSR's
    frame generation, and an RX 9000 card (FSR 4's frame generation runs on those only)."""
    kind = next((k for k in FG_KINDS if k[0] == s.fg_kind), FG_KINDS[0])
    if not (s.upscaler == "fsr" and s.fsr4 and s.frame_generation and kind[1] == "fsr"):
        return False
    return can_fsr4() if card_has_it is None else card_has_it


def proton_note(proton: Path) -> str:
    """What is to be said of a Proton ("": nothing)."""
    try:
        version = (proton / "version").read_text(errors="replace").strip()
    except OSError:
        return "no version file: is this a Proton folder?"
    if (ge := ge_version(version)) and ge >= ML_FG_PROTON and hands_out_ml_fg(proton):
        return ""
    if "GE-Proton" in version or "cachyos" in version.lower():
        return "not the Proton that was tested: the driver's side of some builds crashes on the game's shaders; Proton Experimental is"
    if m := re.search(r"experimental.*-(20\d{6})", version):
        return "older than the one tested: update Proton Experimental in Steam" if int(m.group(1)) < TESTED_PROTON else ""
    return "not Proton Experimental, which is what was tested"


def system_info(game_dir: Path | None = None, runner: runners.Runner | None = None) -> list[tuple[str, str, bool]]:
    """(what, found, all right) for the system check: of the chosen runner (its own program, start
    script and set-up; the Proton its scripts pick) or of the built-in one."""
    settings = Settings.load() if game_dir is None or runner is None else None
    runner = runner or current_runner(settings)
    rows = []
    cpu = "?"
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    rows.append(("Processor", cpu, cpu != "?"))
    ram_gb = 0.0
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal"):
                ram_gb = int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    rows.append(("Memory", f"{ram_gb:.0f} GB" + ("" if ram_gb >= 30 else " (the game wants about 30: under it the PC swaps and stutters)"), ram_gb >= 15))
    gpu = "?"
    if shutil.which("lspci"):
        try:
            out = subprocess.run(["lspci"], capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                if re.search(r"VGA|3D controller|Display controller", line):
                    gpu = line.split(": ", 1)[-1]
                    if "AMD" in gpu or "ATI" in gpu:
                        break
        except (OSError, subprocess.SubprocessError):
            pass
    if "AMD" in gpu or "ATI" in gpu:
        gpu = card_display_name() or gpu
    if main_card()[0] == "nvidia":
        gpu = nvidia_gpus()[0][0]
    memory = card_memory_gb()
    # Built-in graphics with the PC's memory to share (issues 58, 59: a Ryzen AI MAX with 121 GB was
    # told 4 GB was missing): both figures, not "missing", but untested here.
    shared = shared_card_memory_gb() if main_card()[0] == "amd" else 0.0
    if 0 < memory < 7 and shared >= 16:
        rows.append(("Graphics card", gpu + f", {memory:.0f} GB of its own and {shared:.0f} GB shared with the PC's "
                     "memory (built-in graphics: not tested here)", gpu != "?"))
    else:
        rows.append(("Graphics card", gpu + (f", {memory:.0f} GB" if memory else "")
                     + (" (8 GB is the least: the picture is black for the most part with less)" if 0 < memory < 7 else ""),
                     gpu != "?" and not 0 < memory < 7))
    if not runner.builtin:
        return rows + runner_info(runner, game_dir or settings.game_path())
    proton = proton_dir()
    rows.append(("Proton", str(proton) if proton else "missing (Proton Experimental from Steam, or PROTON=)", proton is not None))
    if proton:
        note = proton_note(proton)
        rows.append(("Proton's version", note or "as tested", not note))
    # FSR 4's frame generation, on the cards that run it (not needed to play: FSR 3.1's is used without).
    if can_fsr4():
        ge = ml_fg_proton()
        rows.append(("FSR 4 frame generation",
                     f"{ge.name}, used when FSR 4 and FSR frame generation are on (no ghost behind moving things)" if ge
                     else "install GE-Proton 11-16 or newer (for example with ProtonUp-Qt) for it; until then FSR 3.1's "
                          "frame generation is used, which leaves a ghost behind fast-moving things", ge is not None))
    folder = game_dir or settings.game_path()
    game = game_exe(folder)
    fault = folder_fault(folder)
    rows.append(("Game files", fault or (str(folder) if game else f"no executable in {folder}"), game is not None and not fault))
    bar, ok = bar_check()
    rows.append(("Resizable BAR", bar, ok))
    rows.append(("The program", "found" if EXE.exists() else "missing (linux/setup-build.sh)", EXE.exists()))
    compiler, ok = shader_compiler()
    rows.append(("Microsoft's shader compiler", compiler, ok))
    fsr = fsr_there()
    rows.append(("AMD FidelityFX", "found" if fsr else "missing: the game's own upscaler is used", fsr))
    rows.append(("Launch script", "found" if (BASE / "run.sh").exists() else "missing", (BASE / "run.sh").exists()))
    return rows


def runner_info(r: runners.Runner, folder: Path) -> list[tuple[str, str, bool]]:
    """The system check's rows for another larp build than the built-in one."""
    rows = [("Runner", f"{r.name}: {r.folder}", True)]
    problem = r.problem()
    rows.append(("The program", problem or f"found ({r.exe()})", not problem))
    umu = shutil.which("umu-run", path=runners.clean_env(dict(os.environ))["PATH"])
    rows.append(("umu-run", umu or "missing: its run.sh starts Proton with it (umu-launcher's zipapp in ~/.local/bin)", umu is not None))
    ready = runner_ready(r)
    if r.vodka:
        rows.append(("Its setup", "done (Microsoft's shader compiler is beside vodka.exe)" if ready else
                     "not done yet: SYSTEM, Runner, Set up (once: Microsoft's shader compiler, then its shaders)", ready))
        tools = [t for t in ("curl", "cabextract") if shutil.which(t) is None]
        if tools and not ready:
            rows.append(("Setup's tools", f"missing: {', '.join(tools)} (its setup downloads the compiler with them)", False))
        if nvidia_card():
            dlss = runner_env(Settings.load(), r, {}).get("LARP_DLSS_PATH")
            rows.append(("NVIDIA DLSS", f"found: {dlss}" if dlss else
                         "not found: VODKA comes without nvngx_dlss.dll. TOOLS, Graphics DLLs downloads it "
                         "(or a LarpCity release's bin/dlss is found by itself)", True))
    else:
        rows.append(("Its setup", "done (its Proton folder is made)" if ready else
                     "not done yet: SYSTEM, Runner, Set up (once: its Proton folder and Microsoft's d3dcompiler_47)", ready))
    game = game_exe(folder)
    fault = folder_fault(folder)
    rows.append(("Game files", fault or (str(folder) if game else f"no executable in {folder}"), game is not None and not fault))
    bar, ok = bar_check()
    rows.append(("Resizable BAR", bar, ok))
    return rows


def card_vendors(cards: str = "/sys/class/drm") -> set[int]:
    """The PCI vendors of the graphics cards here (0x1002 AMD, 0x10DE NVIDIA, 0x8086 Intel)."""
    out = set()
    for f in Path(cards).glob("card[0-9]*/device/vendor"):
        try:
            out.add(int(f.read_text(), 16))
        except (OSError, ValueError):
            pass
    return out


def nvidia_card(cards: str = "/sys/class/drm") -> bool:
    """Whether an NVIDIA card is in this PC."""
    return 0x10DE in card_vendors(cards)


def bar_check(cards: str = "/sys/class/drm") -> tuple[str, bool]:
    """The Resizable BAR check (resizable_bar, which looks at AMD cards), run when no NVIDIA or Intel card
    is here. With one, an AMD card is checked only if it is a card of its own (4 GB of memory and more,
    which needs it: an Intel processor's graphics beside an RX card); a Radeon built into the processor
    beside an NVIDIA card is not, and an NVIDIA or Intel card alone is not AMD's to check."""
    vendors = card_vendors(cards)
    others = [name for vendor, name in ((0x10DE, "NVIDIA"), (0x8086, "Intel")) if vendor in vendors]
    if others and amd_card_memory_gb(cards) < 4:
        return f"not checked (an {' and an '.join(others)} card here: the check is for AMD cards)", True
    return resizable_bar(cards)


# ---------------------------------------------------------------- the window

# The icon's colours: aurora green and violet over the night's blue.
ACCENT = "#1fe86b"
ACCENT2 = "#b65cff"

STYLE = """
* { font-family: "Inter", "Noto Sans", sans-serif; font-size: 10pt; color: #eef0f3; }
QLabel#wordmark { font-size: 15pt; font-weight: 700; letter-spacing: 3px; color: #ffffff; }
QLabel#credit { font-size: 9pt; color: rgba(255,255,255,0.62); }
QFrame#sidebar { background: rgba(0,4,30,0.62); border-right: 1px solid rgba(140,190,255,0.10); }
QLabel#status_side { font-size: 9pt; font-weight: 700; color: """ + ACCENT + """; letter-spacing: 1px; }
QPushButton#nav { background: transparent; border: none; border-left: 3px solid transparent; border-radius: 0;
    padding: 10px 14px; text-align: left; color: rgba(225,235,255,0.66); font-size: 10pt; font-weight: 600;
    letter-spacing: 1px; }
QPushButton#nav:hover { color: #ffffff; background: rgba(140,190,255,0.06); }
QPushButton#nav:checked { color: #ffffff; border-left: 3px solid """ + ACCENT + """;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(31,232,107,0.16), stop:1 rgba(31,232,107,0)); }
QLabel#herotitle { font-size: 30pt; font-weight: 800; color: #ffffff; }
QLabel#herosub { font-size: 11pt; color: rgba(255,255,255,0.78); }
QLabel#pagetitle { font-size: 20pt; font-weight: 700; color: #ffffff; }
QLabel#pagesub { color: rgba(255,255,255,0.65); }
QLabel#group { font-size: 8.5pt; font-weight: 700; color: rgba(255,255,255,0.55); letter-spacing: 2px; }
QLabel#rowtitle { font-size: 10.5pt; color: #f1f2f4; font-weight: 500; }
QLabel#rowdesc { font-size: 9pt; color: rgba(255,255,255,0.55); }
QFrame#rows { background: rgba(2,10,44,0.78); border: 1px solid rgba(140,190,255,0.12); border-radius: 6px; }
QFrame#divider { background: rgba(255,255,255,0.07); max-height: 1px; min-height: 1px; border: none; }
QLineEdit { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14); border-radius: 3px;
    padding: 5px 10px; min-height: 22px; min-width: 300px; }
QLineEdit:focus { border-color: """ + ACCENT + """; }
QComboBox, QSpinBox { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14); border-radius: 3px;
    padding: 5px 10px; min-height: 22px; min-width: 180px; }
QComboBox:hover, QSpinBox:hover { border-color: rgba(255,255,255,0.32); }
QComboBox:focus, QSpinBox:focus { border-color: """ + ACCENT + """; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #041038; border: 1px solid #1b2c66; selection-background-color: #0f4a5a;
    outline: none; padding: 4px; }
QRadioButton { spacing: 10px; }
QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px; border: 2px solid rgba(255,255,255,0.4); background: transparent; }
QRadioButton::indicator:checked { border: 5px solid """ + ACCENT + """; background: #ffffff; }
QPushButton#seg, QPushButton#segfirst, QPushButton#seglast { background: rgba(0,6,34,0.60); border: 1px solid rgba(140,190,255,0.20);
    padding: 7px 18px; color: rgba(255,255,255,0.8); font-weight: 600; border-radius: 0; }
QPushButton#segfirst { border-top-left-radius: 3px; border-bottom-left-radius: 3px; }
QPushButton#seglast { border-top-right-radius: 3px; border-bottom-right-radius: 3px; }
QPushButton#seg:checked, QPushButton#segfirst:checked, QPushButton#seglast:checked {
    background: rgba(31,232,107,0.18); border-color: """ + ACCENT + """; color: #ffffff; }
QPushButton#ghost { background: rgba(0,6,34,0.60); border: 1px solid rgba(140,190,255,0.26); border-radius: 3px;
    padding: 9px 20px; color: #eef0f3; font-weight: 600; }
QPushButton#ghost:hover { border-color: rgba(255,255,255,0.5); }
QPushButton#ghost:disabled { color: rgba(255,255,255,0.3); border-color: rgba(255,255,255,0.1); }
QPushButton#play { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 """ + ACCENT + """, stop:1 """ + ACCENT2 + """);
    color: #000a2e; border: none; border-radius: 3px; font-size: 15pt; font-weight: 800; letter-spacing: 4px; padding: 14px 64px; }
QPushButton#play:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #63ff9a, stop:1 #cc8aff); }
QPushButton#play:disabled { background: rgba(255,255,255,0.12); color: rgba(255,255,255,0.4); }
QLabel#status { color: rgba(255,255,255,0.72); }
QLabel#chip { background: rgba(0,6,34,0.62); border: 1px solid rgba(140,190,255,0.20); border-radius: 3px;
    padding: 4px 10px; color: #f1f2f4; font-size: 9pt; font-weight: 600; }
QLabel#ok { color: #6fdc9b; } QLabel#bad { color: #ff7d6e; }
QPlainTextEdit { background: rgba(0,4,26,0.88); border: 1px solid rgba(140,190,255,0.10); border-radius: 4px;
    font-family: "JetBrains Mono", "Noto Sans Mono", monospace; font-size: 9pt; color: #c8ccd2; padding: 6px; }
QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,0.18); border-radius: 2px; }
QSlider::sub-page:horizontal { background: """ + ACCENT + """; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffffff; width: 14px; margin: -6px 0; border-radius: 7px; }
QScrollArea, QScrollArea > QWidget > QWidget { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.2); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QStackedWidget, QWidget#page { background: transparent; }
QLabel#hints { font-size: 10pt; color: rgba(225,235,255,0.75); background: rgba(0,4,28,0.88);
    border-top: 1px solid rgba(140,190,255,0.10); padding: 9px 40px; }
"""

# While a game controller is in use (padnav.py): the focused control stands out, without changing
# any control's size (borders keep their width).
PAD_STYLE = """
QPushButton#ghost:focus, QPushButton#seg:focus, QPushButton#segfirst:focus, QPushButton#seglast:focus {
    border-color: #ffffff; background: rgba(255,255,255,0.18); color: #ffffff; }
QPushButton#nav:focus { color: #ffffff; background: rgba(255,255,255,0.16); border-left: 3px solid #ffffff; }
QPushButton#play:focus { border: 3px solid #ffffff; padding: 11px 61px; }
QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #ffffff; background: rgba(255,255,255,0.16); }
QSlider::handle:horizontal:focus { background: """ + ACCENT + """; }
QMessageBox QPushButton:focus { border: 2px solid #ffffff; }
"""


def game_mode() -> bool:
    """SteamOS's Game Mode (gamescope's session): the launcher fills the screen there."""
    return os.environ.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope" or "GAMESCOPE_WAYLAND_DISPLAY" in os.environ


def pad_hints(playstation: bool) -> str:
    """The bottom line while a pad is used, in its own buttons' names."""
    a, b, bumpers, start = ("✕", "○", "L1 / R1", "OPTIONS") if playstation else ("A", "B", "LB / RB", "START")
    parts = [(a, "Select"), (b, "Back"), (bumpers, "Page"), (start, "Play"), ("Right stick", "Scroll")]
    return "&nbsp;&nbsp;&nbsp;&nbsp;".join(f"<b style='color:#ffffff'>{k}</b>&nbsp;{v}" for k, v in parts)


ICON = HERE / "australisvi.svg"


def app_icon(size: int) -> "QPixmap":
    """AustralisVI's icon at `size` pixels (sharp on scaled screens too)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer
    ratio = QGuiApplication.instance().devicePixelRatio() if QGuiApplication.instance() else 1.0
    pix = QPixmap(int(size * ratio), int(size * ratio))
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(str(ICON)).render(painter, QRectF(0, 0, pix.width(), pix.height()))
    painter.end()
    pix.setDevicePixelRatio(ratio)
    return pix


def run_window() -> int:
    from PySide6.QtCore import QProcess, QProcessEnvironment, QRectF, QSize, Qt, QTimer
    from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
    from PySide6.QtWidgets import (
        QAbstractButton, QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
        QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider,
        QStackedWidget, QVBoxLayout, QWidget,
    )

    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("australisvi")
    app.setStyleSheet(STYLE)
    from PySide6.QtGui import QIcon
    app.setWindowIcon(QIcon(str(ICON)))
    begin_log()

    class Backdrop(QWidget):
        """The window's sky: AustralisVI's icon, stretched over the window. Its own shapes and colours,
        in its own coordinates (the square from 33.86 to 466.14): the night's blue from top to bottom,
        a green aurora hanging from the top edge down to a curve that falls to the left, and a violet
        one over it down to a curve that dips in the middle, each fading towards the top along the
        icon's tilted gradients. The curves sway and their waves travel along them, the bands' light
        breathes a little, and all of it follows the mouse a little. Nothing of the game is shown in it.
        The settings pages darken the sky; while the game runs it stands still."""

        ORIGIN, SIZE = 33.86, 432.28  # the icon's square
        SWAY = 24.0  # icon units the curves' points rise and fall, at most
        DRIFT = 38.0  # and move sideways (the waves travel along the band)
        DEPTH = 6.0  # icon units they move with the mouse, at the window's edge

        def __init__(self) -> None:
            super().__init__()
            self.dim = 0.0
            self.paused = False
            self.offset = [0.0, 0.0]
            self.started = time.time()
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.step)
            self.timer.start(40)

        def step(self) -> None:
            if not self.isVisible() or self.paused:
                return
            from PySide6.QtGui import QCursor
            pos = self.mapFromGlobal(QCursor.pos())
            w, h = max(1, self.width()), max(1, self.height())
            target = [max(-1.0, min(1.0, (pos.x() - w / 2) / (w / 2))), max(-1.0, min(1.0, (pos.y() - h / 2) / (h / 2)))]
            for i in range(2):
                self.offset[i] += (target[i] - self.offset[i]) * 0.05
            self.update()

        def band(self, edge: list[tuple[float, float]], t: float, seed: float) -> "QPainterPath":
            """A band from the square's top edge down to `edge` (the icon's curve: its start on the right,
            two control points, its end on the left), the inner points swaying."""
            from PySide6.QtGui import QPainterPath
            o, n = self.ORIGIN, self.ORIGIN + self.SIZE
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = edge
            dx, dy = self.offset[0] * self.DEPTH, self.offset[1] * self.DEPTH

            def wave(speed: float, phase: float) -> float:
                # Two slow sines a little apart: never quite the same twice, no visible loop.
                return 0.7 * math.sin(t * speed + seed + phase) + 0.3 * math.sin(t * speed * 2.3 + seed * 1.7 + phase)

            # The ends rise and fall less than the middle, which also travels sideways.
            sway = [self.SWAY * f * wave(speed, phase) for f, speed, phase in
                    ((0.6, 0.31, 0.0), (1.0, 0.43, 1.9), (1.0, 0.37, 3.1), (0.6, 0.29, 4.4))]
            drift = [self.DRIFT * wave(speed, phase) for speed, phase in ((0.23, 0.8), (0.27, 2.6))]
            path = QPainterPath()
            path.moveTo(o - 40, o - 40)
            path.lineTo(n + 40, o - 40)
            path.lineTo(n + 40, y0 + sway[0] + dy)
            path.cubicTo(x1 + drift[0] + dx, y1 + sway[1] + dy, x2 + drift[1] + dx, y2 + sway[2] + dy,
                         o - 40, y3 + sway[3] + dy)
            path.closeSubpath()
            return path

        def paintEvent(self, _event: object) -> None:
            from PySide6.QtGui import QBrush, QTransform
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            w, h = self.width(), self.height()
            t = time.time() - self.started
            o, size = self.ORIGIN, self.SIZE
            # The icon's square over the whole window (a little beyond it, so the bands' sides do not show).
            p.save()
            p.scale(w / size, h / size)
            p.translate(-o, -o)
            p.setPen(Qt.NoPen)
            sky = QLinearGradient(250, o, 250, o + size)
            sky.setColorAt(0, QColor(0, 2, 40))
            sky.setColorAt(1, QColor(0, 34, 111))
            p.fillRect(QRectF(o - 40, o - 40, size + 80, size + 80), sky)
            # The green: rgba(0,255,175,0) to rgb(0,255,29) along its tilted gradient, at 58 %.
            green = QLinearGradient(250, 33.86, 250, 130.85)
            green.setColorAt(0, QColor(0, 255, 175, 0))
            green.setColorAt(1, QColor(0, 255, 29))
            brush = QBrush(green)
            brush.setTransform(QTransform(0.993808, -0.111112, 0.212314, 1.898976, -26.233284, 13.53693))
            # (The icon's 58 %, breathing a little: 50 to 66.)
            p.setOpacity(0.58 + 0.08 * math.sin(t * 0.53))
            p.fillPath(self.band([(466.14, 185.983), (301.654, 198.411), (228.842, 319.872), (33.86, 326.042)], t, 0.0), brush)
            p.setOpacity(1.0)
            # The violet over it: rgba(255,0,0,0) to rgba(200,0,255,0.776) along its own.
            violet = QLinearGradient(250, 33.86, 250, 234.24)
            violet.setColorAt(0, QColor(255, 0, 0, 0))
            violet.setColorAt(1, QColor(200, 0, 255, int(0.776 * 255)))
            brush = QBrush(violet)
            brush.setTransform(QTransform(0.970474, 0.241205, -0.293608, 1.181321, 76.156354, -102.773853))
            p.setOpacity(0.92 + 0.08 * math.sin(t * 0.41 + 1.3))
            p.fillPath(self.band([(466.14, 179.246), (301.654, 191.674), (228.842, 137.216), (33.86, 143.386)], t, 2.4), brush)
            p.setOpacity(1.0)
            p.restore()
            if self.dim:
                p.fillRect(self.rect(), QColor(0, 3, 26, int(255 * self.dim)))

    class Toggle(QAbstractButton):
        """A switch."""

        def __init__(self) -> None:
            super().__init__()
            self.setCheckable(True)
            self.setCursor(Qt.PointingHandCursor)

        def sizeHint(self) -> QSize:
            return QSize(40, 22)

        def paintEvent(self, _event: object) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            on = self.isChecked()
            track = QColor(ACCENT) if on else QColor("#26355e")
            if not self.isEnabled():
                track = QColor("#1a2444")
            p.setPen(Qt.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(QRectF(0, 2, 40, 18), 9, 9)
            p.setBrush(QColor("#ffffff" if self.isEnabled() else "#6b7079"))
            x = 22 if on else 2
            p.drawEllipse(QRectF(x, 4, 14, 14))
            if self.hasFocus() and QApplication.instance().property("pad"):
                # (A pad is in use: padnav.py.) A ring around the switch.
                from PySide6.QtGui import QPen
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawRoundedRect(QRectF(1, 1, 38, 20), 10, 10)

    def label(text: str, name: str, wrap: bool = False) -> QLabel:
        l = QLabel(text)
        l.setObjectName(name)
        l.setWordWrap(wrap)
        return l

    class Rows(QFrame):
        """A group of settings rows: title and description left, control right."""

        def __init__(self) -> None:
            super().__init__()
            self.setObjectName("rows")
            self.box = QVBoxLayout(self)
            self.box.setContentsMargins(0, 0, 0, 0)
            self.box.setSpacing(0)
            self.count = 0

        def add(self, title: str, desc: str, control: QWidget) -> QWidget:
            if self.count:
                d = QFrame()
                d.setObjectName("divider")
                self.box.addWidget(d)
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(18, 12, 18, 12)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(label(title, "rowtitle"))
            if desc:
                text.addWidget(label(desc, "rowdesc", True))
            h.addLayout(text, 1)
            h.addSpacing(24)
            h.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
            self.box.addWidget(row)
            self.count += 1
            return row

        def clear(self) -> None:
            while (item := self.box.takeAt(0)) is not None:
                if item.widget() is not None:
                    item.widget().deleteLater()
            self.count = 0

    def page(title: str, subtitle: str) -> tuple[QScrollArea, QVBoxLayout]:
        inner = QWidget()
        inner.setObjectName("page")
        inner.setMaximumWidth(900)
        v = QVBoxLayout(inner)
        v.setContentsMargins(48, 26, 48, 30)
        v.setSpacing(8)
        v.addWidget(label(title, "pagetitle"))
        v.addWidget(label(subtitle, "pagesub", True))
        v.addSpacing(14)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        return area, v

    def group(v: QVBoxLayout, name: str) -> Rows:
        v.addSpacing(8)
        v.addWidget(label(name.upper(), "group"))
        v.addSpacing(2)
        rows = Rows()
        v.addWidget(rows)
        return rows

    class Window(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.s = Settings.load()
            use_runner_log(current_runner(self.s))
            if not game_pids():  # (never while a game has them open)
                try:
                    link_all_saves()
                except OSError as e:
                    log(f"saves: not linked: {e}")
            self.loading = True
            self.started_at = 0.0
            self.game: subprocess.Popen | None = None
            self.stopping = False
            self.tool: QProcess | None = None
            self.closing = False
            self.setWindowTitle(APP)
            self.resize(1120, 740)
            self.setMinimumSize(980, 640)
            self.backdrop = Backdrop()
            self.setCentralWidget(self.backdrop)
            outer = QHBoxLayout(self.backdrop)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

            # The sidebar: the icon and name, the pages, and below them the game's state and the credit.
            side = QFrame()
            side.setObjectName("sidebar")
            side.setFixedWidth(232)
            sv = QVBoxLayout(side)
            sv.setContentsMargins(22, 28, 18, 22)
            sv.setSpacing(2)
            logo = QLabel()
            logo.setPixmap(app_icon(64))
            sv.addWidget(logo)
            sv.addSpacing(12)
            wordmark = label(APP.upper(), "wordmark")
            # Qt's size hint leaves out the style's letter spacing (3px a letter): room for it.
            wordmark.setMinimumWidth(wordmark.sizeHint().width() + 3 * len(APP))
            sv.addWidget(wordmark)
            sv.addSpacing(30)
            self.stack = QStackedWidget()
            self.nav = QButtonGroup(self)
            for i, name in enumerate(["PLAY", "GRAPHICS", "PERFORMANCE", "SYSTEM", "TOOLS", "CONTROLS"]):
                b = QPushButton(name)
                b.setObjectName("nav")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, i=i: self.go(i))
                self.nav.addButton(b, i)
                sv.addWidget(b)
            sv.addStretch(1)
            self.side_status = label("", "status_side")
            sv.addWidget(self.side_status)
            sv.addSpacing(8)
            sv.addWidget(label("fork of SlaktarnVI", "credit"))
            outer.addWidget(side)

            right = QVBoxLayout()
            right.setContentsMargins(0, 0, 0, 0)
            right.setSpacing(0)
            right.addWidget(self.stack, 1)
            # The pad's button hints (padnav.py), while a pad is in use.
            self.hints = label("", "hints")
            self.hints.setTextFormat(Qt.RichText)
            self.hints.hide()
            right.addWidget(self.hints)
            outer.addLayout(right, 1)

            self.game_running = False
            self.cloud_busy = False  # a cloud saves job runs (cloud_job)

            self.build_play()
            self.build_graphics()
            self.build_performance()
            self.build_system()
            self.build_tools()
            self.build_controls()

            self.nav.button(0).setChecked(True)
            self.show_settings()
            self.connect_changes()
            self.loading = False
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(2000)
            import padnav
            self.pad = padnav.PadNavigator(self, go_page=self.pad_page, page_count=self.stack.count(),
                                           current_page=self.stack.currentIndex, play=self.pad_play,
                                           back_home=lambda: self.pad_page(0), on_mode=self.pad_mode)
            self.tick()
            self.check_for_update()

        # A game controller (padnav.py).
        def pad_page(self, i: int) -> None:
            self.nav.button(i).click()
            self.nav.button(i).setFocus()

        def pad_play(self) -> None:
            if self.play_button.isEnabled():
                self.pad_page(0)
                self.play_button.setFocus()
                self.play_button.click()

        def pad_mode(self, on: bool) -> None:
            app = QApplication.instance()
            app.setStyleSheet(STYLE + PAD_STYLE if on else STYLE)
            self.hints.setText(pad_hints(self.pad.playstation))
            self.hints.setVisible(on)
            for t in self.findChildren(Toggle):
                t.update()

        # Pages.
        def go(self, i: int) -> None:
            self.stack.setCurrentIndex(i)
            self.backdrop.dim = 0.0 if i == 0 else 0.5
            self.backdrop.update()

        def build_play(self) -> None:
            hero = QWidget()
            hero.setObjectName("page")
            v = QVBoxLayout(hero)
            v.setContentsMargins(48, 20, 48, 40)
            v.setSpacing(10)
            v.addStretch(1)
            presets = QHBoxLayout()
            presets.setSpacing(0)
            self.preset_buttons = QButtonGroup(self)
            names = [*PRESETS, "Custom"]
            for i, name in enumerate(names):
                b = QPushButton(name.upper())
                b.setObjectName("segfirst" if i == 0 else "seglast" if i == len(names) - 1 else "seg")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.setProperty("preset", name)
                b.clicked.connect(lambda _=False, n=name: self.choose_preset(n))
                self.preset_buttons.addButton(b)
                presets.addWidget(b)
            presets.addSpacing(12)
            # A Custom set-up goes back to the preset it came from.
            self.back_button = QPushButton("BACK TO SMOOTH")
            self.back_button.setObjectName("ghost")
            self.back_button.setCursor(Qt.PointingHandCursor)
            self.back_button.clicked.connect(lambda: self.choose_preset(self.s.base_preset))
            presets.addWidget(self.back_button)
            presets.addStretch(1)
            v.addWidget(label("PRESET", "group"))
            v.addLayout(presets)
            self.suggest_line = label("", "rowdesc")
            v.addWidget(self.suggest_line)
            v.addSpacing(6)
            self.chips = QHBoxLayout()
            self.chips.setSpacing(8)
            self.chip_labels = [label("", "chip") for _ in range(6)]
            for c in self.chip_labels:
                self.chips.addWidget(c)
            self.chips.addStretch(1)
            v.addLayout(self.chips)
            v.addSpacing(14)
            row = QHBoxLayout()
            row.setSpacing(12)
            self.play_button = QPushButton("PLAY")
            self.play_button.setObjectName("play")
            self.play_button.setCursor(Qt.PointingHandCursor)
            self.play_button.clicked.connect(self.play)
            row.addWidget(self.play_button)
            self.stop_button = QPushButton("STOP")
            self.stop_button.setObjectName("ghost")
            self.stop_button.clicked.connect(self.stop)
            row.addWidget(self.stop_button)
            row.addSpacing(10)
            self.status = label("", "status")
            row.addWidget(self.status, 1)
            v.addLayout(row)
            self.checks_line = label("", "rowdesc", True)
            v.addWidget(self.checks_line)
            self.cloud_line = label("", "rowdesc", True)
            v.addWidget(self.cloud_line)
            upd = QHBoxLayout()
            self.update_line = label("", "rowdesc", True)
            upd.addWidget(self.update_line)
            self.update_here = QPushButton("Update now")
            self.update_here.setObjectName("ghost")
            self.update_here.clicked.connect(self.update_now)
            upd.addWidget(self.update_here)
            upd.addStretch(1)
            v.addLayout(upd)
            self.update_line.hide()
            self.update_here.hide()
            self.summary_labels = {}
            self.stack.addWidget(hero)

        def build_graphics(self) -> None:
            area, v = page("Graphics", "Picture and AMD FidelityFX. Changes apply the next time the game starts.")
            self.graphics_sub = v.itemAt(1).widget()
            rows = group(v, "Display")
            self.resolution = QComboBox()
            self.monitor = monitor_sizes()
            self.resolution.addItems(available_resolutions(self.monitor))
            self.resolution_row = rows.add("Output resolution", "The size the game renders its frame for.", self.resolution)
            # VODKA's own sizes (16:10 and 21:9 too), given to it as LARP_RESOLUTION.
            self.vodka_res = QComboBox()
            fit = screen_size(self.monitor)
            self.vodka_res.addItem(f"Match the screen ({fit})" if fit else "Match the screen", "screen")
            self.vodka_res.addItem("VODKA's default (1920x1080)", "default")
            for size in VODKA_SIZES:
                if fits_a_monitor(size, self.monitor):
                    self.vodka_res.addItem(size, size)
            self.vodka_res_row = rows.add("Output resolution", "The size VODKA renders its frame for, in your screen's "
                                          "shape so the picture is not stretched (16:10 and 21:9 with the HUD and "
                                          "camera laid out for them). Larger costs card memory; DLSS or FSR's mode "
                                          "sets the size rendered before upscaling. At the next start.", self.vodka_res)
            self.vodka_res_row.hide()
            self.fullscreen = Toggle()
            self.fullscreen_row = rows.add("Fullscreen", "Borderless fullscreen on the primary display; applies on the next launch. "
                     "On an ultrawide screen, 3440x1440 or 5120x1440 fill it: the interface across the whole "
                     "width and the movies kept 16:9.",
                     self.fullscreen)
            self.frame_cap = QComboBox()
            self.frame_cap.addItems([n for n, _ in FRAME_CAPS])
            self.frame_cap_row = rows.add("Frame rate cap", "The pace the game runs its frames at.", self.frame_cap)
            # A runner with its own settings file (LarpCity's settings.ini, its F10 menu): its options,
            # read from that file and written back to it (show_f10), in place of the launcher's own.
            self.f10_box = QWidget()
            self.f10_v = QVBoxLayout(self.f10_box)
            self.f10_v.setContentsMargins(0, 0, 0, 0)
            self.f10_v.setSpacing(8)
            self.f10_box.hide()
            # At the top of the page (after its title): the runner's own settings, or the note that they come.
            v.insertWidget(3, self.f10_box)
            self.f10_seen: tuple | None = None  # the file's path and time it was last shown at
            self.f10_untested = False  # the untested options shown too
            self.fx_label = label("AMD FIDELITYFX", "group")
            v.addSpacing(8)
            v.addWidget(self.fx_label)
            v.addSpacing(2)
            rows = Rows()
            v.addWidget(rows)
            self.fx_rows = rows
            self.upscaler = QComboBox()
            self.upscaler.addItem("AMD FSR", "fsr")
            self.upscaler.addItem("The game's own", "game")
            rows.add("Upscaler", "AMD FSR on the PC, or the game's own upscaling.", self.upscaler)
            self.fsr_quality = QComboBox()
            for name, scale in FSR_QUALITY:
                self.fsr_quality.addItem(f"{name} ({scale * 100:.0f}%)", name)
            rows.add("FSR quality", "The share of the output the game renders before upscaling: Quality 67%, Balanced 59%, Performance 50%, Native AA 100%.", self.fsr_quality)
            self.fsr4 = Toggle()
            rows.add("FSR 4", "AMD's machine-learning upscaling, where the card's driver runs it (RX 9000, RX 7000, RX 6000 and Ryzen AI); FSR 3.1 elsewhere. Off: FSR 3.1.", self.fsr4)
            self.frame_generation = Toggle()
            rows.add("Frame generation", "Generated frames between the real ones (needs AMD FSR as the upscaler). "
                     "Fast-moving things can leave a ghost behind them; turn it off if that bothers you.",
                     self.frame_generation)
            self.fg_kind = QComboBox()
            for name, _, _ in FG_KINDS:
                self.fg_kind.addItem(name, name)
            rows.add("Frame generation type", "FSR 2x: AMD's, one generated to each real frame. MVFG 3x and 4x: built in, two or three.",
                     self.fg_kind)
            # (larp lights the game with its ray tracing: no stand-in light, no switch.)
            rows = group(v, "Console")
            self.series_s = Toggle()
            rows.add("Series S mode", "The game sees an Xbox Series S instead of a Series X: it uses the Series S's "
                     "lighter picture and less memory. For cards of 6 to 12 GB, and when frames matter more than "
                     "detail. The game's own settings menu (System) changes it too. With every runner; it takes "
                     "effect at the next start.", self.series_s)
            v.addStretch(1)
            self.stack.addWidget(area)

        def build_performance(self) -> None:
            area, v = page("Performance", "What is shown and written while playing.")
            rows = group(v, "While playing")
            self.stats_overlay = Toggle()
            rows.add("Stats overlay", "The box in the top left: the real and the shown frame rate, the frame's "
                     "times, the CPU, the GPU and memory. Off until you turn it on here; F3, F4 and F5 show and hide it "
                     "while playing.",
                     self.stats_overlay)
            self.stats_style = QComboBox()
            for name, *_ in STATS_STYLES:
                self.stats_style.addItem(name, name)
            rows.add("Stats box style", "SlaktarnVI: the full box. Compact: the rates, frame time, 30 seconds' average, "
                     "CPU and GPU. Detailed: the full box with a graph of the last frames' times. While playing "
                     "F3, F4 and F5 show, switch or hide them.",
                     self.stats_style)
            self.hw_log = Toggle()
            rows.add("Hardware log", "GPU and CPU once a second, beside the game's log.", self.hw_log)
            v.addStretch(1)
            self.stack.addWidget(area)

        def build_system(self) -> None:
            area, v = page("System", f"What {APP} found on this PC.")
            rows = group(v, "Runner")
            self.runner_box = QComboBox()
            self.runner_box.setMinimumWidth(300)
            self.runner_box.activated.connect(self.runner_chosen)
            rows.add("The larp PLAY starts", f"{APP}'s own build, or another larp folder with its own Linux scripts "
                     "(a LarpCity release, a built larp-amd-linux checkout…). Each keeps its own Proton folder and "
                     "caches; all of them play the same saves.", self.runner_box)
            cell = QWidget()
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(0, 0, 0, 0)
            for text, slot in (("Add folder…", self.add_runner_folder), ("Look again", self.look_for_runners)):
                b = QPushButton(text)
                b.setObjectName("ghost")
                b.clicked.connect(slot)
                ch.addWidget(b)
            self.runner_setup_button = QPushButton("Set up")
            self.runner_setup_button.setObjectName("ghost")
            self.runner_setup_button.clicked.connect(self.setup_runner)
            ch.addWidget(self.runner_setup_button)
            self.runner_desc = label("", "rowdesc", True)
            self.runner_desc_row = rows.add("Runners", "", cell)
            self.runner_desc_row.layout().itemAt(0).layout().addWidget(self.runner_desc)
            self.runner_extra = QLineEdit()
            self.runner_extra.setPlaceholderText("LARP_DS_TRIGGERS=1 LARP_DS_LIGHTBAR=off")
            self.runner_extra.editingFinished.connect(self.runner_extra_changed)
            self.runner_extra_row = rows.add("Its own switches", "larp's LARP_* switches for this runner, after the "
                                             "launcher's (they win). Passed from here: window mode, frame cap, FSR on or "
                                             "off, frame generation, controls, button icons, mouse and the stats box; "
                                             "its own F10 menu has the rest.", self.runner_extra)
            rows = group(v, "Cloud saves")
            self.cloud_box = QComboBox()
            self.cloud_box.setMinimumWidth(240)
            self.cloud_box.activated.connect(self.cloud_remote_chosen)
            rows.add("Keep the saves in", "An rclone remote (Google Drive, OneDrive, Dropbox, Nextcloud…), set up with "
                     "rclone or a program for it such as Rclone Manager: downloaded before PLAY when another PC played "
                     "since, uploaded when the game ends. The game's own settings stay this PC's.", self.cloud_box)
            cell = QWidget()
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(0, 0, 0, 0)
            self.cloud_folder_edit = QLineEdit()
            self.cloud_folder_edit.setMinimumWidth(220)
            self.cloud_folder_edit.setPlaceholderText("(the remote's top)")
            self.cloud_folder_edit.editingFinished.connect(lambda: self.cloud_folder_changed(self.cloud_folder_edit.text()))
            ch.addWidget(self.cloud_folder_edit)
            self.cloud_browse_button = QPushButton("Browse…")
            self.cloud_browse_button.setObjectName("ghost")
            self.cloud_browse_button.clicked.connect(lambda: self.cloud_browse(self.s.cloud_folder))
            ch.addWidget(self.cloud_browse_button)
            self.cloud_folder_desc = label("", "rowdesc", True)
            row = rows.add("Folder", "", cell)
            row.layout().itemAt(0).layout().addWidget(self.cloud_folder_desc)
            cell = QWidget()
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(0, 0, 0, 0)
            self.cloud_down_button = QPushButton("Download saves")
            self.cloud_down_button.setObjectName("ghost")
            self.cloud_down_button.clicked.connect(self.cloud_download)
            ch.addWidget(self.cloud_down_button)
            self.cloud_up_button = QPushButton("Upload saves")
            self.cloud_up_button.setObjectName("ghost")
            self.cloud_up_button.clicked.connect(self.cloud_upload)
            ch.addWidget(self.cloud_up_button)
            self.cloud_restore_button = QPushButton("Restore…")
            self.cloud_restore_button.setObjectName("ghost")
            self.cloud_restore_button.clicked.connect(self.cloud_restore)
            ch.addWidget(self.cloud_restore_button)
            self.cloud_desc = label("", "rowdesc", True)
            row = rows.add("Now", "", cell)
            row.layout().itemAt(0).layout().addWidget(self.cloud_desc)
            self.fill_cloud_remotes()
            rows = group(v, "The game")
            self.game_label = label(str(self.s.game_path()), "rowdesc")
            cell = QWidget()
            ch = QHBoxLayout(cell)
            ch.setContentsMargins(0, 0, 0, 0)
            ch.addWidget(self.game_label)
            change = QPushButton("Change…")
            change.setObjectName("ghost")
            change.clicked.connect(self.choose_game_dir)
            ch.addWidget(change)
            find = QPushButton("Find it")
            find.setObjectName("ghost")
            find.clicked.connect(lambda: self.find_game(ask_first=False))
            ch.addWidget(find)
            rows.add("Game folder", "Your own copy of the game (the folder with its executable). "
                     f"{APP} ships without any game files.", cell)
            self.pc_rows = group(v, "This PC")
            self.fill_pc_rows()
            self.fill_runners()
            v.addStretch(1)
            self.stack.addWidget(area)

        def fill_pc_rows(self) -> None:
            self.pc_rows.clear()
            for what, found, ok in system_info(self.s.game_path(), current_runner(self.s)):
                value = label(found, "rowdesc")
                value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                cell = QWidget()
                ch = QHBoxLayout(cell)
                ch.setContentsMargins(0, 0, 0, 0)
                ch.addWidget(value)
                ch.addWidget(label("●", "ok" if ok else "bad"))
                self.pc_rows.add(what, "", cell)

        # Runners.
        def fill_runners(self, look: bool = True) -> None:
            self.runner_box.blockSignals(True)
            self.runner_box.clear()
            for r in known_runners(self.s, look):
                kind = {"builtin": "", "release": "  ·  release", "checkout": "  ·  source"}[r.kind]
                problem = r.problem()
                self.runner_box.addItem(r.name + kind + (f"  ·  {problem.split(':')[0]}" if problem else ""), r.key)
            self.runner_box.setCurrentIndex(max(0, self.runner_box.findData(self.s.runner)))
            self.runner_box.blockSignals(False)
            self.show_runner()

        def show_runner(self) -> None:
            r = current_runner(self.s)
            if r.builtin:
                text = (f"Built in: this {APP}'s larp, started by its linux/run.sh with Proton Experimental. "
                        f"Its folder: {private(str(STORE))}.")
            else:
                problem = r.problem()
                state = (f"Cannot start: {problem}." if problem else "Set up." if runner_ready(r)
                         else "Not set up yet: Set up downloads Microsoft's shader compiler and prepares its shaders "
                         "(once, a while)." if r.vodka
                         else "Not set up yet: Set up makes its Proton folder (once, some minutes).")
                text = (f"{r.name}, {private(str(r.folder))}: started by its own linux/run.sh (umu-run, the Proton "
                        f"it picks). Its folder: {private(str(runner_home(r)))}. {state}")
            self.runner_desc.setText(text)
            self.runner_setup_button.setVisible(not r.builtin)
            self.runner_setup_button.setEnabled(not r.builtin and not r.problem() and self.tool is None)
            self.runner_setup_button.setText("Set up again" if runner_ready(r) and not r.builtin else "Set up")
            self.runner_extra_row.setVisible(not r.builtin)
            self.runner_extra.setText(self.s.runner_env.get(r.key, ""))

        def runner_chosen(self, index: int) -> None:
            key = self.runner_box.itemData(index)
            if not key or key == self.s.runner:
                return
            if getattr(self, "game_running", False):
                QMessageBox.information(self, APP, "Close the game first.")
                self.fill_runners(look=False)
                return
            self.s.runner = key
            self.s.save()
            use_runner_log(current_runner(self.s))
            log(f"runner: {current_runner(self.s).name}")
            self.last_session_text = None
            self.runner_changed()

        def runner_changed(self) -> None:
            self.show_runner()
            if hasattr(self, "gdll_rows"):
                self.show_gdlls()
            self.show_f10(again=True)
            self.fill_pc_rows()
            self.refresh()
            self.tick()

        def add_runner_folder(self) -> None:
            from PySide6.QtWidgets import QFileDialog
            chosen = QFileDialog.getExistingDirectory(self, "A larp folder (with linux/run.sh)", str(Path.home()))
            if not chosen:
                return
            r = runners.detect(Path(chosen))
            if r is None:
                QMessageBox.warning(self, APP, "That is not a larp folder with its own Linux scripts: it needs "
                                    "linux/run.sh and linux/common.sh (a LarpCity release, or a larp checkout).")
                return
            if r.key not in self.s.runner_folders:
                self.s.runner_folders.append(r.key)
            self.s.runner = r.key
            self.s.save()
            use_runner_log(r)
            self.fill_runners(look=False)
            self.runner_changed()

        def look_for_runners(self) -> None:
            found_runners(again=True)
            self.fill_runners()

        def runner_extra_changed(self) -> None:
            r = current_runner(self.s)
            text = self.runner_extra.text().strip()
            if r.builtin or self.s.runner_env.get(r.key, "") == text:
                return
            if text:
                self.s.runner_env[r.key] = text
            else:
                self.s.runner_env.pop(r.key, None)
            self.s.save()
            self.show_f10(again=True)

        # A runner's own settings file (LarpCity's settings.ini, its F10 menu) on GRAPHICS.
        def show_f10(self, again: bool = False) -> None:
            """The chosen runner's settings file as rows of choices, in place of the launcher's own picture
            settings; built again when the file changed (the F10 menu writes it while the game runs)."""
            r = current_runner(self.s)
            path = runner_f10_path(r)
            try:
                seen = (str(path), path.stat().st_mtime_ns) if path is not None else None
            except OSError:
                seen = (str(path), 0)
            if seen == self.f10_seen and not again:
                return
            self.f10_seen = seen
            f = runner_f10(r)
            own = f is None
            # The launcher's own: what the built-in larp, and a runner without the file, start with. Not
            # passed to another runner: the resolution (its own run.sh sizes the window), and on an NVIDIA
            # PC AMD FidelityFX (runner_env leaves it out: its run.sh picks DLSS).
            self.resolution_row.setVisible(r.builtin)
            self.vodka_res_row.setVisible(r.vodka)
            self.frame_cap_row.setVisible(own)
            # VODKA's file has the window mode (F10's): shown with its options, not as the launcher's.
            self.fullscreen_row.setVisible(own or not any(o.env == "LARP_DISPLAY_MODE" for o in f.options))
            for w in (self.fx_label, self.fx_rows):
                w.setVisible(own and (r.builtin or not nvidia_card()))
            self.graphics_sub.setText(
                "Picture and AMD FidelityFX. Changes apply the next time the game starts." if own else
                f"{r.name}'s own settings: the same file its F10 menu shows and writes, so a change here "
                "is in F10 and one made in F10 is here. Change them here while the game is closed.")
            while (item := self.f10_v.takeAt(0)) is not None:
                if (gone := item.widget()) is not None:
                    gone.hide()
                    gone.setParent(None)
                    gone.deleteLater()
            self.f10_box.setVisible(not own or (not r.builtin and path is not None))
            if f is None:
                if not r.builtin:
                    note = Rows()
                    first = ("Set it up (SYSTEM, Runner), then " if not runner_ready(r) else "") + "press PLAY once"
                    note.add(f"{r.name}'s own settings come after its first start",
                             f"{first}: at its first start it writes the file its F10 menu shows (DLSS, FSR, frame "
                             "generation, Reflex, textures and more), and from then on they are here, in step with "
                             "F10. It writes no such file before that, so until then it starts with the settings "
                             "below.", QWidget())
                    self.f10_v.addWidget(note)
                return
            fixed = f10_fixed(self.s, r)
            running = getattr(self, "game_running", False)
            for section, title in f10.SECTIONS.items():
                options = [o for o in f.options if o.section == section]
                if not options or (section == "untested" and not self.f10_untested):
                    continue
                self.f10_v.addSpacing(8)
                self.f10_v.addWidget(label(f"{r.name} · {title} (F10)".upper(), "group"))
                rows = Rows()
                self.f10_v.addWidget(rows)
                for o in options:
                    box = QComboBox()
                    for value, text in zip(o.values, o.labels):
                        box.addItem(text, value)
                    box.setCurrentIndex(max(0, box.findData(o.value)))
                    desc = o.desc
                    if o.when and o.when != "at once":
                        desc += f" Takes effect {o.when}."
                    if o.env and o.env in fixed:
                        box.setEnabled(False)
                        desc += f" Fixed by {o.env}={fixed[o.env]} (this runner's switches on SYSTEM, or your environment)."
                    elif running:
                        box.setEnabled(False)
                    box.currentIndexChanged.connect(
                        lambda _i, o=o, box=box: self.f10_changed(o, box.currentData()))
                    rows.add(o.name, desc, box)
                if section == "picture" and any(o.section == "untested" for o in f.options):
                    more = Toggle()
                    more.setChecked(self.f10_untested)
                    more.toggled.connect(self.f10_show_untested)
                    count = sum(o.section == "untested" for o in f.options)
                    rows.add("Untested settings", f"{count} more the game reads, whose effect under larp is not "
                             "known (shadows, water, textures by distance...). In F10 too.", more)

        def f10_show_untested(self, on: bool) -> None:
            self.f10_untested = on
            QTimer.singleShot(0, lambda: self.show_f10(again=True))

        def f10_changed(self, o: "f10.Option", value: str) -> None:
            if value is None or value == o.value:
                return
            if getattr(self, "game_running", False):
                QMessageBox.information(self, APP, "Change it in the game's F10 menu while it runs: "
                                        "it writes the same file.")
                QTimer.singleShot(0, lambda: self.show_f10(again=True))
                return
            path = runner_f10_path(current_runner(self.s))
            try:
                f10.write(path, o.section, o.key, value)
            except (OSError, KeyError) as e:
                QMessageBox.warning(self, APP, f"{path} could not be changed: {e}")
                QTimer.singleShot(0, lambda: self.show_f10(again=True))
                return
            log(f"{path.name}: {o.key} = {value}")
            o.value = value
            try:
                self.f10_seen = (str(path), path.stat().st_mtime_ns)
            except OSError:
                pass
            self.refresh()
            self.tick()

        # Graphics DLLs (dlls.py): VODKA's list, downloaded for every runner that has none of its own.
        def build_gdlls(self, v) -> None:
            rows = group(v, "Graphics DLLs")
            self.gdll_all = QPushButton("Get them")
            self.gdll_all.setObjectName("ghost")
            self.gdll_all.clicked.connect(lambda: self.gdll_get(self.gdll_suggested()))
            self.gdll_line = label("", "rowdesc", True)
            row = rows.add("For this PC's card", "Upscalers, frame generation and the like that the runners load from a "
                           "folder: the ones for this card, not downloaded yet. Each from its maker's release, checked "
                           f"by its SHA-256 (VODKA's list and pins). Kept in {DLLS_HOME}, used by every runner that "
                           "has none of its own (LarpCity, VODKA); a runner's own wins, and so does a switch you set.",
                           self.gdll_all)
            row.layout().itemAt(0).layout().addWidget(self.gdll_line)
            self.gdll_rows: dict[str, tuple[QPushButton, QLabel]] = {}
            vendor = "nvidia" if nvidia_card() else "amd" if amd_card_memory_gb() > 0 else ""
            order = sorted(dlls.PACKAGES, key=lambda p: (p.vendor not in ("", vendor), dlls.PACKAGES.index(p)))
            for p in order:
                b = QPushButton("Download")
                b.setObjectName("ghost")
                b.clicked.connect(lambda _c=False, p=p: self.gdll_clicked(p))
                state = label("", "rowdesc", True)
                note = p.detail + (f" ({p.size_note})" if p.size_note else "")
                row = rows.add(p.title, note, b)
                row.layout().itemAt(0).layout().addWidget(state)
                self.gdll_rows[p.id] = (b, state)
            self.gdll_busy = False
            self.show_gdlls()

        def gdll_suggested(self) -> list["dlls.Package"]:
            """The packages for this card not there yet: NVIDIA's on an NVIDIA PC (DLSS, Ray Reconstruction,
            Streamline), AMD's FSR on any; not the optional ones (Frame Warp, MFG-Unlocker, INT8, XeSS, SDL)."""
            want = ["fsr"] + (["dlss", "dlss-rr", "streamline"] if nvidia_card() else [])
            return [dlls.BY_ID[i] for i in want if dlls.status(DLLS_HOME, dlls.BY_ID[i]).state != "verified"]

        def show_gdlls(self) -> None:
            r = current_runner(self.s)
            for p in dlls.PACKAGES:
                b, state = self.gdll_rows[p.id]
                st = dlls.status(DLLS_HOME, p)
                text = {"verified": "Downloaded and checked.",
                        "missing": "Not downloaded.",
                        "changed": "Changed since it was downloaded (" + ", ".join(st.changed) + "): download it again."
                        }[st.state]
                if st.state == "verified" and p.env and not r.builtin and runner_has(r, p):
                    text += f" {r.name} has its own, which it uses."
                state.setText(text)
                b.setText("Remove" if st.state == "verified" else "Download")
                b.setEnabled(not self.gdll_busy)
            self.gdll_all.setEnabled(not self.gdll_busy and bool(self.gdll_suggested()))
            self.gdll_all.setText("Get them" if self.gdll_suggested() else "All there")

        def gdll_clicked(self, p: "dlls.Package") -> None:
            if dlls.status(DLLS_HOME, p).state == "verified":
                dlls.remove(DLLS_HOME, p)
                log(f"Graphics DLLs: {p.title} removed")
                self.show_gdlls()
            else:
                self.gdll_get([p])

        def gdll_get(self, packages: list) -> None:
            if not packages or self.gdll_busy:
                return
            import threading
            self.gdll_busy = True
            box: dict = {"line": "Starting…", "done": [], "failed": []}

            def say(what: str, n: int, total) -> None:
                box["line"] = f"{what}: {n / 1e6:.1f}" + (f" of {total / 1e6:.1f} MB" if total else " MB")

            def work() -> None:
                for p in packages:
                    box["line"] = f"{p.title}…"
                    try:
                        dlls.install(DLLS_HOME, p, say)
                        box["done"].append(p.title)
                    except Exception as e:  # noqa: BLE001 (said, and the next one is tried)
                        box["failed"].append(f"{p.title}: {e}")

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            timer = QTimer(self)

            def poll() -> None:
                self.gdll_line.setText(box["line"])
                if thread.is_alive():
                    return
                timer.stop()
                timer.deleteLater()
                self.gdll_busy = False
                for t in box["done"]:
                    log(f"Graphics DLLs: {t} downloaded and checked")
                for t in box["failed"]:
                    log(f"Graphics DLLs: {t}")
                self.gdll_line.setText(("Done: " + ", ".join(box["done"]) + "." if box["done"] else "")
                                       + (" Not downloaded: " + "; ".join(box["failed"]) if box["failed"] else ""))
                self.show_gdlls()

            self.show_gdlls()
            timer.timeout.connect(poll)
            timer.start(150)

        def build_tools(self) -> None:
            area, v = page("Tools", "Preparation and files.")
            rows = group(v, "Steam")
            self.steam_button = QPushButton("Add to Steam")
            self.steam_button.setObjectName("ghost")
            self.steam_button.clicked.connect(self.add_to_steam)
            self.steam_desc = label("", "rowdesc", True)
            row = rows.add("AustralisVI in Steam", "A non-Steam game in your library (also in Game Mode), with the "
                           "pictures of linux/launcher/steam-art. Compatibility stays Default: AustralisVI starts Proton "
                           "itself. Again after the pictures changed, or the launcher moved.", self.steam_button)
            row.layout().itemAt(0).layout().addWidget(self.steam_desc)
            self.show_steam()
            rows = group(v, "Preparation")
            self.dlls_button = QPushButton("Get the DLLs")
            self.dlls_button.setObjectName("ghost")
            self.dlls_button.clicked.connect(self.setup_dlls)
            rows.add("The built-in runner's DLLs", "Microsoft's shader compiler and AMD FSR, for AustralisVI's own build. Needed: d3dcompiler_47.dll and dxil.dll, without which the "
                     "world is black; and FSR's two DLLs. From Microsoft's and AMD's own releases, each checked by its "
                     "SHA-256; DLLs already there are kept. Downloads about 125 MB.", self.dlls_button)
            if APPIMAGE:
                # The DLLs are inside the AppImage.
                self.dlls_button.setText("Included")
                self.dlls_button.setEnabled(False)
            self.update_button = QPushButton("Download" if APPIMAGE else "Update")
            self.update_button.setObjectName("ghost")
            self.update_button.clicked.connect(self.update_now)
            self.update_button.setEnabled(bool(APPIMAGE) or ((ROOT / ".git").is_dir() and (ROOT / "install.sh").is_file()))
            rows.add(f"Update {APP}",
                     f"This is {APP} {bundled_version() or '(unknown version)'}. Opens the download page of the newest "
                     f"{APP}.AppImage: put it in place of this file. Your settings, saves and caches are kept."
                     if APPIMAGE else
                     "Brings it up to date (git pull) and builds again what changed: the program, its "
                     "shaders and the DLLs. Restart the launcher afterwards. The same as running install.sh again. "
                     "On a PC without an AMD card, the launcher alone (other runners bring their own build).",
                     self.update_button)
            self.clear_button = QPushButton("Clear caches")
            self.clear_button.setObjectName("ghost")
            self.clear_button.clicked.connect(self.clear_caches)
            rows.add("Clear caches", "For when something looks wrong after an update: deletes the game's pipelines and "
                     "streamed files and the driver's caches (asks first). Your saves and settings are kept. The next "
                     "start makes the pipelines again at the menu (some minutes).", self.clear_button)
            self.build_gdlls(v)
            rows = group(v, "Files")
            b = QPushButton("Open")
            b.setObjectName("ghost")
            b.clicked.connect(lambda: self.open_path(LOG_FILE))
            rows.add("The game's log", str(LOG_FILE), b)
            b = QPushButton("Open")
            b.setObjectName("ghost")
            b.clicked.connect(lambda: self.open_path(LAUNCHER_LOG))
            rows.add("The launcher's log", str(LAUNCHER_LOG), b)
            b = QPushButton("Copy a report")
            b.setObjectName("ghost")
            b.clicked.connect(self.copy_report)
            rows.add("For a bug report", "This PC, the settings and the ends of both logs, on the clipboard. "
                     "Your folder's name is left out; read it before you post it.", b)
            v.addSpacing(10)
            v.addWidget(label("OUTPUT", "group"))
            self.console_out = QPlainTextEdit()
            self.console_out.setReadOnly(True)
            self.console_out.setMinimumHeight(220)
            v.addWidget(self.console_out, 1)
            self.stack.addWidget(area)

        def build_controls(self) -> None:
            area, v = page("Controls", "A connected controller works as before. "
                           "Changes apply the next time the game starts.")
            rows = group(v, "Keyboard and mouse")
            self.keyboard_mouse = Toggle()
            rows.add("Play with keyboard and mouse", "The game sees them as a controller.", self.keyboard_mouse)
            self.button_icons = QComboBox()
            for name, _ in BUTTON_ICONS:
                self.button_icons.addItem(name, name)
            rows.add("Button icons", "The buttons the game shows in its hints: Xbox's, the keyboard's keys or PlayStation's, whatever you play with.",
                     self.button_icons)

            def slider() -> tuple[QWidget, QSlider, QLabel]:
                cell = QWidget()
                h = QHBoxLayout(cell)
                h.setContentsMargins(0, 0, 0, 0)
                bar = QSlider(Qt.Horizontal)
                bar.setRange(20, 500)
                bar.setFixedWidth(150)
                value = label("", "rowdesc")
                value.setFixedWidth(34)
                h.addWidget(bar)
                h.addWidget(value)
                return cell, bar, value

            cell, self.mouse_sens, self.mouse_sens_label = slider()
            rows.add("Mouse sensitivity", "How far the view turns. Lower for mice with a high DPI.", cell)
            self.mouse_invert_y = Toggle()
            rows.add("Invert up and down", "Mouse up looks down.", self.mouse_invert_y)
            rows = group(v, "Keys")
            for what, keys in KEY_LIST:
                rows.add(what, keys, QWidget())
            keys = QPushButton("Edit my keys")
            keys.setObjectName("ghost")
            keys.clicked.connect(self.edit_keys)
            rows.add("Your own keys", f"Every key and mouse button, in {private(str(CONTROLS_INI))} (made from the built-in "
                     "example the first time). Read at the next start.", keys)
            v.addStretch(1)
            self.stack.addWidget(area)

        # Settings <-> widgets.
        def toggles(self) -> list:
            return [self.fullscreen, self.fsr4, self.frame_generation,
                    self.stats_overlay, self.hw_log,
                    self.keyboard_mouse, self.mouse_invert_y, self.series_s]

        def connect_changes(self) -> None:
            for w in (self.resolution, self.frame_cap, self.upscaler, self.fsr_quality, self.fg_kind, self.button_icons,
                      self.stats_style, self.vodka_res):
                w.currentIndexChanged.connect(self.changed)
            for w in self.toggles():
                w.toggled.connect(self.changed)
            self.mouse_sens.valueChanged.connect(self.changed)

        def show_settings(self) -> None:
            s = self.s
            self.loading = True
            s.resolution = fitted_resolution(s.resolution, self.monitor)
            self.resolution.setCurrentText(s.resolution)
            self.vodka_res.setCurrentIndex(max(0, self.vodka_res.findData(s.vodka_resolution)))
            self.fullscreen.setChecked(s.fullscreen)
            self.frame_cap.setCurrentText(s.frame_cap)
            self.upscaler.setCurrentIndex(max(0, self.upscaler.findData(s.upscaler)))
            self.fsr_quality.setCurrentIndex(max(0, self.fsr_quality.findData(s.fsr_quality)))
            self.fsr4.setChecked(s.fsr4)
            self.frame_generation.setChecked(s.frame_generation)
            self.fg_kind.setCurrentIndex(max(0, self.fg_kind.findData(s.fg_kind)))
            self.stats_overlay.setChecked(s.stats_overlay)
            self.stats_style.setCurrentIndex(max(0, self.stats_style.findData(stats_style(s)[0])))
            self.hw_log.setChecked(s.hw_log)
            self.series_s.setChecked(s.series_s)
            self.keyboard_mouse.setChecked(s.keyboard_mouse)
            self.button_icons.setCurrentIndex(max(0, self.button_icons.findData(s.button_icons)))
            self.mouse_sens.setValue(int(round(s.mouse_sens * 100)))
            self.mouse_invert_y.setChecked(s.mouse_invert_y)
            for b in self.preset_buttons.buttons():
                b.setChecked(b.property("preset") == s.preset)
            self.show_f10(again=True)
            self.refresh()
            self.loading = False

        def read_settings(self) -> None:
            s = self.s
            s.resolution = self.resolution.currentText()
            s.vodka_resolution = self.vodka_res.currentData() or "screen"
            s.fullscreen = self.fullscreen.isChecked()
            s.frame_cap = self.frame_cap.currentText()
            s.upscaler = self.upscaler.currentData()
            s.fsr_quality = self.fsr_quality.currentData()
            s.fsr4 = self.fsr4.isChecked()
            s.frame_generation = self.frame_generation.isChecked()
            s.fg_kind = self.fg_kind.currentData()
            s.stats_overlay = self.stats_overlay.isChecked()
            s.stats_style = self.stats_style.currentData()
            s.hw_log = self.hw_log.isChecked()
            s.series_s = self.series_s.isChecked()
            s.keyboard_mouse = self.keyboard_mouse.isChecked()
            s.button_icons = self.button_icons.currentData()
            s.mouse_sens = self.mouse_sens.value() / 100
            s.mouse_invert_y = self.mouse_invert_y.isChecked()

        def refresh(self) -> None:
            s = self.s
            fsr = self.upscaler.currentData() == "fsr" and fsr_there()
            for w in (self.fsr_quality, self.fsr4, self.frame_generation, self.fg_kind):
                w.setEnabled(fsr)
            # (FSR 4 is asked on every card: the runtime takes 3.1 itself where the card's driver
            # does not run 4.)
            self.stats_style.setEnabled(self.stats_overlay.isChecked())
            self.mouse_sens_label.setText(f"{self.mouse_sens.value() / 100:.2f}")
            for w in (self.mouse_sens, self.mouse_invert_y):
                w.setEnabled(self.keyboard_mouse.isChecked())
            # (Which FSR runs is AMD's DLL's to say: the version is in the game's log and the stats box.)
            res, up, frames, cap = picture_summary(s)
            chips = [res.upper(), up.upper(), frames.upper(),
                     "SERIES S" if s.series_s else "SERIES X", cap.upper(), current_runner(s).name.upper()]
            for c, text in zip(self.chip_labels, chips):
                c.setText(text)
            custom = s.preset == "Custom" and s.base_preset in PRESETS
            self.back_button.setVisible(custom)
            self.back_button.setText(f"BACK TO {s.base_preset.upper()}")
            if not hasattr(self, "suggested"):
                self.suggested = recommended_preset(card_memory_gb(), card_name())
            name, why = self.suggested
            self.suggest_line.setText(f"Suggested for this PC: {name} ({why})." + ("" if s.preset == name else
                                      f"  You have {s.preset}."))
            bad = [what for what, _, ok in system_info(s.game_path(), current_runner(s)) if not ok]
            self.checks_line.setText(f"Everything {APP} needs is in place." if not bad
                                     else "Missing: " + ", ".join(bad) + "  (see System)")
            for w in self.toggles():
                w.update()

        def changed(self, *_: object) -> None:
            if self.loading:
                return
            self.read_settings()
            if self.s.preset != "Custom" and any(
                getattr(self.s, k) != v for k, v in preset_values(self.s.preset).items()
            ):
                self.s.preset = "Custom"
                for b in self.preset_buttons.buttons():
                    b.setChecked(b.property("preset") == "Custom")
            self.refresh()
            self.s.save()
            self.tick()

        def choose_preset(self, name: str) -> None:
            apply_preset(self.s, name)
            self.show_settings()
            self.s.save()
            self.tick()

        # Play, stop and the status.
        def play(self) -> None:
            if game_pids():
                QMessageBox.information(self, APP, "The game is running already.")
                return
            runner = current_runner(self.s)
            if not runner.builtin and not runner_ready(runner) and not runner.problem():
                what = ("Microsoft's shader compiler is downloaded and its shaders are prepared" if runner.vodka else
                        "its Proton folder and Microsoft's d3dcompiler_47 are made")
                if QMessageBox.question(self, APP, f"{runner.name} is not set up yet: {what} once (some minutes, "
                                        "in TOOLS). Set it up now?") == QMessageBox.Yes:
                    self.setup_runner()
                return
            missing = [f"{what}: {found}" for what, found, ok in system_info(runner=runner) if not ok and what in
                       ("Proton", "Game files", "The program", "Launch script", "Resizable BAR",
                        "Microsoft's shader compiler", "umu-run", "Its setup")]
            if any(m.startswith("Game files") for m in missing) and self.find_game(ask_first=True):
                missing = [m for m in missing if not m.startswith("Game files")]
            if missing:
                log("Play: not started, " + "; ".join(missing))
                QMessageBox.warning(self, APP, "The game cannot start yet.\n\n" + "\n".join(missing))
                return
            self.read_settings()
            self.s.save()
            if self.cloud_busy:
                return
            if cloud_saves(self.s) is not None:
                # The cloud's save first (cloud_sync), then the game.
                self.cloud_sync(then=lambda: self.launch(runner))
                return
            self.launch(runner)

        def launch(self, runner: runners.Runner) -> None:
            """The game started, with the chosen runner (play() checked first)."""
            use_runner_log(runner)
            if not runner.builtin:
                self.play_runner(runner)
                return
            # (larp makes its own pipelines at the menu, the first time: no preparation here.)
            env = dict(os.environ)
            # The shared settings into the game's files first: what it starts with (a resolution this
            # monitor cannot show made one it can).
            self.s.resolution = fitted_resolution(self.s.resolution, self.monitor)
            to_game(self.s)
            own = launch_env(self.s)
            env.update(own)
            if not self.s.hw_log:
                env["NO_HW_LOG"] = "1"
            log("Play: preset " + self.s.preset + "\n" + "\n".join(f"  {k}={v}" for k, v in sorted(own.items())))
            # What the script and Proton say goes to the launcher's log, the game's own to its log.
            try:
                LOG_DIR.mkdir(parents=True, exist_ok=True)
                said = open(LAUNCHER_LOG, "ab")
            except OSError:
                said = subprocess.DEVNULL
            try:
                self.game = subprocess.Popen(["bash", str(BASE / "run.sh")], cwd=BASE, env=env,
                                             stdout=said, stderr=subprocess.STDOUT, start_new_session=True)
            except OSError as e:
                log(f"the start script did not start: {e}")
                QMessageBox.warning(self, APP, f"The start script did not start: {e}")
                return
            finally:
                if said is not subprocess.DEVNULL:
                    said.close()
            self.started_at = time.time()
            self.stopping = False
            self.tick()

        def play_runner(self, r: runners.Runner) -> None:
            """Another larp build: its own run.sh, in its own folder, with the shared saves."""
            home = runner_home(r)
            (home / "data" / TITLE).mkdir(parents=True, exist_ok=True)
            try:
                link_all_saves()
            except OSError as e:
                QMessageBox.warning(self, APP, f"The saves could not be linked into {r.name}'s folder: {e}")
                return
            env = runner_env(self.s, r, dict(os.environ))
            owned = prepare_f10(self.s, r, env)
            if owned:
                log(f"  {r.name}'s settings.ini decides (run.sh's defaults kept out): {' '.join(owned)}")
            own = {k: v for k, v in env.items() if k.startswith("LARP_")}
            log(f"Play: {r.name} ({r.folder}), preset {self.s.preset}\n"
                + "\n".join(f"  {k}={v}" for k, v in sorted(own.items())))
            # Its run.sh streams its play.log to its output too: that copy goes beside it, not into ours.
            try:
                said = open(home / "run-output.log", "wb")
            except OSError:
                said = subprocess.DEVNULL
            try:
                self.game = subprocess.Popen(runner_command(self.s, r), cwd=r.folder, env=env,
                                             stdout=said, stderr=subprocess.STDOUT, start_new_session=True)
            except OSError as e:
                log(f"{r.name}'s start script did not start: {e}")
                QMessageBox.warning(self, APP, f"{r.name}'s start script did not start: {e}")
                return
            finally:
                if said is not subprocess.DEVNULL:
                    said.close()
            self.started_at = time.time()
            self.stopping = False
            self.tick()

        def setup_runner(self) -> None:
            """A runner's one-time setup (runners.setup_command), in TOOLS."""
            r = current_runner(self.s)
            if r.builtin or self.tool is not None or r.problem():
                return
            runner_home(r).mkdir(parents=True, exist_ok=True)
            env = runner_env(self.s, r, dict(os.environ))
            self.console_out.clear()
            self.console_out.appendPlainText(f"Setting up {r.name} (its Proton folder: {runner_home(r)})\n")
            self.go(4)
            self.nav.button(4).setChecked(True)
            game = self.s.game_path() if r.vodka and game_exe(self.s.game_path()) is not None else None
            self.run_steps([runners.setup_command(r, game)], env)

        def ended(self, code: int) -> None:
            """The game's script ended: said in the log, and to the user when nobody asked for it."""
            secs = int(time.time() - self.started_at)
            log(f"the game ended after {secs} s, code {code}" + (" (stopped here)" if self.stopping else ""))
            if cloud_saves(self.s) is not None:
                self.cloud_upload_after_game()
            # What was changed in the game's own menu shows here too, and is the next game's.
            if from_game(self.s):
                self.s.save()
                self.show_settings()
                self.refresh()
                log("  settings changed in the game's menu: shown here")
            if code == 0 or self.stopping:
                self.last_session_text = None
                return
            tail = read_tail(LOG_FILE) if LOG_FILE.exists() and LOG_FILE.stat().st_mtime >= self.started_at - 1 else ""
            why = why_it_ended(tail + read_tail(LAUNCHER_LOG, 2_000) if "larp-linux:" not in tail else tail)
            log("  " + why)
            self.last_session_text = None
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle(APP)
            box.setText(f"The game stopped by itself after {secs // 60}:{secs % 60:02d}.\n\n" + private(why))
            copy = box.addButton("Copy a report", QMessageBox.ActionRole)
            logs = box.addButton("Open the logs", QMessageBox.ActionRole)
            box.addButton("Close", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is copy:
                self.copy_report()
                QMessageBox.information(self, APP, "The report is on the clipboard: paste it into an issue on GitHub. "
                                        "Read it first; your folder's name is left out.")
            elif box.clickedButton() is logs:
                self.open_path(LOG_DIR)

        def copy_report(self) -> None:
            QApplication.clipboard().setText(report(self.s))
            self.console_out.appendPlainText("The report is on the clipboard. Read it before you post it.")

        def stop(self) -> None:
            self.stopping = True
            for pid in game_pids():
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            # Another runner's larp.exe may not look like ours to game_pids: its start script's group.
            if self.game is not None and self.game.poll() is None and not current_runner(self.s).builtin:
                try:
                    os.killpg(self.game.pid, signal.SIGTERM)
                except OSError:
                    pass
            self.tick()

        def tick(self) -> None:
            if self.game is not None and (code := self.game.poll()) is not None:
                self.game = None
                self.ended(code)
            running = bool(game_pids()) or (self.game is not None and self.game.poll() is None)
            self.play_button.setEnabled(not running and not self.cloud_busy)
            self.stop_button.setEnabled(running)
            if running != self.game_running:
                self.game_running = running
                self.show_f10(again=True)
                self.refresh()
            self.game_running = running
            if hasattr(self, "pad"):
                # (Playing does not press anything here.)
                self.pad.set_enabled(not running)
            self.backdrop.paused = running
            if running:
                secs = int(time.time() - self.started_at) if self.started_at else 0
                fps = last_fps() if secs > 5 or not self.started_at else None
                text = "Running" + (f"  ·  {secs // 60}:{secs % 60:02d}" if self.started_at else "")
                if fps:
                    text += f"  ·  {fps}"
                self.status.setText(text)
                self.side_status.setText("●  GAME RUNNING")
            else:
                # (F10 changes the runner's file while the game runs: shown here once it is closed.)
                self.show_f10()
                if getattr(self, "last_session_text", None) is None:
                    self.last_session_text = last_session(LOG_FILE) or ""
                self.status.setText("Ready" + (f"  ·  {self.last_session_text}" if self.last_session_text else ""))
                self.side_status.setText("")

        # Tools.
        def setup_dlls(self) -> None:
            if self.tool is not None:
                return
            self.console_out.clear()
            self.dlls_button.setEnabled(False)
            self.dlls_button.setText("Fetching…")
            self.go(4)
            self.nav.button(4).setChecked(True)
            self.run_steps([["bash", str(BASE / "setup-dlls.sh")]], dict(os.environ))

        def tools_idle(self) -> None:
            """The Tools buttons back, once no step runs."""
            self.tool = None
            if hasattr(self, "pc_rows"):
                # (A runner's setup may have ended: what it made shows.)
                self.show_runner()
                self.fill_pc_rows()
            self.dlls_button.setEnabled(not APPIMAGE)
            self.dlls_button.setText("Included" if APPIMAGE else "Get the DLLs")
            self.update_button.setText("Download" if APPIMAGE else "Update")
            self.update_button.setEnabled(bool(APPIMAGE) or ((ROOT / ".git").is_dir() and (ROOT / "install.sh").is_file()))

        def steps_failed(self, reason: str) -> None:
            """A step failed: the steps after it are not run, nothing is called done and Play does not follow
            (PR #45 by BottyIvan)."""
            log(f"failed: {reason}")
            self.tools_idle()
            updating, self.updating = getattr(self, "updating", None), None
            self.refresh()
            self.tick()
            self.console_out.appendPlainText(f"\nFailed: {reason}")
            if updating is not None:
                QMessageBox.warning(self, APP, f"The update failed: {reason}.\n\nIts output is in TOOLS.")

        def run_steps(self, steps: list[list[str]], env: dict[str, str]) -> None:
            if not steps:
                self.tools_idle()
                if getattr(self, "updating", None) is not None:
                    before, self.updating = self.updating, None
                    after = Path(__file__).stat().st_mtime if Path(__file__).exists() else 0
                    QMessageBox.information(self, APP, "The update is done." + (
                        "\n\nThe launcher itself was updated: close it and start it again." if after != before else
                        "") + "\n\nIts output is in TOOLS.")
                self.refresh()
                self.tick()
                self.console_out.appendPlainText("\nDone.")
                return
            proc = QProcess(self)
            proc.setWorkingDirectory(str(BASE))
            penv = QProcessEnvironment()
            for k, v in env.items():
                penv.insert(k, v)
            proc.setProcessEnvironment(penv)
            proc.setProcessChannelMode(QProcess.MergedChannels)

            def said() -> None:
                text = re.sub(r"\x1b\[[0-9;]*m", "", bytes(proc.readAllStandardOutput()).decode(errors="replace")).rstrip()
                self.console_out.appendPlainText(text)
                log(text)
            proc.readyReadStandardOutput.connect(said)

            def done(code: int, status: QProcess.ExitStatus) -> None:
                log(f"ended, code {code}: {' '.join(steps[0][1:])}")
                if self.tool is not proc or self.closing:  # (a window being closed has no buttons left to set)
                    return
                name = next((Path(a).name for a in steps[0] if a.endswith(".sh")), Path(steps[0][0]).name)
                if status != QProcess.ExitStatus.NormalExit:
                    self.steps_failed(f"{name} crashed (code {code})")
                elif code != 0:
                    self.steps_failed(f"{name} ended with code {code}")
                else:
                    self.run_steps(steps[1:], env)
            proc.finished.connect(done)

            def not_started(error: QProcess.ProcessError) -> None:
                if error == QProcess.ProcessError.FailedToStart and self.tool is proc and not self.closing:
                    self.steps_failed(f"could not start {steps[0][0]}: {proc.errorString()}")
            proc.errorOccurred.connect(not_started)
            log("$ " + " ".join(steps[0][1:]))
            self.console_out.appendPlainText("$ " + " ".join(steps[0][1:]))
            self.tool = proc
            proc.start(steps[0][0], steps[0][1:])

        def find_game(self, ask_first: bool) -> bool:
            """Looks for the game in the usual places and offers what it found; whether one was taken."""
            if ask_first and QMessageBox.question(self, APP, "The game's folder is not set. Look for it in the "
                                                  "usual places (home, Games, Steam's libraries, other drives)?") != QMessageBox.Yes:
                return False
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                found = find_game_dirs()
            finally:
                QApplication.restoreOverrideCursor()
            if not found:
                QMessageBox.information(self, APP, "No copy of the game was found in the usual places. Choose its "
                                        "folder with SYSTEM, Game folder, Change.")
                return False
            if len(found) == 1:
                chosen = str(found[0])
                if QMessageBox.question(self, APP, f"Found:\n\n{private(chosen)}\n\nUse this folder?") != QMessageBox.Yes:
                    return False
            else:
                from PySide6.QtWidgets import QInputDialog
                chosen, ok = QInputDialog.getItem(self, APP, "Copies of the game found; which one?",
                                                  [str(p) for p in found], 0, False)
                if not ok:
                    return False
            self.s.game_dir = chosen
            self.s.save()
            self.game_label.setText(chosen)
            self.refresh()
            return True

        def check_for_update(self) -> None:
            """Asks GitHub, once a start and in the background, whether a newer version is out."""
            if APPIMAGE:
                self.check_for_release()
                return
            if not (ROOT / ".git").is_dir() or not shutil.which("git"):
                return
            proc = QProcess(self)
            penv = QProcessEnvironment.systemEnvironment()
            penv.insert("GIT_TERMINAL_PROMPT", "0")
            proc.setProcessEnvironment(penv)

            def fetched(code: int, *_: object) -> None:
                if code != 0 or self.closing:
                    return
                try:
                    out = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--count", "HEAD..@{u}"],
                                         capture_output=True, text=True, timeout=10).stdout
                except (OSError, subprocess.SubprocessError):
                    return
                note = update_note(out)
                if note:
                    log("update: " + note)
                    self.update_line.setText(note)
                    self.update_line.show()
                    self.update_here.show()
            proc.finished.connect(fetched)
            proc.start("git", ["-C", str(ROOT), "fetch", "--quiet", "origin"])
            QTimer.singleShot(30_000, lambda: proc.state() != QProcess.NotRunning and proc.kill())
            self.update_check = proc

        def check_for_release(self) -> None:
            """The AppImage's check: GitHub's newest release against VERSION, in the background."""
            from PySide6.QtCore import QUrl
            from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

            have = bundled_version()
            if not have:
                return
            self.net = QNetworkAccessManager(self)
            request = QNetworkRequest(QUrl(LATEST_API))
            request.setRawHeader(b"Accept", b"application/vnd.github+json")
            request.setTransferTimeout(15_000)
            reply = self.net.get(request)

            def answered() -> None:
                reply.deleteLater()
                if self.closing or reply.error() != QNetworkReply.NetworkError.NoError:
                    return
                try:
                    latest = str(json.loads(bytes(reply.readAll().data()).decode()).get("tag_name", ""))
                except (ValueError, AttributeError):
                    return
                note = release_note(latest, have)
                if note:
                    log("update: " + note)
                    self.update_line.setText(note)
                    self.update_line.show()
                    self.update_here.show()
            reply.finished.connect(answered)

        def update_now(self) -> None:
            if APPIMAGE:
                # A new AppImage replaces this one: its download page.
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl(RELEASES_URL))
                return
            if self.tool is not None:
                return
            if game_pids():
                QMessageBox.information(self, APP, "Close the game first.")
                return
            self.console_out.clear()
            self.update_button.setEnabled(False)
            self.update_button.setText("Updating…")
            self.updating = Path(__file__).stat().st_mtime
            self.go(4)
            self.nav.button(4).setChecked(True)
            self.run_steps([["bash", str(ROOT / "install.sh"), "--no-launch", "--no-menu"]], dict(os.environ))

        def edit_keys(self) -> None:
            """Opens the user's controls.ini, made from larp's example the first time (with the mouse
            values the launcher set kept)."""
            if not keys_file_from_example():
                QMessageBox.warning(self, APP, f"The keys file could not be made from the example in "
                                    f"{ROOT / 'docs'}.")
                return
            self.open_path(CONTROLS_INI)

        def clear_caches(self) -> None:
            if self.tool is not None:
                return
            if game_pids():
                QMessageBox.information(self, APP, "Close the game first.")
                return
            there = [p for p in caches() if p.exists()]
            if not there:
                QMessageBox.information(self, APP, "There are no caches to clear.")
                return
            gb = sum(folder_bytes(p) for p in there) / (1 << 30)
            if QMessageBox.question(self, APP, f"Delete {gb:.1f} GB of caches?\n\n" + "\n".join(private(str(p)) for p in there)
                                    + "\n\nYour saves and settings are kept. The next start makes the pipelines again "
                                    "at the menu (some minutes). This cannot be undone.") != QMessageBox.Yes:
                return
            for p in there:
                shutil.rmtree(p, ignore_errors=True)
            log("caches cleared: " + ", ".join(str(p) for p in there))
            self.refresh()
            QMessageBox.information(self, APP, "The caches are cleared.")

        def closeEvent(self, event: object) -> None:
            """Closing stops a Tools job that is still running: said first, and the job's end is not acted on."""
            if self.cloud_busy and QMessageBox.question(
                    self, APP, "The cloud saves are being synced. Closing now can leave the cloud's copy half "
                    "updated (it is put right at the next sync, and nothing on this PC is lost).\n\nClose anyway?") != QMessageBox.Yes:
                event.ignore()
                return
            if self.tool is not None and self.tool.state() != QProcess.NotRunning:
                if QMessageBox.question(self, APP, "A job in Tools is still running. Closing the launcher "
                                        "stops it, and it starts over the next time.\n\nClose anyway?") != QMessageBox.Yes:
                    event.ignore()
                    return
                log("closed while a job ran: it was stopped")
            self.closing = True
            if self.tool is not None:
                self.tool.kill()
                self.tool.waitForFinished(3000)
            event.accept()

        # Steam (steamshortcut.py).
        def show_steam(self) -> None:
            text = steam_status()
            self.steam_desc.setText(text)
            self.steam_button.setText("Update in Steam" if text.startswith("In Steam") else "Add to Steam")

        def add_to_steam(self) -> None:
            configs = steamshortcut.userdata_configs()
            if not configs:
                QMessageBox.warning(self, APP, "No Steam account was found on this PC: Steam is not installed, or was "
                                    "never signed in to here.")
                return
            closed = False
            if steamshortcut.steam_running():
                if game_mode():
                    QMessageBox.information(self, APP, "Steam runs Game Mode, and has to be closed while AustralisVI "
                                            "is added. Switch to Desktop Mode and do it there.")
                    return
                if QMessageBox.question(self, APP, "Steam has to be closed while AustralisVI is added: it writes its "
                                        "list of non-Steam games itself when it closes. Close Steam now? It is started "
                                        "again afterwards.") != QMessageBox.Yes:
                    return
                closed = True
            exe, start_dir = launcher_exe()

            def work() -> list:
                if closed and not steamshortcut.shutdown():
                    raise RuntimeError("Steam did not close (within 40 seconds): close it, then try again.")
                return [steamshortcut.add_or_update(c, exe, start_dir, STEAM_ART) for c in configs]

            def done(results: list | None, error: Exception | None) -> None:
                self.steam_button.setEnabled(True)
                if closed:
                    steamshortcut.start()
                self.show_steam()
                if error:
                    log(f"steam: {error}")
                    QMessageBox.warning(self, APP, f"AustralisVI could not be added to Steam:\n\n{error}")
                    return
                new = any(r[1] for r in results)
                pictures = results[0][2]
                log(f"steam: {'added' if new else 'updated'} in {len(results)} account(s), app ID {results[0][0]}, "
                    f"pictures {', '.join(pictures) or 'none'}")
                QMessageBox.information(self, APP, ("Added to Steam" if new else "Updated in Steam")
                                        + f" ({len(results)} account{'s' if len(results) != 1 else ''}), "
                                        + (f"with {len(pictures)} pictures." if pictures else "without pictures (none in "
                                           "linux/launcher/steam-art yet).")
                                        + ("" if closed else "\n\nSteam shows it from its next start."))

            self.steam_button.setEnabled(False)
            self.steam_desc.setText("Closing Steam and adding AustralisVI…" if closed else "Adding AustralisVI…")
            self.background(work, done)

        def background(self, fn, done) -> None:
            """`fn` run beside the window; `done(result, error)` called in it afterwards."""
            import threading
            box: dict = {}

            def work() -> None:
                try:
                    box["result"] = fn()
                except Exception as e:  # noqa: BLE001 (said, never the launcher's end)
                    box["error"] = e

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            timer = QTimer(self)

            def poll() -> None:
                if not thread.is_alive():
                    timer.stop()
                    timer.deleteLater()
                    done(box.get("result"), box.get("error"))

            timer.timeout.connect(poll)
            timer.start(100)

        # Cloud saves (cloudsave.py). rclone talks to the network, so its steps run beside the window
        # (cloud_job) and PLAY waits for them.
        def fill_cloud_remotes(self) -> None:
            self.cloud_box.blockSignals(True)
            self.cloud_box.clear()
            self.cloud_box.addItem("Off (this PC only)", "")
            exe = cloudsave.find_rclone()
            remotes: list[str] = []
            if exe:
                try:
                    remotes = cloudsave.Rclone(exe).remotes()
                except cloudsave.CloudError as e:
                    log(f"cloud saves: {e}")
            for r in remotes:
                self.cloud_box.addItem(r, r)
            if self.s.cloud_remote and self.s.cloud_remote not in remotes:
                self.cloud_box.addItem(f"{self.s.cloud_remote} (not in rclone's remotes)", self.s.cloud_remote)
            self.cloud_box.setCurrentIndex(max(0, self.cloud_box.findData(self.s.cloud_remote)))
            self.cloud_box.setEnabled(exe is not None)
            self.cloud_box.blockSignals(False)
            self.show_cloud()

        def show_cloud(self) -> None:
            on = cloud_saves(self.s) is not None
            text = cloud_status(self.s)
            self.cloud_desc.setText(text)
            folder = "/".join(cloudsave.folder_parts(self.s.cloud_folder))
            if self.cloud_folder_edit.text() != folder and not self.cloud_folder_edit.hasFocus():
                self.cloud_folder_edit.setText(folder)
            self.cloud_folder_desc.setText("In the remote: " + "/".join(([folder] if folder else []) + ["saves", TITLE])
                                           + ". Another folder starts afresh there (the one before is left as it is).")
            for w in (self.cloud_folder_edit, self.cloud_browse_button):
                w.setEnabled(bool(self.s.cloud_remote) and not self.cloud_busy and not self.game_running)
            for b in (self.cloud_down_button, self.cloud_up_button, self.cloud_restore_button):
                b.setEnabled(on and not self.cloud_busy and not self.game_running)
            if not self.cloud_busy:
                self.cloud_line.setText("Cloud saves: " + text if self.s.cloud_remote else "")
                self.cloud_line.setVisible(bool(self.s.cloud_remote))

        def cloud_remote_chosen(self, index: int) -> None:
            self.s.cloud_remote = self.cloud_box.itemData(index) or ""
            self.s.save()
            log(f"cloud saves: {self.s.cloud_remote or 'off'}")
            self.show_cloud()

        def cloud_folder_changed(self, text: str) -> None:
            folder = "/".join(cloudsave.folder_parts(text))
            if folder == "/".join(cloudsave.folder_parts(self.s.cloud_folder)):
                return
            self.s.cloud_folder = folder
            self.s.save()
            log(f"cloud saves: folder {folder or '(the top)'}")
            self.show_cloud()

        def cloud_browse(self, at: str) -> None:
            """The remote's folders, a level at a time (with a pad too): one is used, opened, or gone up from,
            or a new one named."""
            remote = self.s.cloud_remote
            exe = cloudsave.find_rclone()
            if not remote or not exe or self.cloud_busy:
                return
            at = "/".join(cloudsave.folder_parts(at))
            rc = cloudsave.Rclone(exe)

            def listed(dirs: list[str] | None, error: Exception | None) -> None:
                if error:
                    QMessageBox.warning(self, APP, f"The folders of {remote} could not be listed:\n\n{error}")
                    return
                from PySide6.QtWidgets import QInputDialog
                use = f"✓  Use this folder: {remote}:{at or '(the top)'}"
                up = "↑  Up a level"
                new = "+  A new folder in here…"
                choices = [use] + ([up] if at else []) + [new] + [f"▸  {d}" for d in dirs or []]
                chosen, ok = QInputDialog.getItem(self, APP, f"{remote}:{at or ''}  ·  a folder for the saves", choices, 0, False)
                if not ok:
                    return
                if chosen == use:
                    self.cloud_folder_changed(at)
                elif chosen == up:
                    self.cloud_browse("/".join(cloudsave.folder_parts(at)[:-1]))
                elif chosen == new:
                    name, ok = QInputDialog.getText(self, APP, "The new folder's name (it is made with the first upload):")
                    name = "/".join(cloudsave.folder_parts(name))
                    if ok and name:
                        self.cloud_folder_changed("/".join(([at] if at else []) + [name]))
                else:
                    self.cloud_browse("/".join(([at] if at else []) + [chosen[3:]]))

            self.cloud_job(f"listing the folders of {remote}:{at}", lambda: rc.dirs(f"{remote}:{at}"), listed)

        def cloud_job(self, what: str, fn, done) -> None:
            """`fn` run beside the window; `done(result, error)` called in it afterwards."""
            import threading
            self.cloud_busy = True
            self.cloud_line.setText(f"Cloud saves: {what}…")
            self.cloud_line.show()
            self.play_button.setEnabled(False)
            self.show_cloud()
            box: dict = {}

            def work() -> None:
                try:
                    box["result"] = fn()
                except Exception as e:  # noqa: BLE001 (any failure is said, none ends the launcher)
                    box["error"] = e

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            timer = QTimer(self)

            def poll() -> None:
                if thread.is_alive():
                    return
                timer.stop()
                timer.deleteLater()
                self.cloud_busy = False
                error = box.get("error")
                log(f"cloud saves: {what}: " + (f"failed: {error}" if error else "done"))
                done(box.get("result"), error)
                self.show_cloud()
                self.tick()

            timer.timeout.connect(poll)
            timer.start(100)

        def cloud_sync(self, then=None) -> None:
            """Before PLAY (`then` starts the game): the cloud's save down when another PC
            played since, this PC's up when it is newer, a conflict asked about."""
            c = cloud_saves(self.s)
            if c is None or self.cloud_busy:
                if then is not None and c is None:
                    then()
                return

            def failed(error: Exception) -> None:
                if then is None:
                    QMessageBox.warning(self, APP, f"The cloud saves could not be synced:\n\n{error}")
                elif QMessageBox.question(self, APP, f"The cloud saves could not be synced:\n\n{error}\n\nPlay anyway? "
                                          "This PC's save is uploaded when the game ends, or at the next sync that "
                                          "reaches the cloud.") == QMessageBox.Yes:
                    then()

            def started(_r: object, error: Exception | None) -> None:
                if then is not None:
                    then()

            def synced(_r: object, error: Exception | None) -> None:
                if error:
                    failed(error)
                elif then is not None:
                    # (The mark that this PC plays: another PC that starts is told.)
                    self.cloud_job("telling the other PCs this one plays", c.mark_playing, started)

            def decided(d: cloudsave.Decision | None, error: Exception | None) -> None:
                if error:
                    failed(error)
                    return
                if then is not None and d.playing_elsewhere:
                    pe = d.playing_elsewhere
                    if QMessageBox.question(self, APP, f"{pe.get('device')} started the game ({pe.get('since')}) and has "
                                            "not uploaded its save since. If it is still playing there, or ended without "
                                            "uploading, that progress is not in the cloud yet.\n\nPlay here anyway?") != QMessageBox.Yes:
                        return
                if d.action == "download":
                    self.cloud_job("downloading the save " + (f"from {d.remote.get('device')}" if d.remote else ""),
                                   c.download, synced)
                elif d.action == "upload":
                    self.cloud_job("uploading this PC's save", c.upload, synced)
                elif d.action == "conflict":
                    keep = self.ask_conflict(d)
                    if keep is not None:
                        self.cloud_job("keeping " + ("this PC's save" if keep == "local" else "the cloud's save"),
                                       lambda: c.resolve(keep), synced)
                else:
                    synced(None, None)
                    if then is None:
                        QMessageBox.information(self, APP, "The save here and in the cloud are the same.")

            self.cloud_job("checking", c.decide, decided)

        def cloud_download(self) -> None:
            """Download saves: the cloud's save onto this PC, whatever the PCs did. This PC's is backed up
            first, and when it changed since the last sync also put into the cloud's history (asked first)."""
            c = cloud_saves(self.s)
            if c is None or self.cloud_busy:
                return

            def decided(d: cloudsave.Decision | None, error: Exception | None) -> None:
                if error:
                    QMessageBox.warning(self, APP, f"The cloud saves could not be reached:\n\n{error}")
                    return
                if d.remote is None:
                    QMessageBox.information(self, APP, "The cloud has no save yet.")
                    return
                if d.action == "nothing" and cloudsave.same(d.local, d.remote.get("files")):
                    QMessageBox.information(self, APP, "The save here and in the cloud are the same.")
                    return
                newer_here = d.action in ("upload", "conflict")
                if newer_here and QMessageBox.question(
                        self, APP, "This PC's save changed since its last sync, and downloading replaces it with the "
                        f"cloud's (uploaded by {d.remote.get('device')} on {d.remote.get('time')}).\n\nThis PC's is "
                        "not lost: it goes into the cloud's earlier saves (Restore) and this PC's backups.\n\n"
                        "Download anyway?") != QMessageBox.Yes:
                    return
                self.cloud_job("downloading the save", (lambda: c.resolve("cloud")) if newer_here else c.download,
                               lambda _r, e: QMessageBox.warning(self, APP, f"The save could not be downloaded:\n\n{e}") if e
                               else QMessageBox.information(self, APP, f"Downloaded: the save {d.remote.get('device')} "
                                                            f"uploaded on {d.remote.get('time')}."))

            self.cloud_job("checking", c.decide, decided)

        def cloud_upload(self) -> None:
            """Upload saves: this PC's save into the cloud, whatever the PCs did; the cloud's goes into its
            history (asked first when it is newer than this PC's last sync)."""
            c = cloud_saves(self.s)
            if c is None or self.cloud_busy:
                return

            def decided(d: cloudsave.Decision | None, error: Exception | None) -> None:
                if error:
                    QMessageBox.warning(self, APP, f"The cloud saves could not be reached:\n\n{error}")
                    return
                if not d.local:
                    QMessageBox.information(self, APP, "There is no save on this PC to upload.")
                    return
                if d.remote is not None and cloudsave.same(d.local, d.remote.get("files")):
                    QMessageBox.information(self, APP, "The save here and in the cloud are the same.")
                    return
                newer_there = d.action in ("download", "conflict")
                if newer_there and QMessageBox.question(
                        self, APP, f"The cloud has a newer save (uploaded by {d.remote.get('device')} on "
                        f"{d.remote.get('time')}), and uploading replaces it with this PC's.\n\nThe cloud's is not "
                        "lost: it goes into the cloud's earlier saves (Restore).\n\nUpload anyway?") != QMessageBox.Yes:
                    return
                self.cloud_job("uploading the save", lambda: c.upload(force=True),
                               lambda _r, e: QMessageBox.warning(self, APP, f"The save could not be uploaded:\n\n{e}") if e
                               else QMessageBox.information(self, APP, "Uploaded: this PC's save is the cloud's now."))

            self.cloud_job("checking", c.decide, decided)

        def ask_conflict(self, d: "cloudsave.Decision") -> str | None:
            """Both saves changed: which is kept ("local" or "cloud"), or None."""
            st = cloud_saves(self.s).state()
            theirs = f"uploaded by {d.remote.get('device')} on {d.remote.get('time')}" if d.remote else "?"
            mine = ("This PC has saves of its own, and has not synced with the cloud before." if d.first else
                    "This PC's save changed since its last sync (" +
                    time.strftime("%d %b %H:%M", time.localtime(st.get("synced", 0))) + ").")
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Question)
            box.setText("The save here and the one in the cloud both changed.")
            box.setInformativeText(f"The cloud's: {theirs}.\n{mine}\n\nWhich one do you keep? The other one is not "
                                   "lost: it goes into the cloud's earlier saves (SYSTEM, Cloud saves, Restore).")
            local = box.addButton("Keep this PC's", QMessageBox.AcceptRole)
            cloud = box.addButton("Keep the cloud's", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(cloud)
            box.exec()
            return {local: "local", cloud: "cloud"}.get(box.clickedButton())

        def cloud_upload_after_game(self) -> None:
            """After the game: this PC's save up when it changed, and the mark that it plays taken away."""
            c = cloud_saves(self.s)

            def work() -> "cloudsave.Decision":
                d = c.decide()
                if d.action == "upload":
                    c.upload()
                if d.action != "conflict":
                    c.clear_playing()
                return d

            def done(d: cloudsave.Decision | None, error: Exception | None) -> None:
                if error:
                    c.mark_pending()
                    self.cloud_line.setText(f"Cloud saves: the save could not be uploaded ({error}). It is, at the "
                                            "next PLAY, or with Upload saves.")
                    return
                if d.action == "conflict":
                    keep = self.ask_conflict(d)
                    if keep is not None:
                        self.cloud_job("keeping " + ("this PC's save" if keep == "local" else "the cloud's save"),
                                       lambda: (c.resolve(keep), c.clear_playing()), lambda _r, e: e and QMessageBox.warning(
                                           self, APP, f"The cloud saves could not be synced:\n\n{e}"))

            self.cloud_job("uploading the save", work, done)

        def cloud_restore(self) -> None:
            c = cloud_saves(self.s)
            if c is None or self.cloud_busy:
                return

            def listed(entries: list[str] | None, error: Exception | None) -> None:
                if error:
                    QMessageBox.warning(self, APP, f"The cloud's earlier saves could not be listed:\n\n{error}")
                    return
                if not entries:
                    QMessageBox.information(self, APP, "The cloud has no earlier saves yet.")
                    return
                from PySide6.QtWidgets import QInputDialog
                labels = [history_label(e) for e in entries]
                chosen, ok = QInputDialog.getItem(self, APP, "Which earlier save? The current one goes into the earlier "
                                                  "saves, so this can be undone the same way.", labels, 0, False)
                if not ok:
                    return
                entry = entries[labels.index(chosen)]
                self.cloud_job("restoring an earlier save", lambda: c.restore(entry), lambda _r, e: (
                    QMessageBox.warning(self, APP, f"The earlier save could not be restored:\n\n{e}") if e else
                    QMessageBox.information(self, APP, f"Restored: {chosen}. The other PCs get it at their next PLAY.")))

            self.cloud_job("listing the earlier saves", c.history, listed)

        def choose_game_dir(self) -> None:
            from PySide6.QtWidgets import QFileDialog
            chosen = QFileDialog.getExistingDirectory(self, "The game's folder", str(self.s.game_path()))
            if not chosen:
                return
            if game_exe(Path(chosen)) is None:
                QMessageBox.warning(self, APP, "There is no game executable in that folder"
                                    + (f" ({os.environ['GAME_EXE']}, named by GAME_EXE)." if os.environ.get("GAME_EXE") else "."))
                return
            fault = folder_fault(Path(chosen))
            if fault:
                QMessageBox.warning(self, APP, f"That folder cannot be used: {fault}.")
                return
            self.s.game_dir = chosen
            self.s.save()
            self.game_label.setText(chosen)
            self.refresh()

        def open_path(self, path: Path) -> None:
            if not path.exists():
                QMessageBox.information(self, APP, f"{path} does not exist yet.")
                return
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)

    w = Window()
    if game_mode():
        w.showFullScreen()
    else:
        w.show()
    return app.exec()


def selftest() -> int:
    """Checks the launcher without a window and without the game: python3 launcher/valhalla.py --selftest."""
    global can_fsr4, ml_fg_proton, GAME_SETTINGS, MENU_FILE, CONTROLS_INI
    # (The AppImage has the DLLs and the program inside: no setup scripts.)
    for script in ("run.sh", "proton-run.sh", "hw-log.py") + (() if APPIMAGE else ("setup-build.sh", "setup-dlls.sh")):
        assert (BASE / script).exists(), f"{script} in linux/"
    runners.selftest()
    steamshortcut.selftest()
    assert STEAM_ART.is_dir() and (STEAM_ART / "README.md").is_file()
    import gamepad
    gamepad.selftest()
    assert 'Cross' not in pad_hints(True) and pad_hints(True).count('✕') == 1 and 'LB / RB' in pad_hints(False)
    # The settings keep the runner, the folders added by hand and the player's switches.
    r = Settings(runner="/x/Larp", runner_folders=["/x/Larp"], runner_env={"/x/Larp": "LARP_DS_TRIGGERS=1"})
    back = Settings(**json.loads(json.dumps(asdict(r))))
    assert (back.runner, back.runner_folders, back.runner_env) == (r.runner, r.runner_folders, r.runner_env)
    assert current_runner(Settings()).builtin and runner_home(builtin_runner()) == STORE
    import tempfile
    # Resizable BAR: checked without NVIDIA or Intel cards; with them, only a dedicated AMD card.
    with tempfile.TemporaryDirectory() as t:
        def card(name: str, vendor: str, own_gb: float = 0, seen_mb: int = 256) -> None:
            d = Path(t) / name / "device"
            d.mkdir(parents=True)
            (d / "vendor").write_text(vendor + "\n")
            if vendor == "0x1002":
                (d / "mem_info_vram_total").write_text(str(int(own_gb * 1024**3)))
                (d / "mem_info_vis_vram_total").write_text(str(seen_mb << 20))
        card("card0", "0x1002", 16)  # an RX card alone, BAR off: checked, and off
        assert bar_check(t) == resizable_bar(t) and not bar_check(t)[1]
        card("card1", "0x8086")  # beside Intel graphics: still checked (it is a card of its own)
        assert not bar_check(t)[1]
    with tempfile.TemporaryDirectory() as t:
        card("card0", "0x1002", 0.5)  # a Radeon 890M beside an RTX 4070: not checked
        card("card1", "0x10de")
        text, ok = bar_check(t)
        assert ok and "not checked" in text and "NVIDIA" in text, text
    with tempfile.TemporaryDirectory() as t:
        card("card0", "0x8086")  # Intel alone
        assert bar_check(t)[1] and "Intel" in bar_check(t)[0]
    with tempfile.TemporaryDirectory() as t:
        for name, vendor in (("card0", "0x1002"), ("card1", "0x10de")):
            (Path(t) / name / "device").mkdir(parents=True)
            (Path(t) / name / "device" / "vendor").write_text(vendor + "\n")
        assert nvidia_card(t) and not nvidia_card(t + "/none")
    # The card: a laptop's NVIDIA beside the Radeon built into its processor is the NVIDIA; a big AMD
    # card stays the one beside a small NVIDIA; nvidia-smi's lines read.
    smi = nvidia_gpus("NVIDIA GeForce RTX 4070 Laptop GPU, 8188\n")
    assert smi == [("NVIDIA GeForce RTX 4070 Laptop GPU", 8188 / 1024)], smi
    assert main_card(0.5, smi) == ("nvidia", 8188 / 1024) and main_card(0.0, smi)[0] == "nvidia"
    assert main_card(16.0, smi) == ("amd", 16.0) and main_card(12.0, []) == ("amd", 12.0)
    assert main_card(0.5, [("NVIDIA (lspci)", 0.0)])[0] == "nvidia"
    rel = runners.Runner("/x/Larp", "LarpCity", "release", Path("/x/Larp"))
    assert runner_command(Settings(series_s=True), rel)[-2:] == ["--console", "series-s"]
    assert "--console" not in runner_command(Settings(), rel)
    menu = dict(next(v for p, v, _ in game_values(Settings(series_s=True)) if p == MENU_FILE))
    assert menu["console"] == "series-s" and dict(next(v for p, v, _ in game_values(Settings()) if p == MENU_FILE))["console"] == "series-x"
    assert all("series_s" not in v for v in PRESETS.values()) and apply_preset(Settings(series_s=True), "Smooth").series_s
    gone = current_runner(Settings(runner="/nowhere/Larp"))
    assert not gone.builtin and gone.problem() == "its folder is gone"
    s = apply_preset(Settings(), "Smooth")
    env = launch_env(s)
    # The shared settings are the game's files', not pinned by the environment (but no FSR here).
    for pinned in ("LARP_RESOLUTION", "LARP_FRAME_RATE", "LARP_DISPLAY_MODE", "LARP_CONTROLS", "LARP_PROMPTS",
                   "LARP_MOUSE_SENS", "LARP_MOUSE_INVERT_Y", "LARP_UPSCALER_SCALE", "LARP_FRAME_GENERATOR"):
        assert pinned not in env, pinned
    assert env["LARP_PERF_OVERLAY"] == ("1" if s.stats_overlay else "0")
    if fsr_there():
        assert "LARP_UPSCALER" not in env and "LARP_FRAME_GENERATION" not in env
    else:
        assert env["LARP_UPSCALER"] == "off" and env["LARP_FRAME_GENERATION"] == "off"
    shared = lambda s: {k: v for _, values, _ in game_values(s) for k, v in values.items()}
    assert shared(s)["resolution"] == s.resolution and shared(s)["frame_rate"] in dict(FRAME_CAPS).values()
    assert env["LARP_EXE"].endswith("larp.exe") and env["LARP_HOME"] == str(STORE)
    s.upscaler, s.frame_generation = "fsr", True
    for name, generator, count in FG_KINDS:
        s.fg_kind = name
        assert (shared(s)["frame_generator"], shared(s)["frame_generation"]) == (generator, count)
    assert apply_preset(Settings(), "Smooth").frame_generation and Settings().preset == "Smooth"
    for name, prompts in BUTTON_ICONS:
        s.button_icons = name
        assert shared(s)["prompts"] == prompts
    s.keyboard_mouse, s.button_icons = True, Settings().button_icons
    assert shared(s)["prompts"] == "xbox" and shared(s)["controls"] == "mnk"
    # Every preset names only settings there are, with choices there are.
    known = {f.name for f in fields(Settings)}
    for name, values in PRESETS.items():
        assert set(values) <= known, (name, set(values) - known)
        assert values["frame_cap"] in dict(FRAME_CAPS) and values["fsr_quality"] in dict(FSR_QUALITY), name
        assert values["fg_kind"] in [k[0] for k in FG_KINDS] and values["resolution"] in RESOLUTIONS, name
    assert apply_preset(Settings(), "Uncapped").frame_cap == "No limit"
    s.fsr4 = False
    if fsr_there():
        assert launch_env(s)["LARP_FSR_VERSION"] == "3"
    s.fsr4 = True
    assert "LARP_FSR_VERSION" not in launch_env(s)
    s.fg_kind = FG_KINDS[0][0]
    assert (shared(s)["upscaler"], shared(s)["frame_generation"], shared(s)["frame_generator"]) == ("fsr", "2x", "fsr")
    assert all(name in FSR_MODES for name, _ in FSR_QUALITY), "every FSR quality has the game's name"
    for cap, rate in FRAME_CAPS:
        s.frame_cap = cap
        assert shared(s)["frame_rate"] == rate
    # Only resolutions the monitor can show: ultrawide on an ultrawide monitor, 16:9 there with bars.
    assert resolution_fits("3440x1440", (3440, 1440)) and resolution_fits("2560x1440", (3440, 1440))
    assert not resolution_fits("5120x1440", (3440, 1440)) and not resolution_fits("3440x1440", (2560, 1440))
    assert not resolution_fits("3840x2160", (2560, 1440)) and not resolution_fits("3440x1440", None)
    assert "3440x1440" not in available_resolutions([(2560, 1440)]) and "3440x1440" in available_resolutions([(3440, 1440)])
    assert fitted_resolution("3840x2160", [(2560, 1440)]) == "2560x1440" and fitted_resolution("3440x1440", [(1920, 1080)]) == "1920x1080"
    assert fitted_resolution("3440x1440", [(3440, 1440)]) == "3440x1440"
    # A 1440p monitor beside two 1080p ones, a 1080p one primary (issue #62): 1440p is offered and kept.
    three = [(1920, 1080), (2560, 1440), (1920, 1080)]
    assert "2560x1440" in available_resolutions(three) and "3840x2160" not in available_resolutions(three)
    assert fitted_resolution("2560x1440", three) == "2560x1440"
    assert "1280x720" in available_resolutions([]) and "3440x1440" not in available_resolutions([])
    assert xrandr_sizes("DP-1 connected primary 1920x1080+0+0 (normal) 527mm\nDP-2 connected 2560x1440+1920+0\n"
                        "HDMI-1 disconnected (normal)\nHDMI-2 connected (normal)\n") == [(1920, 1080), (2560, 1440)]
    # Written into the game's files, changed by the game's menu as it writes, read back.
    import tempfile
    real = (GAME_SETTINGS, MENU_FILE, CONTROLS_INI)
    with tempfile.TemporaryDirectory() as d:
        GAME_SETTINGS, MENU_FILE, CONTROLS_INI = Path(d) / "settings.ini", Path(d) / "menu_style.ini", Path(d) / "controls.ini"
        GAME_SETTINGS.write_text("; the game's file\n[picture]\nresolution = default\nframe_rate = default ; cap\n[untested]\ntexture_quality = low\n")
        CONTROLS_INI.write_text("move_up = W\nsensitivity = 1\n")
        a = apply_preset(Settings(), "Smooth")
        a.mouse_sens = 1.5
        to_game(a)
        text = GAME_SETTINGS.read_text()
        assert "resolution = 2560x1440" in text and "frame_rate = 60" in text and "texture_quality = low" in text, text
        assert text.index("upscaler_mode = quality") < text.index("[untested]"), "new keys in [picture]"
        assert "move_up = W" in CONTROLS_INI.read_text() and ini_values(CONTROLS_INI)["sensitivity"] == "1.5"
        # Native ultrawide: offered, written, and read back from the game's menu.
        assert set(ULTRAWIDE) <= set(RESOLUTIONS)
        u = apply_preset(Settings(), "Smooth")
        u.resolution = "3440x1440"
        to_game(u)
        assert ini_values(GAME_SETTINGS)["resolution"] == "3440x1440"
        back = apply_preset(Settings(), "Smooth")
        from_game(back)
        assert (back.resolution, back.preset) == ("3440x1440", "Custom"), back
        to_game(a)
        b = apply_preset(Settings(), "Smooth")
        b.mouse_sens = 1.5
        assert not from_game(b) and b.preset == "Smooth", "as written: nothing changed"
        # The game's menu: a 30 fps cap, windowed (the menu takes the line out), FSR Balanced.
        set_ini_values(GAME_SETTINGS, {"frame_rate": "30", "upscaler_mode": "balanced"})
        MENU_FILE.write_text("".join(f"{k} = {v}\n" for k, v in ini_values(MENU_FILE).items() if k != "display_mode"))
        c = apply_preset(Settings(), "Smooth")
        assert from_game(c)
        assert (c.frame_cap, c.fullscreen, c.fsr_quality, c.mouse_sens, c.preset) == ("30 fps", False, "Balanced", 1.5, "Custom"), c
        # A value the launcher does not offer (the game's ultra quality) leaves the launcher's.
        set_ini_values(GAME_SETTINGS, {"upscaler_mode": "ultra quality"})
        assert not from_game(c) and c.fsr_quality == "Balanced"
        # Series S: written for larp to read at start, and read back when the game's menu changed it,
        # without making the preset Custom (it is no preset's).
        to_game(apply_preset(Settings(series_s=True), "Smooth"))
        assert ini_values(MENU_FILE)["console"] == "series-s"
        set_ini_values(MENU_FILE, {"console": "series-x"})
        d2 = apply_preset(Settings(series_s=True), "Smooth")
        assert from_game(d2) and not d2.series_s and d2.preset == "Smooth"
    # The keys file: made from the example on a first start, not from the mouse values alone; an
    # earlier launcher's file of the mouse values alone made whole, its values kept; a player's own kept.
    with tempfile.TemporaryDirectory() as d:
        example = Path(d) / "example.ini"
        example.write_text("; every key\nmove_up = W\nsensitivity = 1.0\ninvert_y = 0\n")
        CONTROLS_INI = Path(d) / "controls.ini"
        assert keys_file_from_example(example) and "; every key" in CONTROLS_INI.read_text()
        CONTROLS_INI.write_text("sensitivity = 1.5\ninvert_y = 1\n")
        assert keys_file_from_example(example)
        kept = ini_values(CONTROLS_INI)
        assert kept["move_up"] == "W" and kept["sensitivity"] == "1.5" and kept["invert_y"] == "1", kept
        assert "; every key" in CONTROLS_INI.read_text()
        CONTROLS_INI.write_text("move_up = I\n")
        assert keys_file_from_example(example) and CONTROLS_INI.read_text() == "move_up = I\n"
    GAME_SETTINGS, MENU_FILE, CONTROLS_INI = real
    tail = "2026-12-06T00:33:16Z  INFO larp_gpu::host: 55.6 fps, 18.0 ms/frame (4.7 ms preparing: copies 0.0 ms), 6745 draws/frame"
    assert last_fps_of(tail) == "55.6 fps real · 18.0 ms a frame · 6745 draws", last_fps_of(tail)
    assert why_it_ended("a\nlarp-linux: no dll\nexit 1") == "no dll"
    # The AppImage's update note: only for another release than its own.
    assert release_note("2026-12-09", "2026-12-08.3").startswith("AustralisVI 2026-12-09 is out")
    assert release_note("2026-12-08.3", "2026-12-08.3") == "" and release_note("", "x") == "" and release_note("x", "") == ""
    assert release_note("2026-12-08.2", "2026-12-08.3") == "", "an older release marked latest says nothing"
    assert release_note("2026-12-08.10", "2026-12-08.9").startswith("AustralisVI 2026-12-08.10")
    assert release_note("2026-12-09", "2026-12-08.3") and release_order("2026-12-08") == (2026, 12, 8, 0)
    # FSR 4 asked of Proton with FSR4_UPGRADE on every card (the runtime takes 3.1 itself where the
    # card's driver does not run 4); FSR 3.1 forced only by choice.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        def card(name: str, vendor: str, device: str, revision: str = "0xc0") -> None:
            dev = Path(d) / name / "device"
            dev.mkdir(parents=True)
            (dev / "vendor").write_text(vendor + "\n")
            (dev / "device").write_text(device + "\n")
            (dev / "revision").write_text(revision + "\n")
        assert can_fsr4(d)  # no card to read: the setting stands
        card("card0", "0x1002", "0x744c")  # RX 7900
        assert not can_fsr4(d) and amd_card_ids(d) == (0x744C, 0xC0)
        card("card1", "0x1002", "0x7550")  # RX 9070 XT
        assert can_fsr4(d)
        # Beside a processor's built-in graphics (less video memory): the card's name, not its.
        (Path(d) / "card0" / "device" / "mem_info_vram_total").write_text(str(512 << 20))
        (Path(d) / "card1" / "device" / "mem_info_vram_total").write_text(str(16 << 30))
        assert amd_card_ids(d) == (0x7550, 0xC0)
        # A card with its own memory beside built-in graphics: no shared figure (this PC's case).
        for card_name, own, shared in (("card0", 512 << 20, 15 << 30), ("card1", 16 << 30, 15 << 30)):
            (Path(d) / card_name / "device" / "mem_info_vram_total").write_text(str(own))
            (Path(d) / card_name / "device" / "mem_info_gtt_total").write_text(str(shared))
        assert shared_card_memory_gb(d) == 0
    with tempfile.TemporaryDirectory() as d:
        # Built-in graphics alone (a Ryzen AI MAX): 4 GB of its own, 60 GB shared.
        dev = Path(d) / "card0" / "device"
        dev.mkdir(parents=True)
        (dev / "mem_info_vram_total").write_text(str(4 << 30))
        (dev / "mem_info_gtt_total").write_text(str(60 << 30))
        assert shared_card_memory_gb(d) == 60
    real_can, can_fsr4 = can_fsr4, lambda: True
    fsr = launch_env(Settings(upscaler="fsr", fsr4=True))
    if fsr_there():
        assert fsr["FSR4_UPGRADE"] == "1" and "LARP_FSR_VERSION" not in fsr, fsr
        assert "FSR4_UPGRADE" not in launch_env(Settings(upscaler="fsr", fsr4=False))
    can_fsr4 = lambda: False
    # A card before the RX 9000: FSR 4 is asked for all the same, and the runtime answers with
    # 3.1 where the card's driver does not run it (an RX 6700 XT ran FSR 4.1.1, issue 12).
    older = launch_env(Settings(upscaler="fsr", fsr4=True))
    if fsr_there():
        assert older["FSR4_UPGRADE"] == "1" and "LARP_FSR_VERSION" not in older, older
    assert "FSR4_UPGRADE" not in launch_env(Settings(upscaler="game", fsr4=False))
    # FSR 4's frame generation: a GE-Proton 11-16 or newer whose amdxc64.dll hands it out, the newest.
    assert ge_version("GE-Proton11-17-x86_64") == (11, 17) and ge_version("1796543759 GE-Proton11-17") == (11, 17)
    assert ge_version("experimental-11.0-20261112") is None
    with tempfile.TemporaryDirectory() as d:
        def tool(name: str, shim: bool) -> None:
            lib = Path(d) / name / "files" / "lib" / "wine" / "x86_64-windows"
            lib.mkdir(parents=True)
            (Path(d) / name / "files" / "bin").mkdir()
            (Path(d) / name / "files" / "bin" / "wine").write_text("")
            (lib / "amdxc64.dll").write_bytes(b"MZ..UpdateFfxApiProviderEx.." if shim else b"MZ..")
        assert ml_fg_proton([Path(d)]) is None
        tool("GE-Proton11-11-x86_64", True)  # too old: it ended the game 2 to 4 s in
        tool("GE-Proton10-34", True)
        assert ml_fg_proton([Path(d)]) is None
        tool("GE-Proton11-17-x86_64", True)
        tool("GE-Proton11-20-x86_64", False)  # no shim that hands it out
        assert ml_fg_proton([Path(d), Path(d) / "missing"]).name == "GE-Proton11-17-x86_64"
        assert hands_out_ml_fg(Path(d) / "GE-Proton11-17-x86_64") and not hands_out_ml_fg(Path(d) / "GE-Proton11-20-x86_64")
    on = Settings(upscaler="fsr", fsr4=True, frame_generation=True, fg_kind="FSR 2x")
    assert ml_frame_generation(on, True) and not ml_frame_generation(on, False)
    for off in (Settings(upscaler="fsr", fsr4=False, frame_generation=True), Settings(upscaler="game", fsr4=True),
                Settings(upscaler="fsr", fsr4=True, frame_generation=False),
                Settings(upscaler="fsr", fsr4=True, frame_generation=True, fg_kind="MVFG 3x")):
        assert not ml_frame_generation(off, True), off
    real_ge, named = ml_fg_proton, os.environ.pop("PROTON", None)
    try:
        ml_fg_proton = lambda roots=None: Path("/tools/GE-Proton11-17-x86_64")
        can_fsr4 = lambda: True
        env = launch_env(on)
        if fsr_there():
            assert env["PROTON"] == "/tools/GE-Proton11-17-x86_64" and env["PREFIX"].endswith("prefix-ge"), env
            assert env["LARP_WINE_WIN11"] == "1" and env["LARP_FSR_FG_VERSION"] == "4.0", env
        assert "PROTON" not in launch_env(Settings(upscaler="fsr", fsr4=False, frame_generation=True))
        can_fsr4 = lambda: False  # a card before the RX 9000: FSR 3.1's frame generation, Proton as before
        assert "PROTON" not in launch_env(on) and "LARP_FSR_FG_VERSION" not in launch_env(on)
        ml_fg_proton, can_fsr4 = (lambda roots=None: None), (lambda: True)  # no such GE-Proton installed
        assert "PROTON" not in launch_env(on)
        os.environ["PROTON"] = "/my/own/proton"  # a Proton named by hand is kept
        ml_fg_proton = lambda roots=None: Path("/tools/GE-Proton11-17-x86_64")
        assert "PROTON" not in launch_env(on)
    finally:
        ml_fg_proton = real_ge
        os.environ.pop("PROTON", None)
        if named is not None:
            os.environ["PROTON"] = named
    can_fsr4 = real_can
    # The card's sold name from libdrm's list, by device and revision.
    ids = "# comment\n7550,\tC0,\tAMD Radeon RX 9070 XT\n7550,\tC3,\tAMD Radeon RX 9070\n"
    assert marketing_name(ids, 0x7550, 0xC0) == "AMD Radeon RX 9070 XT"
    assert marketing_name(ids, 0x7550, 0xC3) == "AMD Radeon RX 9070"
    assert marketing_name(ids, 0x7550, 0xC1) is None and marketing_name("", 1, 2) is None
    # The update line: only when the branch is behind.
    assert update_note("0\n") == "" and update_note("") == "" and update_note("x") == ""
    assert update_note("1\n").startswith("A new version is out (1 change)")
    assert "(12 changes)" in update_note("12")
    # The stats box's look, when it is on: SlaktarnVI's by default, the panel in two sizes, nothing when off.
    plain = launch_env(Settings(stats_overlay=True))
    assert plain["LARP_PANEL_STYLE"] == "slaktarn" and plain["LARP_PERF_OVERLAY"] == "1", plain
    compact = launch_env(Settings(stats_overlay=True, stats_style="Compact"))
    assert compact["LARP_PANEL_STYLE"] == "slaktarn" and compact["LARP_PERF_OVERLAY"] == "small"
    detailed = launch_env(Settings(stats_overlay=True, stats_style="Detailed"))
    assert detailed["LARP_PANEL_STYLE"] == "slaktarn" and detailed["LARP_PERF_OVERLAY"] == "1" and detailed["LARP_PANEL_DETAIL"] == "1"
    assert plain["LARP_PANEL_DETAIL"] == "0" and compact["LARP_PANEL_DETAIL"] == "0"
    assert all(style[1] == "slaktarn" for style in STATS_STYLES), "every size in SlaktarnVI's look"
    assert launch_env(Settings(stats_overlay=False))["LARP_PERF_OVERLAY"] == "0"
    # The stats box is off for a new player, and no preset turns it on or off.
    assert Settings().stats_overlay is False and launch_env(Settings())["LARP_PERF_OVERLAY"] == "0"
    assert all("stats_overlay" not in p for p in PRESETS.values())
    assert apply_preset(Settings(stats_overlay=True), "Smooth").stats_overlay is True
    assert launch_env(Settings(stats_style="gone"))["LARP_PANEL_STYLE"] == "slaktarn"
    for name in PRESETS:  # a preset leaves the look alone
        assert apply_preset(Settings(stats_style="Compact"), name).stats_style == "Compact"
    # No other project's name in what the launcher says.
    assert not any("larp" in what.lower() for what, _ in KEY_LIST)
    print("selftest ok")
    return 0



if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--dry-run" in sys.argv:
        settings = Settings.load()
        for k, v in sorted(launch_env(settings).items()):
            print(f"{k}={v}")
        print(f"bash {BASE / 'run.sh'}")
        sys.exit(0)
    sys.exit(run_window())
