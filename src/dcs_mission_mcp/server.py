"""The MCP server: the tools the AI calls to build and edit DCS missions.

Each tool is written for a player who has never opened a config file. Names say what the tool does, inputs take the
words a player uses (aircraft nicknames, airfield names, feet and knots), and every error says what to try instead.
"""
import datetime
import logging
import math
import os
import shutil
import sys
import tempfile

import dcs
from dcs import cloud_presets, mapping, task, weather
from dcs.mission import StartType
from dcs.terrain import NoParkingSlotError
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dcs_mission_mcp import names, settings, sites, terrain

settings.apply_to_pydcs()
if sys.platform != "win32":
    logging.getLogger("pydcs").setLevel(logging.CRITICAL)  # logs every registry lookup as an error off Windows

GUIDANCE = """\
You are helping a DCS World player build or change a mission. Most of them are not programmers.

- Talk in plain words and DCS terms they know (flight, two-ship, CAP, SAM site, waypoint, F10 map). Never show tool
  names, ids or JSON unless they ask.
- Ask before guessing when a choice changes what they get: which map, which side, cold or hot start, player slots.
  Everything else: pick a sensible default and say what you picked.
- Places: airfields are the easiest anchor ("15 nm north-east of Batumi"). Use near_airfield + distance_nm +
  bearing_deg for those. Use lat/lon only when the player gives coordinates.
- Nothing is written to disk until save_mission. Save when a piece of work is done, then tell the player the full
  file path and that they can open it in the Mission Editor. The first save over an existing file keeps a copy of the
  original next to it, ending in .backup.miz.
- If a tool refuses, read its message: it usually lists what the player may have meant. Ask them which.
- Terrain questions (height, water, line of sight) need the map sampled once inside the player's DCS. If a terrain
  tool says it isn't, explain that in one sentence: fly any mission on that map once, it happens in the background.
- Before placing ground units or SAM sites, check the spot isn't water. Before promising a radar sees a valley,
  check line of sight.
"""

mcp = MCPServer("DCS Mission Builder", instructions=GUIDANCE)

FEET_TO_METRES = 0.3048
KNOTS_TO_KMH = 1.852
NM_TO_METRES = 1852.0

START_TYPES = {
    "cold": StartType.Cold,
    "parking cold": StartType.Cold,
    "hot": StartType.Warm,
    "parking hot": StartType.Warm,
    "warm": StartType.Warm,
    "runway": StartType.Runway,
}

WEATHER_CLOUDS = {
    "clear": None,
    "few clouds": cloud_presets.Clouds.LightScattered1,
    "scattered": cloud_presets.Clouds.Scattered1,
    "broken": cloud_presets.Clouds.Broken1,
    "overcast": cloud_presets.Clouds.Overcast1,
    "rain": cloud_presets.Clouds.OvercastAndRain1,
}

# Open missions by handle. A mission lives here from open/start until close, so edits pile up and nothing touches
# the file until it is saved.
open_missions = {}


def missions_folder():
    """The player's DCS Missions folder, where a bare file name is opened from and saved to."""
    if os.environ.get("DCS_MISSIONS_DIR"):
        return os.environ["DCS_MISSIONS_DIR"]
    saved_games = settings.saved_games_dir()
    return os.path.join(saved_games, "Missions") if saved_games else None


def full_path(file_name):
    path = os.path.expanduser(os.path.expandvars(file_name))
    if not path.lower().endswith(".miz"):
        path += ".miz"
    if os.path.dirname(path):
        return path
    folder = missions_folder()
    if folder is None:
        raise ToolError("No DCS Missions folder found. Give the full path to the .miz file, or pick the Saved Games "
                        "folder in the DCS Mission Builder setup window.")
    return os.path.join(folder, path)


def new_handle(base):
    handle = base
    number = 2
    while handle in open_missions:
        handle = f"{base}-{number}"
        number += 1
    return handle


