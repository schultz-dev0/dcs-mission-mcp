"""Build a mission through the tools the way the AI would, save it, load it back and check it survived.

Run: uv run python tests/check.py
"""
import os
import sys
import tempfile
import warnings

warnings.simplefilter("ignore", SyntaxWarning)  # pydcs's generated weapon tables carry bad escapes

import dcs
from mcp.server.mcpserver.exceptions import ToolError

from dcs_mission_mcp import server


def expect_refusal(call, words):
    try:
        call()
    except ToolError as error:
        assert words in str(error), f"refusal should mention '{words}': {error}"
        return
    raise AssertionError("expected a refusal")


def main():
    folder = tempfile.mkdtemp(prefix="dcs-mission-mcp-")
    os.environ["DCS_MISSIONS_DIR"] = folder

    handle = server.start_new_mission("caucasus")["mission"]
    flight = server.add_flight(handle, "hornet", "CAP", "blue", count=2, start="cold", airfield="batumi")
    server.add_waypoint(handle, flight["group"], near_airfield="Batumi", distance_nm=40, bearing_deg=45,
                        altitude_ft=25000, orbit="racetrack")
    server.add_waypoint(handle, flight["group"], near_airfield="Batumi", distance_nm=60, bearing_deg=45)
    tanker = server.add_flight(handle, "tanker", "tanker", "blue", count=1, start="air", near_airfield="Kobuleti",
                               distance_nm=30, bearing_deg=270, altitude_ft=22000, player_slots="none")
    site = server.add_air_defence_site(handle, "Buk", "red", near_airfield="Senaki", distance_nm=10, bearing_deg=0)
    server.add_ground_group(handle, "T-72B", "red", count=4, near_airfield="Kutaisi", distance_nm=5, bearing_deg=90)
    server.set_weather(handle, clouds="scattered", wind_kts=12, wind_from_deg=270)
    server.set_mission_time(handle, date="2024-06-15", time="05:30")
    server.set_briefing(handle, situation="Hold the line.", blue_task="CAP over Batumi.")

    assert site["system"] == "SA-11" and site["units"] == 6, site
    expect_refusal(lambda: server.add_flight(handle, "zzzz", "CAP", "blue", airfield="Batumi"), "No aircraft")
    expect_refusal(lambda: server.add_flight(handle, "hornet", "CAP", "green", airfield="Batumi"), "blue or red")
    expect_refusal(lambda: server.add_air_defence_site(handle, "SA-99", "red", lat=42.0, lon=42.0), "SA-11")

    saved = server.save_mission(handle, "check")
    assert saved["saved_to"] == os.path.join(folder, "check.miz") and saved["backup_of_original"] is None
    second = server.save_mission(handle)
    assert second["backup_of_original"] == os.path.join(folder, "check.backup.miz"), second

    reloaded = dcs.Mission()
    reloaded.load_file(saved["saved_to"])
    cap = reloaded.find_group(flight["group"])
    assert cap is not None and len(cap.units) == 2, "CAP flight lost on save"
    orbit_tasks = [t for t in cap.points[1].tasks if isinstance(t, dcs.task.OrbitAction)]
    assert orbit_tasks, "racetrack orbit lost on save"
    assert reloaded.find_group(tanker["group"]) is not None
    assert len(reloaded.find_group(site["group"]).units) == 6
    assert reloaded.start_time.hour == 5 and reloaded.start_time.minute == 30
    assert reloaded.weather.wind_at_ground.direction == 90  # from 270 means blowing to 090

    opened = server.open_mission("check.miz")
    groups = server.describe_mission(opened["mission"])["groups"]
    assert len(groups["blue"]) == 2 and len(groups["red"]) == 2, groups
    print("ok:", saved["saved_to"])


if __name__ == "__main__":
    sys.exit(main())
