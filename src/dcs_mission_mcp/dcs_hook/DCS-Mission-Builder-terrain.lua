-- DCS Mission Builder terrain helper. https://github.com/schultz-dev0/dcs-mission-mcp (GPL-3.0)
--
-- The first time you fly a mission on a map with this DCS version, this samples the map's ground height and
-- surface type on a grid, a few milliseconds per frame so the game doesn't stutter, and writes the result to
-- Saved Games\DCS\dcs-mission-builder\terrain\. The mission builder reads it to answer height, water and
-- line-of-sight questions. If the mission ends first, the next flight on that map carries on where it stopped.
-- Once a map is done it does nothing until DCS updates.
--
-- It uses only DCS's own terrain functions (the ones the Mission Editor uses), sends nothing anywhere and changes
-- nothing in DCS. Delete this file to remove it.

local STEP_M = 250              -- grid spacing; the reader takes it from the files, so it can change
local FRAME_BUDGET_S = 0.004    -- work per frame
local CHECK_TIME_EVERY = 64     -- samples between clock reads

local lfs = require("lfs")
local Terrain = require("terrain")

local job = nil

local function say(text)
    log.write("DCS-MISSION-BUILDER", log.INFO, text)
end

local function file_size(path)
    local attributes = lfs.attributes(path)
    return attributes and attributes.size or nil
end

local function dcs_version()
    local install = lfs.currentdir():gsub("[\\/]+$", "")
    local file = io.open(install .. "/autoupdate.cfg", "r")
    if not file then
        return "unknown"
    end
    local text = file:read("*a")
    file:close()
    return text:match('"version"%s*:%s*"([^"]+)"') or "unknown"
end

local function cache_folder()
    local folder = lfs.writedir() .. "dcs-mission-builder"
    lfs.mkdir(folder)
    folder = folder .. "/terrain"
    lfs.mkdir(folder)
    return folder .. "/"
end

local function read_text(path)
    local file = io.open(path, "r")
    if not file then
        return nil
    end
    local text = file:read("*a")
    file:close()
    return text
end

local function write_text(path, text)
    local file = assert(io.open(path, "w"))
    file:write(text)
    file:close()
end

-- Little-endian int16, metres, clamped. DCS has no ground above 32 km.
local function encode_height(height)
    local value = math.floor(height + 0.5)
    if value > 32767 then value = 32767 end
    if value < -32768 then value = -32768 end
    if value < 0 then value = value + 65536 end
    return string.char(value % 256, math.floor(value / 256))
end

