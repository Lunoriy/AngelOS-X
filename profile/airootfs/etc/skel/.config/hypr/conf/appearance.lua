-- AngelOS! – Erscheinungsbild

local theme = require("conf/theme")

hl.config({
  general = {
    gaps_in     = 10,
    gaps_out    = 18,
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
    rounding       = 8,
    rounding_power = 2,
    active_opacity   = 1.0,
    inactive_opacity = 1.0,

    shadow = {
      enabled      = true,
      range        = 14,
      render_power = 3,
      color        = 0x88000000,
    },

    blur = {
      enabled  = true,
      size     = 8,
      passes   = 3,
      vibrancy = 0.20,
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

hl.animation({ leaf = "global", enabled = true, speed = 8, bezier = "angelEase" })
hl.animation({ leaf = "windows", enabled = true, speed = 4.6, bezier = "angelEase", style = "popin 92%" })
hl.animation({ leaf = "windowsOut", enabled = true, speed = 1.6, bezier = "angelQuick", style = "popin 92%" })
hl.animation({ leaf = "fade", enabled = true, speed = 2.8, bezier = "angelQuick" })
hl.animation({ leaf = "workspaces", enabled = true, speed = 2.4, bezier = "angelEase", style = "fade" })
hl.animation({ leaf = "border", enabled = true, speed = 5, bezier = "angelEase" })

hl.config({
  group = {
    col = {
      border_active   = theme.rgba(theme.accent, "aa"),
      border_inactive = theme.rgba(theme.dim, "66"),
    },

    groupbar = {
      enabled               = true,
      height                = 22,
      font_size             = 10,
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
