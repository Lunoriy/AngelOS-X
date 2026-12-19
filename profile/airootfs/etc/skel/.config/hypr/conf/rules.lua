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
    class = "^(firefox|firefox-esr|firefox-developer-edition|org\\.mozilla\\.firefox|discord|Discord|Vencord|com\\.discordapp\\.Discord|vesktop|Vesktop|dev\\.vencord\\.Vesktop|webcord|WebCord|telegram-desktop|TelegramDesktop|org\\.telegram\\.desktop|thunderbird|Thunderbird|org\\.mozilla\\.Thunderbird)$",
  },

  opacity = "0.92 override 0.88 override 1.0 override",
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
