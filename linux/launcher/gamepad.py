"""Game controllers for the launcher, read from Linux's joystick devices (/dev/input/js*).

Qt 6 has no gamepad module, and the AppImage should not need another library: the kernel's joystick
interface is a stream of 8-byte events, readable from plain Python. Which button is which differs
between drivers (xpad numbers an Xbox pad's A as 0, hid-playstation's DualSense has its own order,
Steam Input's virtual pad another), so each device's button and axis maps are asked of the kernel
(JSIOCGBTNMAP, JSIOCGAXMAP) and the events translated to evdev's codes: BTN_SOUTH is A on an Xbox
pad and Cross on a PlayStation one, whatever number the driver gave it.

What comes out are the launcher's actions, pressed and released: up, down, left, right (D-pad or left
stick), a, b, x, y, lb, rb, start, select, and scroll_up / scroll_down (right stick).

No Qt here: padnav.py reads the devices in Qt's event loop and moves the focus. Tested by `selftest()`.
"""
from __future__ import annotations

import errno
import fcntl
import glob
import os
import struct

EVENT = struct.Struct("IhBB")  # time (ms), value, type, number
JS_BUTTON, JS_AXIS, JS_INIT = 0x01, 0x02, 0x80

# evdev codes (linux/input-event-codes.h).
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x133, 0x134
BTN_TL, BTN_TR, BTN_SELECT, BTN_START = 0x136, 0x137, 0x13A, 0x13B
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 0x220, 0x221, 0x222, 0x223
ABS_X, ABS_Y, ABS_RY, ABS_HAT0X, ABS_HAT0Y = 0x00, 0x01, 0x04, 0x10, 0x11

BUTTONS = {BTN_SOUTH: "a", BTN_EAST: "b", BTN_NORTH: "y", BTN_WEST: "x", BTN_TL: "lb", BTN_TR: "rb",
           BTN_SELECT: "select", BTN_START: "start", BTN_DPAD_UP: "up", BTN_DPAD_DOWN: "down",
           BTN_DPAD_LEFT: "left", BTN_DPAD_RIGHT: "right"}
# An axis: (action below the middle, action above it).
AXES = {ABS_X: ("left", "right"), ABS_Y: ("up", "down"), ABS_HAT0X: ("left", "right"),
        ABS_HAT0Y: ("up", "down"), ABS_RY: ("scroll_up", "scroll_down")}
PRESS, RELEASE = 0.55, 0.35  # of the axis's travel: pressed past PRESS, let go under RELEASE


def _ior(nr: int, size: int) -> int:
    return (2 << 30) | (size << 16) | (ord("j") << 8) | nr


KEY_MAX, BTN_MISC, ABS_CNT = 0x2FF, 0x100, 0x40
JSIOCGAXES, JSIOCGBUTTONS = _ior(0x11, 1), _ior(0x12, 1)
JSIOCGAXMAP, JSIOCGBTNMAP = _ior(0x32, ABS_CNT), _ior(0x34, (KEY_MAX - BTN_MISC + 1) * 2)


def JSIOCGNAME(size: int) -> int:  # noqa: N802 (the kernel's name)
    return _ior(0x13, size)


class Translator:
    """A device's events as the launcher's actions, given its maps: button number -> evdev code,
    axis number -> evdev code."""

    def __init__(self, buttons: list[int], axes: list[int]) -> None:
        self.buttons, self.axes = buttons, axes
        self.held: dict[tuple[int, int], str | None] = {}  # (axis number, side) state

    def feed(self, data: bytes) -> list[tuple[str, bool]]:
        out = []
        for _, value, kind, number in EVENT.iter_unpack(data[: len(data) - len(data) % EVENT.size]):
            if kind & JS_INIT:
                # The state when the device was opened: a stick already off centre is not a press.
                if kind & JS_AXIS and number < len(self.axes):
                    self._axis(number, value, [])
                continue
            if kind == JS_BUTTON and number < len(self.buttons):
                action = BUTTONS.get(self.buttons[number])
                if action:
                    out.append((action, bool(value)))
            elif kind == JS_AXIS and number < len(self.axes):
                self._axis(number, value, out)
        return out

    def _axis(self, number: int, value: int, out: list[tuple[str, bool]]) -> None:
        sides = AXES.get(self.axes[number])
        if not sides:
            return
        level = value / 32767
        for side, action in ((-1, sides[0]), (1, sides[1])):
            pressed = self.held.get((number, side)) is not None
            amount = level * side
            if not pressed and amount >= PRESS:
                self.held[(number, side)] = action
                out.append((action, True))
            elif pressed and amount < RELEASE:
                self.held[(number, side)] = None
                out.append((action, False))


