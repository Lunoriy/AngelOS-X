-- AngelOS! - appearance
-- Glass, radius, blur, spacing and motion come from conf/glass.lua,
-- which angel_glass.py generates. Do not add loose numbers here.

local theme = require("conf/theme")
local glass = require("conf/glass")

hl.config({
  general = {
    gaps_in     = glass.gap_in,
    gaps_out    = glass.gap_out,
    border_size = glass.border_size,

    col = {
      active_border = {
        colors = { theme.rgba(theme.accent, "ff"), theme.rgba(theme.accent2, "ff") },
        angle  = 45,
      },
      inactive_border = theme.rgba(theme.dim, "aa"),
    },

    resize_on_border = true,
    allow_tearing    = false,
    layout           = "dwindle",
  },

  decoration = {
    rounding       = glass.window_radius,
    rounding_power = glass.shadow_power,
    active_opacity   = 1.0,
    inactive_opacity = 1.0,

    shadow = {
      enabled      = true,
      range        = glass.shadow_range,
      render_power = glass.shadow_power,
      color        = glass.shadow_color,
    },

    blur = {
      enabled  = true,
      size     = glass.blur_size,
      passes   = glass.blur_passes,
      vibrancy = glass.blur_vibrancy,
    },
  },

  animations = {
    enabled = true,
  },

  dwindle = {
    preserve_split = true,
  },

  misc = {
    force_default_wallpaper  = -1,
    disable_hyprland_logo    = true,
    disable_splash_rendering = true,
    vfr                      = true,
  },
})

hl.curve("angelEase", { type = "bezier", points = { { 0.23, 1 }, { 0.32, 1 } } })
hl.curve("angelQuick", { type = "bezier", points = { { 0.15, 0 }, { 0.1, 1 } } })

hl.animation({ leaf = "global", enabled = true, speed = glass.anim_global, bezier = "angelEase" })
hl.animation({ leaf = "windows", enabled = true, speed = glass.anim_windows, bezier = "angelEase", style = "popin " .. glass.popin .. "%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = glass.anim_windows_out, bezier = "angelQuick", style = "popin " .. glass.popin .. "%" })
hl.animation({ leaf = "fade", enabled = true, speed = glass.anim_fade, bezier = "angelQuick" })
hl.animation({ leaf = "workspaces", enabled = true, speed = glass.anim_workspaces, bezier = "angelEase", style = "fade" })
hl.animation({ leaf = "border", enabled = true, speed = glass.anim_border, bezier = "angelEase" })

hl.config({
  group = {
    col = {
      border_active   = theme.rgba(theme.accent, "aa"),
      border_inactive = theme.rgba(theme.dim, "66"),
    },

    groupbar = {
      enabled               = true,
      height                = glass.bar_height - glass.space_sm,
      font_size             = glass.font_caption,
      gradients             = true,
      render_titles         = true,
      scrolling             = true,
      text_color            = theme.rgba(theme.fg, "ff"),
      text_color_inactive   = theme.rgba(theme.dim, "ff"),
      col = {
        active   = theme.rgba(theme.accent, "33"),
        inactive = theme.rgba(theme.dim, "22"),
      },
    },
  },
})
