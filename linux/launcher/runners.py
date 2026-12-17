"""Runners: which larp build PLAY starts.

AustralisVI's own build (this repository's larp.exe, through linux/run.sh), or another larp folder
that has its own Linux start script, linux/run.sh, in the layout larpcity/larp's Linux scripts use:

- a LarpCity release (bin/larp.exe beside linux/run.sh), or
- a source checkout that was built (target/x86_64-pc-windows-msvc/release/larp.exe), such as
  larp-amd-linux, or
- VODKA (skuza-oss/vodka), a larp fork whose Linux scripts are its own: vodka.exe in place of
  larp.exe, its folders as LARP_LINUX_DATA, LARP_LINUX_CACHE and WINEPREFIX in place of LARP_HOME,
  and a setup that installs Microsoft's shader compiler (no winetricks). Its saves and settings.ini
  are where larp keeps them, so the rest is the same.

Such a runner is started with its own run.sh (umu-run and the Proton it picks), in a folder of its
own (LARP_HOME: its Proton prefix, caches and log), because builds that translate shaders
differently must not share caches. Its saves are not its own: data/<title>/storage in that folder
is a link to the saves AustralisVI's own build uses, so every runner plays the same game.

Pure logic, no Qt: tested by `selftest()`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

BUILTIN = "builtin"
WINDOWS_EXE = Path("target") / "x86_64-pc-windows-msvc" / "release" / "larp.exe"
VODKA_EXE = Path("target") / "x86_64-pc-windows-msvc" / "release" / "vodka.exe"


@dataclass(frozen=True)
class Runner:
    key: str  # BUILTIN, or the runner's folder (absolute)
    name: str
    kind: str  # "builtin", "release" (bin/larp.exe; vodka.exe) or "checkout" (a built source tree)
    folder: Path | None = None
    flavor: str = "larp"  # "larp" (larpcity/larp's Linux scripts) or "vodka" (VODKA's)

    @property
    def vodka(self) -> bool:
        return self.flavor == "vodka"

    @property
    def builtin(self) -> bool:
        return self.kind == "builtin"

    def exe(self) -> Path | None:
        if self.folder is None:
            return None
        if self.vodka:
            return self.folder / ("vodka.exe" if self.kind == "release" else VODKA_EXE)
        return self.folder / ("bin/larp.exe" if self.kind == "release" else WINDOWS_EXE)

    def script(self) -> Path | None:
        return None if self.folder is None else self.folder / "linux" / "run.sh"

    def setup_script(self) -> Path | None:
        return None if self.folder is None else self.folder / "linux" / "setup.sh"

    def problem(self) -> str:
        """Why it cannot start ("" when it can)."""
        if self.builtin:
            return ""
        if self.folder is None or not self.folder.is_dir():
            return "its folder is gone"
        if not self.script().is_file():
            return "no linux/run.sh in it"
        if not self.exe().is_file():
            exe = "vodka.exe" if self.vodka else "larp.exe"
            return (f"not built yet (no {exe}): build it with its linux/build.sh" if self.kind == "checkout"
                    else f"no {'vodka.exe' if self.vodka else 'bin/larp.exe'} in it")
        return ""

    def compiler(self) -> Path | None:
        """VODKA: Microsoft's shader compiler, beside vodka.exe once its setup installed it."""
        return self.exe().parent / "d3dcompiler_47.dll" if self.vodka and self.folder else None


def detect(folder: Path) -> Runner | None:
    """The runner in `folder`, or None when it is not a larp folder with a Linux start script."""
    try:
        folder = folder.expanduser().resolve()
    except OSError:
        return None
    if not (folder / "linux" / "run.sh").is_file() or not (folder / "linux" / "common.sh").is_file():
        # (common.sh: larpcity/larp's script layout; AustralisVI's and SlaktarnVI's own run.sh have none.)
        return None
    try:
        vodka = (folder / "vodka.exe").is_file() or "VODKA" in (folder / "linux" / "common.sh").read_text(errors="replace")
    except OSError:
        vodka = False
    if vodka:
        kind = "release" if (folder / "vodka.exe").is_file() else "checkout"
    else:
        kind = "release" if (folder / "bin" / "larp.exe").is_file() else "checkout"
    if kind == "checkout" and not (folder / "Cargo.toml").is_file():
        return None
    return Runner(key=str(folder), name=runner_name(folder), kind=kind, folder=folder,
                  flavor="vodka" if vodka else "larp")