-- Surface names get codes 1, 2, 3... in the order they are first seen; the legend goes in the metadata. Kept in
-- the progress file so a resumed run keeps the same codes.
local function legend_text(legend, entry_format)
    local parts = {}
    for name, code in pairs(legend) do
        parts[#parts + 1] = string.format(entry_format, name, code)
    end
    return table.concat(parts, ",")
end

local function write_progress(state)
    local text = string.format(
        "return {version=%q, step=%d, rows=%d, cols=%d, legend={%s}}",
        state.version, state.step, state.rows, state.cols, legend_text(state.legend, "[%q]=%d")
    )
    write_text(state.base .. ".progress.lua", text)
end

local function read_progress(base)
    local text = read_text(base .. ".progress.lua")
    if not text then
        return nil
    end
    local chunk = loadstring(text)
    if not chunk then
        return nil
    end
    local ok, progress = pcall(chunk)
    return ok and progress or nil
end

local function close_job()
    if job then
        job.heights:close()
        job.surfaces:close()
        job = nil
    end
end

local function finish_job()
    local base = job.base
    local meta = string.format(
        '{"theatre":%q,"dcs_version":%q,"x0":%.1f,"z0":%.1f,"step":%d,"rows":%d,"cols":%d,"surfaces":{%s}}',
        job.theatre, job.version, job.x0, job.z0, job.step, job.rows, job.cols, legend_text(job.legend, "%q:%d")
    )
    close_job()
    os.remove(base .. ".height")
    os.remove(base .. ".surface")
    os.rename(base .. ".height.part", base .. ".height")
    os.rename(base .. ".surface.part", base .. ".surface")
    os.remove(base .. ".progress.lua")
    -- The metadata goes last: the reader treats a map as ready only when its .json exists.
    write_text(base .. ".json", meta)
    say("terrain sampled for " .. base)
end

local function start_job()
    local theatre = Terrain.GetTerrainConfig("id")
    local south_west = Terrain.GetTerrainConfig("SW_bound")
    local north_east = Terrain.GetTerrainConfig("NE_bound")
    if not theatre or not south_west or not north_east then
        return
    end

    local version = dcs_version()
    local base = cache_folder() .. theatre
    local done = read_text(base .. ".json")
    if done and done:find(string.format('"dcs_version":%q', version), 1, true) then
        return
    end

    -- The bounds are in kilometres, {x, y, z}: x north, z east.
    local x0 = south_west[1] * 1000
    local z0 = south_west[3] * 1000
    local rows = math.floor((north_east[1] * 1000 - x0) / STEP_M) + 1
    local cols = math.floor((north_east[3] * 1000 - z0) / STEP_M) + 1

    local state = {theatre = theatre, version = version, base = base, x0 = x0, z0 = z0, step = STEP_M,
                   rows = rows, cols = cols, legend = {}, next_code = 1, row = 0}

    -- Carry on from an earlier flight if it was the same DCS version and grid and stopped on a whole row.
    local progress = read_progress(base)
    local height_bytes = file_size(base .. ".height.part") or 0
    local surface_bytes = file_size(base .. ".surface.part") or 0
    local rows_done = math.floor(surface_bytes / cols)
    local resumable = progress and progress.version == version and progress.step == STEP_M
        and progress.rows == rows and progress.cols == cols
        and height_bytes == rows_done * cols * 2 and surface_bytes == rows_done * cols
    local mode = "wb"
    if resumable then
        mode = "ab"
        state.row = rows_done
        state.legend = progress.legend
        for _, code in pairs(state.legend) do
            if code >= state.next_code then
                state.next_code = code + 1
            end
        end
    end

    state.heights = assert(io.open(base .. ".height.part", mode))
    state.surfaces = assert(io.open(base .. ".surface.part", mode))
    state.height_row = {}
    state.surface_row = {}
    state.col = 0
    job = state
    write_progress(job)
    say(string.format("sampling %s terrain: %d x %d points, from row %d", theatre, rows, cols, state.row))
end

local function surface_code(name)
    name = tostring(name)
    local code = job.legend[name]
    if not code then
        code = job.next_code
        job.next_code = job.next_code + 1
        job.legend[name] = code
    end
    return code
end

local function step_job()
    local deadline = os.clock() + FRAME_BUDGET_S
    local count = 0
    while job.row < job.rows do
        local x = job.x0 + job.row * job.step
        local z = job.z0 + job.col * job.step
        job.col = job.col + 1
        job.height_row[job.col] = encode_height(Terrain.GetHeight(x, z) or 0)
        job.surface_row[job.col] = string.char(surface_code(Terrain.GetSurfaceType(x, z)))

        if job.col == job.cols then
            job.heights:write(table.concat(job.height_row))
            job.surfaces:write(table.concat(job.surface_row))
            job.heights:flush()
            job.surfaces:flush()
            job.height_row = {}
            job.surface_row = {}
            job.col = 0
            job.row = job.row + 1
            write_progress(job)
        end

        count = count + 1
        if count % CHECK_TIME_EVERY == 0 and os.clock() > deadline then
            return
        end
    end
    finish_job()
end

local callbacks = {}

function callbacks.onSimulationStart()
    local ok, problem = pcall(start_job)
    if not ok then
        say("not sampling terrain: " .. tostring(problem))
        close_job()
    end
end

function callbacks.onSimulationFrame()
    if not job then
        return
    end
    local ok, problem = pcall(step_job)
    if not ok then
        say("stopped sampling terrain: " .. tostring(problem))
        close_job()
    end
end

function callbacks.onSimulationStop()
    close_job()
end

DCS.setUserCallbacks(callbacks)
