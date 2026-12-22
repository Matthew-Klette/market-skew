"""Keeps an installed copy up to date with GitHub: each time the app opens it fetches `main` and moves to it.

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
from pathlib import Path

from . import system

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "main"
FETCH_SECONDS, INSTALL_SECONDS, BUILD_SECONDS, CHECK_SECONDS = 12, 300, 180, 90
REQUIREMENTS = "requirements.txt"
WINDOW_FILES = {"app/main.swift", "app/bundle.sh", "app/AppIcon.icns"}
CHECK = "import market_skew.cli, market_skew.ui.server"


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


def update(root: Path = ROOT, install=install_packages, check=starts, rebuild=rebuild_window) -> str:
    """Returns what happened, in a few words. Raises when git, the packages or the new version fail; the old version is then in place."""
    if not (root / ".git").exists():
        return "not a git copy"
    if _git(root, "rev-parse", "--abbrev-ref", "HEAD") != BRANCH:
        return "not on main"
    if _git(root, "status", "--porcelain", "--untracked-files=no"):
        return "has local edits"
    _git(root, "fetch", "--quiet", "origin", BRANCH, timeout=FETCH_SECONDS)
    old, new = _git(root, "rev-parse", "HEAD"), _git(root, "rev-parse", "FETCH_HEAD")
    if old == new:
        return "up to date"
    if _git(root, "merge-base", old, new) != old:
        return "has its own commits"
    changed = set(_git(root, "diff", "--name-only", old, new).splitlines())
    if REQUIREMENTS in changed:
        install(root, _git(root, "show", f"{new}:{REQUIREMENTS}"))
    _git(root, "merge", "--ff-only", "--quiet", new)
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


def on_open(root: Path = ROOT, run=update) -> str:
    """Never stops the app from opening. Writes one line to data/logs/update.log."""
    try:
        said = run(root)
    except Exception as error:
        said = f"skipped: {error}"
    try:
        log = root / "data" / "logs" / "update.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as file:
            file.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} {' '.join(said.split())}\n")
    except OSError:
        pass
    return said
