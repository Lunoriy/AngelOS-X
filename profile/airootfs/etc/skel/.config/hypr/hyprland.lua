-- ============================================================================
--  AngelTerminal UI – Hyprland-Konfiguration für AngelOS!
--  Hyprland >= 0.55 nutzt Lua (hyprland.lua). Diese Datei lädt die Module
--  aus ./conf/. Farben stammen aus dem aktiven AngelOS!-Theme.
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