def runner_name(folder: Path) -> str:
    """A name to show: the release's own ("LarpCity v1.2.4-linux"; VODKA's from its CHANGELOG,
    "VODKA v0.7.6"), the checkout's GitHub repository ("larp-amd-linux (StarMrGamer)"), else the
    folder's name."""
    try:
        if (folder / "vodka.exe").is_file() or "VODKA" in (folder / "linux" / "common.sh").read_text(errors="replace"):
            text = (folder / "CHANGELOG.md").read_text(errors="replace")
            m = re.search(r"^##\s*v?(\d+\.\d+\.\d+)", text, re.M)
            return f"VODKA v{m.group(1)}" if m else "VODKA"
    except OSError:
        pass
    try:
        first = (folder / "README-LINUX.txt").read_text(errors="replace").splitlines()[0]
        if m := re.match(r"\s*(\S+ v[\w.\-]+)", first):
            return m.group(1)
    except (OSError, IndexError):
        pass
    try:
        config = (folder / ".git" / "config").read_text(errors="replace")
        if m := re.search(r'url\s*=\s*\S*github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?\s*$', config, re.M):
            return f"{m.group(2)} ({m.group(1)})"
    except OSError:
        pass
    return folder.name


def candidates(home: Path | None = None) -> list[Path]:
    """Where larp folders usually are: the home folder, ~/Games, ~/Downloads, ~/Applications,
    ~/Projects and VILauncher's projects, a few levels down."""
    home = home or Path.home()
    roots = [(home, 1), (home / "Games", 2), (home / "Downloads", 2), (home / "Applications", 2),
             (home / "Projects", 2), (home / ".local" / "share" / "VILauncher" / "target", 4)]
    found: list[Path] = []
    for root, depth in roots:
        found += _walk(root, depth)
    return found


def _walk(root: Path, depth: int) -> list[Path]:
    out = []
    try:
        entries = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        return out
    for p in entries:
        if (p / "linux" / "run.sh").is_file():
            out.append(p)
        elif depth > 1:
            out += _walk(p, depth - 1)
    return out


def find(own_root: Path | None = None, home: Path | None = None) -> list[Runner]:
    """The larp folders found on this PC, without AustralisVI's own."""
    own = own_root.resolve() if own_root else None
    runners, seen = [], set()
    for folder in candidates(home):
        r = detect(folder)
        if r and r.key not in seen and (own is None or r.folder != own):
            seen.add(r.key)
            runners.append(r)
    return runners


def home_of(runner: Runner, base: Path) -> Path:
    """The runner's own folder (its LARP_HOME): its name and a short hash of where it is, so two
    copies of one release do not share."""
    slug = re.sub(r"[^a-z0-9]+", "-", runner.name.lower()).strip("-") or "runner"
    return base / f"{slug}-{hashlib.sha1(runner.key.encode()).hexdigest()[:8]}"


def has_files(folder: Path) -> bool:
    return folder.is_dir() and any(p.is_file() for p in folder.rglob("*"))


def link_saves(own: Path, shared: Path) -> str:
    """Makes `own` (a runner's data/<title>/saves or /storage) a link to `shared` (the same folder of
    AustralisVI's own build), so every runner plays the same saves. What the runner had there by itself
    is never deleted: moved into `shared` when that has no files yet (the runner's progress becomes the
    shared one), else kept beside it, renamed. Empty folders the runner made go. What was done, for the
    log ("" when the link was there already)."""
    if own.is_symlink():
        if own.resolve() == shared.resolve():
            return ""
        own.unlink()
        shared.mkdir(parents=True, exist_ok=True)
        own.symlink_to(shared, target_is_directory=True)
        return f"saves: {own} now links to {shared} (it linked elsewhere)"
    note = ""
    if own.is_dir():
        if not has_files(own):
            shutil.rmtree(own)
        elif not has_files(shared):
            if shared.is_dir():
                shutil.rmtree(shared)  # (empty folders only)
            shared.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(own), str(shared))
            note = " (its own saves moved there: there were none yet)"
        else:
            kept = own.with_name(f"{own.name}.before-australisvi-{time.strftime('%Y%m%d-%H%M%S')}")
            own.rename(kept)
            note = f" (its own saves kept in {kept.name}: the shared ones were there already)"
    shared.mkdir(parents=True, exist_ok=True)
    own.parent.mkdir(parents=True, exist_ok=True)
    own.symlink_to(shared, target_is_directory=True)
    return f"saves: {own} links to {shared}" + note


