-- AngelOS! - appearance

local theme = require("conf/theme")

hl.config({
  general = {
    gaps_in     = 8,
    gaps_out    = 16,
    border_size = 2,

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
    rounding       = 12,
    rounding_power = 2,
    active_opacity   = 1.0,
    inactive_opacity = 1.0,

    shadow = {
      enabled      = true,
      range        = 24,
      render_power = 3,
      color        = 0x66000000,
    },

    blur = {
      enabled  = true,
      size     = 8,
      passes   = 3,
      vibrancy = 0.0,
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

hl.animation({ leaf = "global", enabled = true, speed = 2.0, bezier = "angelEase" })
hl.animation({ leaf = "windows", enabled = true, speed = 2.0, bezier = "angelEase", style = "popin 97%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = 1.6, bezier = "angelQuick", style = "popin 97%" })
hl.animation({ leaf = "fade", enabled = true, speed = 1.6, bezier = "angelQuick" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 2.0, bezier = "angelEase", style = "fade" })
hl.animation({ leaf = "border", enabled = true, speed = 1.6, bezier = "angelEase" })

hl.config({
  group = {
    col = {
      border_active   = theme.rgba(theme.accent, "aa"),
      border_inactive = theme.rgba(theme.dim, "66"),
    },

    groupbar = {
      enabled               = true,
      height                = 24,
      font_size             = 12,
      gradients             = true,
      render_titles         = true,
      scrolling             = true,
      text_color            = theme.rgba(theme.fg, "ff"),
      text_color_inactive   = theme.rgba(theme.fg, "dd"),
      col = {
        active   = theme.rgba(theme.track, "eb"),
        inactive = theme.rgba(theme.bg, "d1"),
      },
    },
  },
})
