"""The setup window: what a player sees when they double-click the program or open it from the app menu.

Three things, top to bottom: connect it to Claude Desktop, find DCS, put the terrain helper into DCS. Each row says
in plain words whether it's done, and has one button to do it.
"""
import json
import os
import shutil
import sys
import tkinter as tk
from importlib import metadata
from tkinter import filedialog, messagebox, ttk

from mcp.server.mcpserver.exceptions import ToolError

from dcs_mission_mcp import settings, terrain

INSTALLED_EXE_NAME = "DCS-Mission-Builder.exe"
CLAUDE_BACKUP_SUFFIX = ".before-dcs-mission-builder"


def app_version():
    try:
        return metadata.version("dcs-mission-mcp")
    except metadata.PackageNotFoundError:
        return "dev"


def installed_exe_path():
    """Where the Windows exe copies itself, so the player can delete the download and Claude still finds it."""
    programs = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs")
    return os.path.join(programs, settings.APP_NAME, INSTALLED_EXE_NAME)


def server_command():
    """The command Claude Desktop runs to start the server: the installed exe on Windows, this checkout's Python
    when run from source (Linux)."""
    if getattr(sys, "frozen", False):
        return installed_exe_path(), ["serve"]
    return sys.executable, ["-m", "dcs_mission_mcp", "serve"]


def install_program():
    """Copy the running exe to its fixed place. Does nothing when run from source or already running from there."""
    if not getattr(sys, "frozen", False):
        return
    target = installed_exe_path()
    if os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(target):
        return
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        shutil.copy2(sys.executable, target)
    except PermissionError:
        raise RuntimeError("Claude Desktop is still running the old version. Quit Claude (right-click its icon by "
                           "the clock, then Quit) and press Connect again.")


def read_claude_config(path):
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as file:
        text = file.read()
    if not text.strip():
        return {}
    try:
        return json.loads(text)
    except ValueError:
        raise RuntimeError(f"Claude's settings file isn't readable, so it was left alone:\n{path}\n\n"
                           "Open Claude Desktop, go to Settings, Developer, Edit Config, fix or empty the file, "
                           "and press Connect again.")


def connect_claude():
    """Add the server to every Claude Desktop config file found. Keeps a copy of each file as it was the first
    time. Returns the files written."""
    install_program()
    command, args = server_command()
    files = settings.claude_config_files()
    written = []
    for index, path in enumerate(files):
        is_usual_place = index == 0
        if not is_usual_place and not os.path.isdir(os.path.dirname(path)):
            continue
        config = read_claude_config(path)
        backup = path + CLAUDE_BACKUP_SUFFIX
        if os.path.isfile(path) and not os.path.exists(backup):
            shutil.copy2(path, backup)
        config.setdefault("mcpServers", {})[settings.CLAUDE_SERVER_NAME] = {"command": command, "args": args}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump(config, file, indent=2)
        written.append(path)
    return written


def claude_connected():
    for path in settings.claude_config_files():
        try:
            entry = read_claude_config(path).get("mcpServers", {}).get(settings.CLAUDE_SERVER_NAME)
        except (OSError, RuntimeError):
            continue
        if entry and os.path.exists(entry.get("command", "")):
            return True
    return False


