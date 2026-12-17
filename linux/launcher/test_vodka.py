"""A VODKA runner end to end, in a fake home: found in ~/Downloads, chosen, set up (its compiler, then
its shaders prepared), played; its run.sh gets its folders as LARP_LINUX_DATA, LARP_LINUX_CACHE,
WINEPREFIX and LARP_LOG_FILE, Series S after `--`, a LarpCity release's DLSS folder on an NVIDIA PC, and
its saves land in the shared ones. QT_QPA_PLATFORM=offscreen python3 test_vodka.py"""
import os, runpy, tempfile, time
from pathlib import Path
home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
vk = home / "Downloads/vodka"
(vk / "linux").mkdir(parents=True)
(vk / "vodka.exe").write_text("x")
(vk / "CHANGELOG.md").write_text("# Changelog\n\n## 0.7.6 - Driving texture streaming\n")
(vk / "linux/common.sh").write_text("die() { printf 'VODKA: %s\\n' \"$*\" >&2; exit 1; }\n")
(vk / "linux/setup.sh").write_text('''#!/bin/bash
echo "setup $*" >> "$HOME/vodka-saw.txt"
if [ "$1" = --install-compiler ]; then touch "$(dirname "$0")/../d3dcompiler_47.dll"; fi
''')
(vk / "linux/run.sh").write_text('''#!/bin/bash
if [ "$1" = --prepare ]; then echo "prepare $2 $3" >> "$HOME/vodka-saw.txt"; mkdir -p "$WINEPREFIX"; exit 0; fi
{ echo "ARGS=$*"; env | grep -E '^(LARP_|WINEPREFIX|VODKA_)' | sort; } > "$HOME/vodka-run.txt"
mkdir -p "$LARP_LINUX_DATA/7952987A/storage"
echo "host: 72.0 fps, 13.9 ms/frame (x), 1234 draws/frame" > "$LARP_LOG_FILE"
echo "saved" > "$LARP_LINUX_DATA/7952987A/storage/slot2"
echo "vodka saved" > "$LARP_LINUX_DATA/7952987A/saves/vodka-slot"
sleep 1
''')
for f in ("setup.sh", "run.sh"): (vk / "linux" / f).chmod(0o755)
# A LarpCity release beside it, with NVIDIA's DLSS DLL in bin/dlss (added by hand).
rel = home / "Games/LarpCity/Larp"
(rel / "linux").mkdir(parents=True); (rel / "bin/dlss").mkdir(parents=True)
for f in ("bin/larp.exe", "linux/common.sh", "linux/run.sh", "bin/dlss/nvngx_dlss.dll"): (rel / f).write_text("x")
(home / ".local/bin").mkdir(parents=True); (home / ".local/bin/umu-run").write_text("#!/bin/sh\n"); (home / ".local/bin/umu-run").chmod(0o755)
game = home / "Games/game"; game.mkdir(parents=True)
with open(game / "main.exe", "wb") as f: f.truncate(5 << 20)

# LarpCity played before AustralisVI shared `saves`: its progress is in its own folder only.
lc_saves = home / ".local/share/australisvi/runners/larpcity-v1-2-4-linux-2e215c69/data/7952987A/saves"
(lc_saves / "0009000000000001/x/SARC0000~a/v1").mkdir(parents=True)
(lc_saves / "0009000000000001/x/SARC0000~a/v1/0").write_text("larpcity progress")
from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__
g["resizable_bar"] = lambda *a: ("on", True)
g["nvidia_card"] = lambda *a: True
g["monitor_sizes"] = lambda *a: [(3840, 2400)]  # the ProArt P16's 16:10 screen
def wait(cond, secs=10):
    loop = QEventLoop(); t = QTimer(); end = time.time() + secs
    t.timeout.connect(lambda: loop.quit() if cond() or time.time() > end else None); t.start(50); loop.exec(); t.stop()
