"""f10.py and the launcher's use of a runner's settings file (LarpCity's settings.ini).

python3 test_f10.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import f10  # noqa: E402

SAMPLE = HERE / "testdata" / "larpcity-settings.ini"


def test_parse() -> None:
    f = f10.read(SAMPLE)
    assert f is not None and len(f.options) > 90, len(f.options) if f else None
    up = f.get("upscaler")
    assert up.section == "picture" and up.name == "Upscaler" and up.value == "dlss"
    assert up.values == ["default", "off", "dlss", "fsr", "dittosr"] and up.env == "LARP_UPSCALER"
    assert up.labels[0].startswith("Default") and up.label() == "DLSS"
    mode = f.get("upscaler_mode")
    assert "ultra performance" in mode.values and mode.env == "LARP_UPSCALER_SCALE"
    assert f.get("frame_generation").values[-1] == "6x"
    assert f.get("frame_generator").values == ["default", "dlss", "fsr", "mvfg", "ditto"]
    assert f.get("resolution").when.startswith("at the next start")
    gamma = f.get("gamma")
    assert gamma.values[1:] == [str(n) for n in range(31)], gamma.values
    assert f.get("upscaler_sharpening").values[2] == "0.1"
    assert f.get("pipeline_cache_dir") is None  # [layer]: left to F10
    assert f.get("directional_shadow_quality").section == "untested"
    # Labels: "default (off)" is the value default.
    vals, labels = f10.values_of("default (off), off, on")
    assert vals == ["default", "off", "on"] and labels[0] == "Default (off)"
    assert f10.values_of("default, a folder's path") is None


def test_set_value() -> None:
    text = SAMPLE.read_text()
    new = f10.set_value(text, "picture", "upscaler_mode", "balanced")
    diff = [(a, b) for a, b in zip(text.splitlines(), new.splitlines()) if a != b]
    assert diff == [("upscaler_mode = ultra performance", "upscaler_mode = balanced")], diff
    assert len(new) == len(text) - len("ultra performance") + len("balanced")
    crlf = "[picture]\r\n; X. y\r\n; Values: default, on. Takes effect at once.\r\nx = default\r\n"
    assert f10.set_value(crlf, "picture", "x", "on").endswith("x = on\r\n")
    try:
        f10.set_value(text, "picture", "nothing_here", "1")
    except KeyError:
        pass
    else:
        raise AssertionError("an unknown key is refused")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text(text)
        f10.write(p, "picture", "reflex", "boost")
        assert f10.read(p).get("reflex").value == "boost" and not list(Path(d).glob("*.australisvi"))


def test_bash_env() -> None:
    """run.sh's own defaults for what the file decides do nothing; the rest, and the player's, stay."""
    f = f10.read(SAMPLE)
    owned = f10.owned_env(f, {"LARP_REFLEX": "on"})
    assert "LARP_REFLEX" not in owned and {"LARP_UPSCALER", "LARP_FRAME_RATE", "LARP_UPSCALER_SCALE"} <= set(owned)
    with tempfile.TemporaryDirectory() as d:
        hook = Path(d) / "hook.sh"
        hook.write_text(f10.bash_env(owned))
        run = Path(d) / "run.sh"
        run.write_text('set -euo pipefail\n'
                       'export LARP_FRAME_RATE="${LARP_FRAME_RATE:-60}"\n'
                       'f() { export LARP_UPSCALER="${LARP_UPSCALER:-dlss}"; export LARP_REFLEX="${LARP_REFLEX:-boost}"; }\n'
                       'f\nexport LARP_DSTORAGE_WORKERS="${LARP_DSTORAGE_WORKERS:-4}"\n'
                       'X=1; export X\n'
                       'env | grep -E "^(LARP_|X=|BASH_ENV)" | sort\n'
                       'bash -c "type -t export"\n')
        env = {k: v for k, v in os.environ.items() if not k.startswith("LARP_")}
        env.update(BASH_ENV=str(hook), LARP_REFLEX="on")
        out = subprocess.run(["bash", str(run)], env=env, capture_output=True, text=True, check=True).stdout.split()
        assert out == ["LARP_DSTORAGE_WORKERS=4", "LARP_REFLEX=on", "X=1", "builtin"], out
        assert subprocess.run(["bash", "-n", str(hook)]).returncode == 0


def test_launcher() -> None:
    """valhalla.py: a runner with the file gets the launcher's picture settings left out and the hook;
    frame_rate default becomes the launcher's cap; the PLAY chips read the file."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import valhalla as v
    import runners
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d) / "LarpCity"
        (folder / "linux").mkdir(parents=True)
        for name in ("run.sh", "common.sh"):
            (folder / "linux" / name).write_text("#!/bin/bash\n")
        (folder / "bin").mkdir()
        (folder / "bin" / "larp.exe").write_bytes(b"MZ")
        v.RUNNERS_HOME = Path(d) / "runners"
        r = runners.detect(folder)
        assert r is not None
        s = v.Settings(runner=r.key, frame_cap="40 fps")
        base = {k: val for k, val in os.environ.items() if not k.startswith("LARP_")}
        env = v.runner_env(s, r, base)
        assert v.runner_f10(r) is None and env["LARP_FRAME_RATE"] == "40"  # no file yet: the launcher's
        assert v.prepare_f10(s, r, env) == [] and "BASH_ENV" not in env
        path = v.runner_f10_path(r)
        path.parent.mkdir(parents=True)
        path.write_text(SAMPLE.read_text())
        env = v.runner_env(s, r, base)
        for k in v.F10_OWNS:
            assert k not in env, k
        assert env["LARP_CONTROLS"] and env["LARP_HOME"] == str(v.runner_home(r))
        owned = v.prepare_f10(s, r, env)
        assert "LARP_UPSCALER" in owned and Path(env["BASH_ENV"]).read_text().startswith("# Written by AustralisVI")
        assert v.runner_f10(r).value("frame_rate") == "40"  # was default (the title's 30)
        # The player's own switch for one wins over the file, and is not kept out.
        s.runner_env[r.key] = "LARP_UPSCALER=fsr"
        env = v.runner_env(s, r, base)
        assert env["LARP_UPSCALER"] == "fsr" and "LARP_UPSCALER" not in v.prepare_f10(s, r, env)
        assert v.f10_fixed(s, r)["LARP_UPSCALER"] == "fsr"
        assert v.picture_summary(s) == ["Game's resolution", "DLSS ultra performance", "DLSS 2x", "40 fps"]
        # The built-in runner: no file, the launcher's own.
        assert v.runner_f10_path(v.builtin_runner()) is None
        assert v.picture_summary(v.Settings())[1].startswith(("FSR", "Game"))



