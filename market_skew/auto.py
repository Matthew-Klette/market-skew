"""Daily update without opening the app (optional, Mac only): `skew autoupdate on` adds a macOS login item (a LaunchAgent)
that runs `skew auto`. Off by default; `skew autoupdate off` removes it.

When it runs: every half hour, at 22:20 and 23:20 (just after the New York close in South Africa, US summer and winter),
at login, and on wake when the Mac slept through one of those times. Each run is a cheap check: it only scans when no
report covers the latest New York close (scan.is_stale, the same rule as opening the app), so it scans once a day and,
if the Mac was off or asleep at the close, the first time it is back on. Then it updates the paper fund when one is set up.
"""
import plistlib
import subprocess
import sys
from pathlib import Path

from . import broker, cloud, scan, store, system

LABEL = "com.marketskew.daily"
ROOT = Path(__file__).resolve().parent.parent
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
TIMES = [(22, 20), (23, 20)]


def run(log=print) -> str:
    """One check. Returns what it did: "scanned", "paper", "busy" or "nothing"."""
    with store.connect() as conn:
        latest = store.report(conn)
    if scan.read_status().get("state") == "running":
        return "busy"
    if scan.is_stale(latest):
        try:
            scan.run(log=log)  # the scan sends the Picks to the paper fund itself
        except RuntimeError as error:  # another scan holds the lock, or Yahoo refused: the next check tries again
            log(f"auto: {error}")
            return "busy"
        return "scanned"
    if (broker.enabled() or cloud.enabled()) and latest:
        with store.connect() as conn:
            if broker.synced_for(conn) != latest["date"]:
                broker.safe_sync(conn, latest, latest["date"], log=log)
                return "paper"
    return "nothing"


def plist(python: str, root: Path = ROOT) -> dict:
    logs = root / "data" / "logs"
    return {
        "Label": LABEL,
        "ProgramArguments": [python, *system.python_flags(), "-B", str(root / "skew"), "auto"],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "StartInterval": 1800,
        "StartCalendarInterval": [{"Hour": h, "Minute": m} for h, m in TIMES],
        "ProcessType": "Background",
        "Nice": 10,
        "LowPriorityIO": True,
        "EnvironmentVariables": {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"},
        "StandardOutPath": str(logs / "auto.log"),
        "StandardErrorPath": str(logs / "auto.log"),
    }


def _launchctl(*args: str) -> None:
    subprocess.run(["launchctl", *args], capture_output=True, check=False)


def turn_on() -> Path:
    if system.IS_WINDOWS:
        raise RuntimeError("The daily update is Mac only for now.")
    python = system.venv_python(ROOT / ".venv")
    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    domain = f"gui/{_uid()}"
    _launchctl("bootout", domain, str(PLIST))
    PLIST.write_bytes(plistlib.dumps(plist(str(python if python.exists() else sys.executable))))
    _launchctl("bootstrap", domain, str(PLIST))
    return PLIST


def turn_off() -> bool:
    if not PLIST.exists():
        return False
    _launchctl("bootout", f"gui/{_uid()}", str(PLIST))
    PLIST.unlink()
    return True


def is_on() -> bool:
    return PLIST.exists()


def _uid() -> int:
    import os
    return os.getuid()