def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "runner_box"))
    w.s.game_dir = str(game)
    w.series_s.setChecked(True)
    w.fill_runners(look=False)
    w.s.runner_folders = [str(rel.resolve())]
    w.s.save()
    w.fill_runners(look=True)
    i = w.runner_box.findData(str(vk.resolve())); assert i > 0, [w.runner_box.itemText(j) for j in range(w.runner_box.count())]
    assert w.runner_box.itemText(i).startswith("VODKA v0.7.6")
    w.runner_box.setCurrentIndex(i); w.runner_chosen(i)
    r = g["current_runner"](w.s)
    assert r.vodka and not g["runner_ready"](r)
    # GRAPHICS before its first start: the note at the top, no AMD FidelityFX on this NVIDIA PC.
    from PySide6.QtWidgets import QLabel
    page = w.f10_box.parentWidget().layout()
    assert page.indexOf(w.f10_box) == 3 and not w.f10_box.isHidden()
    assert w.fx_rows.isHidden() and w.resolution_row.isHidden() and not w.frame_cap_row.isHidden()
    assert not w.vodka_res_row.isHidden() and w.vodka_res.currentData() == "screen"
    assert w.vodka_res.currentText() == "Match the screen (1920x1200)" and w.vodka_res.findData("2560x1600") > 0
    assert any("Set it up" in l.text() for l in w.f10_box.findChildren(QLabel))
    with patch.object(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes):
        w.play()
    wait(lambda: w.tool is None, 15)
    saw = (home / "vodka-saw.txt").read_text().splitlines()
    assert saw[0] == "setup --install-compiler" and saw[1] == "setup --check" and saw[2] == f"prepare balanced {game}", saw
    assert g["runner_ready"](r)
    w.play()
    wait(lambda: w.game is None, 15)
    rh = g["runner_home"](r)
    ran = (home / "vodka-run.txt").read_text()
    assert f"ARGS={game} -- --console series-s" in ran, ran
    assert "LARP_RESOLUTION=1920x1200\n" in ran, ran  # its shape, not stretched 16:9
    for k, v in (("LARP_LINUX_DATA", rh / "data"), ("LARP_LINUX_CACHE", rh / "cache"), ("WINEPREFIX", rh / "pfx"),
                 ("LARP_LOG_FILE", rh / "play.log"), ("LARP_DLSS_PATH", (rel / "bin/dlss").resolve())):
        assert f"{k}={v}\n" in ran, (k, ran)
    assert "VODKA_RUNNER=proton" in ran and "LARP_UPSCALER=" not in ran, ran  # NVIDIA, no file yet: VODKA picks DLSS
    shared = Path(os.environ["XDG_DATA_HOME"]) / "larp-linux/data/7952987A/storage"
    assert (rh / "data/7952987A/storage").is_symlink() and (shared / "slot2").read_text().strip() == "saved"
    # The saves: LarpCity's moved into the shared folder when the launcher opened; VODKA's links there.
    assert lc_saves.is_symlink() and (rh / "data/7952987A/saves").is_symlink()
    assert (rh / "data/7952987A/saves/0009000000000001/x/SARC0000~a/v1/0").read_text() == "larpcity progress"
    assert (rh / "data/7952987A/saves/vodka-slot").read_text().strip() == "vodka saved"
    assert (Path(os.environ["XDG_DATA_HOME"]) / "larp-linux/data/7952987A/saves/vodka-slot").exists()
    assert g["runner_log"](r) == rh / "play.log" and "72" in (g["last_fps_of"](g["read_tail"](rh / "play.log")) or "")
    assert w.chip_labels[-1].text() == "VODKA V0.7.6"
    # Its settings.ini (written at its first start) has the window mode: F10's, not the launcher's.
    (rh / "data/7952987A/settings.ini").write_text(
        "[picture]\n\n; Window mode. Borderless or windowed.\n; Values: default, borderless, windowed. Takes effect at once. "
        "LARP_DISPLAY_MODE wins over it.\ndisplay_mode = borderless\n")
    env = g["runner_env"](w.s, r, {})
    assert "LARP_DISPLAY_MODE" not in env and env["LARP_RESOLUTION"] == "1920x1200", env
    w.show_f10(again=True)
    assert w.fullscreen_row.isHidden() and not w.vodka_res_row.isHidden()
    return 0
def refuse(*a, **k):
    raise AssertionError(f"unexpected message: {a[2]}")
with patch.object(QMessageBox, "warning", refuse), patch.object(QMessageBox, "information", refuse), \
     patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
print("vodka end to end ok")