class SetupWindow:
    def __init__(self, root):
        self.root = root
        root.title(f"{settings.APP_NAME} {app_version()}")
        root.minsize(620, 0)
        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        self.frame = frame
        self.row = 0

        self.heading("Free AI mission builder for DCS World. Set it up here once, then ask Claude for missions.")

        self.section("1. Claude Desktop")
        self.claude_status = self.status_row("Status", "Connect to Claude", self.on_connect)

        self.section("2. DCS World")
        self.install_status = self.status_row("DCS World folder", "Choose…", self.on_choose_install)
        self.saved_status = self.status_row("Saved Games folder", "Choose…", self.on_choose_saved_games)

        self.section("3. Terrain (for height, water and line-of-sight checks)")
        self.hook_status = self.status_row("Helper in DCS", "Install helper", self.on_install_hook)
        self.maps_status = self.status_row("Maps ready", None, None)

        ttk.Separator(frame).grid(row=self.next_row(), column=0, columnspan=3, sticky="ew", pady=(12, 8))
        ttk.Label(frame, wraplength=580, justify="left", text=(
            "After connecting, quit Claude Desktop fully (right-click its icon by the clock, then Quit) and open it "
            "again. Then start a chat and ask, for example: \"Make a Caucasus mission with two Hornets on CAP out "
            "of Batumi.\"\n\nA map's terrain is sampled inside DCS the first time you fly any mission on it, in "
            "the background, and again only after DCS updates.")).grid(row=self.next_row(), column=0, columnspan=3,
                                                                       sticky="w")
        ttk.Button(frame, text="Close", command=root.destroy).grid(row=self.next_row(), column=2, sticky="e",
                                                                   pady=(12, 0))
        self.refresh()

    def next_row(self):
        self.row += 1
        return self.row

    def heading(self, text):
        ttk.Label(self.frame, text=text, wraplength=580).grid(row=self.next_row(), column=0, columnspan=3,
                                                              sticky="w", pady=(0, 4))

    def section(self, text):
        label = ttk.Label(self.frame, text=text, font=("TkDefaultFont", 10, "bold"))
        label.grid(row=self.next_row(), column=0, columnspan=3, sticky="w", pady=(12, 2))

    def status_row(self, name, button_text, action):
        row = self.next_row()
        ttk.Label(self.frame, text=name).grid(row=row, column=0, sticky="nw", padx=(0, 12))
        value = ttk.Label(self.frame, text="", wraplength=380, justify="left")
        value.grid(row=row, column=1, sticky="w")
        if button_text:
            ttk.Button(self.frame, text=button_text, command=lambda: self.run(action)).grid(row=row, column=2,
                                                                                         sticky="e", padx=(8, 0))
        return value

    def run(self, action):
        try:
            action()
        except (RuntimeError, OSError, ToolError) as error:
            messagebox.showerror(settings.APP_NAME, str(error))
        self.refresh()

    def refresh(self):
        self.claude_status["text"] = "Connected" if claude_connected() else "Not connected yet"

        install = settings.dcs_install_dir()
        version = settings.dcs_version(install)
        if install and version:
            self.install_status["text"] = f"{install}\nDCS {version}"
        else:
            self.install_status["text"] = "Not found. Choose the folder that holds bin\\DCS.exe."

        saved_games = settings.saved_games_dir()
        self.saved_status["text"] = saved_games or "Not found. Choose Saved Games\\DCS."

        hook_words = {
            "installed": "Installed",
            "outdated": "An older version is installed. Press Install to update it.",
            "missing": "Not installed",
        }
        self.hook_status["text"] = hook_words[terrain.hook_state()] if saved_games else "Needs the Saved Games folder"

        maps = terrain.cached_maps()
        if not maps:
            self.maps_status["text"] = "None yet: fly any mission on a map to sample it."
            return
        lines = []
        for theatre, meta in maps.items():
            note = " (DCS updated since; refreshed on your next flight there)" if terrain.is_stale(meta) else ""
            lines.append(theatre + note)
        self.maps_status["text"] = "\n".join(lines)

    def on_connect(self):
        written = connect_claude()
        messagebox.showinfo(settings.APP_NAME, "Connected. Now quit Claude Desktop fully (right-click its icon by "
                                               "the clock, then Quit) and open it again.\n\nWritten to:\n"
                            + "\n".join(written))

    def choose_folder(self, key, title):
        folder = filedialog.askdirectory(title=title)
        if not folder:
            return
        chosen = settings.load()
        chosen[key] = folder
        settings.save(chosen)

    def on_choose_install(self):
        self.choose_folder("dcs_install_dir", "Choose the DCS World folder (the one holding bin/DCS.exe)")

    def on_choose_saved_games(self):
        self.choose_folder("saved_games_dir", "Choose your Saved Games/DCS folder")

    def on_install_hook(self):
        path = terrain.install_hook()
        messagebox.showinfo(settings.APP_NAME, f"Installed:\n{path}\n\nFly any mission on a map to sample its "
                                               "terrain. DCS can stay open.")


def run():
    root = tk.Tk()
    SetupWindow(root)
    root.mainloop()
