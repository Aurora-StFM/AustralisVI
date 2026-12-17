"""Optional graphics DLLs (DLSS, Streamline, FSR, XeSS, ...) that larp builds load from a folder, downloaded
once into ~/.local/share/australisvi/dlls/ and given to every runner that has none of its own.

The list, its sources and every SHA-256 are VODKA's (skuza-oss/vodka, launcher/src-tauri/src/runtimes.rs,
GPL-3.0 like AustralisVI), so a DLL here is byte for byte the one VODKA's launcher installs: each file comes
from its maker's own release (NVIDIA, AMD, Intel, libsdl) or the project that made it, and is checked
against its pin before it is put in place. A pinned archive is checked as a whole too. Nothing is run.

Each package's folder is given to the runner as the variable larp reads (LARP_DLSS_PATH,
LARP_STREAMLINE_DIR, ...): `env_for`. Windows-only packages of VODKA's (the Agility SDK, DLSS 5 neural
rendering) are left out.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

MAX_DOWNLOAD = 512 * 1024 * 1024
MAX_MEMBER = 192 * 1024 * 1024
NVIDIA_DLSS = "https://github.com/NVIDIA/DLSS/raw/9981c6350dc58c0ce21f024fd65e31e851c31689/lib/Windows_x86_64/rel"
AMD_FSR = ("https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/raw/7539ae8b6568ad29ed78a753404351daf3b5cca7"
           "/Kits/FidelityFX/signedbin")


@dataclass(frozen=True)
class Member:
    name: str  # where it goes, in the package's folder
    in_archive: str  # its path in the archive ("" for a file downloaded by itself)
    sha256: str


@dataclass(frozen=True)
class Package:
    id: str
    title: str
    detail: str
    folder: str
    members: tuple[Member, ...]
    base: str = ""  # files downloaded one by one: base/name
    archive: str = ""  # or one archive (a zip) holding them
    pin: str = ""  # the archive's own SHA-256, when known
    env: str = ""  # the variable its folder (or file) is given to a runner as
    marker: str = ""  # the file that says a runner has this package of its own
    vendor: str = ""  # "nvidia" / "amd" / "intel": shown first for that card; "" any
    file_env: bool = False  # env names a file of it (marker), not its folder

    @property
    def size_note(self) -> str:
        return {"streamline": "about 300 MB download", "xess": "about 200 MB download",
                "dlss-int8": "about 250 MB download"}.get(self.id, "")


PACKAGES: tuple[Package, ...] = (
    Package("dlss", "NVIDIA DLSS 310.9.16", "DLSS upscaling for GeForce RTX.", "dlss",
            (Member("nvngx_dlss.dll", "", "d00b5b0ab29c3ca101b70c3a5ecb3a01b7ef33766a3383a28a18623083e6123e"),),
            base=NVIDIA_DLSS, env="LARP_DLSS_PATH", marker="nvngx_dlss.dll", vendor="nvidia"),
    Package("dlss-rr", "NVIDIA DLSS Ray Reconstruction 310.9.16",
            "Reduces noise in reflections and lighting on RTX cards. Goes beside DLSS.", "dlss",
            (Member("nvngx_dlssd.dll", "", "b49435ae346f227feafe7bbe937d88277ea0ee7323975ec06488f377fdb46cee"),),
            base=NVIDIA_DLSS, vendor="nvidia"),
    Package("dlss-latewarp", "NVIDIA Reflex 2 Frame Warp 310.7",
            "Reduces camera input latency on RTX cards (optional). Goes beside DLSS.", "dlss",
            (Member("nvngx_latewarp.dll", "", "4cd075c1602458f731480db39c8c84965fb15c36e77c5ecc3304a6c199a893d2"),),
            base="https://github.com/skuza-oss/vodka-runtimes/releases/download/latewarp-310.7", vendor="nvidia"),
    Package("streamline", "NVIDIA Streamline 2.14.16", "DLSS frame generation and NVIDIA Reflex.", "streamline", (
        Member("sl.interposer.dll", "bin/x64/sl.interposer.dll",
               "b1d7395aebd7b9722841d64dcf7433680020b6a8e421f851c16d5ba0c2182edf"),
        Member("sl.common.dll", "bin/x64/sl.common.dll", "38eea3b4209afc455636ea372b5933d65fcc13becec6c84d101dcfc4d8648f75"),
        Member("sl.dlss_g.dll", "bin/x64/sl.dlss_g.dll", "3ed9538df724993bea8a050195a6a78b9c8c8a566d5b05ade477aab3c390e90f"),
        Member("sl.reflex.dll", "bin/x64/sl.reflex.dll", "443577e869352436ff7ec8f4d9c90418d3e95368436ce219261e0f4f07a38122"),
        Member("sl.pcl.dll", "bin/x64/sl.pcl.dll", "5698c38e722318681f215c9fe68e45b9bedd51378acc699d8eee26e961e57770"),
        Member("nvngx_dlssg.dll", "bin/x64/nvngx_dlssg.dll",
               "8d59d49b36410dd6b62fef2503a5871d347415bd85d943fa0848563a95dd50c7"),
    ), archive="https://github.com/NVIDIA-RTX/Streamline/releases/download/v2.14.16/streamline-sdk-v2.14.16.zip",
            pin="32041e51db0cab709a271b72a352281b690c2abbd669a827809401a5dd23956b",
            env="LARP_STREAMLINE_DIR", marker="sl.interposer.dll", vendor="nvidia"),
    Package("mfg", "Universal MFG-Unlocker 1.7.3",
            "DLSS frame generation on RTX 20, 30 and 40 series cards (with Streamline).", "mfg",
            (Member("MFGUnlocker.dll", "MFGUnlocker.dll", "ae31d1d40ad47c017e7a61c94b40ee828475ebc544bf4a84711c70b7fa46db7c"),),
            archive="https://github.com/dashdogy/MFG-Unlocker/releases/download/v1.7.3/MFGUnlocker-v1.7.3.zip",
            pin="004a22747fd00aa0ea906b5d9a6f2f7ef35578631b7f3849da73cba811cd1222",
            env="LARP_MFG_UNLOCKER", marker="MFGUnlocker.dll", vendor="nvidia", file_env=True),
    Package("dlss-int8", "DLSS INT8 Accelerator 0.4.3-bugfix2",
            "Speeds up DLSS on RTX 20 and 30 series cards. Used once you set LARP_DLSS_INT8 in the runner's switches.",
            "dlss-int8", (
                Member("dlssg_sm86.dll", "version.dll", "898190fe1521027cd6b3a2a881a2558a993be7dbf9c94ec90c6128e36f634a56"),
                Member("dlssg_sm86/backend/sm86_backend.dll", "dlssg_sm86/backend/sm86_backend.dll",
                       "2e73ff16db16cf75bd9aecfdbe918520c112db4595572602bab0be311e472fdb"),
                Member("dlssg_sm86/kernels/fg_kernels.dll", "dlssg_sm86/kernels/fg_kernels.dll",
                       "1b98a185873edefbfac0fbc2874b1da85289b84c963d340f87c7cc5e7eaff7b3"),
                Member("dlssg_sm86/runtime/nvngx_dlssg.dll", "dlssg_sm86/runtime/nvngx_dlssg.dll",
                       "cadee1aa6db3907babdc3285da2aebc4553d92b89c38ba3eae8abd8bba1bea72"),
                Member("dlssg_sm86/sr/nvngx_dlss.dll", "dlssg_sm86/sr/nvngx_dlss.dll",
                       "858ccff96360c3098db9264cd6f13d04a027e09b6ce7ad5bbc297570e824b4f2"),
                Member("dlssg_sm86/sr/sr_kernels.dll", "dlssg_sm86/sr/sr_kernels.dll",
                       "da77fb2ee39137145545511b68a179c85942b32615ddc615dcc4807a9c48801c"),
                Member("dlssg_sm86/rr/nvngx_dlssd.dll", "dlssg_sm86/rr/nvngx_dlssd.dll",
                       "8be37e0da7a04852a84e45315f7d231ca59a3c3c71f6b4ea9680e883966b3cbf"),
                Member("dlssg_sm86/rr/rr_kernels.dll", "dlssg_sm86/rr/rr_kernels.dll",
                       "66450c1e516c8341323adb95eb4b872b8165ee6bec0edc0c7919368c94d4cc7a"),
                Member("THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt",
                       "4963071aad4988b4b2323a35eb36ae0fbb23faba3d50be03cf0d85313f5206b9"),
            ), archive="https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3-bugfix2/dlssg-release-0.4.3-bugfix2-x64.zip",
            pin="032735c063d372d52961ca4583d449fa2f800be74d5d6373da3ee9b574bc0860",
            env="LARP_DLSS_INT8_DIR", marker="dlssg_sm86.dll", vendor="nvidia"),
    Package("fsr", "AMD FidelityFX 2.4.0", "FSR upscaling and 2× frame generation (any card).", "fsr", (
        Member("amd_fidelityfx_loader_dx12.dll", "", "e2191d3c0828be45eb8affd4e3ec0378f2293adc345b772a7170edcf3b021ecb"),
        Member("amd_fidelityfx_upscaler_dx12.dll", "", "aad4fccccb29084a655f9a4f9f613bd22c8c03fb4a0f8840148cc6543b4ccace"),
        Member("amd_fidelityfx_framegeneration_dx12.dll", "",
               "e6843252f58b0341a0d80f6a20bc0d840643ee95bc48c22cac08745344577bb6"),
    ), base=AMD_FSR, env="LARP_FSR_PATH", marker="amd_fidelityfx_loader_dx12.dll", vendor="amd"),
    Package("xess", "Intel XeSS 3.0.2", "XeSS upscaling and frame generation (any card).", "xess", (
        Member("libxess.dll", "bin/libxess.dll", "251659dd84a3e84de67c886a4186e01f3eca49b00641906fe38bb6b807e5d5b7"),
        Member("libxess_fg.dll", "bin/libxess_fg.dll", "ec5e0c65e075570c6ede72618bb666d0be0c2e10b2ea9762c0fe8cb8e375ab27"),
        Member("libxell.dll", "bin/libxell.dll", "d2030dcd694fda8f2ec7e044b13e6db8f0b56d4ba9113a5efad334e3f3ded8c7"),
        Member("LICENSE.txt", "LICENSE.txt", "784be42c39a4a4d03cf85d88e15e59d75828fca773ce45b8dbfffbd7eaf208df"),
    ), archive="https://github.com/intel/xess/releases/download/v3.0.2/XeSS_SDK_3.0.2.zip",
            pin="88b8a373f30e33f3558a77a93e634f11b8132fc3047ea1a8edeead32b8471990",
            env="LARP_XESS_PATH", marker="libxess.dll", vendor="intel"),
    Package("sdl", "SDL3 3.4.20", "Controller support through SDL (VODKA).", "sdl", (
        Member("SDL3.dll", "SDL3.dll", "66844F10251CC1C10619ED5D8E4E3224F564900EE6D69BA87D63DE782ADDAE40"),
        Member("sdl3-license.txt", "LICENSE.txt", "1c040b8271b37e5076359f8fd54240e371114112924d2df81ef87c7d6a1dfdfd"),
    ), archive="https://github.com/libsdl-org/SDL/releases/download/release-3.4.20/SDL3-3.4.20-win32-x64.zip",
            env="LARP_SDL_PATH", marker="SDL3.dll"),
)

BY_ID = {p.id: p for p in PACKAGES}


@dataclass
class Status:
    package: Package
    state: str  # "verified", "changed" (there, but not the pinned file) or "missing"
    missing: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)


_hashes: dict[tuple, str] = {}


def sha256_of(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _hashes:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _hashes[key] = h.hexdigest()
    return _hashes[key]


def status(root: Path, p: Package) -> Status:
    out = Status(p, "verified")
    for m in p.members:
        f = root / p.folder / m.name
        if not f.is_file():
            out.missing.append(m.name)
        else:
            try:
                ok = sha256_of(f).lower() == m.sha256.lower()
            except OSError:
                ok = False
            if not ok:
                out.changed.append(m.name)
    out.state = "missing" if out.missing else "changed" if out.changed else "verified"
    return out


def statuses(root: Path) -> list[Status]:
    return [status(root, p) for p in PACKAGES]


Progress = Callable[[str, int, "int | None"], None]


def _fetch(url: str, into: Path, limit: int, progress: Progress | None, what: str) -> Path:
    """`url` downloaded into a file in `into`, at most `limit` bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": "AustralisVI"})
    fd, name = tempfile.mkstemp(dir=into, prefix=".download-")
    out = Path(name)
    try:
        with urllib.request.urlopen(req, timeout=60) as r, os.fdopen(fd, "wb") as f:
            total = r.length
            if total is not None and total > limit:
                raise ValueError(f"{what} is larger than the download limit")
            done = 0
            while chunk := r.read(256 * 1024):
                done += len(chunk)
                if done > limit:
                    raise ValueError(f"{what} is larger than the download limit")
                f.write(chunk)
                if progress:
                    progress(what, done, total)
        return out
    except BaseException:
        out.unlink(missing_ok=True)
        raise