def get_mission(mission):
    if mission not in open_missions:
        open_list = ", ".join(open_missions) or "none"
        raise ToolError(f"No open mission called '{mission}'. Open missions: {open_list}.")
    return open_missions[mission]["mission"]


def position(dcs_mission, lat=None, lon=None, near_airfield=None, distance_nm=0.0, bearing_deg=0.0):
    """A point from either coordinates or "distance and bearing from an airfield"."""
    if lat is not None and lon is not None:
        return mapping.Point.from_latlng(mapping.LatLng(lat, lon), dcs_mission.terrain)
    if near_airfield:
        anchor = names.airfield(dcs_mission.terrain, near_airfield).position
        return anchor.point_from_heading(bearing_deg, distance_nm * NM_TO_METRES)
    raise ToolError("Say where: give lat and lon, or near_airfield (with distance_nm and bearing_deg if not on it).")


def describe_point(point):
    latlng = point.latlng()
    return f"{latlng.lat:.4f}, {latlng.lng:.4f}"


def find_group(dcs_mission, group_name):
    group = dcs_mission.find_group(group_name)
    if group is None:
        group = dcs_mission.find_group(group_name, search="match")
    if group is None:
        raise ToolError(f"No group called '{group_name}'. describe_mission lists the groups.")
    return group


@mcp.tool()
def list_maps() -> list[str]:
    """The DCS maps missions can be built on."""
    return names.map_names()


@mcp.tool()
def start_new_mission(map: str) -> dict:
    """Start a new, empty mission on a map (e.g. "Caucasus", "Syria", "Persian Gulf"). Returns its handle."""
    dcs_mission = dcs.Mission(names.map_class(map)())
    handle = new_handle("new-" + names.squash(dcs_mission.terrain.name))
    open_missions[handle] = {"mission": dcs_mission, "path": None}
    terrain.preload(dcs_mission.terrain.name)
    return {"mission": handle, "map": dcs_mission.terrain.name, "saved": False}


@mcp.tool()
def open_mission(file: str) -> dict:
    """Open a .miz file. A bare name like "strike.miz" is looked for in the player's DCS Missions folder."""
    path = full_path(file)
    if not os.path.isfile(path):
        folder = os.path.dirname(path)
        found = sorted(name for name in os.listdir(folder) if name.endswith(".miz")) if os.path.isdir(folder) else []
        raise ToolError(f"No file at {path}. Missions in that folder: {', '.join(found) or 'none'}.")

    dcs_mission = dcs.Mission()
    problems = dcs_mission.load_file(path)
    handle = new_handle(os.path.splitext(os.path.basename(path))[0])
    open_missions[handle] = {"mission": dcs_mission, "path": path}
    terrain.preload(dcs_mission.terrain.name)
    return {
        "mission": handle,
        "map": dcs_mission.terrain.name,
        "file": path,
        "load_warnings": [str(problem) for problem in problems],
    }


@mcp.tool()
def save_mission(mission: str, file: str | None = None) -> dict:
    """Write the mission to disk. Without a file it saves over the file it was opened from.

    The first save over an existing file keeps the original as <name>.backup.miz. The write goes to a temporary
    file first, so a crash never leaves a half-written mission.
    """
    entry = open_missions.get(mission)
    if entry is None:
        get_mission(mission)
    if file:
        path = full_path(file)
    elif entry["path"]:
        path = entry["path"]
    else:
        raise ToolError("This mission has never been saved. Give a file name, e.g. \"my mission.miz\".")

    backup = None
    if os.path.isfile(path):
        backup = path[:-4] + ".backup.miz"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)

    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    handle, temporary = tempfile.mkstemp(suffix=".miz", dir=folder)
    os.close(handle)
    try:
        entry["mission"].save(temporary)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)

    entry["path"] = path
    return {"saved_to": path, "backup_of_original": backup}


