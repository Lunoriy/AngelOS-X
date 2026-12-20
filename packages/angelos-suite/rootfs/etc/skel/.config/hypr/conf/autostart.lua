-- AngelOS! – autostart of the terminal session
-- `hyprland.start` fires once per Hyprland session. Each helper is single
-- instance: angelbg guards hyprpaper, angel-clip locks the watcher, and
-- angel-bar holds a runtime lock. The terminal is opened last so the bar and
-- background start on a ready compositor.

hl.on("hyprland.start", function()
  hl.exec_cmd("angelbg")
  hl.exec_cmd("angel-clip watch")
  hl.exec_cmd("angel-monitors apply")
  hl.exec_cmd("angel-bar")
  hl.exec_cmd("angel power idle-daemon")
  hl.exec_cmd("kitty --title 'AngelOS! 1.0 (Auriel)'")
end)
