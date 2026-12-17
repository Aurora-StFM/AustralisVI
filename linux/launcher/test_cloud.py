"""Cloud saves in the window, offscreen, with rclone itself and a local folder as the cloud: a remote is
chosen, PLAY uploads this PC's save first and marks it as playing, the game's end uploads, another PC's
newer save is downloaded before PLAY, a conflict is asked about, a PC still playing elsewhere is said,
an earlier save restored, and a cloud that cannot be reached does not stop PLAY.
QT_QPA_PLATFORM=offscreen python3 test_cloud.py   (needs rclone)"""
import json, os, runpy, shutil, tempfile, time
from pathlib import Path
home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
assert shutil.which("rclone"), "rclone is needed"
cloud = home / "drive"
cloud.mkdir()
(home / ".config/rclone").mkdir(parents=True)
(home / ".config/rclone/rclone.conf").write_text(f"[gdrive]\ntype = alias\nremote = {cloud}\n")
from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__
cs = g["cloudsave"]
saves = g["GAME_DATA"]  # the title's data folder: saves/ and storage/ are synced
root = cloud / "AustralisVI/saves/7952987A"


def settle(cond=lambda: False, secs=20):
    loop, t, end = QEventLoop(), QTimer(), time.time() + secs
    t.timeout.connect(lambda: loop.quit() if cond() or time.time() > end else None)
    t.start(30)
    loop.exec()
    t.stop()


