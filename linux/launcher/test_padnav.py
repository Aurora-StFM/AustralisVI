"""The launcher with a game controller, offscreen: padnav.py's actions fed in as a pad would send them.
QT_QPA_PLATFORM=offscreen python3 test_padnav.py"""
import os, runpy, tempfile, time
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp()
os.environ["HOME"] = tempfile.mkdtemp()
from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__


def settle(ms=60):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "pad"))
    w.show(); w.activateWindow(); settle(200)
    pad = w.pad
    press = lambda a: (pad.handle(a, True), pad.handle(a, False), settle())
    focus = QApplication.focusWidget
    # The first move lands on PLAY; the pad's look and hints come on.
    press("down")
    assert focus() is w.play_button, focus()
    assert pad.active and w.hints.isVisible() and "Select" in w.hints.text() and app.property("pad")
    # Up from PLAY reaches the presets; left from there the sidebar's pages.
    press("up")
    assert focus().objectName() in ("seg", "segfirst", "seglast"), focus().objectName()
    for _ in range(8):
        press("left")
    assert focus() in w.nav.buttons(), focus().text()
    first = focus()
    press("up")
    assert focus() in w.nav.buttons() and focus() is not first, "up and down go through the sidebar"
    # RB: the next page, its tab focused; LB back; B home to PLAY.
    press("rb")
    assert w.stack.currentIndex() == 1 and focus() is w.nav.button(1)
    press("lb"); press("lb")
    assert w.stack.currentIndex() == 5
    press("b")
    assert w.stack.currentIndex() == 0 and w.nav.button(0).isChecked()
    # On GRAPHICS: right from its page button into the page, to a list; A opens it, down and A pick.
    press("rb")
    press("right")
    combo = None
    for _ in range(12):
        if isinstance(focus(), QComboBox):
            combo = focus(); break
        press("down")
        if isinstance(focus(), QComboBox):
            combo = focus(); break
    assert combo is not None, "no list reached on GRAPHICS"
    before = combo.currentIndex()
    press("a"); settle(150)
    assert QApplication.activePopupWidget() is not None, "the list did not open"
    press("down"); press("a"); settle(150)
    assert QApplication.activePopupWidget() is None and combo.currentIndex() == min(before + 1, combo.count() - 1)
    press("a"); settle(150); press("b"); settle(150)
    assert QApplication.activePopupWidget() is None
    # A focused page scrolls with the right stick.
    bar = w.stack.currentWidget().verticalScrollBar()
    pad.handle("scroll_down", True); settle(200); pad.handle("scroll_down", False)
    assert bar.maximum() == 0 or bar.value() > 0
    # A mouse click ends the pad's look.
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    QApplication.sendEvent(w, QMouseEvent(QEvent.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    assert not pad.active and not w.hints.isVisible()
    # While the game runs, the pad does nothing here.
    pad.set_enabled(False)
    page = w.stack.currentIndex()
    press("rb")
    assert w.stack.currentIndex() == page
    pad.set_enabled(True)
    # START: PLAY, when it can start (here it cannot: a message, which B closes).
    shown = []
    with patch.object(QMessageBox, "warning", lambda *a, **k: shown.append(a[2])):
        press("start")
    assert w.stack.currentIndex() == 0 and shown and "cannot start" in shown[0]
    # One pad seen as two devices (the real one and Steam Input's copy): one move, not two.
    class Fake:
        playstation = False
        steam_virtual = False
        def __init__(self, acts): self.acts = acts
        def read(self): return list(self.acts)
    w.pad_page(1); settle()
    pad.devices["/dev/input/js8"] = (Fake([("rb", True), ("rb", False)]), None)
    pad.devices["/dev/input/js9"] = (Fake([("rb", True), ("rb", False)]), None)
    pad.readable("/dev/input/js8"); pad.readable("/dev/input/js9"); settle()
    assert w.stack.currentIndex() == 2, w.stack.currentIndex()
    del pad.devices["/dev/input/js8"], pad.devices["/dev/input/js9"]
    # With Steam Input's pad there, the real controller is not listened to (Steam's menus leak otherwise).
    class Real(Fake):
        steam_virtual = False
    class Virtual(Fake):
        steam_virtual = True
    pad.devices["/dev/input/js8"] = (Real([("rb", True), ("rb", False)]), None)
    pad.readable("/dev/input/js8"); settle()
    assert w.stack.currentIndex() == 3  # alone, the real one is listened to
    pad.devices["/dev/input/js9"] = (Virtual([]), None)
    pad.readable("/dev/input/js8"); settle()
    assert w.stack.currentIndex() == 3, "the real pad was listened to beside Steam's"
    pad.devices["/dev/input/js9"] = (Virtual([("rb", True), ("rb", False)]), None)
    pad.readable("/dev/input/js9"); settle()
    assert w.stack.currentIndex() == 4
    del pad.devices["/dev/input/js8"], pad.devices["/dev/input/js9"]
    print("padnav ok")
    return 0


with patch.object(QMessageBox, "information", lambda *a, **k: None), patch.object(QMessageBox, "question", lambda *a, **k: None), \
     patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
