"""Air-defence sites placed as one group: the radars in the middle, the launchers on a ring round them.

The layouts are our own simplification of how each system deploys (one search radar, its tracking radar or command
post, launchers spaced out so one bomb can't take two). They are good enough for the AI to work; they don't copy any
template file.
"""
from dcs import mapping
from dcs.vehicles import AirDefence
from mcp.server.mcpserver.exceptions import ToolError

# Each entry: (unit type, how many, distance from the centre in metres). Distance 0 units are spread on a small
# ring of their own so they don't stand on top of each other.
SITES = {
    "SA-2": [(AirDefence.P_19_s_125_sr, 1, 0), (AirDefence.SNR_75V, 1, 0), (AirDefence.S_75M_Volhov, 6, 300)],
    "SA-3": [(AirDefence.P_19_s_125_sr, 1, 0), (AirDefence.Snr_s_125_tr, 1, 0), (AirDefence.X_5p73_s_125_ln, 4, 250)],
    "SA-6": [(AirDefence.Kub_1S91_str, 1, 0), (AirDefence.Kub_2P25_ln, 4, 250)],
    "SA-10": [
        (AirDefence.S_300PS_54K6_cp, 1, 0),
        (AirDefence.S_300PS_40B6MD_sr, 1, 0),
        (AirDefence.S_300PS_40B6M_tr, 1, 0),
        (AirDefence.S_300PS_64H6E_sr, 1, 0),
        (AirDefence.S_300PS_5P85C_ln, 4, 400),
        (AirDefence.S_300PS_5P85D_ln, 4, 600),
    ],
    "SA-11": [(AirDefence.SA_11_Buk_CC_9S470M1, 1, 0), (AirDefence.SA_11_Buk_SR_9S18M1, 1, 0),
              (AirDefence.SA_11_Buk_LN_9A310M1, 4, 300)],
    "Patriot": [
        (AirDefence.Patriot_cp, 1, 0),
        (AirDefence.Patriot_ECS, 1, 0),
        (AirDefence.Patriot_str, 1, 0),
        (AirDefence.Patriot_EPP, 1, 0),
        (AirDefence.Patriot_AMG, 1, 0),
        (AirDefence.Patriot_ln, 4, 300),
    ],
    "Hawk": [(AirDefence.Hawk_pcp, 1, 0), (AirDefence.Hawk_sr, 1, 0), (AirDefence.Hawk_tr, 1, 0),
             (AirDefence.Hawk_cwar, 1, 0), (AirDefence.Hawk_ln, 3, 250)],
    "NASAMS": [(AirDefence.NASAMS_Command_Post, 1, 0), (AirDefence.NASAMS_Radar_MPQ64F1, 1, 0),
               (AirDefence.NASAMS_LN_C, 3, 250)],
    "Rapier": [(AirDefence.Rapier_fsa_blindfire_radar, 1, 0), (AirDefence.Rapier_fsa_optical_tracker_unit, 1, 0),
               (AirDefence.Rapier_fsa_launcher, 3, 150)],
    "EWR": [(AirDefence.X_1L13_EWR, 1, 0)],
}

SITE_ALIASES = {
    "s75": "SA-2", "guideline": "SA-2",
    "s125": "SA-3", "goa": "SA-3", "neva": "SA-3",
    "kub": "SA-6", "gainful": "SA-6",
    "s300": "SA-10", "grumble": "SA-10",
    "buk": "SA-11", "gadfly": "SA-11",
    "mim104": "Patriot",
    "mim23": "Hawk",
    "earlywarning": "EWR", "earlywarningradar": "EWR",
}

CENTRE_RING_M = 40


def site_layout(system):
    """The unit list for a system name the player typed ("sa11", "Buk", "patriot")."""
    wanted = "".join(ch for ch in system.lower() if ch.isalnum())
    for name in SITES:
        if wanted == "".join(ch for ch in name.lower() if ch.isalnum()):
            return name, SITES[name]
    if wanted in SITE_ALIASES:
        name = SITE_ALIASES[wanted]
        return name, SITES[name]
    raise ToolError(f"No air-defence site called '{system}'. The sites are: {', '.join(SITES)}.")


def unit_positions(centre, heading, layout):
    """Where each unit of the site stands, in layout order: centre units on a small ring, launchers on the big one."""
    centre_units = [unit_type for unit_type, count, distance in layout if distance == 0 for _ in range(count)]
    positions = []
    for index, unit_type in enumerate(centre_units):
        bearing = heading + 360.0 * index / max(len(centre_units), 1)
        positions.append((unit_type, centre.point_from_heading(bearing, CENTRE_RING_M)))

    for unit_type, count, distance in layout:
        if distance == 0:
            continue
        for index in range(count):
            bearing = heading + 360.0 * index / count
            positions.append((unit_type, centre.point_from_heading(bearing, distance)))
    return positions


def place_site(mission, country, group_name, system, centre, heading=0):
    """One vehicle group holding the whole site, so killing the radar matters to every launcher in it."""
    site_name, layout = site_layout(system)
    positions = unit_positions(centre, heading, layout)

    first_type, first_position = positions[0]
    group = mission.vehicle_group(country, group_name, first_type, first_position, heading)
    for index, (unit_type, position) in enumerate(positions[1:], start=2):
        unit = mission.vehicle(f"{group_name}-{index}", unit_type)
        unit.position = mapping.Point(position.x, position.y, mission.terrain)
        unit.heading = heading
        group.add_unit(unit)
    return site_name, group
