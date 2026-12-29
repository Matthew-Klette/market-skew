"""Keeps an installed copy up to date with GitHub: the app shows a bar when `main` is ahead, and clicking Update
restarts it. The launcher then moves to `main` before the rest of the app loads.

It only acts on an untouched git clone on `main` that is purely behind GitHub, so a copy someone is editing is never changed.
New Python packages go in before the code switches, and the new version must start in a test process or the old one comes back.
Offline, or any other problem: the app opens as it is. Your own files (config/, data/) are gitignored and never touched.
Only the standard library and system.py are imported here, so the rest of the app loads from the new files."""
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import system

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "main"
FETCH_SECONDS, INSTALL_SECONDS, BUILD_SECONDS, CHECK_SECONDS = 12, 300, 180, 90
REQUIREMENTS = "requirements.txt"
REQUEST = Path("data") / "update-requested"
OPENING = Path("data") / "opening"  # there from launch until the page works; still there at the next launch = it never did
UNDO = Path("data") / "update-from"  # "old new", there only while an update is being installed
SET_ASIDE = Path("data") / "set-aside"  # files found changed after a cut-off update are copied here before they are replaced
STALE_LOCK = 60  # seconds after which a git lock can only be left over from a crash
RESULT = "MARKET_SKEW_UPDATE_RESULT"  # environment variable: how the launcher tells the page what happened
WINDOW_FILES = {"app/main.swift", "app/bundle.sh", "app/AppIcon.icns"}
CHECK = "import market_skew.cli, market_skew.ui.server, market_skew.winapp"


def _run(command: list[str], root: Path, timeout: int) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, timeout=timeout, **system.hidden_window())
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:3])}: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout.strip()


def _find(tool: str) -> str | None:
    """The app starts with a short PATH, so the usual install folders are searched too."""
    folders = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin"), str(Path.home() / ".cargo" / "bin")]
    if system.IS_WINDOWS:
        folders += [str(Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git" / "cmd"),
                    str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links")]
    return shutil.which(tool) or shutil.which(tool, path=os.pathsep.join(folders))


def _git(root: Path, *args: str, timeout: int = 30) -> str:
    return _run([_find("git") or "git", *args], root, timeout)


def _python(root: Path) -> str:
    own = system.venv_python(root / ".venv")
    return str(own if own.exists() else system.console_python(sys.executable))


def install_packages(root: Path, text: str) -> None:
    """Install the new version's packages."""
    uv = _find("uv")
    if not uv:
        raise RuntimeError("uv was not found, so the new packages could not be installed")
    with tempfile.TemporaryDirectory() as folder:
        wanted = Path(folder) / REQUIREMENTS
        wanted.write_text(text, encoding="utf-8")
        _run([uv, "pip", "install", "--python", _python(root), "-r", str(wanted)], root, INSTALL_SECONDS)


def starts(root: Path) -> None:
    """Raises when the code on disk cannot even be loaded."""
    _run([_python(root), *system.python_flags(), "-B", "-c", CHECK], root, CHECK_SECONDS)


def rebuild_window(root: Path) -> None:
    """Mac only: the window is compiled, so a change to it needs a build. It shows the next time the app opens."""
    if not system.IS_WINDOWS and (Path.home() / "Applications" / "Market Skew.app").exists():
        _run(["/bin/bash", str(root / "app" / "bundle.sh")], root, BUILD_SECONDS)


def _behind(root: Path) -> tuple[str, str, str]:
    """(why this copy can't move, its version, GitHub's version). The reason is empty when an update is waiting."""
    if not (root / ".git").exists():
        return "not a git copy", "", ""
    if _git(root, "rev-parse", "--abbrev-ref", "HEAD") != BRANCH:
        return "not on main", "", ""
    if _git(root, "status", "--porcelain", "--untracked-files=no"):
        return "has local edits", "", ""
    _clear_locks(root)
    _git(root, "fetch", "--quiet", "origin", BRANCH, timeout=FETCH_SECONDS)
    old, new = _git(root, "rev-parse", "HEAD"), _git(root, "rev-parse", "FETCH_HEAD")
    if old == new:
        return "up to date", old, new
    if _git(root, "merge-base", old, new) != old:
        return "has its own commits", old, new
    return "", old, new


def available(root: Path = ROOT) -> str:
    """The short name of a newer version on GitHub, or "" when there is none or this copy can't be checked. Installs nothing."""
    try:
        why, _, new = _behind(root)
    except Exception as error:
        why, new = f"check skipped: {error}", ""
    if why and why != "up to date":
        _log(root, why)
    return "" if why else new[:7]


def request(root: Path = ROOT) -> None:
    """Remembers that Update was clicked. The next start installs it, even if the restart itself goes wrong."""
    _write(root / REQUEST)


def page_works(root: Path = ROOT) -> None:
    """Called by the page itself, so a version whose window never works is noticed at the next launch."""
    (root / OPENING).unlink(missing_ok=True)


def _write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)  # whole or not at all


def update(root: Path = ROOT, install=install_packages, check=starts, rebuild=rebuild_window) -> str:
    """Returns what happened, in a few words. Raises when git, the packages or the new version fail; the old version is then in place."""
    why, old, new = _behind(root)
    if why:
        return why
    changed = set(_git(root, "diff", "--name-only", old, new).splitlines())
    _write(root / UNDO, f"{old} {new}")
    try:
        said = _move(root, old, new, changed, install, check, rebuild)
    except Exception:
        _undo_half(root)
        raise
    (root / UNDO).unlink(missing_ok=True)
    return said


def _move(root: Path, old: str, new: str, changed: set[str], install, check, rebuild) -> str:
    if REQUIREMENTS in changed:
        install(root, _git(root, "show", f"{new}:{REQUIREMENTS}"))
    _git(root, "merge", "--ff-only", "--quiet", new, timeout=120)
    try:
        check(root)
    except Exception:
        _git(root, "reset", "--hard", "--quiet", old)  # nothing to lose: the copy had no edits
        raise
    if changed & WINDOW_FILES:
        try:
            rebuild(root)
        except Exception as error:  # the old window still opens the new pages
            return f"updated to {new[:7]}, window not rebuilt ({error})"
    return f"updated to {new[:7]}"


def _log(root: Path, said: str) -> None:
    try:
        log = root / "data" / "logs" / "update.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as file:
            file.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} {' '.join(said.split())}\n")
    except OSError:
        pass


