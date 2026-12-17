"""TOOLS, Graphics DLLs, in a fake home with a local server standing in for the downloads: "Get them"
downloads the ones for this card and checks them; a VODKA runner gets them as Linux paths, a LarpCity
release as Z:\\ paths, except what it has of its own; Remove takes them away.
QT_QPA_PLATFORM=offscreen python3 test_dlls.py"""
import hashlib, http.server, os, runpy, tempfile, threading, time
from pathlib import Path
home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
served = home / "served"; served.mkdir()
files = {"nvngx_dlss.dll": b"MZ dlss", "nvngx_dlssd.dll": b"MZ rr", "amd_fidelityfx_loader_dx12.dll": b"MZ fsr"}
for name, data in files.items(): (served / name).write_bytes(data)
http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(served), **k))
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"

vk = home / "Downloads/vodka"; (vk / "linux").mkdir(parents=True)
(vk / "vodka.exe").write_text("x"); (vk / "linux/run.sh").write_text("x"); (vk / "linux/common.sh").write_text("# VODKA\n")
rel = home / "Games/LarpCity/Larp"; (rel / "linux").mkdir(parents=True); (rel / "bin/fsr").mkdir(parents=True)
for f in ("bin/larp.exe", "linux/common.sh", "linux/run.sh", "bin/fsr/amd_fidelityfx_loader_dx12.dll"): (rel / f).write_text("x")

from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
import sys; sys.path.insert(0, str(Path(__file__).parent))
import dlls
sha = lambda b: hashlib.sha256(b).hexdigest()
D = dlls.Package
fake = (
    D("dlss", "NVIDIA DLSS", "x", "dlss", (dlls.Member("nvngx_dlss.dll", "", sha(files["nvngx_dlss.dll"])),), base=url,
      env="LARP_DLSS_PATH", marker="nvngx_dlss.dll", vendor="nvidia"),
    D("dlss-rr", "Ray Reconstruction", "x", "dlss", (dlls.Member("nvngx_dlssd.dll", "", sha(files["nvngx_dlssd.dll"])),),
      base=url, vendor="nvidia"),
    D("streamline", "Streamline", "x", "streamline", (dlls.Member("sl.interposer.dll", "", "00" * 32),), base=url,
      env="LARP_STREAMLINE_DIR", marker="sl.interposer.dll", vendor="nvidia"),
    D("fsr", "FSR", "x", "fsr", (dlls.Member("amd_fidelityfx_loader_dx12.dll", "",
                                             sha(files["amd_fidelityfx_loader_dx12.dll"])),),
      base=url, env="LARP_FSR_PATH", marker="amd_fidelityfx_loader_dx12.dll", vendor="amd"),
)
dlls.PACKAGES = fake
dlls.BY_ID = {p.id: p for p in fake}
L = runpy.run_path(str(Path(__file__).with_name("valhalla.py")))
g = L["run_window"].__globals__
assert g["dlls"] is dlls
g["nvidia_card"] = lambda *a: True
g["resizable_bar"] = lambda *a: ("on", True)
def wait(cond, secs=10):
    loop = QEventLoop(); t = QTimer(); end = time.time() + secs
    t.timeout.connect(lambda: loop.quit() if cond() or time.time() > end else None); t.start(50); loop.exec(); t.stop()
def go(app):
    w = next(w for w in app.topLevelWidgets() if hasattr(w, "gdll_rows"))
    root = g["DLLS_HOME"]
    assert [p.id for p in w.gdll_suggested()] == ["fsr", "dlss", "dlss-rr", "streamline"]
    w.gdll_all.click()
    wait(lambda: not w.gdll_busy, 15)
    st = {p.id: dlls.status(root, p).state for p in fake}
    assert st == {"dlss": "verified", "dlss-rr": "verified", "streamline": "missing", "fsr": "verified"}, st
    assert "Not downloaded: Streamline" in w.gdll_line.text() and "Done: FSR, NVIDIA DLSS" in w.gdll_line.text(), w.gdll_line.text()
    assert not [f for f in root.rglob(".*")]
    assert w.gdll_rows["dlss"][0].text() == "Remove" and w.gdll_rows["streamline"][0].text() == "Download"
    base = {k: v for k, v in os.environ.items() if not k.startswith("LARP_")}
    v = g["runners"].detect(vk)
    env = g["runner_env"](w.s, v, base)
    assert env["LARP_DLSS_PATH"] == str(root / "dlss") and env["LARP_FSR_PATH"] == str(root / "fsr"), env
    assert "LARP_STREAMLINE_DIR" not in env
    lc = g["runners"].detect(rel)
    env = g["runner_env"](w.s, lc, base)
    assert env["LARP_DLSS_PATH"] == "Z:" + str(root / "dlss").replace("/", "\\") and "LARP_FSR_PATH" not in env, env
    # The player's own switch wins.
    w.s.runner_env[v.key] = f"LARP_DLSS_PATH={home}/mine"
    assert g["runner_env"](w.s, v, base)["LARP_DLSS_PATH"] == f"{home}/mine"
    # Remove: DLSS's file goes, Ray Reconstruction's (same folder) stays.
    w.gdll_rows["dlss"][0].click()
    assert dlls.status(root, fake[0]).state == "missing" and dlls.status(root, fake[1]).state == "verified"
    assert w.gdll_rows["dlss"][0].text() == "Download"
    # A file changed afterwards: said, and offered again.
    (root / "fsr/amd_fidelityfx_loader_dx12.dll").write_bytes(b"other")
    w.show_gdlls()
    assert "Changed since" in w.gdll_rows["fsr"][1].text()
    return 0
def refuse(*a, **k):
    raise AssertionError(f"unexpected message: {a[2]}")
with patch.object(QMessageBox, "warning", refuse), patch.object(QMessageBox, "information", refuse), \
     patch.object(QApplication, "exec", go):
    assert L["run_window"]() == 0
srv.shutdown()
print("graphics dlls ok")
