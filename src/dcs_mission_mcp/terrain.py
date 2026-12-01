"""Ground height, surface type and line of sight from the terrain cache the DCS helper writes on this machine.

The helper (dcs_hook/DCS-Mission-Builder-terrain.lua) samples a map inside the player's own DCS the first time they
fly it with a given DCS version. Nothing of a map is ever shipped with this program. Each map is read from disk
the first time a mission on it is opened, and kept in memory while the server runs.

Files per map in <Saved Games>/dcs-mission-builder/terrain/: <id>.json (grid and legend, written last, so it means
"complete"), <id>.height (int16 metres, little-endian) and <id>.surface (one byte per point, codes in the legend).
Rows run north from x0, columns east from z0, both in DCS metres.
"""
import array
import functools
import json
import math
import os
import sys
import threading

from mcp.server.mcpserver.exceptions import ToolError

from dcs_mission_mcp import settings

HOOK_NAME = "DCS-Mission-Builder-terrain.lua"
HOOK_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dcs_hook", HOOK_NAME)

# Line of sight bends the ray with the usual 4/3 Earth radius (standard refraction, as radar coverage is usually
# worked out). ponytail: one model for radar and eyes; split if visual checks need the plain radius.
EFFECTIVE_EARTH_RADIUS_M = 6371000.0 * 4.0 / 3.0

WATER_WORDS = ("water", "sea", "lake", "river")


def cache_folder(saved_games=None):
    saved_games = saved_games or settings.saved_games_dir()
    if not saved_games:
        return None
    return os.path.join(saved_games, "dcs-mission-builder", "terrain")


def hook_path(saved_games=None):
    saved_games = saved_games or settings.saved_games_dir()
    return os.path.join(saved_games, "Scripts", "Hooks", HOOK_NAME) if saved_games else None


def hook_state(saved_games=None):
    """"installed", "outdated" (an older copy) or "missing"."""
    path = hook_path(saved_games)
    if not path or not os.path.isfile(path):
        return "missing"
    with open(path, "rb") as installed, open(HOOK_SOURCE, "rb") as ours:
        return "installed" if installed.read() == ours.read() else "outdated"


def install_hook(saved_games=None):
    """Copy the helper into Saved Games/DCS/Scripts/Hooks. It stays there: it has to sample again after a DCS
    update. Returns where it went."""
    path = hook_path(saved_games)
    if not path:
        raise ToolError("No DCS Saved Games folder found. Pick it in the DCS Mission Builder setup window.")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(HOOK_SOURCE, "rb") as ours, open(path, "wb") as installed:
        installed.write(ours.read())
    return path


def cached_maps(saved_games=None):
    """Every complete map in the cache: {id: metadata}."""
    folder = cache_folder(saved_games)
    if not folder or not os.path.isdir(folder):
        return {}
    maps = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as file:
                meta = json.load(file)
        except (OSError, ValueError):
            continue
        maps[meta.get("theatre", name[:-5])] = meta
    return maps


