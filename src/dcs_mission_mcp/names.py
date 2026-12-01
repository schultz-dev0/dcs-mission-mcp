"""Turn the words a player types ("hornet", "batumi", "red", "cap") into the pydcs objects a mission needs.

Players don't know DCS's type ids (FA-18C_hornet, Su-25T), so every lookup accepts loose input and, when it can't
pick one, fails with a short list of what the player may have meant. The model reads that list back to them.
"""
import difflib
import re

import dcs
from dcs import helicopters, planes, ships, task, vehicles
from mcp.server.mcpserver.exceptions import ToolError

MAPS = {
    "caucasus": dcs.terrain.Caucasus,
    "syria": dcs.terrain.Syria,
    "persiangulf": dcs.terrain.PersianGulf,
    "nevada": dcs.terrain.Nevada,
    "normandy": dcs.terrain.Normandy,
    "thechannel": dcs.terrain.TheChannel,
    "marianaislands": dcs.terrain.MarianaIslands,
    "falklands": dcs.terrain.Falklands,
    "sinai": dcs.terrain.Sinai,
    "kola": dcs.terrain.Kola,
    "afghanistan": dcs.terrain.Afghanistan,
    "germanycoldwar": dcs.terrain.Germany,
}
MAP_ALIASES = {
    "gulf": "persiangulf",
    "pg": "persiangulf",
    "nttr": "nevada",
    "channel": "thechannel",
    "marianas": "marianaislands",
    "southatlantic": "falklands",
    "germany": "germanycoldwar",
    "germanycw": "germanycoldwar",
    "coldwargermany": "germanycoldwar",
}

# Roles in the words players use, mapped to DCS's group tasks. The task decides which AI behaviour and which
# default loadout the flight gets.
ROLES = {
    "cap": task.CAP,
    "combat air patrol": task.CAP,
    "cas": task.CAS,
    "close air support": task.CAS,
    "sead": task.SEAD,
    "wild weasel": task.SEAD,
    "strike": task.PinpointStrike,
    "pinpoint strike": task.PinpointStrike,
    "ground attack": task.GroundAttack,
    "escort": task.Escort,
    "intercept": task.Intercept,
    "fighter sweep": task.FighterSweep,
    "sweep": task.FighterSweep,
    "antiship": task.AntishipStrike,
    "anti ship": task.AntishipStrike,
    "runway attack": task.RunwayAttack,
    "awacs": task.AWACS,
    "tanker": task.Refueling,
    "refueling": task.Refueling,
    "transport": task.Transport,
    "recon": task.Reconnaissance,
    "reconnaissance": task.Reconnaissance,
    "afac": task.AFAC,
    "jtac": task.AFAC,
    "none": task.Nothing,
    "nothing": task.Nothing,
}

# Nicknames the community uses. Only names that don't already appear in the type id belong here.
AIRCRAFT_NICKNAMES = {
    "hornet": "FA-18C_hornet",
    "f18": "FA-18C_hornet",
    "viper": "F-16C_50",
    "f16": "F-16C_50",
    "tomcat": "F-14B",
    "f14": "F-14B",
    "warthog": "A-10C_2",
    "hog": "A-10C_2",
    "a10": "A-10C_2",
    "eagle": "F-15C",
    "strikeeagle": "F-15ESE",
    "mudhen": "F-15ESE",
    "harrier": "AV8BNA",
    "flanker": "Su-27",
    "frogfoot": "Su-25T",
    "fulcrum": "MiG-29S",
    "fishbed": "MiG-21Bis",
    "huey": "UH-1H",
    "hip": "Mi-8MT",
    "hind": "Mi-24P",
    "apache": "AH-64D_BLK_II",
    "blackshark": "Ka-50_3",
    "shark": "Ka-50_3",
    "kiowa": "OH58D",
    "chinook": "CH-47Fbl1",
    "tanker": "KC135MPRS",
    "awacs": "E-3A",
}

# ponytail: blue and red only; pydcs keeps no neutral coalition. Add one if a player asks for neutrals.
COALITION_DEFAULT_COUNTRY = {"blue": "USA", "red": "Russia"}


def squash(text):
    """Lowercase and drop everything that isn't a letter or digit, so "F/A-18C" and "fa18c" compare equal."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def pick(what, typed, choices, nicknames=None):
    """Find the one entry of `choices` (a dict keyed by display name) that the player meant by `typed`."""
    wanted = squash(typed)
    by_squashed = {squash(name): name for name in choices}

    if wanted in by_squashed:
        return choices[by_squashed[wanted]]
    if nicknames and wanted in nicknames:
        return choices[nicknames[wanted]]

    containing = [name for key, name in by_squashed.items() if wanted and wanted in key]
    if len(containing) == 1:
        return choices[containing[0]]

    close = difflib.get_close_matches(wanted, by_squashed.keys(), n=6, cutoff=0.6)
    suggestions = containing[:8] or [by_squashed[key] for key in close]
    if suggestions:
        raise ToolError(f"More than one {what} could match '{typed}'. Did you mean: {', '.join(suggestions)}?")
    raise ToolError(f"No {what} called '{typed}'. Ask the player to say it another way, or list the choices.")


def map_class(typed):
    wanted = squash(typed)
    wanted = MAP_ALIASES.get(wanted, wanted)
    if wanted in MAPS:
        return MAPS[wanted]
    raise ToolError(f"No map called '{typed}'. The maps are: {', '.join(map_names())}.")


def map_names():
    return [cls().name for cls in MAPS.values()]


def aircraft_type(typed):
    choices = dict(planes.plane_map)
    choices.update(helicopters.helicopter_map)
    nicknames = {key: value for key, value in AIRCRAFT_NICKNAMES.items() if value in choices}
    return pick("aircraft", typed, choices, nicknames)


def ground_unit_type(typed):
    """Vehicles are matched on their display name ("SAM Hawk SR (AN/MPQ-50)") as well as their id ("Hawk sr")."""
    choices = {}
    for unit_type in vehicles.vehicle_map.values():
        choices[unit_type.id] = unit_type
        if getattr(unit_type, "name", None):
            choices[unit_type.name] = unit_type
    return pick("ground unit", typed, choices)


def ship_type(typed):
    choices = {}
    for unit_type in ships.ship_map.values():
        choices[unit_type.id] = unit_type
        if getattr(unit_type, "name", None):
            choices[unit_type.name] = unit_type
    return pick("ship", typed, choices)


def role_task(typed):
    wanted = str(typed).lower().replace("-", " ").strip()
    if wanted in ROLES:
        return ROLES[wanted]
    raise ToolError(f"No role called '{typed}'. The roles are: {', '.join(sorted(set(ROLES)))}.")


def airfield(terrain, typed):
    return pick("airfield on " + terrain.name, typed, terrain.airports)


def country(mission, coalition, country_name=None):
    side = str(coalition).lower()
    if side not in COALITION_DEFAULT_COUNTRY:
        raise ToolError(f"Coalition must be blue or red, not '{coalition}'.")
    name = country_name or COALITION_DEFAULT_COUNTRY[side]
    found = mission.country(name)
    if found is None:
        raise ToolError(f"No country called '{name}' in this mission.")
    return found
