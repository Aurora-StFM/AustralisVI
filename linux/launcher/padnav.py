"""The launcher with a game controller: the pad's actions (gamepad.py) move Qt's focus.

  D-pad / left stick   move to the nearest control that way (repeats while held)
  A (Cross)            press it: a button, a switch, a list (opens it; A again picks)
  B (Circle)           back: closes a list or a message, else goes to PLAY
  LB / RB (L1 / R1)    the page before / after
  Start (Options)      PLAY
  right stick          scrolls the page
  left / right on a slider move it

While a pad is in use the focused control has a clear ring and a line of button hints shows at the
bottom; a mouse click hides them again. While the game runs the pad is left alone (the devices are
closed), so playing does not press anything here. With Steam Input on, only Steam's virtual pad is
listened to, not the real controller under it: Steam silences its own pad while its menus are open.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, QPoint, QSocketNotifier, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QAbstractSlider, QApplication, QComboBox,
                               QDialog, QLineEdit, QScrollArea, QScrollBar, QWidget)

import gamepad

from gamepad import DIRECTIONS, nearest
KEYS = {"up": Qt.Key_Up, "down": Qt.Key_Down, "left": Qt.Key_Left, "right": Qt.Key_Right}
REPEAT_FIRST_MS, REPEAT_MS, SCROLL_MS = 380, 110, 30
# One controller seen twice (the real one and a virtual pad Steam Input made of it): the second
# device's copy of an action within this many seconds is dropped.
TWIN_S = 0.06


def focusable(w: QWidget) -> bool:
    """A control the pad can land on: shown, enabled, taking focus, and not a scroll area (which
    would swallow the arrows) or a scroll bar. (Click focus counts: Qt takes Tab focus from the
    unchecked buttons of an exclusive group, such as the pages and the presets.)"""
    return (w.isVisible() and w.isEnabled() and bool(w.focusPolicy() & (Qt.TabFocus | Qt.ClickFocus))
            and not isinstance(w, (QAbstractScrollArea, QScrollBar)) and w.width() > 0 and w.height() > 0)


class PadNavigator(QObject):
    def __init__(self, window: QWidget, *, go_page, page_count: int, current_page, play, back_home,
                 on_mode=None) -> None:
        super().__init__(window)
        self.window = window
        self.go_page, self.page_count, self.current_page = go_page, page_count, current_page
        self.play, self.back_home, self.on_mode = play, back_home, on_mode
        self.devices: dict[str, tuple[gamepad.Device, QSocketNotifier]] = {}
        self.enabled = True
        self.active = False  # a pad was used last (not the mouse)
        self.playstation = False
        self.held: str | None = None  # the direction held, repeating
        self.recent: dict[tuple[str, bool], tuple[str, float]] = {}  # (action, pressed): (device, when)
        self.scrolling = 0
        self.repeat = QTimer(self)
        self.repeat.timeout.connect(self.repeat_step)
        self.scroll_timer = QTimer(self)
        self.scroll_timer.timeout.connect(self.scroll_step)
        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self.scan)
        self.scan_timer.start(2000)
        QApplication.instance().installEventFilter(self)
        self.scan()

    # Devices.
    def scan(self) -> None:
        """Opens pads plugged in since, forgets those gone (every 2 s)."""
        if not self.enabled:
            return
        for path in gamepad.device_paths():
            if path in self.devices:
                continue
            dev = gamepad.open_device(path)
            if dev is None:
                continue
            note = QSocketNotifier(dev.fd, QSocketNotifier.Read, self)
            note.activated.connect(lambda _=None, p=path: self.readable(p))
            self.devices[path] = (dev, note)

    def drop(self, path: str) -> None:
        dev, note = self.devices.pop(path)
        note.setEnabled(False)
        note.deleteLater()
        dev.close()

    def set_enabled(self, on: bool) -> None:
        """Off while the game runs: the devices closed, nothing pressed here by playing."""
        if on == self.enabled:
            return
        self.enabled = on
        self.stop_repeats()
        if not on:
            for path in list(self.devices):
                self.drop(path)
        else:
            self.scan()

    def readable(self, path: str) -> None:
        if path not in self.devices:
            return
        dev = self.devices[path][0]
        actions = dev.read()
        if actions is None:
            self.drop(path)
            return
        if not dev.steam_virtual and any(d.steam_virtual for d, _ in self.devices.values()):
            # Steam Input's pad is there: the real controller under it is Steam's, which it keeps quiet
            # while its menus are open only on its own pad. (Read anyway, so nothing queues up.)
            return
        for action, pressed in actions:
            now = time.monotonic()
            seen = self.recent.get((action, pressed))
            if seen and seen[0] != path and now - seen[1] < TWIN_S:
                continue
            self.recent[(action, pressed)] = (path, now)
            self.playstation = dev.playstation
            self.handle(action, pressed)

    # Actions.
    def handle(self, action: str, pressed: bool) -> None:
        if not self.enabled or QApplication.activeWindow() is None:
            # (Another program in front: the pad is its.)
            self.stop_repeats()
            return
        if action in DIRECTIONS:
            if pressed:
                first = not self.active
                self.set_active(True)
                self.held = action
                start = self.default(self.window, []) if first and self.modal() is None else None
                if start is not None and start is not QApplication.focusWidget():
                    # The pad's first move: to where it starts (PLAY), not on from where the mouse left Qt's focus.
                    self.focus(start)
                else:
                    self.move(action)
                self.repeat.start(REPEAT_FIRST_MS)
            elif self.held == action:
                self.stop_repeats()
            return
        if action in ("scroll_up", "scroll_down"):
            self.scrolling = (-1 if action == "scroll_up" else 1) if pressed else 0
            if self.scrolling:
                self.scroll_step()
                self.scroll_timer.start(SCROLL_MS)
            else:
                self.scroll_timer.stop()
            return
        if not pressed:
            return
        self.set_active(True)
        if action == "a":
            self.activate()
        elif action == "b":
            self.back()
        elif action in ("lb", "rb") and self.modal() is None:
            self.go_page((self.current_page() + (1 if action == "rb" else -1)) % self.page_count)
        elif action == "start" and self.modal() is None:
            self.play()

    def stop_repeats(self) -> None:
        self.held = None
        self.repeat.stop()
        self.scrolling = 0
        self.scroll_timer.stop()

    def repeat_step(self) -> None:
        if self.held:
            self.repeat.start(REPEAT_MS)
            self.move(self.held)

    def scroll_step(self) -> None:
        area = self.scroll_area(QApplication.focusWidget()) or self.page_area()
        if area is not None and self.scrolling:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + self.scrolling * 18)

    # Focus.
    def modal(self) -> QWidget | None:
        """A list's pop-up, or a message box, in front of the window: the pad works in it."""
        return QApplication.activePopupWidget() or QApplication.activeModalWidget()

    def root(self) -> QWidget:
        return self.modal() or self.window

    def move(self, direction: str) -> None:
        focus = QApplication.focusWidget()
        popup = QApplication.activePopupWidget()
        if popup is not None:
            # A list's pop-up takes the arrows itself.
            self.key(KEYS[direction], focus or popup)
            return
        if isinstance(focus, QAbstractSlider) and direction in ("left", "right") and focus.isVisible():
            self.key(KEYS[direction], focus)
            return
        root = self.root()
        here = None
        if focus is not None and focus.isVisible() and (focus is root or root.isAncestorOf(focus)):
            here = self.rect_of(focus, root)
        others = [(w, self.rect_of(w, root)) for w in root.findChildren(QWidget) if w is not focus and focusable(w)
                  and w.window() is root.window()]
        target = nearest(here, others, direction) if here is not None else self.default(root, others)
        if isinstance(target, QWidget):
            self.focus(target)

    def default(self, root: QWidget, others: list) -> QWidget | None:
        """Where the pad starts: PLAY on the PLAY page, a message box's default button, else the top left."""
        if root is self.window and self.current_page() == 0 and getattr(self.window, "play_button", None) is not None \
                and focusable(self.window.play_button):
            return self.window.play_button
        if isinstance(root, QDialog):
            default = next((b for b in root.findChildren(QAbstractButton) if getattr(b, "isDefault", lambda: False)()), None)
            if default is not None:
                return default
        return nearest(None, others, "down")

    @staticmethod
    def rect_of(w: QWidget, root: QWidget) -> tuple[int, int, int, int]:
        p = w.mapTo(root, QPoint(0, 0)) if root.isAncestorOf(w) else w.mapToGlobal(QPoint(0, 0))
        return (p.x(), p.y(), w.width(), w.height())

    def focus(self, w: QWidget) -> None:
        w.setFocus(Qt.OtherFocusReason)
        area = self.scroll_area(w)
        if area is not None:
            area.ensureWidgetVisible(w, 40, 90)

    @staticmethod
    def scroll_area(w: QWidget | None) -> QScrollArea | None:
        while w is not None:
            w = w.parentWidget()
            if isinstance(w, QScrollArea):
                return w
        return None

    def page_area(self) -> QScrollArea | None:
        stack = getattr(self.window, "stack", None)
        page = stack.currentWidget() if stack is not None else None
        return page if isinstance(page, QScrollArea) else None

    def activate(self) -> None:
        w = QApplication.focusWidget()
        if QApplication.activePopupWidget() is not None:
            self.key(Qt.Key_Return, w)
        elif w is None or not w.isVisible():
            self.move("down")
        elif isinstance(w, QComboBox):
            w.showPopup()
        elif isinstance(w, QAbstractButton):
            w.click()
        elif isinstance(w, QLineEdit):
            w.selectAll()

    def back(self) -> None:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            self.key(Qt.Key_Escape, QApplication.focusWidget() or popup)
        elif isinstance(QApplication.activeModalWidget(), QDialog):
            QApplication.activeModalWidget().reject()
        else:
            self.back_home()

    @staticmethod
    def key(code: int, to: QWidget) -> None:
        for kind in (QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(to, QKeyEvent(kind, code, Qt.NoModifier))

    # The look while a pad is used.
    def set_active(self, on: bool) -> None:
        if on != self.active:
            self.active = on
            QApplication.instance().setProperty("pad", on)
            if self.on_mode:
                self.on_mode(on)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        if self.active and event.type() == QEvent.MouseButtonPress:
            self.set_active(False)
        return False