def _check(data_sha: str, expected: str, what: str) -> None:
    if data_sha.lower() != expected.lower():
        raise ValueError(f"SHA-256 of {what} is not the pinned one (expected {expected}, got {data_sha}): not installed")


def install(root: Path, p: Package, progress: Progress | None = None) -> None:
    """Downloads `p`, checks every file (and a pinned archive) against its SHA-256 and only then puts the
    files in place, all of them or none. Files already verified are kept."""
    folder = root / p.folder
    folder.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Member, Path]] = []
    try:
        if p.archive:
            zipped = _fetch(p.archive, folder, MAX_DOWNLOAD, progress, p.archive.rsplit("/", 1)[-1])
            staged.append((Member(".archive", "", ""), zipped))
            if p.pin:
                _check(sha256_of(zipped), p.pin, "the archive")
            with zipfile.ZipFile(zipped) as z:
                for m in p.members:
                    try:
                        info = z.getinfo(m.in_archive)
                    except KeyError:
                        raise ValueError(f"{m.in_archive} is not in the archive") from None
                    if info.file_size > MAX_MEMBER:
                        raise ValueError(f"{m.name} is larger than the file limit")
                    fd, name = tempfile.mkstemp(dir=folder, prefix=".staged-")
                    with os.fdopen(fd, "wb") as f, z.open(info) as src:
                        shutil.copyfileobj(src, f)
                    staged.append((m, Path(name)))
                    _check(sha256_of(Path(name)), m.sha256, m.name)
        else:
            for m in p.members:
                f = _fetch(f"{p.base}/{m.name}", folder, MAX_MEMBER, progress, m.name)
                staged.append((m, f))
                _check(sha256_of(f), m.sha256, m.name)
        for m, f in staged:
            if m.name == ".archive":
                continue
            dest = folder / m.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(f, dest)
    finally:
        for _m, f in staged:
            Path(f).unlink(missing_ok=True)


