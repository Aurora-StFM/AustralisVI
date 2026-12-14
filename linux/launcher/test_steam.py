"""Add to Steam in the window, offscreen, in a fake home with a Steam account: added with the pictures,
another game of the user's left as it was, updated the second time; with Steam running it is closed
first (asked) and started again. QT_QPA_PLATFORM=offscreen python3 test_steam.py"""
import os, runpy, tempfile, time
from pathlib import Path
home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
config = home / ".local/share/Steam/userdata/4242/config"
config.mkdir(parents=True)
from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__
ss = g["steamshortcut"]
other = [(ss.INT32, "appid", 0x91234567), (ss.STRING, "AppName", "Some Game"), (ss.STRING, "Exe", '"/usr/bin/x"')]
(config / "shortcuts.vdf").write_bytes(ss.dump([(ss.MAP, "shortcuts", [(ss.MAP, "0", other)])]))
art = home / "art"
art.mkdir()
for name in ("capsule.png", "wide.png", "hero.png", "logo.png", "icon.png"):
    (art / name).write_bytes(name.encode())
g["STEAM_ART"] = art


def settle(cond, secs=10):
    loop, t, end = QEventLoop(), QTimer(), time.time() + secs
    t.timeout.connect(lambda: loop.quit() if cond() or time.time() > end else None)
    t.start(30)
    loop.exec()
    t.stop()


def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "steam_button"))
    said = []
    assert w.steam_button.text() == "Add to Steam" and "Not in Steam yet" in w.steam_desc.text(), w.steam_desc.text()
    with patch.object(QMessageBox, "information", lambda *a, **k: said.append(a[2])):
        w.add_to_steam()
        settle(lambda: said)
    assert said and said[0].startswith("Added to Steam (1 account), with 5 pictures"), said
    entries = ss.get(ss.parse((config / "shortcuts.vdf").read_bytes()), "shortcuts")
    assert len(entries) == 2 and entries[0][2] == other
    ours = entries[1][2]
    exe, _ = g["launcher_exe"]()
    assert ss.get(ours, "Exe") == f'"{exe}"' and ss.get(ours, "AppName") == "AustralisVI"
    appid = ss.get(ours, "appid")
    for f in (f"{appid}p.png", f"{appid}.png", f"{appid}_hero.png", f"{appid}_logo.png", f"{appid}_icon.png"):
        assert (config / "grid" / f).exists(), f
    assert w.steam_button.text() == "Update in Steam" and "with 5 pictures" in w.steam_desc.text(), w.steam_desc.text()
    # Steam running: asked, closed, the shortcut updated, Steam started again.
    calls = []
    with patch.object(ss, "steam_running", lambda *a: True), \
         patch.object(ss, "shutdown", lambda *a: calls.append("shutdown") or True), \
         patch.object(ss, "start", lambda: calls.append("start")), \
         patch.object(QMessageBox, "question", lambda *a, **k: said.append(a[2]) or QMessageBox.Yes), \
         patch.object(QMessageBox, "information", lambda *a, **k: said.append(a[2])):
        w.add_to_steam()
        settle(lambda: said[-1].startswith("Updated"))
    assert "has to be closed" in said[-2] and said[-1].startswith("Updated in Steam") and calls == ["shutdown", "start"], (said, calls)
    assert len(ss.get(ss.parse((config / "shortcuts.vdf").read_bytes()), "shortcuts")) == 2
    # Steam running and "no": nothing changes, Steam is left alone.
    calls.clear()
    before = (config / "shortcuts.vdf").read_bytes()
    with patch.object(ss, "steam_running", lambda *a: True), patch.object(ss, "shutdown", lambda *a: calls.append("x")), \
         patch.object(QMessageBox, "question", lambda *a, **k: QMessageBox.No):
        w.add_to_steam()
    assert not calls and (config / "shortcuts.vdf").read_bytes() == before
    print("add to steam ok")
    return 0


def refuse(*a, **k):
    raise AssertionError(f"unexpected message: {a[2]}")


with patch.object(QMessageBox, "warning", refuse), patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