@mcp.tool()
def close_mission(mission: str) -> str:
    """Forget an open mission. Unsaved changes are lost."""
    get_mission(mission)
    del open_missions[mission]
    return f"Closed {mission}."


@mcp.tool()
def describe_mission(mission: str) -> dict:
    """What's in the mission: map, time, weather, briefing and every group per side with its units and location."""
    dcs_mission = get_mission(mission)
    sides = {}
    for side_name, coalition in dcs_mission.coalition.items():
        groups = []
        for country in coalition.countries.values():
            categories = {
                "plane": country.plane_group,
                "helicopter": country.helicopter_group,
                "ground": country.vehicle_group,
                "ship": country.ship_group,
                "static": country.static_group,
            }
            for category, group_list in categories.items():
                for group in group_list:
                    unit_types = sorted({unit.type for unit in group.units})
                    groups.append({
                        "name": group.name,
                        "kind": category,
                        "country": country.name,
                        "units": len(group.units),
                        "types": unit_types,
                        "at": describe_point(group.position),
                    })
        sides[side_name] = groups

    return {
        "map": dcs_mission.terrain.name,
        "start_time": dcs_mission.start_time.strftime("%Y-%m-%d %H:%M"),
        "weather": dcs_mission.weather.name,
        "briefing": dcs_mission.description_text()[:300],
        "groups": sides,
    }


@mcp.tool()
def list_airfields(mission: str) -> list[dict]:
    """Every airfield on the mission's map, with its position and who owns it."""
    dcs_mission = get_mission(mission)
    airfields = []
    for airport in dcs_mission.terrain.airports.values():
        airfields.append({"name": airport.name, "at": describe_point(airport.position), "side": airport.coalition})
    return airfields


@mcp.tool()
def find_unit_type(kind: str, search: str = "") -> list[str]:
    """Search the unit types DCS knows. kind is "aircraft", "ground" or "ship"; search filters by any part of the
    name ("hornet", "abrams", "SA-11"). Use it when the player names something a tool didn't recognise."""
    if kind == "aircraft":
        type_names = list(dcs.planes.plane_map) + list(dcs.helicopters.helicopter_map)
    elif kind == "ground":
        type_names = [unit_type.name or unit_type.id for unit_type in dcs.vehicles.vehicle_map.values()]
    elif kind == "ship":
        type_names = [unit_type.name or unit_type.id for unit_type in dcs.ships.ship_map.values()]
    else:
        raise ToolError("kind must be aircraft, ground or ship.")
    wanted = names.squash(search)
    return sorted(name for name in type_names if wanted in names.squash(name))[:60]