# The folders of data/<title>/ that hold what a player keeps: `saves` (the game's save containers) and
# `storage` (its options file and cloud folders). Shared by every runner, synced by cloud saves.
SAVE_FOLDERS = ("saves", "storage")


# The launcher's settings as larp's own switches, for a runner's run.sh (which hands every LARP_*
# variable to larp.exe). Not the resolution: larpcity/larp's docs warn that LARP_RESOLUTION crashes
# Series X builds (int3 at start); larp scales its window by itself.
def settings_env(*, fullscreen: bool, frame_rate: str, upscaler: str, frame_generation: bool,
                 keyboard_mouse: bool, prompts: str, mouse_sens: float, mouse_invert_y: bool,
                 stats: bool) -> dict[str, str]:
    return {
        "LARP_DISPLAY_MODE": "borderless" if fullscreen else "windowed",
        "LARP_FRAME_RATE": frame_rate,
        "LARP_UPSCALER": "fsr" if upscaler == "fsr" else "off",
        "LARP_FRAME_GENERATION": "2x" if upscaler == "fsr" and frame_generation else "off",
        "LARP_FRAME_GENERATOR": "fsr",
        "LARP_CONTROLS": "auto" if keyboard_mouse else "pad",
        "LARP_PROMPTS": prompts,
        "LARP_MOUSE_SENS": f"{mouse_sens:g}",
        "LARP_MOUSE_INVERT_Y": "1" if mouse_invert_y else "0",
        "LARP_PERF_OVERLAY": "1" if stats else "0",
    }


def extra_env(text: str) -> dict[str, str]:
    """The player's own switches for a runner, as typed: `LARP_DS_TRIGGERS=1 LARP_DS_LIGHTBAR=off`
    (spaces, commas or lines between them). Only names of letters, digits and _."""
    out = {}
    for part in re.split(r"[\s,;]+", text.strip()):
        if "=" in part:
            k, v = part.split("=", 1)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
                out[k] = v
    return out


# Left out of a runner's environment: what this launcher's own Python, an AppImage around it or a
# launcher that started it may have set, which would break the Python of umu-run and Proton.
FOREIGN_ENV = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONSAFEPATH", "QT_PLUGIN_PATH",
               "QML2_IMPORT_PATH", "LD_LIBRARY_PATH")


def clean_env(env: dict[str, str]) -> dict[str, str]:
    """`env` for a runner: FOREIGN_ENV out, ~/.local/bin (umu-run, winetricks) first on PATH."""
    out = {k: v for k, v in env.items() if k not in FOREIGN_ENV}
    local_bin = str(Path.home() / ".local" / "bin")
    path = [p for p in out.get("PATH", "/usr/local/bin:/usr/bin:/bin").split(":") if p and p != local_bin]
    out["PATH"] = ":".join([local_bin] + path)
    return out


def setup_command(runner: Runner, game: Path | None = None) -> list[str]:
    """Its one-time setup (Proton prefix, Microsoft's d3dcompiler_47), with winetricks given the Wine
    of the Proton its scripts picked (SteamOS has no Wine of its own for winetricks to find).

    VODKA: its setup.sh downloads the compiler from Microsoft and checks it (curl, cabextract), then
    its run.sh prepares the shaders (balanced: compute and the graphics pipelines used before), which
    makes the Proton prefix too, so the first game starts sooner."""
    if runner.vodka:
        steps = "bash linux/setup.sh --install-compiler && bash linux/setup.sh --check"
        if game is not None:
            steps += f" && bash linux/run.sh --prepare balanced {_quote(str(game))}"
        return ["bash", "-c", f"cd {_quote(str(runner.folder))} && {steps}"]
    script = (
        'p="$(./linux/setup.sh --check | sed -n "s/^ *proton: *//p")"\n'
        'if [ -x "$p/files/bin/wine" ]; then export WINE="$p/files/bin/wine" WINESERVER="$p/files/bin/wineserver"; fi\n'
        'exec ./linux/setup.sh\n'
    )
    return ["bash", "-c", f"cd {_quote(str(runner.folder))} && {script}"]


