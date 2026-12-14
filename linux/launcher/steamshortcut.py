"""AustralisVI as a non-Steam game in Steam: the shortcut and its artwork.

Steam keeps a user's non-Steam games in `userdata/<account>/config/shortcuts.vdf`, a binary key-value
file, and their custom artwork beside it in `config/grid/`, named by the shortcut's app ID:

    <appid>p.png       the portrait capsule in the library (600x900)
    <appid>.png        the wide capsule, as in "recent games" (920x430)
    <appid>_hero.png   the banner at the top of the game's page (3840x1240)
    <appid>_logo.png   the logo over the banner (transparent)
    <appid>_icon.png   the small icon (the shortcut's "icon" field points at it)

`add_or_update` puts AustralisVI's shortcut in (or brings an existing one up to date, also one added by
hand), leaving every other entry as it was, and copies the artwork from a folder with the names in ART
(steam-art/ beside this file). Steam reads both when it starts and writes shortcuts.vdf itself when it
closes, so Steam must not run while the file is changed: `steam_running`, `shutdown` and `start` are
for the launcher to ask about that.

No Qt here. Tested by `selftest()`.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import time
import zlib
from pathlib import Path

MAP, STRING, INT32, END = 0x00, 0x01, 0x02, 0x08
NAME = "AustralisVI"
# The artwork's files in the art folder (any of these extensions) and their names in Steam's grid/.
ART = {"capsule": "{appid}p", "wide": "{appid}", "hero": "{appid}_hero", "logo": "{appid}_logo", "icon": "{appid}_icon"}
ART_EXTS = (".png", ".jpg", ".jpeg")
STEAM_ROOTS = (".steam/steam", ".steam/root", ".local/share/Steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam",
               ".var/app/com.valvesoftware.Steam/data/Steam", "snap/steam/common/.local/share/Steam")


# Steam's binary key-value format: a map is a list of (type, key, value) in the file's order, so that
# what is read is written back the same.
def parse(data: bytes) -> list:
    def cstring(i: int) -> tuple[str, int]:
        j = data.index(b"\0", i)
        return data[i:j].decode("utf-8", errors="surrogateescape"), j + 1

    def read_map(i: int) -> tuple[list, int]:
        items = []
        while True:
            kind = data[i]
            i += 1
            if kind == END:
                return items, i
            key, i = cstring(i)
            if kind == MAP:
                value, i = read_map(i)
            elif kind == STRING:
                value, i = cstring(i)
            elif kind == INT32:
                value = struct.unpack_from("<I", data, i)[0]
                i += 4
            else:
                raise ValueError(f"unknown entry type {kind:#x} at {i - 1}")
            items.append((kind, key, value))

    items, end = read_map(0)
    return items


def dump(items: list) -> bytes:
    out = bytearray()

    def write_map(m: list) -> None:
        for kind, key, value in m:
            out.append(kind)
            out.extend(key.encode("utf-8", errors="surrogateescape") + b"\0")
            if kind == MAP:
                write_map(value)
            elif kind == STRING:
                out.extend(value.encode("utf-8", errors="surrogateescape") + b"\0")
            elif kind == INT32:
                out.extend(struct.pack("<I", value & 0xFFFFFFFF))
        out.append(END)

    write_map(items)
    return bytes(out)


def get(m: list, key: str, default=None):
    """A map's value by key, its case aside (Steam has written AppName and appname)."""
    return next((v for _, k, v in m if k.lower() == key.lower()), default)


def put(m: list, key: str, kind: int, value) -> None:
    for i, (_, k, _v) in enumerate(m):
        if k.lower() == key.lower():
            m[i] = (kind, k, value)
            return
    m.append((kind, key, value))


def shortcut_appid(exe: str, name: str) -> int:
    """The app ID Steam gives a non-Steam game: CRC-32 of its quoted program and its name, top bit set."""
    return (zlib.crc32((exe + name).encode()) & 0xFFFFFFFF) | 0x80000000


def userdata_configs(home: Path | None = None) -> list[Path]:
    """Every Steam account's config folder on this PC (Steam's own install, Flatpak's, Snap's)."""
    home = home or Path.home()
    seen, out = set(), []
    for root in STEAM_ROOTS:
        users = home / root / "userdata"
        try:
            real = users.resolve()
        except OSError:
            continue
        if real in seen or not users.is_dir():
            continue
        seen.add(real)
        for account in sorted(users.iterdir()):
            if account.name.isdigit() and account.name != "0" and (account / "config").is_dir():
                out.append(account / "config")
    return out


def is_ours(entry: list) -> bool:
    exe = str(get(entry, "Exe", ""))
    return get(entry, "AppName", "") == NAME or "valhalla.sh" in exe or "AustralisVI.AppImage" in exe


def find_ours(config: Path) -> tuple[list, list | None]:
    """(the file's top map, AustralisVI's entry or None)."""
    path = config / "shortcuts.vdf"
    top = parse(path.read_bytes()) if path.exists() and path.stat().st_size else [(MAP, "shortcuts", [])]
    shortcuts = get(top, "shortcuts")
    if shortcuts is None:
        shortcuts = []
        top.append((MAP, "shortcuts", shortcuts))
    return top, next((entry for _, _, entry in shortcuts if is_ours(entry)), None)