def _clear_locks(root: Path) -> None:
    """Remove git locks left by a crash. Raises while one is fresh, because another git may still be working."""
    for lock in [*(root / ".git").glob("*.lock"), *(root / ".git" / "refs").rglob("*.lock")]:
        if time.time() - lock.stat().st_mtime < STALE_LOCK:
            raise RuntimeError("git is still busy in this folder")
        lock.unlink(missing_ok=True)


def _files(root: Path, version: str) -> dict[str, str]:
    rows = (line.split("\t", 1) for line in _git(root, "ls-tree", "-r", version).splitlines())
    return {name: details.split()[2] for details, name in rows}


def _undo_half(root: Path) -> None:
    """Go back to the version before an update that was cut off, wherever it stopped. Only files that update touches are
    changed, and one that matches neither version is copied to data/set-aside first. The note goes only once this worked."""
    note = root / UNDO
    if not note.exists():
        return
    _clear_locks(root)
    versions = note.read_text(encoding="utf-8").split()
    if len(versions) == 2 and _git(root, "rev-parse", "--abbrev-ref", "HEAD") == BRANCH and _git(root, "rev-parse", "HEAD") in versions:
        old, new = versions
        before, after = _files(root, old), _files(root, new)
        names = sorted(n for n in {**before, **after} if before.get(n) != after.get(n))
        found = [n for n in names if (root / n).is_file()]
        kept = root / SET_ASIDE / f"{dt.datetime.now():%Y%m%d-%H%M%S}"
        for name in found:
            if _git(root, "hash-object", name) not in (before.get(name), after.get(name)):
                (kept / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / name, kept / name)
        _git(root, "reset", "--quiet", old)  # the version and git's list of files; what is on disk is put right below
        for name in found:
            if name not in before:
                (root / name).unlink()
        back = [n for n in names if n in before]
        if back:
            _git(root, "checkout", "--quiet", old, "--", *back)
    note.unlink()


def on_open(root: Path = ROOT, run=update, busy: bool = False) -> str:
    """Updates when Update was clicked, when the last launch never showed a working page (or the fix could never arrive),
    or when an update was cut off. Else, or while another copy is open (`busy`), returns "". Never stops the app from opening."""
    if busy:
        return ""
    said = ""
    try:
        wanted = [(root / name).exists() for name in (REQUEST, OPENING, UNDO)]
        _write(root / OPENING)
        (root / REQUEST).unlink(missing_ok=True)  # first, so a failing update is tried once per click and not on every open
        if any(wanted):
            _undo_half(root)
            _clear_locks(root)
            said = run(root)
    except Exception as error:
        said = f"skipped: {error}"
    if said:
        _log(root, said)
    return said