@mcp.tool()
def add_flight(
    mission: str,
    aircraft: str,
    role: str,
    coalition: str,
    count: int = 2,
    start: str = "cold",
    airfield: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
    altitude_ft: int = 20000,
    speed_kts: int = 350,
    player_slots: str = "none",
    country: str | None = None,
    name: str | None = None,
) -> dict:
    """Add a flight of aircraft with a role, armed with DCS's default loadout for that role.

    aircraft: type or nickname ("F/A-18C", "hornet", "Su-27", "huey").
    role: cap, cas, sead, strike, ground attack, escort, intercept, sweep, antiship, runway attack, awacs, tanker,
          transport, recon, afac, none.
    coalition: blue or red. country defaults to USA (blue) or Russia (red).
    start: "cold", "hot" or "runway" at `airfield`, or "air" at a position (lat/lon, or near_airfield +
           distance_nm + bearing_deg) at altitude_ft and speed_kts.
    player_slots: "none" (all AI), "lead" (the lead is the player) or "all" (every aircraft a client slot for
                  multiplayer).
    Add waypoints afterwards with add_waypoint.
    """
    dcs_mission = get_mission(mission)
    aircraft_type = names.aircraft_type(aircraft)
    main_task = names.role_task(role)
    flight_country = names.country(dcs_mission, coalition, country)
    group_name = name or f"{flight_country.name} {aircraft_type.id} {role.upper()}"

    if start == "air":
        point = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)
        group = dcs_mission.flight_group_inflight(
            flight_country, group_name, aircraft_type, point,
            altitude=int(altitude_ft * FEET_TO_METRES), speed=int(speed_kts * KNOTS_TO_KMH),
            maintask=main_task, group_size=count,
        )
    else:
        if start not in START_TYPES:
            raise ToolError("start must be cold, hot, runway or air.")
        if not airfield:
            raise ToolError("A ground start needs an airfield. Give airfield, or use start=\"air\".")
        airport = names.airfield(dcs_mission.terrain, airfield)
        try:
            group = dcs_mission.flight_group_from_airport(
                flight_country, group_name, aircraft_type, airport,
                maintask=main_task, start_type=START_TYPES[start], group_size=count,
            )
        except NoParkingSlotError:
            raise ToolError(f"Not enough free parking at {airport.name} for {count} {aircraft_type.id}. "
                            "Try fewer aircraft, another airfield, or an air start.")

    loadout_note = "Armed with DCS's default loadout for the role."
    try:
        group.load_task_default_loadout(main_task)
    except Exception as error:  # pydcs raises several kinds here when it can't find DCS's payload files
        loadout_note = f"No loadout set ({error}). Set weapons in the Mission Editor."
    if all(not unit.pylons for unit in group.units) and main_task not in (task.Nothing, task.Transport):
        loadout_note = "No default loadout found for this aircraft and role; it carries no weapons yet."

    if player_slots == "lead":
        group.units[0].set_player()
    elif player_slots == "all":
        for unit in group.units:
            unit.set_client()
    elif player_slots != "none":
        raise ToolError("player_slots must be none, lead or all.")

    return {
        "group": group.name,
        "aircraft": aircraft_type.id,
        "count": count,
        "role": main_task.name,
        "at": describe_point(group.position),
        "loadout": loadout_note,
    }


@mcp.tool()
def add_ground_group(
    mission: str,
    unit: str,
    coalition: str,
    count: int = 4,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
    heading_deg: float = 0.0,
    country: str | None = None,
    name: str | None = None,
) -> dict:
    """Add a group of ground vehicles of one type ("T-72B", "Abrams", "ZSU-23-4 Shilka", "Ural truck").
    For a whole SAM site use add_air_defence_site instead. Give it somewhere to go with add_waypoint."""
    dcs_mission = get_mission(mission)
    unit_type = names.ground_unit_type(unit)
    group_country = names.country(dcs_mission, coalition, country)
    point = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)
    group_name = name or f"{group_country.name} {unit_type.id}"
    group = dcs_mission.vehicle_group(group_country, group_name, unit_type, point, heading_deg, count)
    return {"group": group.name, "unit": unit_type.id, "count": count, "at": describe_point(point)}


@mcp.tool()
def add_ship_group(
    mission: str,
    ship: str,
    coalition: str,
    count: int = 1,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
    heading_deg: float = 0.0,
    country: str | None = None,
    name: str | None = None,
) -> dict:
    """Add a group of ships of one type ("CVN-74 Stennis", "Ticonderoga", "Moskva"). Check the spot is at sea."""
    dcs_mission = get_mission(mission)
    unit_type = names.ship_type(ship)
    group_country = names.country(dcs_mission, coalition, country)
    point = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)
    group_name = name or f"{group_country.name} {unit_type.id}"
    group = dcs_mission.ship_group(group_country, group_name, unit_type, point, heading_deg, count)
    return {"group": group.name, "ship": unit_type.id, "count": count, "at": describe_point(point)}


