-- ============================================================================
--  AngelTerminal UI - Hyprland configuration for AngelOS!
--  Hyprland >= 0.55 uses Lua (hyprland.lua). This file loads the modules
--  from ./conf/. Colors come from the active AngelOS! theme.
-- ============================================================================

hl.monitor({
  output   = "",
  mode     = "preferred",
  position = "auto",
  scale    = "auto",
})

require("conf/theme")
require("conf/appearance")
require("conf/input")
require("conf/keybinds")
require("conf/rules")
require("conf/autostart")
