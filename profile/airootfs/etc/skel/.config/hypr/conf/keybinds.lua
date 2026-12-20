-- AngelOS! - global key bindings
-- Terminal-first: SUPER + Return opens a terminal, SUPER + Space opens the launcher, SUPER + D opens the dashboard.

local mod = "SUPER"
local term = "kitty"

-- Optional desktop apps come from the installer extras and may be absent on
-- the live ISO. Guard them so a missing app gives a notice instead of a dead
-- keybinding.
local function optional_app(name)
  return "command -v " .. name .. " >/dev/null 2>&1 && exec " .. name
    .. " || notify-send 'AngelOS!' '" .. name .. " is not installed (optional package)'"
end

-- Terminal and session
hl.bind(mod .. " + Return", hl.dsp.exec_cmd(term))
hl.bind(mod .. " + SHIFT + Return", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Shell'"))
hl.bind(mod .. " + Space", hl.dsp.exec_cmd("angel-launcher"))
hl.bind(mod .. " + Q", hl.dsp.window.close())
hl.bind(mod .. " + M", hl.dsp.exit())
hl.bind(mod .. " + R", hl.dsp.reload_config())
hl.bind(mod .. " + L", hl.dsp.exec_cmd("hyprlock"))

-- AngelOS! tools
hl.bind(mod .. " + D", hl.dsp.exec_cmd(term .. " --class angel-dashboard --title 'AngelOS! Monitor' -e angel monitor"))
hl.bind(mod .. " + SHIFT + L", hl.dsp.exec_cmd(term .. " --title 'AngelLog' -e angel logs -f"))
hl.bind(mod .. " + B", hl.dsp.exec_cmd("angelbg next"))
hl.bind(mod .. " + SHIFT + B", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Backgrounds' -e angelbg status"))
-- Bar: start or raise the top bar (single instance, never a duplicate)
hl.bind(mod .. " + ALT + C", hl.dsp.exec_cmd("angel-bar"))
-- Desktop capture: screenshots (PRINT) and screen recording toggle (SUPER+SHIFT+R)
hl.bind("PRINT", hl.dsp.exec_cmd("angel-shot region"))
hl.bind(mod .. " + PRINT", hl.dsp.exec_cmd("angel-shot screen"))
hl.bind(mod .. " + SHIFT + PRINT", hl.dsp.exec_cmd("angel-shot window"))
hl.bind(mod .. " + SHIFT + R", hl.dsp.exec_cmd("angel-record toggle"))
-- File manager (angel-files: Yazi in a glass kitty window, class angel-files)
hl.bind(mod .. " + E", hl.dsp.exec_cmd("angel-files"))

-- Preset apps: control center and the five terminal tools
hl.bind(mod .. " + SHIFT + C", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Control Center' -e angel center"))
hl.bind(mod .. " + ALT + M", hl.dsp.exec_cmd(term .. " --title 'AngelPlayer' -e angel media"))
hl.bind(mod .. " + ALT + B", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Bluetooth' -e angel bt"))
hl.bind(mod .. " + ALT + N", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Network' -e angel net"))
hl.bind(mod .. " + ALT + A", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Audio' -e angel audio"))
hl.bind(mod .. " + ALT + E", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Settings' -e angel settings"))

-- AngelVD glass player (libVLC, glass window; terminal player stays `angel vd`)
hl.bind(mod .. " + ALT + V", hl.dsp.exec_cmd("angelvd"))

-- Desktop apps in the preset (optional packages; transparent via conf/rules.lua)
hl.bind(mod .. " + ALT + F", hl.dsp.exec_cmd(optional_app("firefox")))
hl.bind(mod .. " + ALT + D", hl.dsp.exec_cmd(optional_app("discord")))
hl.bind(mod .. " + ALT + T", hl.dsp.exec_cmd(optional_app("telegram-desktop")))

-- Windows (Super + V toggles the floating glass terminal back to tiling)
hl.bind(mod .. " + F", hl.dsp.window.fullscreen({ action = "toggle" }))
hl.bind(mod .. " + V", hl.dsp.window.float({ action = "toggle" }))
hl.bind(mod .. " + P", hl.dsp.window.pseudo())
hl.bind(mod .. " + J", hl.dsp.layout("togglesplit"))
hl.bind(mod .. " + Tab", hl.dsp.window.cycle_next())
hl.bind(mod .. " + SHIFT + Tab", hl.dsp.window.cycle_next({ next = false }))
hl.bind(mod .. " + S", hl.dsp.workspace.toggle_special("angel"))
hl.bind(mod .. " + SHIFT + S", hl.dsp.window.move({ workspace = "special:angel" }))

-- Groups / tabs
hl.bind(mod .. " + G", hl.dsp.group.toggle())
hl.bind(mod .. " + SHIFT + G", hl.dsp.window.move({ out_of_group = true }))
hl.bind(mod .. " + CTRL + Tab", hl.dsp.group.next())
hl.bind(mod .. " + CTRL + SHIFT + Tab", hl.dsp.group.prev())
hl.bind(mod .. " + ALT + left", hl.dsp.group.move_window({ forward = false }))
hl.bind(mod .. " + ALT + right", hl.dsp.group.move_window({ forward = true }))
hl.bind(mod .. " + CTRL + ALT + left", hl.dsp.window.move({ into_or_create_group = "left" }))
hl.bind(mod .. " + CTRL + ALT + right", hl.dsp.window.move({ into_or_create_group = "right" }))

-- Focus
hl.bind(mod .. " + left", hl.dsp.focus({ direction = "left" }))
hl.bind(mod .. " + right", hl.dsp.focus({ direction = "right" }))
hl.bind(mod .. " + up", hl.dsp.focus({ direction = "up" }))
hl.bind(mod .. " + down", hl.dsp.focus({ direction = "down" }))

-- Move windows
hl.bind(mod .. " + SHIFT + left", hl.dsp.window.move({ direction = "left" }))
hl.bind(mod .. " + SHIFT + right", hl.dsp.window.move({ direction = "right" }))
hl.bind(mod .. " + SHIFT + up", hl.dsp.window.move({ direction = "up" }))
hl.bind(mod .. " + SHIFT + down", hl.dsp.window.move({ direction = "down" }))

-- Resize windows
hl.bind(mod .. " + CTRL + left", hl.dsp.window.resize({ x = -40, y = 0, relative = true }))
hl.bind(mod .. " + CTRL + right", hl.dsp.window.resize({ x = 40, y = 0, relative = true }))
hl.bind(mod .. " + CTRL + up", hl.dsp.window.resize({ x = 0, y = -40, relative = true }))
hl.bind(mod .. " + CTRL + down", hl.dsp.window.resize({ x = 0, y = 40, relative = true }))

-- Workspaces
for i = 1, 10 do
  local key = i % 10
  hl.bind(mod .. " + " .. key, hl.dsp.focus({ workspace = i }))
  hl.bind(mod .. " + SHIFT + " .. key, hl.dsp.window.move({ workspace = i }))
end

hl.bind(mod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" }))
hl.bind(mod .. " + mouse_up", hl.dsp.focus({ workspace = "e-1" }))

-- Mouse
hl.bind(mod .. " + mouse:272", hl.dsp.window.drag(), { mouse = true })
hl.bind(mod .. " + mouse:273", hl.dsp.window.resize(), { mouse = true })

-- Volume and brightness: the OSD pill (angel-bar --osd) changes the level and shows for 1.2 s
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("angel-bar --osd volume up"), { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd("angel-bar --osd volume down"), { locked = true, repeating = true })
hl.bind("XF86AudioMute", hl.dsp.exec_cmd("angel-bar --osd volume mute"), { locked = true, repeating = true })
hl.bind("XF86AudioMicMute", hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"), { locked = true, repeating = true })
hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd("angel-bar --osd brightness up"), { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("angel-bar --osd brightness down"), { locked = true, repeating = true })