def state(config: Path, art_dir: Path) -> tuple[int | None, int]:
    """(AustralisVI's app ID in this account, or None; how many of ART are in its grid/)."""
    try:
        _, ours = find_ours(config)
    except (OSError, ValueError):
        return None, 0
    if ours is None:
        return None, 0
    appid = get(ours, "appid")
    grid = config / "grid"
    have = sum(1 for name in ART.values() if any((grid / (name.format(appid=appid) + e)).exists() for e in ART_EXTS))
    return appid, have


def art_files(art_dir: Path) -> dict[str, Path]:
    """The artwork the art folder has: ART's names with any of ART_EXTS."""
    out = {}
    for kind in ART:
        for ext in ART_EXTS:
            if (art_dir / (kind + ext)).is_file():
                out[kind] = art_dir / (kind + ext)
                break
    return out


def add_or_update(config: Path, exe: Path, start_dir: Path, art_dir: Path) -> tuple[int, bool, list[str]]:
    """AustralisVI's shortcut in this account's shortcuts.vdf, starting `exe` in `start_dir` (a new one,
    or the one there brought up to date: every other entry is left as it was), and the art folder's
    artwork in grid/. Returns (app ID, whether it was new, the artwork put in). The file before is kept
    as shortcuts.vdf.australisvi-backup. Steam must not be running."""
    path = config / "shortcuts.vdf"
    top, ours = find_ours(config)
    shortcuts = get(top, "shortcuts")
    quoted_exe, quoted_dir = f'"{exe}"', f'"{start_dir}"'
    new = ours is None
    if new:
        ours = []
        index = max((int(k) for _, k, _ in shortcuts if k.isdigit()), default=-1) + 1
        shortcuts.append((MAP, str(index), ours))
        put(ours, "appid", INT32, shortcut_appid(quoted_exe, NAME))
        put(ours, "AppName", STRING, NAME)
        for key, kind, value in (("icon", STRING, ""), ("ShortcutPath", STRING, ""), ("LaunchOptions", STRING, ""),
                                 ("IsHidden", INT32, 0), ("AllowDesktopConfig", INT32, 1), ("AllowOverlay", INT32, 1),
                                 ("OpenVR", INT32, 0), ("Devkit", INT32, 0), ("DevkitGameID", STRING, ""),
                                 ("DevkitOverrideAppID", INT32, 0), ("LastPlayTime", INT32, 0), ("FlatpakAppID", STRING, ""),
                                 ("tags", MAP, [])):
            put(ours, key, kind, value)
    elif get(ours, "appid") is None:
        # (One added by an older Steam: its ID as Steam works it out, so its artwork is found.)
        put(ours, "appid", INT32, shortcut_appid(str(get(ours, "Exe", quoted_exe)), str(get(ours, "AppName", NAME))))
    put(ours, "Exe", STRING, quoted_exe)
    put(ours, "StartDir", STRING, quoted_dir)
    appid = get(ours, "appid")
    grid = config / "grid"
    grid.mkdir(parents=True, exist_ok=True)
    placed = []
    for kind, src in art_files(art_dir).items():
        name = ART[kind].format(appid=appid)
        for ext in ART_EXTS:  # (one picture a place: an older one of another kind of file goes)
            (grid / (name + ext)).unlink(missing_ok=True)
        dest = grid / (name + src.suffix.lower())
        shutil.copyfile(src, dest)
        placed.append(kind)
        if kind == "icon":
            put(ours, "icon", STRING, str(dest))
    if path.exists():
        shutil.copyfile(path, path.with_name("shortcuts.vdf.australisvi-backup"))
    tmp = path.with_name("shortcuts.vdf.australisvi-new")
    tmp.write_bytes(dump(top))
    tmp.replace(path)
    return appid, new, placed


# Steam itself.
def steam_running(proc: str = "/proc") -> bool:
    for p in Path(proc).iterdir():
        if p.name.isdigit():
            try:
                if (p / "comm").read_text().strip() == "steam":
                    return True
            except OSError:
                pass
    return False


def steam_command() -> list[str] | None:
    if shutil.which("steam"):
        return ["steam"]
    if shutil.which("flatpak") and any((Path.home() / r).is_dir() for r in STEAM_ROOTS if "flatpak" in r or ".var/app" in r):
        return ["flatpak", "run", "com.valvesoftware.Steam"]
    return None