class MapTerrain:
    def __init__(self, meta, heights, surfaces):
        self.meta = meta
        self.x0 = meta["x0"]
        self.z0 = meta["z0"]
        self.step = meta["step"]
        self.rows = meta["rows"]
        self.cols = meta["cols"]
        self.heights = heights
        self.surfaces = surfaces
        self.surface_names = {code: name for name, code in meta["surfaces"].items()}

    def _grid(self, x, z):
        """Fractional row and column, or None outside the sampled area."""
        row = (x - self.x0) / self.step
        col = (z - self.z0) / self.step
        if row < 0 or col < 0 or row > self.rows - 1 or col > self.cols - 1:
            return None
        return row, col

    def height(self, x, z):
        """Ground height in metres, blended between the four nearest samples. None outside the map."""
        grid = self._grid(x, z)
        if grid is None:
            return None
        row, col = grid
        row0 = min(int(row), self.rows - 2)
        col0 = min(int(col), self.cols - 2)
        north = row - row0
        east = col - col0
        index = row0 * self.cols + col0
        south_west = self.heights[index]
        south_east = self.heights[index + 1]
        north_west = self.heights[index + self.cols]
        north_east = self.heights[index + self.cols + 1]
        south = south_west + (south_east - south_west) * east
        north_edge = north_west + (north_east - north_west) * east
        return south + (north_edge - south) * north

    def surface(self, x, z):
        """DCS's surface name at the nearest sample ("land", "sea", "road"...). None outside the map."""
        grid = self._grid(x, z)
        if grid is None:
            return None
        row, col = grid
        code = self.surfaces[round(row) * self.cols + round(col)]
        return self.surface_names.get(code, "unknown")

    def is_water(self, x, z):
        name = self.surface(x, z)
        if name is None:
            return None
        return any(word in name.lower() for word in WATER_WORDS)

    def line_of_sight(self, start, start_height, end, end_height):
        """Whether the straight line between two points (x, z) at heights above sea level clears the ground.
        Returns (clear, where_blocked) with where_blocked the (x, z) of the first hit or None."""
        distance = math.hypot(end[0] - start[0], end[1] - start[1])
        steps = max(int(distance / (self.step / 2)), 1)
        for index in range(1, steps):
            fraction = index / steps
            x = start[0] + (end[0] - start[0]) * fraction
            z = start[1] + (end[1] - start[1]) * fraction
            ground = self.height(x, z)
            if ground is None:
                continue
            along = distance * fraction
            curvature_drop = along * (distance - along) / (2.0 * EFFECTIVE_EARTH_RADIUS_M)
            ray = start_height + (end_height - start_height) * fraction - curvature_drop
            if ground > ray:
                return False, (x, z)
        return True, None


def _read_map(folder, theatre, meta_mtime):
    """Read one map from disk. `meta_mtime` is only part of the cache key, so a re-sampled map is read again."""
    base = os.path.join(folder, theatre)
    with open(base + ".json", encoding="utf-8") as file:
        meta = json.load(file)
    heights = array.array("h")
    with open(base + ".height", "rb") as file:
        heights.frombytes(file.read())
    if sys.byteorder != "little":
        heights.byteswap()
    with open(base + ".surface", "rb") as file:
        surfaces = file.read()
    points = meta["rows"] * meta["cols"]
    if len(heights) != points or len(surfaces) != points:
        raise ToolError(f"The terrain files for {theatre} are incomplete. Fly a mission on {theatre} in DCS again "
                        "to sample it again.")
    return MapTerrain(meta, heights, surfaces)


_read_map_cached = functools.lru_cache(maxsize=3)(_read_map)


def for_map(theatre):
    """The terrain of one map, or a refusal that tells the player how to get it."""
    folder = cache_folder()
    if folder is None:
        raise ToolError("No DCS Saved Games folder found. Pick it in the DCS Mission Builder setup window.")
    meta_path = os.path.join(folder, theatre + ".json")
    if not os.path.isfile(meta_path):
        if hook_state() == "missing":
            raise ToolError("Terrain checks need the terrain helper in DCS, which isn't installed. Use "
                            "install_terrain_helper (or the setup window), then fly any mission on "
                            f"{theatre} in DCS once.")
        raise ToolError(f"{theatre}'s terrain hasn't been sampled yet. Fly any mission on {theatre} in DCS once; "
                        "it is sampled in the background while you fly and carries on next time if you stop early.")
    return _read_map_cached(folder, theatre, os.path.getmtime(meta_path))


def preload(theatre):
    """Read a map in the background when a mission on it is opened, so the first terrain question is quick."""
    def read_quietly():
        try:
            for_map(theatre)
        except Exception:
            pass  # the first real question gets the refusal with the reason
    threading.Thread(target=read_quietly, daemon=True).start()


def is_stale(meta):
    """True when DCS has updated since the map was sampled. The data is still used until DCS samples it again."""
    current = settings.dcs_version()
    return bool(current) and meta.get("dcs_version") not in (current, "unknown")
