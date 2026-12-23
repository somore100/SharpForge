"""Where things live, and which Python runs the engine.

Source checkout: the engine runs in the same Python as the app (as before).
Packaged app (PyInstaller): there is no usable Python inside the bundle, so
the engine runs in its own virtual environment under the user's data folder,
created by the setup assistant. SHARPFORGE_PYTHON overrides either case.

The project used to be called ShapeForge. Data and output folders with the old
name are moved to the new name automatically the first time they are needed,
and the old SHAPEFORGE_* environment variables still work.
"""

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "SharpForge"
LEGACY_NAME = "ShapeForge"


def env(name):
    """SHARPFORGE_<name>, falling back to the old SHAPEFORGE_<name>."""
    return os.environ.get("SHARPFORGE_" + name) or os.environ.get("SHAPEFORGE_" + name)


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def _migrate(new, legacy):
    """Move a folder from its old name to its new one. Returns the folder to use."""
    if new.exists() or not legacy.exists():
        return new
    try:
        legacy.rename(new)
    except OSError:
        try:
            shutil.move(str(legacy), str(new))
        except (OSError, shutil.Error):
            return legacy  # could not move: keep using the old folder
    return new


def _data_base():
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def app_data_dir():
    base = _data_base()
    return _migrate(base / APP_NAME, base / LEGACY_NAME)


def venv_dir():
    return app_data_dir() / "engine-venv"


def venv_python():
    sub = ("Scripts", "python.exe") if sys.platform.startswith("win") else ("bin", "python")
    return venv_dir().joinpath(*sub)


def engine_python():
    override = env("PYTHON")
    if override:
        return override
    return str(venv_python()) if is_frozen() else sys.executable


def uses_managed_python():
    """True when the setup assistant must create the engine's Python itself."""
    return is_frozen() and not env("PYTHON")


def portable_root():
    """A folder named SharpForge-data next to the AppImage / app / exe turns on
    portable mode: output goes there instead of the home folder."""
    if not is_frozen():
        return None
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        bases = [Path(appimage).resolve().parent]
    else:
        exe = Path(sys.executable).resolve()
        if sys.platform == "darwin" and ".app/Contents/MacOS" in exe.as_posix():
            bases = [exe.parents[3]]
        else:
            bases = [exe.parent, exe.parent.parent]
    for base in bases:
        if (base / "SharpForge-data").is_dir():
            return base / "SharpForge-data"
    return None


def output_root():
    """Where generated models go (generated/ and outputs/ live under it).

    Order: SHARPFORGE_OUTPUT, the folder chosen in Settings, a portable data
    folder, the home folder (packaged app), or next to the code (checkout)."""
    chosen = env("OUTPUT")
    if not chosen:
        from engine import settings
        chosen = settings.get("output_dir")
    if chosen:
        return Path(chosen).expanduser()
    portable = portable_root()
    if portable is not None:
        return portable / "output"
    if is_frozen():
        return _migrate(Path.home() / APP_NAME, Path.home() / LEGACY_NAME)
    return Path(__file__).resolve().parent.parent