@mcp.tool()
def add_air_defence_site(
    mission: str,
    system: str,
    coalition: str,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
    heading_deg: float = 0.0,
    country: str | None = None,
    name: str | None = None,
) -> dict:
    """Place a complete SAM site in one go: radars, command post and launchers laid out round a centre.
    system: SA-2, SA-3, SA-6, SA-10, SA-11, Patriot, Hawk, NASAMS, Rapier, or EWR (early-warning radar).
    Russian names work too ("Buk", "S-300", "Kub")."""
    dcs_mission = get_mission(mission)
    group_country = names.country(dcs_mission, coalition, country)
    centre = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)
    site_name, _ = sites.site_layout(system)
    group_name = name or f"{group_country.name} {site_name} site"
    site_name, group = sites.place_site(dcs_mission, group_country, group_name, system, centre, heading_deg)
    unit_types = sorted({unit.type for unit in group.units})
    return {"group": group.name, "system": site_name, "units": len(group.units), "types": unit_types,
            "at": describe_point(centre)}


@mcp.tool()
def add_waypoint(
    mission: str,
    group: str,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
    altitude_ft: int = 20000,
    speed_kts: int = 350,
    orbit: str = "none",
) -> dict:
    """Add a waypoint at the end of a group's route.

    For aircraft, altitude_ft and speed_kts apply. orbit makes the flight hold there: "circle" circles this point;
    "racetrack" flies a racetrack between this waypoint and the NEXT one, so add that second waypoint too (the usual
    CAP, tanker and AWACS setup). Ground groups and ships ignore altitude and orbit, and speed is road speed.
    """
    dcs_mission = get_mission(mission)
    target_group = find_group(dcs_mission, group)
    point = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)

    if isinstance(target_group, dcs.unitgroup.FlyingGroup):
        altitude = int(altitude_ft * FEET_TO_METRES)
        speed = int(speed_kts * KNOTS_TO_KMH)
        waypoint = target_group.add_waypoint(point, altitude, speed)
        if orbit == "circle":
            waypoint.tasks.append(task.OrbitAction(altitude, speed, task.OrbitAction.OrbitPattern.Circle))
        elif orbit == "racetrack":
            waypoint.tasks.append(task.OrbitAction(altitude, speed, task.OrbitAction.OrbitPattern.RaceTrack))
        elif orbit != "none":
            raise ToolError("orbit must be none, circle or racetrack.")
    else:
        target_group.add_waypoint(point, speed=int(speed_kts * KNOTS_TO_KMH))

    return {"group": target_group.name, "waypoint_number": len(target_group.points) - 1, "at": describe_point(point)}


@mcp.tool()
def set_weather(
    mission: str,
    clouds: str = "clear",
    wind_kts: float = 0.0,
    wind_from_deg: float = 0.0,
    visibility_km: float = 80.0,
    fog: bool = False,
    temperature_c: float | None = None,
) -> dict:
    """Set the weather. clouds: clear, few clouds, scattered, broken, overcast or rain.
    wind_from_deg is where the wind blows FROM, as pilots say it. Wind is set the same at every height."""
    dcs_mission = get_mission(mission)
    if clouds not in WEATHER_CLOUDS:
        raise ToolError(f"clouds must be one of: {', '.join(WEATHER_CLOUDS)}.")

    mission_weather = dcs_mission.weather
    preset = WEATHER_CLOUDS[clouds]
    if preset is None:
        mission_weather.clouds_preset = None
        mission_weather.clouds_density = 0
    else:
        mission_weather.clouds_preset = preset.value
        mission_weather.clouds_base = (preset.value.min_base + preset.value.max_base) // 2

    # DCS stores the direction the wind blows TO, in m/s; pilots give where it comes FROM, in knots.
    blows_to = (wind_from_deg + 180.0) % 360.0
    speed_ms = wind_kts * 0.514444
    mission_weather.wind_at_ground = weather.Wind(blows_to, speed_ms)
    mission_weather.wind_at_2000 = weather.Wind(blows_to, speed_ms)
    mission_weather.wind_at_8000 = weather.Wind(blows_to, speed_ms)
    mission_weather.visibility_distance = int(visibility_km * 1000)
    mission_weather.enable_fog = fog
    if temperature_c is not None:
        mission_weather.season_temperature = temperature_c
    mission_weather.name = f"{clouds}, wind {wind_from_deg:03.0f}/{wind_kts:.0f} kt"
    return {"weather": mission_weather.name}