def remove(root: Path, p: Package) -> None:
    """`p`'s files (not the folder's other files: DLSS's folder holds three packages)."""
    for m in p.members:
        (root / p.folder / m.name).unlink(missing_ok=True)
    for d in sorted({(root / p.folder / m.name).parent for m in p.members}, key=lambda d: -len(d.parts)):
        try:
            d.rmdir()  # only when empty
        except OSError:
            pass


def wine_path(path: Path) -> str:
    return "Z:" + str(path).replace("/", "\\")


def env_for(root: Path, has_own: Callable[[Package], bool], windows_paths: bool) -> dict[str, str]:
    """The variables for the verified packages a runner has none of its own of. `windows_paths`: as
    Z:\\... (a runner whose run.sh passes them on as they are: larpcity/larp's); else Linux paths
    (VODKA's run.sh maps them itself). The MFG-Unlocker only with Streamline beside it, as VODKA does."""
    out: dict[str, str] = {}
    for p in PACKAGES:
        if not p.env or has_own(p) or status(root, p).state != "verified":
            continue
        target = root / p.folder / p.marker if p.file_env else root / p.folder
        out[p.env] = wine_path(target) if windows_paths else str(target)
    if "LARP_STREAMLINE_DIR" not in out and not any(has_own(p) for p in PACKAGES if p.id == "streamline"):
        out.pop("LARP_MFG_UNLOCKER", None)
    return out