def vodka_env(home: Path) -> dict[str, str]:
    """A VODKA runner's folders, all in its own folder (home_of), as its scripts take them: they know
    no LARP_HOME. The log where the launcher reads the game's log (play.log)."""
    return {"LARP_LINUX_DATA": str(home / "data"), "LARP_LINUX_CACHE": str(home / "cache"),
            "WINEPREFIX": str(home / "pfx"), "LARP_LOG_FILE": str(home / "play.log"), "VODKA_RUNNER": "proton"}


def run_args(runner: Runner, game: Path, series_s: bool) -> list[str]:
    """Its run.sh's arguments: the game, then Series S for larp.exe/vodka.exe (VODKA's run.sh wants
    them after `--`; larpcity/larp's hands on what follows the game)."""
    console = ["--console", "series-s"] if series_s else []
    if runner.vodka and console:
        console = ["--"] + console
    return [str(runner.script()), str(game)] + console


def _quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def selftest() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        home = Path(t)
        # A LarpCity release in ~/Games, a built checkout in ~, an unbuilt one, and things that are not runners.
        rel = home / "Games" / "LarpCity" / "Larp"
        (rel / "linux").mkdir(parents=True)
        (rel / "bin").mkdir()
        for f in ("linux/run.sh", "linux/common.sh", "bin/larp.exe"):
            (rel / f).write_text("x")
        (rel / "README-LINUX.txt").write_text("LarpCity v1.2.4-linux - Linux / Proton [Test] - READ THIS FIRST\n")
        co = home / "larp"
        (co / "linux").mkdir(parents=True)
        (co / ".git").mkdir()
        (co / WINDOWS_EXE).parent.mkdir(parents=True)
        for f in ("linux/run.sh", "linux/common.sh", "Cargo.toml", str(WINDOWS_EXE)):
            (co / f).write_text("x")
        (co / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/StarMrGamer/larp-amd-linux\n')
        raw = home / "Projects" / "larp-raw"
        (raw / "linux").mkdir(parents=True)
        for f in ("linux/run.sh", "linux/common.sh", "Cargo.toml"):
            (raw / f).write_text("x")
        own = home / "AustralisVI"  # AustralisVI's own tree: its run.sh has no common.sh
        (own / "linux").mkdir(parents=True)
        (own / "linux" / "run.sh").write_text("x")
        found = {r.name: r for r in find(own_root=own, home=home)}
        assert set(found) == {"LarpCity v1.2.4-linux", "larp-amd-linux (StarMrGamer)", "larp-raw"}, found
        assert found["LarpCity v1.2.4-linux"].kind == "release" and not found["LarpCity v1.2.4-linux"].problem()
        assert found["larp-amd-linux (StarMrGamer)"].kind == "checkout" and not found["larp-amd-linux (StarMrGamer)"].problem()
        assert "not built" in found["larp-raw"].problem()
        assert detect(own) is None and detect(home / "nothing") is None
        assert Runner(BUILTIN, "AustralisVI", "builtin").problem() == ""
        # Each its own folder; the same name in two places is two folders.
        a = home_of(found["LarpCity v1.2.4-linux"], home / "runners")
        assert a.name.startswith("larpcity-v1-2-4-linux-") and a != home_of(Runner(str(home / "x"), "LarpCity v1.2.4-linux", "release", home / "x"), home / "runners")
        # Saves: an empty folder becomes the link; a runner's saves move into an empty shared folder,
        # and are kept beside it when the shared one has saves already; a link stays.
        shared = home / "shared" / "saves"
        st = home / "r1" / "data" / "T" / "saves"
        (st / "0009/abc").mkdir(parents=True)  # (VODKA's first start: empty folders)
        assert "links to" in link_saves(st, shared) and st.is_symlink() and st.resolve() == shared.resolve()
        assert link_saves(st, shared) == ""
        st2 = home / "r2" / "data" / "T" / "saves"
        (st2 / "0009/abc/SARC0000~x/v1").mkdir(parents=True)
        (st2 / "0009/abc/SARC0000~x/v1/0").write_text("larpcity's progress")
        note = link_saves(st2, shared)
        assert st2.is_symlink() and "moved there" in note and not any(st2.parent.glob("saves.before*"))
        assert (shared / "0009/abc/SARC0000~x/v1/0").read_text() == "larpcity's progress"
        assert (st / "0009/abc/SARC0000~x/v1/0").read_text() == "larpcity's progress"  # r1 sees it too
        st3 = home / "r3" / "data" / "T" / "saves"
        st3.mkdir(parents=True)
        (st3 / "save0").write_text("mine")
        note = link_saves(st3, shared)
        kept = [p for p in st3.parent.iterdir() if p.name.startswith("saves.before-australisvi-")]
        assert st3.is_symlink() and len(kept) == 1 and (kept[0] / "save0").read_text() == "mine" and "kept" in note
        assert (shared / "0009/abc/SARC0000~x/v1/0").exists() and not (shared / "save0").exists()
        # Switches.
        assert extra_env("LARP_DS_TRIGGERS=1, LARP_DS_LIGHTBAR=off\nbad-name=1 nothing") == {"LARP_DS_TRIGGERS": "1", "LARP_DS_LIGHTBAR": "off"}
        env = clean_env({"PATH": "/usr/bin:" + str(Path.home() / ".local/bin"), "PYTHONHOME": "/tmp/.mount_x/usr", "HOME": "/h"})
        assert "PYTHONHOME" not in env and env["PATH"].split(":")[0] == str(Path.home() / ".local/bin") and env["PATH"].count(".local/bin") == 1
        e = settings_env(fullscreen=True, frame_rate="60", upscaler="game", frame_generation=True, keyboard_mouse=False,
                         prompts="playstation", mouse_sens=1.25, mouse_invert_y=False, stats=False)
        assert e["LARP_UPSCALER"] == "off" and e["LARP_FRAME_GENERATION"] == "off" and e["LARP_CONTROLS"] == "pad"
        assert "LARP_RESOLUTION" not in e and e["LARP_MOUSE_SENS"] == "1.25"
        cmd = setup_command(found["LarpCity v1.2.4-linux"])
        assert cmd[:2] == ["bash", "-c"] and "setup.sh --check" in cmd[2] and "WINESERVER" in cmd[2]
        # VODKA: its release (vodka.exe at the top) and an unbuilt checkout (its common.sh says VODKA).
        vk = home / "Games" / "vodka"
        (vk / "linux").mkdir(parents=True)
        for f in ("linux/run.sh", "vodka.exe"):
            (vk / f).write_text("x")
        (vk / "linux" / "common.sh").write_text("die() { printf 'VODKA: %s' \"$*\"; }\n")
        (vk / "CHANGELOG.md").write_text("# Changelog\n\n## 0.7.6 - Driving texture streaming\n\n## 0.7.5 - x\n")
        v = detect(vk)
        assert v and v.vodka and v.kind == "release" and v.name == "VODKA v0.7.6" and not v.problem(), v
        assert v.exe() == vk / "vodka.exe" and v.compiler() == vk / "d3dcompiler_47.dll"
        assert detect(rel).flavor == "larp" and detect(rel).compiler() is None
        vco = home / "src" / "vodka"
        (vco / "linux").mkdir(parents=True)
        (vco / "linux" / "run.sh").write_text("x")
        (vco / "linux" / "common.sh").write_text("# VODKA\n")
        (vco / "Cargo.toml").write_text("x")
        vc = detect(vco)
        assert vc.vodka and vc.kind == "checkout" and "no vodka.exe" in vc.problem() and vc.exe() == vco / VODKA_EXE
        cmd = setup_command(v, Path("/games/VI"))
        assert "--install-compiler" in cmd[2] and "--prepare balanced '/games/VI'" in cmd[2] and "winetricks" not in cmd[2]
        assert "--prepare" not in setup_command(v)[2]
        assert run_args(v, Path("/g"), True)[1:] == ["/g", "--", "--console", "series-s"]
        assert run_args(found["LarpCity v1.2.4-linux"], Path("/g"), True)[1:] == ["/g", "--console", "series-s"]
        assert run_args(v, Path("/g"), False)[1:] == ["/g"]
        e = vodka_env(home / "r")
        assert e["WINEPREFIX"] == str(home / "r" / "pfx") and e["LARP_LOG_FILE"].endswith("play.log")


if __name__ == "__main__":
    selftest()
    print("runners selftest ok")