# Steam Input's virtual pad (SDL's USB_VENDOR_VALVE, USB_PRODUCT_STEAM_VIRTUAL_GAMEPAD).
STEAM_VIRTUAL = (0x28DE, 0x11FF)


def usb_ids(path: str, sys_input: str = "/sys/class/input") -> tuple[int, int] | None:
    """A joystick device's vendor and product, from sysfs."""
    base = os.path.join(sys_input, os.path.basename(path), "device", "id")
    try:
        with open(os.path.join(base, "vendor")) as v, open(os.path.join(base, "product")) as p:
            return int(v.read().strip(), 16), int(p.read().strip(), 16)
    except (OSError, ValueError):
        return None


class Device:
    """An open /dev/input/js* that is a gamepad (it has a south button)."""

    def __init__(self, path: str, fd: int, name: str, translator: Translator, ids: tuple[int, int] | None = None) -> None:
        self.path, self.fd, self.name, self.translator, self.ids = path, fd, name, translator, ids

    @property
    def steam_virtual(self) -> bool:
        """Steam Input's pad. While Steam Input runs, the real controller under it is a device too, and
        Steam cannot keep it quiet while its menus are open: only this one should be listened to."""
        return self.ids == STEAM_VIRTUAL

    @property
    def playstation(self) -> bool:
        n = self.name.lower()
        return any(k in n for k in ("dualsense", "dualshock", "playstation", "wireless controller", "sony"))

    def read(self) -> list[tuple[str, bool]] | None:
        """The actions waiting; None when the device is gone."""
        try:
            data = os.read(self.fd, EVENT.size * 64)
        except BlockingIOError:
            return []
        except OSError as e:
            return [] if e.errno == errno.EAGAIN else None
        return self.translator.feed(data) if data else None

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


def open_device(path: str) -> Device | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        count = bytearray(1)
        fcntl.ioctl(fd, JSIOCGBUTTONS, count)
        buttons = bytearray((KEY_MAX - BTN_MISC + 1) * 2)
        fcntl.ioctl(fd, JSIOCGBTNMAP, buttons)
        btnmap = list(struct.unpack(f"{len(buttons) // 2}H", buttons))[: count[0]]
        count = bytearray(1)
        fcntl.ioctl(fd, JSIOCGAXES, count)
        axes = bytearray(ABS_CNT)
        fcntl.ioctl(fd, JSIOCGAXMAP, axes)
        axmap = list(axes)[: count[0]]
        name = bytearray(128)
        fcntl.ioctl(fd, JSIOCGNAME(len(name)), name)
    except OSError:
        os.close(fd)
        return None
    if BTN_SOUTH not in btnmap:
        # (Not a gamepad: a joystick of another kind, or motion sensors.)
        os.close(fd)
        return None
    return Device(path, fd, name.split(b"\0", 1)[0].decode(errors="replace"), Translator(btnmap, axmap), usb_ids(path))


def device_paths() -> list[str]:
    return sorted(glob.glob("/dev/input/js*"))


DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def nearest(current: tuple[int, int, int, int] | None, others: list[tuple[object, tuple[int, int, int, int]]],
            direction: str) -> object | None:
    """Of `others` ((item, (x, y, w, h)) in one coordinate space), the nearest that way from `current`.
    Ahead counts from `current`'s edge that way to the other's near edge; sideways is the gap between
    the two across the way (0 when they overlap there), counted 3 times, so the next control in the
    same row or column wins over a closer one off to the side; their centres' offset breaks ties.
    Nothing focused yet: the top left one."""
    if current is None:
        return min(others, key=lambda o: (o[1][1], o[1][0]))[0] if others else None
    dx, dy = DIRECTIONS[direction]
    x, y, w, h = current
    best, best_score = None, None
    for item, (ox, oy, ow, oh) in others:
        if dx:
            ahead = (ox - (x + w)) if dx > 0 else (x - (ox + ow))
            gap = max(0, max(y, oy) - min(y + h, oy + oh))
            offset = abs((oy + oh / 2) - (y + h / 2))
        else:
            ahead = (oy - (y + h)) if dy > 0 else (y - (oy + oh))
            gap = max(0, max(x, ox) - min(x + w, ox + ow))
            offset = abs((ox + ow / 2) - (x + w / 2))
        if ahead < -4:  # (behind, or overlapping it that way: not that way)
            continue
        score = max(0, ahead) + 3 * gap + 0.3 * offset
        if best_score is None or score < best_score:
            best, best_score = item, score
    return best


