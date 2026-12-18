-- AngelOS! – Fensterregeln

-- Maximieren-Anfragen von Anwendungen ignorieren
hl.window_rule({
  name  = "angelos-suppress-maximize",
  match = { class = ".*" },

  suppress_event = "maximize",
})

-- Dashboard schwebt mittig
hl.window_rule({
  name  = "angelos-dashboard",
  match = { class = "angel-dashboard" },

  float  = true,
  size   = "70% 70%",
  center = true,
})

-- XWayland-Korrekturen
hl.window_rule({
  name  = "angelos-xwayland-fix",
  match = {
    class      = "^$",
    title      = "^$",
    xwayland   = true,
    float      = true,
    fullscreen = false,
    pin        = false,
  },

  no_focus = true,
})

-- Terminalfenster: kein erzwungenes Schweben, keine Maximierung
hl.window_rule({
  name  = "angelos-terminals",
  match = { class = "^(kitty|Kitten)$" },

  float = false,
})

-- Firefox-Glas: Blur nur hinter den transparenten Chrome-Flächen aus
-- userChrome.css. Das Fenster selbst bleibt voll deckend (Opacity 1.0),
-- damit Webseiten und Video nicht durchscheinen.
hl.window_rule({
  name  = "angelos-firefox-glass",
  match = { class = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox)$" },

  no_blur = false,
  opacity = "1.0 override 1.0 override 1.0 override",
})

-- Firefox im Vollbild (Video): Alpha und Blur komplett aus.
hl.window_rule({
  name  = "angelos-firefox-fullscreen",
  match = {
    class      = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox)$",
    fullscreen = true,
  },

  opacity    = "1.0 override 1.0 override 1.0 override",
  no_blur    = true,
  force_rgbx = true,
})

-- Desktop-Apps im Preset: transparent, im Vollbild deckend.
-- Vencord läuft im gepatchten Discord und teilt dessen Fensterklasse.
hl.window_rule({
  name  = "angelos-desktop-transparency",
  match = {
    class = "^(discord|Discord|Vencord|com\\.discordapp\\.Discord|vesktop|Vesktop|dev\\.vencord\\.Vesktop|webcord|WebCord|telegram-desktop|TelegramDesktop|org\\.telegram\\.desktop|thunderbird|Thunderbird|org\\.mozilla\\.Thunderbird)$",
  },

  opacity = "0.92 override 0.88 override 1.0 override",
})
