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

-- Desktop-Apps im Preset: transparent, im Vollbild deckend.
-- Vencord läuft im gepatchten Discord und teilt dessen Fensterklasse.
hl.window_rule({
  name  = "angelos-desktop-transparency",
  match = {
    class = "^(discord|Discord|Vencord|com\\.discordapp\\.Discord|vesktop|Vesktop|dev\\.vencord\\.Vesktop|webcord|WebCord|telegram-desktop|TelegramDesktop|org\\.telegram\\.desktop|thunderbird|Thunderbird|org\\.mozilla\\.Thunderbird)$",
  },

  opacity = "0.92 override 0.88 override 1.0 override",
})

-- Firefox (AngelOS Glass): blur only, the window itself stays fully opaque.
-- Transparent tabs/toolbar/sidebar come from the profile theme (userChrome.css);
-- websites and fullscreen video remain solid.
hl.window_rule({
  name  = "angelos-firefox-glass",
  match = {
    class = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox)$",
  },

  blur    = true,
  opacity = "1.0 override 1.0 override",
})
