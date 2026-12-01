"""One program, three jobs, picked by the first argument:

    (none)     the setup window, for a player who double-clicked it
    serve      the MCP server; this is what Claude Desktop starts
    selftest   build a small mission and exit; CI runs it on the built exe to prove nothing was left out
"""
import os
import sys


def hide_own_console():
    """The Windows exe is a console program, because Claude talks to the server over stdin and stdout. When a
    player double-clicks it, Windows opens a console just for it; hide that one so only the setup window shows.
    A console the player opened themselves (more than one process attached) stays."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    attached = (ctypes.c_uint * 2)()
    if kernel32.GetConsoleProcessList(attached, 2) == 1:
        ctypes.windll.user32.ShowWindow(kernel32.GetConsoleWindow(), 0)


def selftest():
    import tempfile

    from dcs_mission_mcp import server, terrain

    assert os.path.isfile(terrain.HOOK_SOURCE), "the DCS terrain helper was left out of the build"
    os.environ["DCS_MISSIONS_DIR"] = tempfile.mkdtemp(prefix="dcs-mission-builder-selftest-")
    handle = server.start_new_mission("Caucasus")["mission"]
    server.add_flight(handle, "hornet", "CAP", "blue", airfield="Batumi")
    server.add_air_defence_site(handle, "SA-11", "red", near_airfield="Senaki", distance_nm=10)
    saved = server.save_mission(handle, "selftest")
    print("selftest ok:", saved["saved_to"])


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "serve":
        from dcs_mission_mcp import server
        server.serve()
    elif command == "selftest":
        selftest()
    else:
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            hide_own_console()
        from dcs_mission_mcp import setup_app
        setup_app.run()


if __name__ == "__main__":
    main()
