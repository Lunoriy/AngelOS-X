-- AngelOS! - window rules
-- Radius, opacity and kitty geometry come from conf/glass.lua (angel_glass.py).

local glass = require("conf/glass")

-- Ignore maximize requests from applications
hl.window_rule({
  name  = "angelos-suppress-maximize",
  match = { class = ".*" },

  suppress_event = "maximize",
})

-- Dashboard floats centered
hl.window_rule({
  name  = "angelos-dashboard",
  match = { class = "angel-dashboard" },

  float  = true,
  size   = { "monitor_w * 0.7", "monitor_h * 0.7" },
  center = true,
})

-- XWayland corrections
hl.window_rule({
  name  = "angelos-xwayland-fix",
  match = {
    class    = "^$",
    title    = "^$",
    xwayland = true,
  },

  float      = true,
  fullscreen = false,
  pin        = false,
  no_focus   = true,
})

-- Terminal windows: kitty starts as a free floating glass window, centered
-- at 80% x 70% of the screen. SUPER + V toggles it back to tiling.
-- Transparency comes from kitty itself (background_opacity), so text stays
-- sharp; Hyprland blurs the wallpaper behind it.
hl.window_rule({
  name  = "angelos-terminals",
  match = { class = "^(kitty|Kitten)$" },

  float    = true,
  size     = { glass.kitty_width, glass.kitty_height },
  center   = true,
  rounding = glass.window_radius,
})

-- AngelOS! Files (angel-files): tiled glass window like the other kitty
-- apps; Hyprland blurs the wallpaper behind the transparent terminal and
-- rounds the corners.
hl.window_rule({
  name  = "angelos-angel-files-glass",
  match = { class = "^angel-files$" },

  float    = false,
  blur     = true,
  rounding = glass.window_radius,
})

-- Desktop apps in the preset: transparent, opaque in fullscreen.
-- Vencord runs in patched Discord and shares its window class.
hl.window_rule({
  name  = "angelos-desktop-transparency",
  match = {
    class = "^(discord|Discord|Vencord|com\\.discordapp\\.Discord|vesktop|Vesktop|dev\\.vencord\\.Vesktop|webcord|WebCord|telegram-desktop|TelegramDesktop|org\\.telegram\\.desktop|thunderbird|Thunderbird|org\\.mozilla\\.Thunderbird)$",
  },

  opacity = "0.92 override 0.88 override 1.0 override",
})

-- Firefox (AngelOS Glass): blur and rounded corners for the transparent
-- tabs/toolbar/sidebar from the profile theme (userChrome.css). The window
-- opacity itself stays 1.0, so only the glass pixels show the wallpaper;
-- websites stay opaque via the CSS backstop.
hl.window_rule({
  name  = "angelos-firefox-glass",
  match = {
    class = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox)$",
  },

  blur     = true,
  rounding = glass.window_radius,
  opacity  = "1.0 override 1.0 override 1.0 override",
})

-- Firefox fullscreen: opaque, square corners and no blur, so fullscreen
-- video and pages are never tinted or rounded. The third opacity slot is
-- the fullscreen value; all three slots are explicit.
hl.window_rule({
  name  = "angelos-firefox-fullscreen",
  match = {
    class      = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox)$",
    fullscreen = true,
  },

  blur     = false,
  rounding = 0,
  opacity  = "1.0 override 1.0 override 1.0 override",
})

-- AngelOS VLC: the dedicated VLC process runs without its own Qt interface,
-- so only the video output window (class vlc) appears. It gets liquid glass:
-- translucent, blurred, rounded; fullscreen video stays opaque.
hl.window_rule({
  name  = "angelos-vlc-glass",
  match = { class = "^(vlc|VLC|vlc-media-player)$" },

  blur     = true,
  rounding = glass.window_radius,
  opacity  = glass.opacity_shell,
})

-- AngelOS VLC controller window: floating, centered, translucent glass
-- surfaces with blur and rounded corners (text stays opaque via RGBA UI).
hl.window_rule({
  name  = "angelos-angel-vlc-glass",
  match = { class = "^(angel-vlc|AngelVLC|AngelOS VLC)$" },

  float    = true,
  size     = "70% 70%",
  center   = true,
  blur     = true,
  rounding = glass.window_radius,
  opacity  = glass.opacity_shell,
})

-- AngelVD glass player: floating window, translucent surfaces (blur from the
-- global decoration.blur setting); fullscreen is solid black without UI.
-- No window opacity here: the glass comes from RGBA surfaces in the UI.
hl.window_rule({
  name  = "angelos-angelvd-glass",
  match = { class = "^(angelvd|AngelVD)$" },

  float  = true,
  size   = "68% 68%",
  center = true,
})

-- Fullscreen video stays opaque and square (AngelVD, AngelOS VLC, VLC).
hl.window_rule({
  name  = "angelos-video-fullscreen",
  match = { class = "^(vlc|VLC|vlc-media-player|angelvd|AngelVD)$", fullscreen = true },

  blur     = false,
  rounding = 0,
  opacity  = "1.0 override 1.0 override 1.0 override",
})

-- AngelOS! Bar: liquid glass for the top bar (angelos-bar), the two
-- click-catching overlays (control center, calendar) and the OSD pill.
-- Background alpha comes from GTK CSS; ignore_alpha keeps fully transparent
-- pixels sharp.
hl.layer_rule({
  name  = "angelos-bar-glass",
  match = { namespace = "^(angelos-bar|angelos-control|angelos-calendar|angelos-osd)$" },

  blur         = true,
  blur_popups  = true,
  ignore_alpha = glass.layer_ignore_alpha,
  no_anim      = true,
})

-- AngelOS! Launcher: liquid glass overlay (namespace angelos-launcher).
hl.layer_rule({
  name  = "angelos-launcher-glass",
  match = { namespace = "^angelos-launcher$" },

  blur         = true,
  ignore_alpha = glass.layer_ignore_alpha,
  no_anim      = true,
})

-- AngelOS! Key bindings overview: liquid glass overlay (namespace angelos-keys).
hl.layer_rule({
  name  = "angelos-keys-glass",
  match = { namespace = "^angelos-keys$" },

  blur         = true,
  ignore_alpha = 0.08,
  no_anim      = true,
})
