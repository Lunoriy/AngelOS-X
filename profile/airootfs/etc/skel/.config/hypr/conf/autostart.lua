-- AngelOS! – autostart of the terminal session

hl.on("hyprland.start", function()
  hl.exec_cmd("angelbg")
  hl.exec_cmd("angel-clip watch")
  hl.exec_cmd("angel-monitors apply")
  hl.exec_cmd("angel-bar")
  hl.exec_cmd("kitty --title 'AngelOS! 1.0 (Auriel)'")
end)