@mcp.tool()
def set_mission_time(mission: str, date: str | None = None, time: str | None = None) -> dict:
    """Set the mission's start date ("2024-06-15") and/or local time ("05:30")."""
    dcs_mission = get_mission(mission)
    start = dcs_mission.start_time
    try:
        if date:
            day = datetime.date.fromisoformat(date)
            start = start.replace(year=day.year, month=day.month, day=day.day)
        if time:
            clock = datetime.time.fromisoformat(time)
            start = start.replace(hour=clock.hour, minute=clock.minute, second=0)
    except ValueError:
        raise ToolError("Give the date as YYYY-MM-DD (2024-06-15) and the time as HH:MM (05:30).")
    dcs_mission.start_time = start
    return {"start_time": start.strftime("%Y-%m-%d %H:%M")}


@mcp.tool()
def set_briefing(mission: str, situation: str | None = None, blue_task: str | None = None,
                 red_task: str | None = None) -> dict:
    """Write the briefing players read before they fly: the situation, and each side's task."""
    dcs_mission = get_mission(mission)
    if situation is not None:
        dcs_mission.set_description_text(situation)
    if blue_task is not None:
        dcs_mission.set_description_bluetask_text(blue_task)
    if red_task is not None:
        dcs_mission.set_description_redtask_text(red_task)
    return {"briefing_set": True}


def ground_at(dcs_mission, point):
    ground = terrain.for_map(dcs_mission.terrain.name)
    height = ground.height(point.x, point.y)
    if height is None:
        raise ToolError("That point is outside the map.")
    return ground, height


@mcp.tool()
def terrain_status() -> dict:
    """Which maps have their terrain sampled on this machine, whether DCS has updated since, and whether the terrain
    helper is installed in DCS. Terrain checks work only on sampled maps."""
    maps = {}
    for theatre, meta in terrain.cached_maps().items():
        maps[theatre] = {"sampled_with_dcs": meta.get("dcs_version"), "out_of_date": terrain.is_stale(meta)}
    return {
        "helper_in_dcs": terrain.hook_state(),
        "dcs_version": settings.dcs_version(),
        "saved_games_folder": settings.saved_games_dir(),
        "maps": maps,
        "note": "A map is sampled the first time the player flies any mission on it with the helper installed. "
                "Out-of-date maps still work and are sampled again on the next flight there.",
    }


@mcp.tool()
def install_terrain_helper() -> dict:
    """Put the terrain helper into DCS (Saved Games/DCS/Scripts/Hooks). It samples each map's ground once per DCS
    version, in the background while the player flies, using DCS's own terrain functions. It sends nothing anywhere
    and changes nothing in DCS; deleting the file removes it."""
    path = terrain.install_hook()
    return {"installed_at": path, "next": "Fly any mission on the map you want terrain checks for. DCS can be "
                                          "running: it is picked up at the next mission start."}


@mcp.tool()
def ground_height(
    mission: str,
    lat: float | None = None,
    lon: float | None = None,
    near_airfield: str | None = None,
    distance_nm: float = 0.0,
    bearing_deg: float = 0.0,
) -> dict:
    """Ground height and surface (land, water, road...) at a point, from DCS's own terrain."""
    dcs_mission = get_mission(mission)
    point = position(dcs_mission, lat, lon, near_airfield, distance_nm, bearing_deg)
    ground, height = ground_at(dcs_mission, point)
    return {
        "at": describe_point(point),
        "height_ft": round(height / FEET_TO_METRES),
        "height_m": round(height),
        "surface": ground.surface(point.x, point.y),
        "water": ground.is_water(point.x, point.y),
    }


