-- AngelOS! - window rules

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

-- Center a new terminal with room to drag it. SUPER+V returns it to tiling.
hl.window_rule({
  name  = "angelos-terminals",
  match = { class = "^(kitty|Kitten)$" },

  float    = true,
  size     = { "monitor_w * 0.80", "monitor_h * 0.70" },
  center   = true,
  blur     = true,
  rounding = 12,
})

-- AngelOS! Files (angel-files): tiled glass window like the other kitty
-- apps; Hyprland blurs the wallpaper behind the transparent terminal and
-- rounds the corners.
hl.window_rule({
  name  = "angelos-angel-files-glass",
  match = { class = "^angel-files$" },

  float    = false,
  blur     = true,
  rounding = 12,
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
  rounding = 12,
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

-- VLC owns the video pixels. Only the separate GTK controller uses glass.
hl.window_rule({
  name  = "angelos-vlc-glass",
  match = { class = "^(vlc|VLC|vlc-media-player)$" },

  blur     = false,
  rounding = 12,
  opacity  = "1.0 override 1.0 override 1.0 override",
})

-- AngelOS VLC controller window: floating, centered, translucent glass
-- surfaces with blur and rounded corners (text stays opaque via RGBA UI).
hl.window_rule({
  name  = "angelos-angel-vlc-glass",
  match = { class = "^(angel-vlc|AngelVLC|AngelOS VLC|org\\.angelos\\.AngelVLC)$" },

  float    = true,
  size     = "70% 70%",
  center   = true,
  blur     = true,
  rounding = 12,
  opacity  = "1.0 override 1.0 override 1.0 override",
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

hl.window_rule({
  name  = "angelos-video-fullscreen",
  match = { class = "^(vlc|VLC|vlc-media-player|angelvd|AngelVD)$", fullscreen = true },

  blur     = false,
  rounding = 0,
  opacity  = "1.0 override 1.0 override 1.0 override",
})

-- AngelOS! Bar: liquid glass for the top bar (angelos-bar) and the two
-- click-catching overlays (control center, calendar). Background alpha comes
-- from GTK CSS; ignore_alpha keeps fully transparent pixels sharp.
hl.layer_rule({
  name  = "angelos-bar-glass",
  match = { namespace = "^(angelos-bar|angelos-control|angelos-calendar|angelos-osd)$" },

  blur         = true,
  blur_popups  = true,
  ignore_alpha = 0.08,
  no_anim      = true,
})

-- AngelOS! Launcher: liquid glass overlay (namespace angelos-launcher).
hl.layer_rule({
  name  = "angelos-launcher-glass",
  match = { namespace = "^angelos-launcher$" },

  blur         = true,
  ignore_alpha = 0.08,
  no_anim      = true,
})
