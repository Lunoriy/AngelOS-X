-- AngelOS! – Hyprland theme bridge.
-- Single source of truth for the color mode: ANGELOS_COLOR_MODE in the
-- environment, then COLOR_MODE in ~/.config/angelos/settings.conf, then
-- COLOR_MODE in /etc/angelos/terminal.conf. Unknown values fall back to Mono;
-- missing files or keys fall back to the default Color (Dawn).

local function read_kv(path)
  local values = {}
  local file = io.open(path, "r")
  if not file then
    return values
  end
  for line in file:lines() do
    local key, value = line:match("^([%w_]+)=(.*)$")
    if key then
      value = value:gsub("\r$", ""):gsub('^"', ""):gsub('"$', "")
      values[key] = value
    end
  end
  file:close()
  return values
end

local function parse_mode(raw)
  if not raw then
    return nil
  end
  local value = raw:gsub('^"', ""):gsub('"$', ""):gsub("%s+$", ""):gsub("^%s+", ""):lower()
  if value == "" then
    return nil
  end
  if value == "color" or value == "colour" or value == "dawn" then
    return "color"
  end
  -- mono, bw, black, grayscale, gray, grey, and any unknown value.
  return "mono"
end

local home = os.getenv("HOME") or "/home/angel"
local settings_path = os.getenv("ANGEL_THEME_USER_CONF")
if not settings_path or settings_path == "" then
  local config_home = os.getenv("XDG_CONFIG_HOME") or (home .. "/.config")
  settings_path = config_home .. "/angelos/settings.conf"
end
local system_path = os.getenv("ANGEL_THEME_SYSTEM_CONF") or "/etc/angelos/terminal.conf"

local settings = read_kv(settings_path)
local system = read_kv(system_path)

local mode = parse_mode(os.getenv("ANGELOS_COLOR_MODE"))
  or parse_mode(settings.COLOR_MODE)
  or parse_mode(system.COLOR_MODE)
  or "color"

local palettes = {
  color = {
    halo = "#FFF1CC",
    sky = "#8EC5FF",
    track = "#2A3040",
    fg = "#E6EAF2",
    dim = "#8A93A8",
    ok = "#8FE3B0",
    warn = "#FFD28A",
    err = "#FF8FA3",
    bg = "#10131A",
    accent = "#8EC5FF",
    accent2 = "#FFF1CC",
    lock = "#FF8FA3",
  },
  mono = {
    halo = "#FFFFFF",
    sky = "#D8D8D8",
    track = "#333333",
    fg = "#F2F2F2",
    dim = "#8C8C8C",
    ok = "#FFFFFF",
    warn = "#C4C4C4",
    err = "#FFFFFF",
    bg = "#000000",
    accent = "#FFFFFF",
    accent2 = "#D0D0D0",
    lock = "#FFFFFF",
  },
}

local palette = palettes[mode]

local M = {
  name = mode,
  mode = mode,
  accent = palette.accent,
  accent2 = palette.accent2,
  bg = palette.bg,
  fg = palette.fg,
  dim = palette.dim,
  halo = palette.halo,
  sky = palette.sky,
  track = palette.track,
  ok = palette.ok,
  warn = palette.warn,
  err = palette.err,
  lock = palette.lock,
}

-- "#f0f0f0" -> "rgba(f0f0f0ee)"
function M.rgba(hex, alpha)
  local clean = hex:gsub("#", "")
  return "rgba(" .. clean .. (alpha or "ff") .. ")"
end

return M