def selftest() -> None:
    def ev(kind: int, number: int, value: int) -> bytes:
        return EVENT.pack(0, value, kind, number)

    # An Xbox pad under xpad: A is button 0, the D-pad the hat axes 6 and 7.
    xbox = Translator([BTN_SOUTH, BTN_EAST, BTN_WEST, BTN_NORTH, BTN_TL, BTN_TR, BTN_SELECT, BTN_START],
                      [ABS_X, ABS_Y, 0x02, 0x03, ABS_RY, 0x05, ABS_HAT0X, ABS_HAT0Y])
    assert xbox.feed(ev(JS_BUTTON, 0, 1) + ev(JS_BUTTON, 0, 0)) == [("a", True), ("a", False)]
    assert xbox.feed(ev(JS_BUTTON, 7, 1)) == [("start", True)]
    assert xbox.feed(ev(JS_AXIS, 7, -32767) + ev(JS_AXIS, 7, 0)) == [("up", True), ("up", False)]
    # The stick: pressed past 55 %, held while above 35 % (no flicker around one line), then let go.
    assert xbox.feed(ev(JS_AXIS, 0, 12000)) == []
    assert xbox.feed(ev(JS_AXIS, 0, 20000)) == [("right", True)]
    assert xbox.feed(ev(JS_AXIS, 0, 14000) + ev(JS_AXIS, 0, 17000)) == []
    assert xbox.feed(ev(JS_AXIS, 0, 9000)) == [("right", False)]
    assert xbox.feed(ev(JS_AXIS, 0, -32767) + ev(JS_AXIS, 0, 32767)) == [("left", True), ("left", False), ("right", True)]
    assert xbox.feed(ev(JS_AXIS, 4, 30000)) == [("scroll_down", True)]
    # The state at opening (JS_INIT) is no press, but a stick held then is let go later.
    assert xbox.feed(ev(JS_BUTTON | JS_INIT, 1, 1) + ev(JS_AXIS | JS_INIT, 1, 32767)) == []
    assert xbox.feed(ev(JS_AXIS, 1, 0)) == [("down", False)]
    # A DualSense under hid-playstation: its own order, Cross is still "a", Circle "b", Options "start".
    ds = Translator([BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR, 0x138, 0x139, BTN_SELECT, BTN_START, 0x13C],
                    [ABS_X, ABS_Y, 0x02, 0x03, ABS_RY, 0x05, ABS_HAT0X, ABS_HAT0Y])
    assert ds.feed(ev(JS_BUTTON, 1, 1) + ev(JS_BUTTON, 9, 1) + ev(JS_BUTTON, 10, 1)) == [("b", True), ("start", True)]
    # D-pad as buttons (the Steam Deck's hid-steam); half an event (the kernel never gives one) is dropped.
    deck = Translator([BTN_SOUTH, BTN_DPAD_UP, BTN_DPAD_DOWN], [])
    assert deck.feed(ev(JS_BUTTON, 2, 1) + ev(JS_BUTTON, 1, 1)[:4]) == [("down", True)]
    assert Device("x", -1, "Sony Interactive Entertainment DualSense Wireless Controller", deck).playstation
    assert Device("x", -1, "Microsoft X-Box 360 pad 0", deck, (0x28DE, 0x11FF)).steam_virtual
    assert not Device("x", -1, "DualSense", deck, (0x054C, 0x0CE6)).steam_virtual
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "js3", "device", "id"))
        for f, v in (("vendor", "28de\n"), ("product", "11ff\n")):
            with open(os.path.join(t, "js3", "device", "id", f), "w") as out:
                out.write(v)
        assert usb_ids("/dev/input/js3", t) == STEAM_VIRTUAL and usb_ids("/dev/input/js4", t) is None
    assert not Device("x", -1, "Microsoft X-Box 360 pad", deck).playstation
    # Moving the focus: a page of rows (title left, control right) under a bar of tabs.
    tabs = [(f"tab{i}", (100 + 120 * i, 10, 100, 30)) for i in range(4)]
    rows = [("combo1", (600, 100, 200, 30)), ("toggle2", (760, 160, 40, 22)), ("button3a", (500, 220, 120, 34)),
            ("button3b", (640, 220, 120, 34))]
    every = tabs + rows

    def go(name: str, way: str) -> object:
        here = dict(every)[name]
        return nearest(here, [o for o in every if o[0] != name], way)
    assert go("combo1", "down") == "toggle2" and go("toggle2", "down") == "button3b"
    assert go("button3b", "left") == "button3a" and go("button3a", "right") == "button3b"
    assert go("button3b", "up") == "toggle2" and go("toggle2", "up") == "combo1" and go("combo1", "up") == "tab3"
    assert go("tab0", "right") == "tab1" and go("tab1", "left") == "tab0" and go("tab0", "left") is None
    assert go("button3a", "down") is None
    assert nearest(None, rows, "down") == "combo1"  # nothing focused: the top one
    assert JSIOCGBTNMAP == 0x84006A34 and JSIOCGAXMAP == 0x80406A32 and JSIOCGNAME(128) == 0x80806A13


if __name__ == "__main__":
    selftest()
    print("gamepad selftest ok")