def shutdown(wait_s: float = 40) -> bool:
    """Steam asked to close (as its menu's Exit does); whether it did within `wait_s`."""
    cmd = steam_command()
    if cmd is None:
        return False
    subprocess.Popen(cmd + ["-shutdown"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.time() + wait_s
    while time.time() < end:
        time.sleep(0.5)
        if not steam_running():
            time.sleep(1.5)  # (its last writes)
            return True
    return False


def start() -> None:
    cmd = steam_command()
    if cmd:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def selftest() -> None:
    import tempfile
    # A file as Steam writes it, by hand: one game of the user's own, with tags.
    other = [(INT32, "appid", 0x9A1B2C3D), (STRING, "AppName", "Some Game"), (STRING, "Exe", '"/usr/bin/somegame"'),
             (STRING, "StartDir", '"/usr/bin/"'), (INT32, "LastPlayTime", 1765000000),
             (MAP, "tags", [(STRING, "0", "favorite")])]
    raw = dump([(MAP, "shortcuts", [(MAP, "0", other)])])
    assert raw.startswith(b"\x00shortcuts\x00\x000\x00\x02appid\x00") and raw.endswith(b"\x08\x08\x08\x08")
    assert dump(parse(raw)) == raw, "read and written back the same"
    assert shortcut_appid('"/x/valhalla.sh"', NAME) & 0x80000000
    with tempfile.TemporaryDirectory() as t:
        home = Path(t)
        config = home / ".local/share/Steam/userdata/12345678/config"
        config.mkdir(parents=True)
        (home / ".local/share/Steam/userdata/0/config").mkdir(parents=True)  # (no account)
        (home / ".steam").mkdir()
        (home / ".steam/steam").symlink_to(home / ".local/share/Steam")  # (the same, twice)
        found = userdata_configs(home)
        assert [c.resolve() for c in found] == [config.resolve()], found  # (once, though reached two ways)
        (config / "shortcuts.vdf").write_bytes(raw)
        art = home / "art"
        art.mkdir()
        (art / "capsule.png").write_bytes(b"P")
        (art / "hero.jpg").write_bytes(b"H")
        (art / "icon.png").write_bytes(b"I")
        (art / "notes.txt").write_text("not art")
        exe = home / "AustralisVI/linux/valhalla.sh"
        appid, new, placed = add_or_update(config, exe, exe.parent, art)
        assert new and sorted(placed) == ["capsule", "hero", "icon"], placed
        top = parse((config / "shortcuts.vdf").read_bytes())
        entries = get(top, "shortcuts")
        assert [k for _, k, _ in entries] == ["0", "1"] and get(entries[0][2], "LastPlayTime") == 1765000000
        assert get(get(entries[0][2], "tags"), "0") == "favorite", "the user's own game untouched"
        ours = entries[1][2]
        assert get(ours, "Exe") == f'"{exe}"' and get(ours, "appid") == appid == shortcut_appid(f'"{exe}"', NAME)
        assert (config / f"grid/{appid}p.png").read_bytes() == b"P" and (config / f"grid/{appid}_hero.jpg").exists()
        assert get(ours, "icon") == str(config / f"grid/{appid}_icon.png")
        assert (config / "shortcuts.vdf.australisvi-backup").read_bytes() == raw
        assert state(config, art) == (appid, 3)
        # Again, the clone moved and the hero now a PNG: updated in place, the same ID, no second entry.
        (art / "hero.jpg").unlink()
        (art / "hero.png").write_bytes(b"H2")
        exe2 = home / "Games/AustralisVI/linux/valhalla.sh"
        appid2, new2, _ = add_or_update(config, exe2, exe2.parent, art)
        entries = get(parse((config / "shortcuts.vdf").read_bytes()), "shortcuts")
        assert not new2 and appid2 == appid and len(entries) == 2 and get(entries[1][2], "Exe") == f'"{exe2}"'
        assert (config / f"grid/{appid}_hero.png").read_bytes() == b"H2" and not (config / f"grid/{appid}_hero.jpg").exists()
        # One added by hand from the menu (no "AustralisVI" name, an older one without appid): found and kept.
        hand = [(STRING, "appname", "australisvi"), (STRING, "exe", '"/home/u/AustralisVI/linux/valhalla.sh"')]
        (config / "shortcuts.vdf").write_bytes(dump([(MAP, "shortcuts", [(MAP, "0", other), (MAP, "1", hand)])]))
        appid3, new3, _ = add_or_update(config, exe, exe.parent, art)
        entries = get(parse((config / "shortcuts.vdf").read_bytes()), "shortcuts")
        assert not new3 and len(entries) == 2 and appid3 == shortcut_appid('"/home/u/AustralisVI/linux/valhalla.sh"', "australisvi")
        # No shortcuts.vdf yet (an account that never added one).
        fresh = home / "fresh/config"
        fresh.mkdir(parents=True)
        appid4, new4, _ = add_or_update(fresh, exe, exe.parent, home / "no-art")
        assert new4 and len(get(parse((fresh / "shortcuts.vdf").read_bytes()), "shortcuts")) == 1 and state(fresh, art)[0] == appid4
        proc = home / "proc"
        (proc / "1").mkdir(parents=True)
        (proc / "1/comm").write_text("bash\n")
        assert not steam_running(str(proc))
        (proc / "2").mkdir()
        (proc / "2/comm").write_text("steam\n")
        assert steam_running(str(proc))


if __name__ == "__main__":
    selftest()
    print("steam shortcut selftest ok")
