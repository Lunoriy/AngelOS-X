-- AngelOS! – Theme-Brücke für Hyprland
-- Liest ~/.config/angelos/settings.conf und /usr/share/angelos/themes/<name>/theme.conf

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

local home = os.getenv("HOME") or "/home/angel"
local settings = read_kv(home .. "/.config/angelos/settings.conf")
local name = settings.THEME or "preset"
local theme = read_kv("/usr/share/angelos/themes/" .. name .. "/theme.conf")

local M = {
  name = name,
  accent = theme.ACCENT or "#f0f0f0",
  accent2 = theme.ACCENT2 or "#d0d0d0",
  bg = theme.BG or "#000000",
  fg = theme.FG or "#f0f0f0",
  dim = theme.DIM or "#9e9e9e",
}

-- "#f0f0f0" -> "rgba(f0f0f0ee)"
function M.rgba(hex, alpha)
  local clean = hex:gsub("#", "")
  return "rgba(" .. clean .. (alpha or "ff") .. ")"
end

return M
