"""Cloud saves: the game's saves kept in a cloud folder through rclone (Google Drive, OneDrive, Dropbox,
Nextcloud, SFTP… whatever remote rclone has), and brought to every PC that plays.

The launcher syncs at two moments only, never while the game runs: before PLAY (`decide`, then
`download` when the cloud has a newer save) and after the game (`upload` when this PC's changed). It
decides from three lists of files with their hashes ("manifests"): this PC's now, the cloud's now, and
the one both had at the last sync (kept on this PC). From them:

    only the cloud changed      -> download (this PC's files are backed up first)
    only this PC changed        -> upload (the cloud's are moved into its history first)
    both changed                -> a conflict: the player chooses; the other side is kept as a backup
    the same on both            -> nothing

The cloud folder, `<remote>:<folder>/saves/<title>/`:

    current/            the save files
    manifest.json       their hashes, and which PC uploaded them when
    playing.json        a PC that started the game and has not uploaded since
    history/<when>-<pc>/  earlier `current/`s with their manifests (the newest HISTORY_KEEP)

What is synced, of the title's data folder (data/<title>/): `saves/`, the game's save containers, and
`storage/` without `storage/settings/` (the game's own picture and options, which differ from PC to PC).
The rest of it (larp's settings.ini, its logs, temp/) stays this PC's. rclone's own two-way sync (bisync) is not used: its manual warns of data
loss when its limitations are not understood, and these few files need no more than this.

No Qt here: valhalla.py runs it in the background. Tested by `selftest()` against rclone itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

# rclone's filter rules for the title's data folder: the save containers and the storage folder, not the
# game's own per-PC settings in it, nothing else. What they leave out is left alone on both sides.
FILTERS = ("- storage/settings/**", "+ saves/**", "+ storage/**", "- **")
HISTORY_KEEP = 10  # earlier saves kept in the cloud
BACKUPS_KEEP = 10  # this PC's saves kept before a download replaced them
TIMEOUT_S = 120


class CloudError(Exception):
    """rclone failed: no network, the remote's login expired, or another error (its words in it)."""


def folder_parts(folder: str) -> list[str]:
    """A folder in the remote ("Games/Saves/", "/AustralisVI") as its parts, no empty ones; "" is the
    remote's top."""
    return [p for p in folder.replace("\\", "/").split("/") if p and p != "."]


def device_name() -> str:
    return socket.gethostname() or "this PC"


def stamp(t: float | None = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime(t))


def excluded(rel: str) -> bool:
    """Whether a file of the title's data folder (its path in it) is left out (FILTERS)."""
    if rel == "storage/settings" or rel.startswith("storage/settings/"):
        return True
    return not (rel.startswith("saves/") or rel.startswith("storage/"))


