-- ============================================================================
--  AngelTerminal UI - Hyprland configuration for AngelOS!
--  Hyprland >= 0.55 uses Lua (hyprland.lua). This file loads the modules
--  from ./conf/. Colors come from the active AngelOS! theme.
-- ============================================================================

-- Monitor defaults (no output name is hardcoded, so a single-monitor or
-- headless start does not fail). The primary output uses its preferred mode
-- and automatic scale; a second monitor is extended to the right by default.
-- Mirrored setup: set MONITOR_LAYOUT=mirror in ~/.config/angelos/settings.conf.
-- `angel-monitors apply` (conf/autostart.lua) then mirrors every extra output
-- onto the primary output with `hl.monitor({ ..., mirror = "<primary>" })`.
hl.monitor({
  output   = "",
  mode     = "preferred",
  position = "auto-right",
  scale    = "auto",
})

require("conf/theme")
require("conf/appearance")
require("conf/input")
require("conf/keybinds")
require("conf/rules")
require("conf/autostart")