@mcp.tool()
def check_line_of_sight(
    mission: str,
    from_lat: float | None = None,
    from_lon: float | None = None,
    from_airfield: str | None = None,
    from_distance_nm: float = 0.0,
    from_bearing_deg: float = 0.0,
    from_height_above_ground_ft: float = 30.0,
    to_lat: float | None = None,
    to_lon: float | None = None,
    to_airfield: str | None = None,
    to_distance_nm: float = 0.0,
    to_bearing_deg: float = 0.0,
    to_altitude_ft: float | None = None,
    to_height_above_ground_ft: float = 10.0,
) -> dict:
    """Can one point see another past the hills? E.g. can a SAM radar 30 ft up see a valley, or a target at
    500 ft. The target height is to_altitude_ft above sea level if given, else to_height_above_ground_ft.
    Hills and Earth's curvature count; buildings and trees don't."""
    dcs_mission = get_mission(mission)
    start = position(dcs_mission, from_lat, from_lon, from_airfield, from_distance_nm, from_bearing_deg)
    end = position(dcs_mission, to_lat, to_lon, to_airfield, to_distance_nm, to_bearing_deg)
    ground, start_ground = ground_at(dcs_mission, start)
    _, end_ground = ground_at(dcs_mission, end)

    start_height = start_ground + from_height_above_ground_ft * FEET_TO_METRES
    if to_altitude_ft is not None:
        end_height = to_altitude_ft * FEET_TO_METRES
    else:
        end_height = end_ground + to_height_above_ground_ft * FEET_TO_METRES

    clear, blocked_at = ground.line_of_sight((start.x, start.y), start_height, (end.x, end.y), end_height)
    distance_nm = math.hypot(end.x - start.x, end.y - start.y) / NM_TO_METRES
    answer = {"can_see": clear, "distance_nm": round(distance_nm, 1)}
    if blocked_at:
        blocking_point = mapping.Point(blocked_at[0], blocked_at[1], dcs_mission.terrain)
        answer["blocked_by_ground_at"] = describe_point(blocking_point)
        answer["blocking_ground_ft"] = round(ground.height(*blocked_at) / FEET_TO_METRES)
    return answer


@mcp.tool()
def terrain_profile(
    mission: str,
    from_lat: float | None = None,
    from_lon: float | None = None,
    from_airfield: str | None = None,
    from_distance_nm: float = 0.0,
    from_bearing_deg: float = 0.0,
    to_lat: float | None = None,
    to_lon: float | None = None,
    to_airfield: str | None = None,
    to_distance_nm: float = 0.0,
    to_bearing_deg: float = 0.0,
    points: int = 20,
) -> dict:
    """Ground height along a straight line, for planning a low-level route or checking a ridge between two places.
    Also gives the highest point."""
    dcs_mission = get_mission(mission)
    start = position(dcs_mission, from_lat, from_lon, from_airfield, from_distance_nm, from_bearing_deg)
    end = position(dcs_mission, to_lat, to_lon, to_airfield, to_distance_nm, to_bearing_deg)
    ground = terrain.for_map(dcs_mission.terrain.name)
    points = max(2, min(points, 200))
    distance_nm = math.hypot(end.x - start.x, end.y - start.y) / NM_TO_METRES

    samples = []
    for index in range(points):
        fraction = index / (points - 1)
        x = start.x + (end.x - start.x) * fraction
        z = start.y + (end.y - start.y) * fraction
        height = ground.height(x, z)
        samples.append({
            "nm_along": round(distance_nm * fraction, 1),
            "height_ft": None if height is None else round(height / FEET_TO_METRES),
            "surface": ground.surface(x, z),
        })
    known = [sample for sample in samples if sample["height_ft"] is not None]
    highest = max(known, key=lambda sample: sample["height_ft"]) if known else None
    return {"distance_nm": round(distance_nm, 1), "highest": highest, "profile": samples}


def serve():
    mcp.run()