def manifest_of(folder: Path) -> dict[str, dict]:
    """The save files in `folder` (relative path: sha256 and size), as FILTERS take them."""
    files: dict[str, dict] = {}
    if not folder.is_dir():
        return files
    for p in sorted(folder.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(folder).as_posix()
        if excluded(rel):
            continue
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        files[rel] = {"sha256": h.hexdigest(), "size": p.stat().st_size}
    return files


def same(a: dict | None, b: dict | None) -> bool:
    """Whether two manifests' files are the same (who uploaded them, and when, aside)."""
    return (a or {}) == (b or {})


class Rclone:
    """The rclone commands used, each a separate run of rclone."""

    def __init__(self, exe: str, config: str | None = None) -> None:
        self.exe, self.config = exe, config

    def run(self, *args: str, stdin: str | None = None, ok_missing: bool = False) -> str:
        cmd = [self.exe, *(["--config", self.config] if self.config else []), *args]
        try:
            done = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise CloudError(f"rclone {args[0]} took longer than {TIMEOUT_S} s (no network?)") from None
        except OSError as e:
            raise CloudError(f"rclone could not start: {e}") from None
        if done.returncode != 0:
            if ok_missing and ("not found" in done.stderr or "doesn't exist" in done.stderr
                               or "directory not found" in done.stderr or done.returncode == 3):
                return ""
            last = [line for line in done.stderr.strip().splitlines() if line.strip()]
            raise CloudError(f"rclone {args[0]}: " + (last[-1] if last else f"exit {done.returncode}"))
        return done.stdout

    def remotes(self) -> list[str]:
        return [r.strip().rstrip(":") for r in self.run("listremotes").splitlines() if r.strip()]

    def read_json(self, path: str) -> dict | None:
        text = self.run("cat", path, ok_missing=True)
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError:
            raise CloudError(f"{path} is not readable JSON") from None

    def write_json(self, path: str, data: dict) -> None:
        self.run("rcat", path, stdin=json.dumps(data, indent=1, sort_keys=True))

    def delete(self, path: str) -> None:
        self.run("deletefile", path, ok_missing=True)

    def dirs(self, path: str) -> list[str]:
        return sorted(d.rstrip("/") for d in self.run("lsf", "--dirs-only", path, ok_missing=True).splitlines() if d.strip())

    def sync(self, src: str, dst: str) -> None:
        """`dst` made like `src` as FILTERS take them; what they leave out is left alone on both sides."""
        self.run("sync", src, dst, *[a for f in FILTERS for a in ("--filter", f)], "--create-empty-src-dirs")

    def move(self, src: str, dst: str) -> None:
        self.run("moveto", src, dst)

    def purge(self, path: str) -> None:
        self.run("purge", path, ok_missing=True)


def find_rclone(extra_dirs: list[Path] | None = None) -> str | None:
    """rclone on PATH or in ~/.local/bin (where SteamOS keeps programs of the user's own)."""
    dirs = [str(d) for d in (extra_dirs or [Path.home() / ".local" / "bin"])]
    return shutil.which("rclone", path=os.pathsep.join(dirs + [os.environ.get("PATH", "")]))


@dataclass
class Decision:
    """What to do before PLAY (or at Sync now)."""
    action: str  # "nothing", "download", "upload" or "conflict"
    local: dict
    remote: dict | None  # the cloud's manifest (with device and time), None when it has no save yet
    playing_elsewhere: dict | None = None  # playing.json of another PC
    first: bool = False  # no sync on this PC before


class CloudSaves:
    def __init__(self, rclone: Rclone, remote: str, folder: str, title: str, storage: Path, state_dir: Path,
                 device: str | None = None) -> None:
        self.rc = rclone
        self.root = f"{remote}:" + "/".join(folder_parts(folder) + ["saves", title])
        self.storage = storage
        # This PC's memory of the last sync, one per remote and folder (another folder is another cloud).
        folder_key = "/".join(folder_parts(folder))
        suffix = "" if folder_key == "AustralisVI" else "-" + hashlib.sha1(folder_key.encode()).hexdigest()[:10]
        self.state_file = state_dir / f"cloud-{remote}{suffix}.json"
        self.backups = state_dir / "cloud-backups"
        self.device = device or device_name()

    # This PC's memory of the last sync.
    def state(self) -> dict:
        try:
            return json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            return {}

    def remember(self, manifest: dict, **more: object) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = {**self.state(), "base": manifest.get("files", {}), "synced": time.time(),
                "from": manifest.get("device"), "uploaded": manifest.get("time"), "pending": False, **more}
        new = self.state_file.with_suffix(".new")
        new.write_text(json.dumps(data, indent=1, sort_keys=True))
        new.replace(self.state_file)

    def mark_pending(self) -> None:
        """An upload that failed (offline): said by the launcher until a sync goes through."""
        if "base" in self.state():
            self.state_file.write_text(json.dumps({**self.state(), "pending": True}, indent=1, sort_keys=True))

    def remote_manifest(self) -> dict | None:
        return self.rc.read_json(f"{self.root}/manifest.json")

    def decide(self) -> Decision:
        local = manifest_of(self.storage)
        remote = self.remote_manifest()
        playing = self.rc.read_json(f"{self.root}/playing.json")
        elsewhere = playing if playing and playing.get("device") != self.device else None
        st = self.state()
        base = st.get("base")
        first = "base" not in st
        if remote is None:
            return Decision("upload" if local else "nothing", local, None, elsewhere, first)
        theirs = remote.get("files", {})
        if same(local, theirs):
            if not same(base, theirs):
                self.remember(remote)  # the same files on both: nothing to move
            return Decision("nothing", local, remote, elsewhere, first)
        if first:
            # This PC has not synced before: the cloud's, unless this PC has saves of its own.
            return Decision("download" if not local else "conflict", local, remote, elsewhere, True)
        local_changed, remote_changed = not same(local, base), not same(theirs, base)
        if remote_changed and not local_changed:
            return Decision("download", local, remote, elsewhere)
        if local_changed and not remote_changed:
            return Decision("upload", local, remote, elsewhere)
        return Decision("conflict", local, remote, elsewhere)

    def download(self) -> dict:
        """The cloud's save onto this PC; this PC's files backed up first. The cloud's manifest."""
        remote = self.remote_manifest()
        if remote is None:
            raise CloudError("the cloud has no save to download")
        self.backup_local("before-download")
        self.storage.mkdir(parents=True, exist_ok=True)
        self.rc.sync(f"{self.root}/current", str(self.storage))
        got = manifest_of(self.storage)
        if not same(got, remote.get("files")):
            raise CloudError("the downloaded files do not match the cloud's list of them (an upload in between?)")
        self.remember(remote)
        return remote

    def upload(self, force: bool = False) -> dict:
        """This PC's save into the cloud; the cloud's before it moved into its history. Unless `force`, it
        stops (CloudError) when the cloud changed since this PC's last sync, rather than overwrite that."""
        local = manifest_of(self.storage)
        remote = self.remote_manifest()
        base = self.state().get("base")
        if remote is not None and not force and not same(remote.get("files"), base):
            raise CloudError("the cloud's save changed since this PC last synced (played elsewhere): not overwritten")
        if remote is not None:
            # (A move on the remote's side: nothing is downloaded or uploaded for it.)
            when = stamp(remote.get("time_unix"))
            entry = f"{self.root}/history/{when}-{remote.get('device', 'unknown')}"
            self.rc.move(f"{self.root}/current", f"{entry}/current")
            self.rc.move(f"{self.root}/manifest.json", f"{entry}/manifest.json")
        self.rc.sync(str(self.storage), f"{self.root}/current")
        now = time.time()
        manifest = {"files": local, "device": self.device, "time": time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(now)),
                    "time_unix": now, "app": "AustralisVI"}
        self.rc.write_json(f"{self.root}/manifest.json", manifest)
        self.prune_history()
        self.remember(manifest)
        return manifest

    def resolve(self, keep: str) -> dict:
        """A conflict decided: "local" uploads this PC's (the cloud's into the history), "cloud"
        downloads the cloud's (this PC's into its backups, and into the cloud's history too, so the
        other PCs can get it back)."""
        if keep == "local":
            return self.upload(force=True)
        if keep != "cloud":
            raise ValueError(keep)
        local = manifest_of(self.storage)
        if local:
            entry = f"{self.root}/history/{stamp()}-{self.device}-not-kept"
            self.rc.sync(str(self.storage), f"{entry}/current")
            self.rc.write_json(f"{entry}/manifest.json", {"files": local, "device": self.device,
                                                          "time": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "time_unix": time.time()})
        return self.download()

    # The playing mark: another PC that starts sees this one has not uploaded yet.
    def mark_playing(self) -> None:
        self.rc.write_json(f"{self.root}/playing.json", {"device": self.device, "since": time.strftime("%Y-%m-%d %H:%M %Z"),
                                                         "since_unix": time.time()})

    def clear_playing(self) -> None:
        playing = self.rc.read_json(f"{self.root}/playing.json")
        if playing and playing.get("device") == self.device:
            self.rc.delete(f"{self.root}/playing.json")

    # History.
    def history(self) -> list[str]:
        """The cloud's earlier saves, newest first ("20261214-201455-SteamTower")."""
        return sorted(self.rc.dirs(f"{self.root}/history"), reverse=True)

    def prune_history(self) -> None:
        for old in self.history()[HISTORY_KEEP:]:
            self.rc.purge(f"{self.root}/history/{old}")

    def restore(self, entry: str) -> dict:
        """An earlier save back as the current one, on this PC and in the cloud (the one it replaces
        goes into the history as any other)."""
        manifest = self.rc.read_json(f"{self.root}/history/{entry}/manifest.json")
        if manifest is None:
            raise CloudError(f"no such earlier save: {entry}")
        self.backup_local("before-restore")
        self.rc.sync(f"{self.root}/history/{entry}/current", str(self.storage))
        self.remember(self.remote_manifest() or {"files": {}})  # (so the upload is not seen as a conflict)
        return self.upload(force=True)

    def backup_local(self, why: str) -> Path | None:
        """This PC's save files copied aside, before they are replaced (the newest BACKUPS_KEEP kept)."""
        files = [p for p in self.storage.rglob("*") if p.is_file() and not excluded(p.relative_to(self.storage).as_posix())] \
            if self.storage.is_dir() else []
        if not files:
            return None
        dest = self.backups / f"{stamp()}-{why}"
        for p in files:
            target = dest / p.relative_to(self.storage)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
        for old in sorted((d for d in self.backups.iterdir() if d.is_dir()), reverse=True)[BACKUPS_KEEP:]:
            shutil.rmtree(old, ignore_errors=True)
        return dest


