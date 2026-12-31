-- Test helper, loaded next to the script under test (never shipped to users).
-- It polls a command file and does what only code inside OBS can do:
--   props                      build the properties of a source/filter. OBS then
--                              fires every "modified" callback, exactly as it does
--                              when the Filters dialog is opened.
--   pick <prop> <s|i|f|b> <v>  choose a value the way the dialog does: write the
--                              setting, fire the property's modified callback,
--                              update the source.
--   click <prop>               press a button property.
-- Command line:  <id> TAB <verb> TAB <source> TAB <filter or ""> TAB args...
-- Answer line:   <id> TAB ok|err TAB text
obs = obslua

local DIR = os.getenv("OBS_RIG_DIR") or "/tmp/obs-rig"
local CMD, RESP = DIR .. "/cmd.txt", DIR .. "/resp.txt"

local function with_target(source_name, filter_name, fn)
    local src = obs.obs_get_source_by_name(source_name)
    if src == nil then return false, "source not found: " .. source_name end
    local filter = nil
    if filter_name ~= "" then
        filter = obs.obs_source_get_filter_by_name(src, filter_name)
        if filter == nil then
            obs.obs_source_release(src)
            return false, "filter not found: " .. filter_name
        end
    end
    local ok, res = pcall(fn, filter or src)
    if filter then obs.obs_source_release(filter) end
    obs.obs_source_release(src)
    if not ok then return false, tostring(res) end
    return true, res
end

local function with_prop(target, name, fn)
    local props = obs.obs_source_properties(target)
    if props == nil then error("no properties") end
    local prop = obs.obs_properties_get(props, name)
    if prop == nil then
        obs.obs_properties_destroy(props)
        error("property not found: " .. name)
    end
    local ok, res = pcall(fn, prop, props)
    obs.obs_properties_destroy(props)
    if not ok then error(res, 0) end
    return res
end

local verbs = {}

function verbs.props(target)
    local props = obs.obs_source_properties(target)
    if props == nil then error("no properties") end
    obs.obs_properties_destroy(props)
    return "built"
end

function verbs.pick(target, name, kind, value)
    return with_prop(target, name, function(prop)
        local settings = obs.obs_source_get_settings(target)
        if kind == "s" then obs.obs_data_set_string(settings, name, value)
        elseif kind == "i" then obs.obs_data_set_int(settings, name, tonumber(value))
        elseif kind == "f" then obs.obs_data_set_double(settings, name, tonumber(value))
        elseif kind == "b" then obs.obs_data_set_bool(settings, name, value == "true")
        else obs.obs_data_release(settings); error("unknown kind: " .. tostring(kind)) end
        local refresh = obs.obs_property_modified(prop, settings)
        obs.obs_data_release(settings)
        obs.obs_source_update(target, nil)
        return "refresh=" .. tostring(refresh)
    end)
end

function verbs.click(target, name)
    return with_prop(target, name, function(prop)
        return "refresh=" .. tostring(obs.obs_property_button_clicked(prop, target))
    end)
end

local function split_tabs(line)
    local parts = {}
    for field in (line .. "\t"):gmatch("(.-)\t") do parts[#parts + 1] = field end
    return parts
end

local function poll()
    local fh = io.open(CMD, "rb")
    if not fh then return end
    local line = fh:read("*l") or ""
    fh:close()
    os.remove(CMD)
    line = line:gsub("\r$", "")
    local parts = split_tabs(line)
    local id, verb, source, filter = parts[1] or "?", parts[2] or "", parts[3] or "", parts[4] or ""
    local ok, res
    if verbs[verb] then
        ok, res = with_target(source, filter, function(target)
            return verbs[verb](target, unpack(parts, 5))
        end)
    else
        ok, res = false, "unknown verb: " .. verb
    end
    local out = io.open(RESP .. ".tmp", "wb")
    if out then
        out:write(id, "\t", ok and "ok" or "err", "\t", tostring(res):gsub("[\r\n\t]", " "), "\n")
        out:close()
        os.remove(RESP)
        os.rename(RESP .. ".tmp", RESP)
    end
end

function script_description()
    return "OBS script test helper (development only)."
end

function script_load()
    obs.timer_add(poll, 50)
end

function script_unload()
    obs.timer_remove(poll)
end