def test_window() -> None:
    """GRAPHICS with a LarpCity runner chosen, offscreen in a fake home: its file's options in place of the
    launcher's, a change written to the file, F10's change shown, locked while the game runs."""
    import runpy
    import shutil
    home = Path(tempfile.mkdtemp())
    os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
    from unittest.mock import patch
    from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox
    L = runpy.run_path(str(HERE / "valhalla.py"))
    g = L["run_window"].__globals__
    folder = home / "Larp"
    (folder / "linux").mkdir(parents=True)
    (folder / "bin").mkdir()
    (folder / "bin" / "larp.exe").write_bytes(b"MZ")
    for name in ("run.sh", "common.sh"):
        (folder / "linux" / name).write_text("#!/bin/bash\n")
    (folder / "README-LINUX.txt").write_text("LarpCity v1.2.4-linux\n")
    r = g["runners"].detect(folder)
    s = g["Settings"](runner=r.key, runner_folders=[r.key])
    s.save()
    path = g["runner_f10_path"](r)
    path.parent.mkdir(parents=True)
    shutil.copy(SAMPLE, path)
    shot = os.environ.get("F10_SHOT")

    def go(app):
        w = next(w for w in app.topLevelWidgets() if hasattr(w, "f10_box"))
        w.go(1)
        assert w.fx_rows.isHidden() and w.resolution_row.isHidden() and not w.f10_box.isHidden()
        boxes = w.f10_box.findChildren(QComboBox)
        assert len(boxes) == len([o for o in g["f10"].read(path).options if o.section == "picture"]), len(boxes)
        assert "DLSS ULTRA PERFORMANCE" in [c.text() for c in w.chip_labels], [c.text() for c in w.chip_labels]
        if shot:
            w.resize(1120, 900)
            w.grab().save(shot)
        up = boxes[[b.currentData() for b in boxes].index("ultra performance")]
        up.setCurrentIndex(up.findData("balanced"))
        assert g["f10"].read(path).get("upscaler_mode").value == "balanced"
        assert "DLSS BALANCED" in [c.text() for c in w.chip_labels]
        # F10 changed the file meanwhile: shown at the next tick.
        g["f10"].write(path, "picture", "reflex", "boost")
        w.tick()
        reflex = [b for b in w.f10_box.findChildren(QComboBox) if b.findData("boost") >= 0][0]
        assert reflex.currentData() == "boost"
        # Untested ones on demand.
        n = len(w.f10_box.findChildren(QComboBox))
        w.f10_show_untested(True)
        app.processEvents()
        app.processEvents()
        assert len([b for b in w.f10_box.findChildren(QComboBox) if b.isVisibleTo(w)]) > n + 50
        # The game running: locked.
        w.game_running = True
        w.show_f10(again=True)
        app.processEvents()
        assert not any(b.isEnabled() for b in w.f10_box.findChildren(QComboBox) if b.isVisibleTo(w))
        w.game_running = False
        # The built-in runner: the launcher's own again.
        i = w.runner_box.findData(g["runners"].BUILTIN)
        w.runner_box.setCurrentIndex(i)
        w.runner_chosen(i)  # (what choosing it in the list does)
        assert not w.fx_rows.isHidden() and w.f10_box.isHidden(), (w.fx_rows.isHidden(), w.f10_box.isHidden())
        return 0

    def refuse(*a, **k):
        raise AssertionError(f"unexpected dialog: {a[2] if len(a) > 2 else a}")

    with patch.object(QMessageBox, "warning", refuse), patch.object(QMessageBox, "information", refuse), \
            patch.object(QApplication, "exec", go):
        assert L["run_window"]() == 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