if __name__ == "__main__":  # selftest: offline, with a local archive and files standing in for the downloads
    import hashlib as _h
    import http.server
    import threading

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        served = d / "served"
        served.mkdir()
        dll = b"MZ fake dlss"
        (served / "nvngx_dlss.dll").write_bytes(dll)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("bin/x64/sl.interposer.dll", b"interposer")
            z.writestr("bin/x64/other.dll", b"x")
        (served / "sl.zip").write_bytes(buf.getvalue())
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(served), **k)  # noqa: E731
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        sha = lambda b: _h.sha256(b).hexdigest()  # noqa: E731
        dl = Package("dlss", "DLSS", "", "dlss", (Member("nvngx_dlss.dll", "", sha(dll)),), base=url,
                     env="LARP_DLSS_PATH", marker="nvngx_dlss.dll")
        sl = Package("streamline", "SL", "", "streamline", (Member("sl.interposer.dll", "bin/x64/sl.interposer.dll",
                     sha(b"interposer")),), archive=url + "/sl.zip", pin=sha(buf.getvalue()),
                     env="LARP_STREAMLINE_DIR", marker="sl.interposer.dll")
        bad = Package("bad", "Bad", "", "dlss", (Member("nvngx_dlss.dll", "", "00" * 32),), base=url)
        root = d / "dlls"
        seen = []
        assert status(root, dl).state == "missing"
        install(root, dl, lambda what, n, total: seen.append((what, n, total)))
        assert status(root, dl).state == "verified" and seen[-1] == ("nvngx_dlss.dll", len(dll), len(dll))
        install(root, sl)
        assert status(root, sl).state == "verified" and not (root / "streamline/other.dll").exists()
        assert not [f for f in root.rglob(".*") if f.is_file()], list(root.rglob(".*"))
        # A wrong hash: refused, nothing changed, nothing left behind.
        (root / "dlss/nvngx_dlss.dll").write_bytes(b"other")
        try:
            install(root, bad)
        except ValueError as e:
            assert "not the pinned one" in str(e)
        else:
            raise AssertionError("a wrong hash is refused")
        assert (root / "dlss/nvngx_dlss.dll").read_bytes() == b"other" and status(root, dl).state == "changed"
        assert not [f for f in (root / "dlss").iterdir() if f.name.startswith(".")]
        bad_pin = Package("sl2", "SL", "", "sl2", sl.members, archive=url + "/sl.zip", pin="11" * 32)
        try:
            install(root, bad_pin)
        except ValueError:
            pass
        else:
            raise AssertionError("a wrong archive pin is refused")
        install(root, dl)
        # env_for, with the real list replaced by these two.
        real = PACKAGES
        PACKAGES = (dl, sl)  # noqa: F811 (the selftest's own list)
        env = env_for(root, lambda p: False, windows_paths=False)
        assert env == {"LARP_DLSS_PATH": str(root / "dlss"), "LARP_STREAMLINE_DIR": str(root / "streamline")}, env
        env = env_for(root, lambda p: p.id == "dlss", windows_paths=True)
        assert env == {"LARP_STREAMLINE_DIR": "Z:" + str(root / "streamline").replace("/", "\\")}, env
        remove(root, sl)
        assert not (root / "streamline").exists() and status(root, sl).state == "missing"
        PACKAGES = real
        srv.shutdown()
    # The real list: every pin is a SHA-256, ids unique, every env'd package has a marker among its files.
    assert len(BY_ID) == len(PACKAGES)
    for p in PACKAGES:
        assert bool(p.base) != bool(p.archive), p.id
        for m in p.members:
            assert len(m.sha256) == 64 and int(m.sha256, 16) >= 0, (p.id, m.name)
        assert not p.env or p.marker in {m.name for m in p.members}, p.id
    print("dlls selftest ok")
