"""A larp build's own settings file: LarpCity's settings.ini, the file its F10 menu shows and writes.

The file describes itself: each option has a comment block above it with its name, what it does,
the values it takes and the environment variable that wins over it:

    ; Upscaler. What upscales the picture: ...
    ; Values: default, off, dlss, fsr, dittosr. Takes effect at once: ... LARP_UPSCALER wins over it.
    upscaler = dlss

So the launcher builds its controls from the file (whatever options this LarpCity version has) and
writes a change back into the same line, keeping every comment, as the F10 menu does.

An environment variable that sets the same thing locks the option in F10 ("Fixed by ... in the
environment"), so for these runners the launcher leaves them out of the game's environment
(`owned_env`, `bash_env`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# The sections shown, in order, and their titles. [layer] holds folders and the like: left to F10.
SECTIONS = {"picture": "Picture", "untested": "Untested"}


@dataclass
class Option:
    section: str
    key: str
    name: str
    desc: str
    values: list[str]  # what the file takes, "default" first where it takes it
    labels: list[str]  # how each is shown
    value: str  # what the file has now
    env: str | None = None  # the variable that wins over it (LARP_...)
    when: str = ""  # "at once", "at the next start", ...

    def label(self, value: str | None = None) -> str:
        v = self.value if value is None else value
        return self.labels[self.values.index(v)] if v in self.values else v


@dataclass
class File:
    path: Path
    options: list[Option] = field(default_factory=list)

    def get(self, key: str) -> Option | None:
        return next((o for o in self.options if o.key == key), None)

    def value(self, key: str, default: str = "default") -> str:
        o = self.get(key)
        return o.value if o else default


# Names as the F10 menu writes them.
NAMES = {"dlss": "DLSS", "fsr": "FSR", "dittosr": "DittoSR", "ditto": "DittoSR", "mvfg": "MVFG",
         "off": "Off", "on": "On"}

KEY_LINE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$")


def values_of(text: str) -> tuple[list[str], list[str]] | None:
    """`default, off, 0.1, 0 to 4, default (off)` as values and labels; None when the values are not a
    fixed list (a folder's path)."""
    values: list[str] = []
    labels: list[str] = []
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        if m := re.fullmatch(r"(-?\d+) to (-?\d+)", part):
            lo, hi = int(m.group(1)), int(m.group(2))
            if hi - lo > 64:
                return None
            for n in range(lo, hi + 1):
                values.append(str(n))
                labels.append(str(n))
            continue
        if "path" in part or "folder" in part:
            return None
        m = re.fullmatch(r"default \((.+)\)", part)
        value = "default" if m else part
        if value in values:
            continue
        values.append(value)
        labels.append(f"Default ({m.group(1)})" if m else "Default (the game's own)" if part == "default"
                      else NAMES.get(part, part[:1].upper() + part[1:]))
    return (values, labels) if values else None


def parse(text: str, path: Path = Path("settings.ini")) -> File:
    out = File(path)
    section = ""
    notes: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(";"):
            notes.append(s.lstrip(";").strip())
            continue
        if not s:
            notes = []
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip().lower()
            notes = []
            continue
        m = KEY_LINE.match(line)
        if not m or section not in SECTIONS:
            notes = []
            continue
        key, value = m.group(1), m.group(2)
        block = " ".join(n for n in notes if n)
        notes = []
        vm = re.search(r"Values:\s*(.+?)\.(?:\s|$)", block)
        if not vm:
            continue
        vl = values_of(vm.group(1))
        if vl is None:
            continue
        values, labels = vl
        head = block[:vm.start()].strip()
        name, _, desc = head.partition(". ")
        name = name.rstrip(".") or key.replace("_", " ").capitalize()
        env = re.search(r"\b(LARP_[A-Z0-9_]+) wins", block)
        when = re.search(r"Takes effect ([^.:]+)", block[vm.end():])
        if value not in values:
            # (A value the file has that the comment does not list: shown as it is.)
            values.append(value)
            labels.append(value)
        out.options.append(Option(section, key, name, desc.strip(), values, labels, value,
                                  env.group(1) if env else None, when.group(1).strip() if when else ""))
    return out


def read(path: Path) -> File | None:
    try:
        return parse(path.read_text(encoding="utf-8", errors="replace"), path)
    except OSError:
        return None


def set_value(text: str, section: str, key: str, value: str) -> str:
    """`text` with `key` in `[section]` set to `value`, every other line (the comments) as it was."""
    lines = text.splitlines(keepends=True)
    current = ""
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            current = s[1:-1].strip().lower()
            continue
        if current != section or s.startswith(";"):
            continue
        m = KEY_LINE.match(line)
        if m and m.group(1) == key:
            end = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            lines[i] = f"{key} = {value}{end}"
            return "".join(lines)
    raise KeyError(f"{section}.{key}")


def write(path: Path, section: str, key: str, value: str) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    new = set_value(text, section, key, value)
    if new != text:
        tmp = path.with_suffix(".ini.australisvi")
        tmp.write_text(new, encoding="utf-8")
        tmp.replace(path)


def owned_env(f: File, env: dict[str, str]) -> list[str]:
    """The variables the file's options name that nobody set (not the player, not the launcher):
    left out of the game's environment so the file, and F10, decide them."""
    return sorted({o.env for o in f.options if o.env and o.env not in env})


def bash_env(names: list[str]) -> str:
    """A BASH_ENV script for a runner's run.sh: its `export LARP_X="${LARP_X:-default}"` lines do
    nothing for `names`, so the game takes those from settings.ini (an exported variable locks the
    option in F10). Read by bash before run.sh, once: not by what run.sh starts."""
    owned = " ".join(names)
    return f"""# Written by AustralisVI before each start of this runner (bash reads it as BASH_ENV before
# run.sh). run.sh gives larp some settings of its own when they are not set ({owned}); set, they
# would lock those options in the game's F10 menu. Left out, LarpCity's settings.ini decides them:
# the file the F10 menu and AustralisVI's GRAPHICS page both write.
unset BASH_ENV
__australisvi_owned=" {owned} "
export() {{
  local a out=()
  for a in "$@"; do
    if [[ "$a" == *=* && "$__australisvi_owned" == *" ${{a%%=*}} "* ]]; then continue; fi
    out+=("$a")
  done
  (( ${{#out[@]}} == 0 )) || builtin export "${{out[@]}}"
}}
"""