def selftest(exe: str | None = None) -> None:
    """Two PCs and a cloud, the cloud a local folder rclone writes to as to any remote."""
    import tempfile
    exe = exe or find_rclone()
    assert exe, "rclone is needed for the cloud saves' test"
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        conf = t / "rclone.conf"
        conf.write_text(f"[cloud]\ntype = alias\nremote = {t / 'drive'}\n")
        (t / "drive").mkdir()
        rc = Rclone(exe, str(conf))
        assert rc.remotes() == ["cloud"]

        def pc(name: str) -> CloudSaves:
            storage = t / name / "7952987A"  # the title's data folder
            (storage / "storage" / "settings").mkdir(parents=True, exist_ok=True)
            (storage / "storage" / "settings" / "settings.xml").write_text(f"<{name}'s own picture settings/>")
            (storage / "saves").mkdir(exist_ok=True)
            (storage / "settings.ini").write_text(f"; {name}'s larp settings\n")
            return CloudSaves(rc, "cloud", "AustralisVI", "7952987A", storage, t / name / "state", device=name)

        tower, deck = pc("SteamTower"), pc("Deck")
        assert tower.decide().action == "nothing", "no saves anywhere"
        # The tower saves and uploads; the cloud has it, without the tower's settings.
        (tower.storage / "saves/slot0.sav").write_bytes(b"tower 1")
        d = tower.decide()
        assert d.action == "upload" and d.remote is None
        tower.mark_playing()
        assert deck.decide().playing_elsewhere["device"] == "SteamTower"
        tower.upload()
        tower.clear_playing()
        assert (t / "drive/AustralisVI/saves/7952987A/current/saves/slot0.sav").read_bytes() == b"tower 1"
        assert not (t / "drive/AustralisVI/saves/7952987A/current/storage/settings").exists()
        assert not (t / "drive/AustralisVI/saves/7952987A/current/settings.ini").exists()
        assert tower.decide().action == "nothing" and deck.decide().playing_elsewhere is None
        # The Deck, first time, no saves of its own: downloads; its settings stay its own.
        d = deck.decide()
        assert d.action == "download" and d.first
        deck.download()
        assert (deck.storage / "saves/slot0.sav").read_bytes() == b"tower 1"
        assert "Deck's own" in (deck.storage / "storage/settings/settings.xml").read_text()
        # The Deck plays on and uploads; the tower then downloads it (its old file backed up).
        (deck.storage / "saves/slot0.sav").write_bytes(b"deck 2")
        (deck.storage / "saves/slot1.sav").write_bytes(b"deck new slot")
        assert deck.decide().action == "upload"
        deck.upload()
        assert tower.decide().action == "download"
        tower.download()
        assert (tower.storage / "saves/slot0.sav").read_bytes() == b"deck 2" and (tower.storage / "saves/slot1.sav").exists()
        assert "SteamTower's own" in (tower.storage / "storage/settings/settings.xml").read_text()
        backups = list((t / "SteamTower/state/cloud-backups").iterdir())
        assert len(backups) == 1 and (backups[0] / "saves/slot0.sav").read_bytes() == b"tower 1"
        assert len(tower.history()) == 1, tower.history()
        # Both play without syncing: a conflict, and an upload that would overwrite is refused.
        (tower.storage / "saves/slot0.sav").write_bytes(b"tower 3")
        (deck.storage / "saves/slot0.sav").write_bytes(b"deck 3")
        deck.upload()
        assert tower.decide().action == "conflict"
        try:
            tower.upload()
            raise AssertionError("an upload over another PC's newer save went through")
        except CloudError as e:
            assert "changed since" in str(e)
        # Kept: the cloud's. The tower's goes into the cloud's history, so it is not lost.
        tower.resolve("cloud")
        assert (tower.storage / "saves/slot0.sav").read_bytes() == b"deck 3"
        assert any(h.endswith("SteamTower-not-kept") for h in tower.history()), tower.history()
        assert tower.decide().action == "nothing" and deck.decide().action == "nothing"
        # A conflict kept the other way.
        (tower.storage / "saves/slot0.sav").write_bytes(b"tower 4")
        (deck.storage / "saves/slot0.sav").write_bytes(b"deck 4")
        deck.upload()
        tower.resolve("local")
        assert deck.decide().action == "download"
        deck.download()
        assert (deck.storage / "saves/slot0.sav").read_bytes() == b"tower 4"
        # An earlier save back.
        entry = next(h for h in tower.history() if "not-kept" not in h)
        tower.restore(entry)
        assert deck.decide().action == "download"
        # A deleted save file is deleted on the other PC too (it is the save as it is).
        (tower.storage / "saves/slot1.sav").unlink()
        tower.upload()
        deck.download()
        assert not (deck.storage / "saves/slot1.sav").exists()
        # History is pruned to HISTORY_KEEP.
        for i in range(HISTORY_KEEP + 2):
            (tower.storage / "saves/slot0.sav").write_bytes(b"x%d" % i)
            tower.upload()
            time.sleep(1.05)  # (entries are named by the second)
        assert len(tower.history()) == HISTORY_KEEP, len(tower.history())
        # Another folder is another cloud: its own memory of the last sync, its own files.
        other = CloudSaves(rc, "cloud", "/Games/Saves/", "7952987A", tower.storage, t / "SteamTower" / "state", device="SteamTower")
        assert other.root == "cloud:Games/Saves/saves/7952987A" and other.state_file != tower.state_file
        assert other.decide().action == "upload"
        other.upload()
        assert (t / "drive/Games/Saves/saves/7952987A/current/saves/slot0.sav").exists() and tower.decide().action == "nothing"
        top = CloudSaves(rc, "cloud", "", "7952987A", tower.storage, t / "SteamTower" / "state", device="SteamTower")
        assert top.root == "cloud:saves/7952987A"
        assert rc.dirs("cloud:") == ["AustralisVI", "Games"], rc.dirs("cloud:")
        # rclone failing (no such remote) is a CloudError, not a crash.
        bad = CloudSaves(rc, "nowhere", "AustralisVI", "7952987A", tower.storage, t / "x", device="x")
        try:
            bad.decide()
            raise AssertionError("no error from a missing remote")
        except CloudError:
            pass
        assert excluded("storage/settings/settings.xml") and excluded("storage/settings") and not excluded("storage/settingsX.sav")
        assert not excluded("saves/0009/x/SARC0000~a/v1/0") and excluded("settings.ini") and excluded("temp/x.dmp")
        assert "SteamTower's larp" in (tower.storage / "settings.ini").read_text()  # never synced


if __name__ == "__main__":
    selftest()
    print("cloud saves selftest ok")
