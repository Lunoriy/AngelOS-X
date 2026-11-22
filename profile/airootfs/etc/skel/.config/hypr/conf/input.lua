-- AngelOS! – Eingabe

hl.config({
  input = {
    kb_layout    = "de",
    kb_variant   = "",
    kb_model     = "",
    kb_options   = "caps:escape",
    kb_rules     = "",
    follow_mouse = 1,
    sensitivity  = 0,

    touchpad = {
      natural_scroll = true,
      tap_to_click   = true,
      drag_lock      = true,
    },
  },
})

hl.gesture({
  fingers   = 3,
  direction = "horizontal",
  action    = "workspace",
})
