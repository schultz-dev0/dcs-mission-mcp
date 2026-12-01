# AGENTS.md

DCS Mission Builder: a free (GPL-3.0) MCP server that lets an AI assistant build and edit DCS World missions.
Players are mostly not programmers. They talk to Claude; Claude calls the tools in `src/dcs_mission_mcp/`.

**Agents:** if `docs/agents/` exists (it is local and git-ignored), read `docs/agents/Charter.md` and follow its cold
start before your first edit.

## Hard rules

- **Clean room.** A paid product (dcs-mcp) does the same job. Its public website may be used as a list of ideas.
  Never unpack, decompile or run its installer, and never copy its code, tool descriptions or data.
- **Nothing from Eagle Dynamics in this repo**: no DCS files, missions, terrain data, dumps or decompiles. Terrain
  is sampled on each player's machine by `src/dcs_mission_mcp/dcs_hook/` through DCS's own Lua `terrain` module and
  cached in their Saved Games folder. Loadouts are read from their DCS install at run time.
- **Commits and pushes only when the human asks**, each time. No agent trailers in commit messages.

## Writing for players

- Tool names say what they do (`add_air_defence_site`, not `create_sa11_site_v2`). Inputs take the words players use:
  aircraft nicknames, airfield names, feet, knots, nautical miles, "wind from".
- Every refusal is a `ToolError` (other exceptions reach the AI as a bare "Error executing tool") and says what to
  try instead, usually with a short "Did you mean" list.
- Docs and UI text: short words, short sentences, no jargon a DCS player wouldn't use.

## Code

Plain beats clever. One idea per line, named intermediate values, early returns, lines under 120 columns.
Comments say why, not what. No banner comments, no emoji. Match the surrounding file.

## Build, test, release

```sh
uv sync
uv run python tests/check.py          # tools build, save and reload a mission
uv run python tests/terrain_check.py  # needs luajit: the DCS hook and the Python reader agree
uv run dcs-mission-builder            # setup window; `serve` runs the MCP server, `selftest` a quick check
```

A release: bump `version` in `pyproject.toml`, then tag the same `vX.Y.Z`. The Release workflow builds
`DCS-Mission-Builder.exe`, runs its selftest and publishes it with a SHA-256. Linux players clone and run
`./install-linux.sh`.
