"""Where things are on this machine: DCS, its Saved Games folder, our settings file and Claude Desktop's config.

Order for each DCS folder: environment variable (for developers), then the setup window's saved choice, then a
search of the usual places. Windows players never need to touch any of it; Wine players pick the folders once in
the setup window.
"""
import glob
import json
import os
import re
import sys

from dcs import installation

APP_NAME = "DCS Mission Builder"
APP_FOLDER = "dcs-mission-builder"
CLAUDE_SERVER_NAME = "dcs-missions"

# pydcs's own registry lookup, kept before we replace it below.
_pydcs_find_install = installation.get_dcs_install_directory


def config_folder():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_FOLDER)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, APP_FOLDER)


def settings_file():
    return os.path.join(config_folder(), "settings.json")


def load():
    try:
        with open(settings_file(), encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def save(settings):
    os.makedirs(config_folder(), exist_ok=True)
    with open(settings_file(), "w", encoding="utf-8") as file:
        json.dump(settings, file, indent=2)


def wine_candidates(*parts):
    """The same path inside the Wine and Proton prefixes players usually have."""
    home = os.path.expanduser("~")
    prefixes = glob.glob(os.path.join(home, "Games", "*", "drive_c"))
    prefixes += glob.glob(os.path.join(home, ".wine", "drive_c"))
    prefixes += glob.glob(os.path.join(home, ".local/share/Steam/steamapps/compatdata/223750/pfx/drive_c"))
    found = []
    for prefix in prefixes:
        found += glob.glob(os.path.join(prefix, *parts))
    return found


def dcs_install_dir():
    """The DCS World folder (the one holding bin/DCS.exe), or None."""
    chosen = os.environ.get("DCS_INSTALL_DIR") or load().get("dcs_install_dir")
    if chosen:
        return chosen
    if sys.platform == "win32":
        found = _pydcs_find_install()
        return found.rstrip("\\/") or None
    candidates = wine_candidates("Program Files", "Eagle Dynamics", "DCS World*")
    candidates += glob.glob(os.path.expanduser("~/.local/share/Steam/steamapps/common/DCSWorld"))
    return candidates[0] if candidates else None


def saved_games_dir():
    """The "Saved Games/DCS" folder, or None."""
    chosen = os.environ.get("DCS_SAVED_GAMES") or load().get("saved_games_dir")
    if chosen:
        return chosen
    if sys.platform == "win32":
        profile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
        candidates = [os.path.join(profile, "Saved Games", name) for name in ("DCS", "DCS.openbeta")]
    else:
        candidates = wine_candidates("users", "*", "Saved Games", "DCS")
        candidates += wine_candidates("users", "*", "Saved Games", "DCS.openbeta")
    existing = [folder for folder in candidates if os.path.isdir(folder)]
    return existing[0] if existing else None


def dcs_version(install_dir=None):
    """The DCS version from autoupdate.cfg ("2.9.31.29434"), or None. The terrain helper reads the same file, so
    the two agree on when a map's terrain is out of date."""
    install_dir = install_dir or dcs_install_dir()
    if not install_dir:
        return None
    try:
        with open(os.path.join(install_dir, "autoupdate.cfg"), encoding="utf-8", errors="replace") as file:
            text = file.read()
    except OSError:
        return None
    match = re.search(r'"version"\s*:\s*"([^"]+)"', text)
    return match.group(1) if match else None


def apply_to_pydcs():
    """Point pydcs at the folders found here. pydcs reads loadouts from the DCS install at run time, the way the
    Mission Editor does, so nothing of DCS ships with this program."""
    install = dcs_install_dir()
    saved = saved_games_dir()
    if install:
        installation.get_dcs_install_directory = lambda: install.rstrip("\\/") + os.sep
    if saved:
        installation.get_dcs_saved_games_directory = lambda: saved


def claude_config_files():
    """Every claude_desktop_config.json Claude Desktop may read. The Microsoft Store build keeps its own copy, and
    newer builds moved it, so we write to each one whose folder exists, plus the usual one."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        localappdata = os.environ.get("LOCALAPPDATA", "")
        usual = os.path.join(appdata, "Claude", "claude_desktop_config.json")
        others = glob.glob(os.path.join(localappdata, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude",
                                        "claude_desktop_config.json"))
        others += glob.glob(os.path.join(localappdata, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude"))
    elif sys.platform == "darwin":
        usual = os.path.expanduser("~/Library/Application Support/Claude/claude_desktop_config.json")
        others = []
    else:
        usual = os.path.expanduser("~/.config/Claude/claude_desktop_config.json")
        others = []

    files = [usual]
    for path in others:
        if os.path.isdir(path):
            path = os.path.join(path, "claude_desktop_config.json")
        if path not in files:
            files.append(path)
    return files
