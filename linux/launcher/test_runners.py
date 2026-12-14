"""Runners end to end, in a fake home: a LarpCity release is found, chosen, set up (Tools) and played;
its run.sh gets its own LARP_HOME, the settings, the player's switches, ~/.local/bin first and no leaked
PYTHONHOME, and its saves land in the shared ones. QT_QPA_PLATFORM=offscreen python3 test_runners.py"""
import json, os, runpy, tempfile, time
from pathlib import Path
home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen",
                  PYTHONHOME="/tmp/.mount_VILaunX/usr")  # a leaked one: must not reach the runner
rel = home / "Games/LarpCity/Larp"
(rel / "linux").mkdir(parents=True); (rel / "bin").mkdir()
(rel / "bin/larp.exe").write_text("x")
(rel / "README-LINUX.txt").write_text("LarpCity v1.2.4-linux - Linux / Proton [Test]\n")
(rel / "linux/common.sh").write_text("")
(rel / "linux/setup.sh").write_text('''#!/bin/bash
if [ "$1" = --check ]; then echo " proton:      /fake/GE-Proton11-17"; exit 0; fi
mkdir -p "$LARP_HOME/pfx" && touch "$LARP_HOME/pfx/system.reg"
echo "WINE=$WINE" > "$LARP_HOME/setup-saw.txt"
''')
(rel / "linux/run.sh").write_text('''#!/bin/bash
{ echo "ARGS=$*"; env | grep -E '^(LARP_|PYTHONHOME|PATH=)' | sort; } > "$LARP_HOME/run-saw.txt"
echo "host: 61.0 fps, 16.4 ms/frame (x), 1234 draws/frame" > "$LARP_HOME/play.log"
echo "saved" > "$LARP_HOME/data/7952987A/storage/slot1"
sleep 1
''')
for f in ("setup.sh", "run.sh"): (rel / "linux" / f).chmod(0o755)
(home / ".local/bin").mkdir(parents=True); (home / ".local/bin/umu-run").write_text("#!/bin/sh\n"); (home / ".local/bin/umu-run").chmod(0o755)
game = home / "Games/game"; game.mkdir(parents=True)
with open(game / "main.exe", "wb") as f: f.truncate(5 << 20)

from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__
def wait(cond, secs=10):
    loop = QEventLoop(); t = QTimer(); end = time.time() + secs
    t.timeout.connect(lambda: loop.quit() if cond() or time.time() > end else None); t.start(50); loop.exec(); t.stop()
g["resizable_bar"] = lambda *a: ("on", True)
def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "runner_box"))
    w.s.game_dir = str(game)
    names = [w.runner_box.itemText(i) for i in range(w.runner_box.count())]
    i = w.runner_box.findData(str(rel.resolve())); assert i > 0
    w.runner_box.setCurrentIndex(i); w.runner_chosen(i)
    assert w.s.runner == str(rel.resolve()), w.s.runner
    w.runner_extra.setText("LARP_DS_TRIGGERS=1"); w.runner_extra_changed()
    # Play before setup: asks, and (yes) sets up in Tools.
    with patch.object(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes):
        w.play()
    wait(lambda: w.tool is None)
    rh = g["runner_home"](g["current_runner"](w.s))
    assert (rh / "setup-saw.txt").exists()
    assert (rh / "pfx/system.reg").exists()
    w.play()
    wait(lambda: w.game is None, 15)
    saw = (rh / "run-saw.txt").read_text()
    assert "PYTHONHOME" not in saw and f"PATH={home}/.local/bin:" in saw and "LARP_DS_TRIGGERS=1" in saw and f"LARP_HOME={rh}" in saw
    assert f"ARGS={game}" in saw
    shared = Path(os.environ["XDG_DATA_HOME"]) / "larp-linux/data/7952987A/storage"
    assert (rh / "data/7952987A/storage").is_symlink() and (shared / "slot1").read_text().strip() == "saved"
    assert w.chip_labels[-1].text() == "LARPCITY V1.2.4-LINUX"
    saved = json.loads((Path(os.environ["XDG_DATA_HOME"]) / "larp-linux/launcher.json").read_text())
    assert saved["runner"] == str(rel.resolve()) and saved["runner_env"] == {str(rel.resolve()): "LARP_DS_TRIGGERS=1"}
    return 0
def refuse(*a, **k):
    raise AssertionError(f"unexpected message: {a[2]}")
with patch.object(QMessageBox, "warning", refuse), patch.object(QMessageBox, "information", refuse), \
     patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
print("runners end to end ok")
