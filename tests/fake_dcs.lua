-- Runs the terrain helper outside DCS against a made-up map with known heights.
-- Usage: luajit fake_dcs.lua <hook.lua> <write dir/> <install dir> <frames, or "all">
-- Ground: 100 m + x/100 + z/200, sea east of z = 15 km. A flat plane, so blended heights come back exact.

local hook_path, write_dir, install_dir, frames = arg[1], arg[2], arg[3], arg[4]

lfs = {
    writedir = function() return write_dir end,
    currentdir = function() return install_dir .. "/" end,
    mkdir = function(path) os.execute('mkdir -p "' .. path .. '"') end,
    attributes = function(path)
        local file = io.open(path, "rb")
        if not file then return nil end
        local size = file:seek("end")
        file:close()
        return {size = size}
    end,
}
package.loaded.lfs = lfs

package.loaded.terrain = {
    GetTerrainConfig = function(key)
        if key == "id" then return "TestMap" end
        if key == "SW_bound" then return {-50, 0, -50} end
        if key == "NE_bound" then return {50, 0, 50} end
    end,
    GetHeight = function(x, z)
        if z > 15000 then return 0 end
        return 100 + x / 100 + z / 200
    end,
    GetSurfaceType = function(x, z)
        if z > 15000 then return "sea" end
        return "land"
    end,
}

local finished = false
log = {INFO = 1, write = function(_, _, text)
    print(text)
    if text:find("terrain sampled", 1, true) then finished = true end
end}

local callbacks
DCS = {setUserCallbacks = function(given) callbacks = given end}

dofile(hook_path)
callbacks.onSimulationStart()
local count = 0
while frames == "all" or count < tonumber(frames) do
    callbacks.onSimulationFrame()
    count = count + 1
    if finished or count > 100000 then break end
end
callbacks.onSimulationStop()