def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "cloud_box"))
    launched = []
    w.launch = lambda runner: launched.append(runner.name)
    idle = lambda: not w.cloud_busy

    # The remote, from rclone's own list.
    i = w.cloud_box.findData("gdrive")
    assert i > 0, [w.cloud_box.itemText(k) for k in range(w.cloud_box.count())]
    w.cloud_box.setCurrentIndex(i)
    w.cloud_remote_chosen(i)
    assert w.s.cloud_remote == "gdrive" and "not synced from this PC yet" in w.cloud_desc.text()

    # A save here; PLAY uploads it first, marks this PC as playing, then starts the game.
    (saves / "storage/settings").mkdir(parents=True, exist_ok=True)
    (saves / "saves").mkdir(parents=True, exist_ok=True)
    (saves / "storage/settings/settings.xml").write_text("<this PC's picture/>")
    (saves / "saves/slot0.sav").write_bytes(b"here 1")
    w.play()
    settle(lambda: launched)
    assert launched, "the game did not start"
    assert (root / "current/saves/slot0.sav").read_bytes() == b"here 1" and not (root / "current/storage/settings").exists()
    assert json.loads((root / "playing.json").read_text())["device"] == cs.device_name()
    assert "synced" in w.cloud_line.text(), w.cloud_line.text()

    # The game ends: its newer save goes up, the playing mark away.
    (saves / "saves/slot0.sav").write_bytes(b"here 2")
    w.cloud_upload_after_game()
    settle(idle)
    assert (root / "current/saves/slot0.sav").read_bytes() == b"here 2" and not (root / "playing.json").exists()

    # Another PC plays and uploads: PLAY here downloads it first.
    other_storage = home / "deck/7952987A"
    deck = cs.CloudSaves(cs.Rclone(shutil.which("rclone")), "gdrive", "AustralisVI", "7952987A", other_storage,
                         home / "deck/state", device="Deck")
    assert deck.decide().action == "download"
    deck.download()
    (other_storage / "saves/slot0.sav").write_bytes(b"deck 3")
    deck.upload()
    launched.clear()
    w.play()
    settle(lambda: launched)
    assert launched and (saves / "saves/slot0.sav").read_bytes() == b"deck 3"
    assert (saves / "storage/settings/settings.xml").read_text() == "<this PC's picture/>"
    w.cloud_upload_after_game()
    settle(idle)

    # Both changed: the question; the cloud's kept, this PC's into the cloud's history.
    (saves / "saves/slot0.sav").write_bytes(b"here 4")
    deck.download() if deck.decide().action == "download" else None
    (other_storage / "saves/slot0.sav").write_bytes(b"deck 4")
    deck.upload()
    launched.clear()
    asked = []
    with patch.object(type(w), "ask_conflict", lambda self, d: asked.append(d.action) or "cloud"):
        w.play()
        settle(lambda: launched)
    assert asked == ["conflict"] and (saves / "saves/slot0.sav").read_bytes() == b"deck 4"
    assert any(p.name.endswith("not-kept") for p in (root / "history").iterdir())
    w.cloud_upload_after_game()
    settle(idle)

    # The Deck is still playing: said, and "no" does not start the game here.
    deck.mark_playing()
    launched.clear()
    said = []
    with patch.object(QMessageBox, "question", lambda *a, **k: said.append(a[2]) or QMessageBox.No):
        w.play()
        settle(idle)
        settle(secs=0.3)
    assert not launched and said and "Deck started the game" in said[0], said
    deck.clear_playing()

    # An earlier save back (the first in the list).
    with patch.object(QInputDialog, "getItem", lambda *a, **k: (a[3][0], True)), \
         patch.object(QMessageBox, "information", lambda *a, **k: said.append(a[2])):
        w.cloud_restore()
        settle(lambda: said[-1].startswith("Restored"))
    assert said[-1].startswith("Restored"), said[-1]

    # Download saves and Upload saves, whatever the PCs did. The same on both: said so.
    with patch.object(QMessageBox, "information", lambda *a, **k: said.append(a[2])):
        w.cloud_upload()
        settle(lambda: "the same" in said[-1])
        assert "the same" in said[-1], said[-1]
        # This PC's newer: uploaded.
        (saves / "saves/slot0.sav").write_bytes(b"here 5")
        w.cloud_upload()
        settle(lambda: said[-1].startswith("Uploaded"))
        assert (root / "current/saves/slot0.sav").read_bytes() == b"here 5"
        # The Deck's newer: downloaded.
        deck.download()
        (other_storage / "saves/slot0.sav").write_bytes(b"deck 6")
        deck.upload()
        w.cloud_download()
        settle(lambda: said[-1].startswith("Downloaded"))
        assert (saves / "saves/slot0.sav").read_bytes() == b"deck 6"
        # Uploading over the cloud's newer save: asked first, then done; the cloud's into its history.
        (other_storage / "saves/slot0.sav").write_bytes(b"deck 7")
        deck.upload()
        (saves / "saves/slot0.sav").write_bytes(b"here 7")
        with patch.object(QMessageBox, "question", lambda *a, **k: said.append(a[2]) or QMessageBox.Yes):
            w.cloud_upload()
            settle(lambda: said[-1].startswith("Uploaded"))
        assert "newer save" in said[-2] and (root / "current/saves/slot0.sav").read_bytes() == b"here 7"
        # Downloading over this PC's newer save: asked first; "no" leaves it.
        (saves / "saves/slot0.sav").write_bytes(b"here 8")
        with patch.object(QMessageBox, "question", lambda *a, **k: said.append(a[2]) or QMessageBox.No):
            w.cloud_download()
            settle(idle)
            settle(secs=0.3)
        assert "changed since its last sync" in said[-1] and (saves / "saves/slot0.sav").read_bytes() == b"here 8"
        w.cloud_upload()
        settle(lambda: said[-1].startswith("Uploaded"))

    # Another folder, browsed to: a new one made inside an existing one; PLAY then uploads there, afresh.
    picks = iter(["+  A new folder in here…"])
    def pick(_parent, _title, label, items, *a, **k):
        want = next(picks)
        assert want in items, (want, items)
        return want, True
    with patch.object(QInputDialog, "getItem", pick), patch.object(QInputDialog, "getText", lambda *a, **k: ("Games/Saves", True)):
        w.cloud_browse("")
        settle(lambda: w.s.cloud_folder == "Games/Saves")
    assert w.s.cloud_folder == "Games/Saves" and "Games/Saves/saves/7952987A" in w.cloud_folder_desc.text()
    assert "not synced from this PC yet" in w.cloud_desc.text()
    launched.clear()
    w.play()
    settle(lambda: launched)
    assert (cloud / "Games/Saves/saves/7952987A/current/saves/slot0.sav").exists()
    w.cloud_upload_after_game()
    settle(idle)
    # Browsing into the first folder and up again, then using it; and the folder typed.
    picks = iter(["↑  Up a level", "↑  Up a level", "▸  AustralisVI", "↑  Up a level", "▸  AustralisVI",
                  "✓  Use this folder: gdrive:AustralisVI"])
    with patch.object(QInputDialog, "getItem", pick):
        w.cloud_browse("Games/Saves")
        settle(lambda: w.s.cloud_folder == "AustralisVI")
    assert w.s.cloud_folder == "AustralisVI", w.s.cloud_folder
    w.cloud_folder_edit.setText("/Games//Saves/")
    w.cloud_folder_changed(w.cloud_folder_edit.text())
    assert w.s.cloud_folder == "Games/Saves" and "synced" in w.cloud_desc.text()

    # A cloud that cannot be reached: asked, and PLAY goes on when told so.
    w.s.cloud_remote = "nowhere"
    launched.clear()
    with patch.object(QMessageBox, "question", lambda *a, **k: said.append(a[2]) or QMessageBox.Yes):
        w.play()
        settle(lambda: launched)
    assert launched and "could not be synced" in said[-1], said[-1]
    print("cloud saves in the window ok")
    return 0


g["system_info"] = lambda *a, **k: []  # (no game or card here: nothing missing)


def refuse(*a, **k):
    raise AssertionError(f"unexpected message: {a[2]}")


with patch.object(QMessageBox, "warning", refuse), patch.object(QMessageBox, "information", refuse), \
     patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
