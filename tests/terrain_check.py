"""The DCS terrain helper and the Python reader agree on the cache format, and a stopped sampling run resumes.

Runs the real helper under LuaJIT or Lua 5.1 with tests/fake_dcs.lua standing in for DCS.
Run: uv run python tests/terrain_check.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import warnings

warnings.simplefilter("ignore", SyntaxWarning)  # pydcs's generated weapon tables carry bad escapes

from dcs_mission_mcp import terrain

HERE = os.path.dirname(os.path.abspath(__file__))


def lua():
    for name in ("luajit", "lua5.1", "lua"):
        if shutil.which(name):
            return name
    sys.exit("terrain_check needs luajit or lua5.1 on the PATH")


def run_hook(write_dir, install_dir, frames):
    result = subprocess.run(
        [lua(), os.path.join(HERE, "fake_dcs.lua"), terrain.HOOK_SOURCE, write_dir, install_dir, frames],
        capture_output=True, text=True, check=True,
    )
    return result.stdout


def main():
    root = tempfile.mkdtemp(prefix="dcs-mission-terrain-")
    saved_games = os.path.join(root, "Saved Games", "DCS")
    install = os.path.join(root, "DCS World")
    os.makedirs(saved_games)
    os.makedirs(install)
    with open(os.path.join(install, "autoupdate.cfg"), "w") as file:
        file.write('{\n  "version": "2.9.99.1",\n  "branch": "release"\n}\n')
    os.environ["DCS_SAVED_GAMES"] = saved_games
    os.environ["DCS_INSTALL_DIR"] = install

    first = run_hook(saved_games + "/", install, "1")
    assert "from row 0" in first, first
    assert not terrain.cached_maps(), "a stopped run must not look complete"
    second = run_hook(saved_games + "/", install, "all")
    assert "from row 0" not in second, "the second flight should carry on, not start over: " + second
    assert "terrain sampled" in second, second

    meta = terrain.cached_maps()["TestMap"]
    assert meta["dcs_version"] == "2.9.99.1" and meta["rows"] == 401 and meta["cols"] == 401, meta
    assert not terrain.is_stale(meta)

    ground = terrain.for_map("TestMap")
    for x, z in ((0, 0), (1234, -5678), (-40000, 10000), (333.3, 777.7)):
        expected = 100 + x / 100 + z / 200
        assert abs(ground.height(x, z) - expected) < 1.0, (x, z, ground.height(x, z), expected)
    assert ground.height(60000, 0) is None, "outside the map"
    assert ground.surface(0, 0) == "land" and ground.is_water(0, 30000)

    # The ground rises 1 m per 100 m north. A line 100 m above it all the way clears. A level line at 85 m from
    # 20 km south to 20 km north would touch flat-earth ground at x = -1.5 km; Earth's curvature drops the ray
    # about 23 m mid-way over 40 km, so it hits earlier, near x = -3.75 km.
    clear, _ = ground.line_of_sight((0, 0), 200, (0, 10000), 300)
    assert clear
    clear, where = ground.line_of_sight((-20000, 0), 85, (20000, 0), 85)
    assert not clear and -4000 < where[0] < -3500, where

    # A DCS update makes the cache stale; running the helper again replaces it.
    with open(os.path.join(install, "autoupdate.cfg"), "w") as file:
        file.write('{"version": "2.9.100.1"}')
    assert terrain.is_stale(terrain.cached_maps()["TestMap"])
    run_hook(saved_games + "/", install, "all")
    assert terrain.cached_maps()["TestMap"]["dcs_version"] == "2.9.100.1"

    assert terrain.hook_state() == "missing"
    terrain.install_hook()
    assert terrain.hook_state() == "installed"
    print("ok")


if __name__ == "__main__":
    main()
