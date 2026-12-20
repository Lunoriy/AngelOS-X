-- AngelOS! - global key bindings
-- Terminal-first: SUPER + Return opens a terminal, SUPER + Space opens the launcher, SUPER + D opens the dashboard.
--
-- This file is the single source for the key binding overview (`angel keybinds`,
-- SUPER + /). Each hl.bind() line carries an inline `-- @<Group>: <Label>`
-- comment. The overview tool reads these comments to group and label the
-- bindings. Add a new binding here and it shows up in the overview, the
-- terminal list and `angel keybinds --json` without a second list.

local mod = "SUPER"
local term = "kitty"

-- Optional desktop apps come from the installer extras and may be absent on
-- the live ISO. Guard them so a missing app gives a notice instead of a dead
-- keybinding.
local function optional_app(name)
  return "command -v " .. name .. " >/dev/null 2>&1 && exec " .. name
    .. " || notify-send 'AngelOS!' '" .. name .. " is not installed (optional package)'"
end

-- ============================================================================
--  Windows
-- ============================================================================

hl.bind(mod .. " + Q", hl.dsp.window.close()) -- @Windows: Close focused window
hl.bind(mod .. " + F", hl.dsp.window.fullscreen({ action = "toggle" })) -- @Windows: Toggle fullscreen
hl.bind(mod .. " + V", hl.dsp.window.float({ action = "toggle" })) -- @Windows: Toggle floating window
hl.bind(mod .. " + P", hl.dsp.window.pseudo()) -- @Windows: Toggle pseudo-tiling
hl.bind(mod .. " + J", hl.dsp.layout("togglesplit")) -- @Windows: Toggle split layout
hl.bind(mod .. " + Tab", hl.dsp.window.cycle_next()) -- @Windows: Focus next window on workspace
hl.bind(mod .. " + SHIFT + Tab", hl.dsp.window.cycle_next({ next = false })) -- @Windows: Focus previous window on workspace
hl.bind(mod .. " + S", hl.dsp.workspace.toggle_special("angel")) -- @Windows: Toggle special workspace "angel"
hl.bind(mod .. " + SHIFT + S", hl.dsp.window.move({ workspace = "special:angel" })) -- @Windows: Move window to special workspace "angel"

-- Groups / tabs
hl.bind(mod .. " + G", hl.dsp.group.toggle()) -- @Windows: Toggle window group
hl.bind(mod .. " + SHIFT + G", hl.dsp.window.move({ out_of_group = true })) -- @Windows: Move window out of group
hl.bind(mod .. " + CTRL + Tab", hl.dsp.group.next()) -- @Windows: Focus next window in group
hl.bind(mod .. " + CTRL + SHIFT + Tab", hl.dsp.group.prev()) -- @Windows: Focus previous window in group
hl.bind(mod .. " + ALT + left", hl.dsp.group.move_window({ forward = false })) -- @Windows: Move window backward in group
hl.bind(mod .. " + ALT + right", hl.dsp.group.move_window({ forward = true })) -- @Windows: Move window forward in group
hl.bind(mod .. " + CTRL + ALT + left", hl.dsp.window.move({ into_or_create_group = "left" })) -- @Windows: Move window into group on the left
hl.bind(mod .. " + CTRL + ALT + right", hl.dsp.window.move({ into_or_create_group = "right" })) -- @Windows: Move window into group on the right

-- Focus
hl.bind(mod .. " + left", hl.dsp.focus({ direction = "left" })) -- @Windows: Focus window to the left
hl.bind(mod .. " + right", hl.dsp.focus({ direction = "right" })) -- @Windows: Focus window to the right
hl.bind(mod .. " + up", hl.dsp.focus({ direction = "up" })) -- @Windows: Focus window above
hl.bind(mod .. " + down", hl.dsp.focus({ direction = "down" })) -- @Windows: Focus window below

-- Move windows
hl.bind(mod .. " + SHIFT + left", hl.dsp.window.move({ direction = "left" })) -- @Windows: Move window to the left
hl.bind(mod .. " + SHIFT + right", hl.dsp.window.move({ direction = "right" })) -- @Windows: Move window to the right
hl.bind(mod .. " + SHIFT + up", hl.dsp.window.move({ direction = "up" })) -- @Windows: Move window up
hl.bind(mod .. " + SHIFT + down", hl.dsp.window.move({ direction = "down" })) -- @Windows: Move window down

-- Resize windows
hl.bind(mod .. " + CTRL + left", hl.dsp.window.resize({ x = -40, y = 0, relative = true })) -- @Windows: Resize window to the left
hl.bind(mod .. " + CTRL + right", hl.dsp.window.resize({ x = 40, y = 0, relative = true })) -- @Windows: Resize window to the right
hl.bind(mod .. " + CTRL + up", hl.dsp.window.resize({ x = 0, y = -40, relative = true })) -- @Windows: Resize window up
hl.bind(mod .. " + CTRL + down", hl.dsp.window.resize({ x = 0, y = 40, relative = true })) -- @Windows: Resize window down

-- Mouse
hl.bind(mod .. " + mouse:272", hl.dsp.window.drag(), { mouse = true }) -- @Windows: Drag window with mouse button
hl.bind(mod .. " + mouse:273", hl.dsp.window.resize(), { mouse = true }) -- @Windows: Resize window with mouse button

-- ============================================================================
--  Workspaces
-- ============================================================================

for i = 1, 10 do
  local key = i % 10
  hl.bind(mod .. " + " .. key, hl.dsp.focus({ workspace = i })) -- @Workspaces: Switch to workspace {i}
  hl.bind(mod .. " + SHIFT + " .. key, hl.dsp.window.move({ workspace = i })) -- @Workspaces: Move window to workspace {i}
end

hl.bind(mod .. " + mouse_down", hl.dsp.focus({ workspace = "e+1" })) -- @Workspaces: Switch to next workspace
hl.bind(mod .. " + mouse_up", hl.dsp.focus({ workspace = "e-1" })) -- @Workspaces: Switch to previous workspace

-- ============================================================================
--  Apps
-- ============================================================================

hl.bind(mod .. " + Return", hl.dsp.exec_cmd(term)) -- @Apps: Open terminal
hl.bind(mod .. " + SHIFT + Return", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Shell'")) -- @Apps: Open terminal window "AngelOS! Shell"
hl.bind(mod .. " + Space", hl.dsp.exec_cmd("angel-launcher")) -- @Apps: Open app launcher
hl.bind(mod .. " + E", hl.dsp.exec_cmd("angel-files")) -- @Apps: Open file manager
hl.bind(mod .. " + ALT + V", hl.dsp.exec_cmd("angelvd")) -- @Apps: Open Angel Player (glass)

-- Desktop apps in the preset (optional packages; transparent via conf/rules.lua)
hl.bind(mod .. " + ALT + F", hl.dsp.exec_cmd(optional_app("firefox"))) -- @Apps: Open Firefox (optional package)
hl.bind(mod .. " + ALT + D", hl.dsp.exec_cmd(optional_app("discord"))) -- @Apps: Open Discord (optional package)
hl.bind(mod .. " + ALT + T", hl.dsp.exec_cmd(optional_app("telegram-desktop"))) -- @Apps: Open Telegram Desktop (optional package)

-- ============================================================================
--  System
-- ============================================================================

hl.bind(mod .. " + slash", hl.dsp.exec_cmd("angel-keys")) -- @System: Show this key binding overview
hl.bind(mod .. " + L", hl.dsp.exec_cmd("hyprlock")) -- @System: Lock screen
hl.bind(mod .. " + M", hl.dsp.exit()) -- @System: Exit Hyprland
hl.bind(mod .. " + R", hl.dsp.reload_config()) -- @System: Reload Hyprland config
hl.bind(mod .. " + D", hl.dsp.exec_cmd(term .. " --class angel-dashboard --title 'AngelOS! Monitor' -e angel monitor")) -- @System: Open system monitor
hl.bind(mod .. " + SHIFT + L", hl.dsp.exec_cmd(term .. " --title 'AngelLog' -e angel logs -f")) -- @System: Follow system logs
hl.bind(mod .. " + SHIFT + C", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Control Center' -e angel center")) -- @System: Open control center
hl.bind(mod .. " + ALT + E", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Settings' -e angel settings")) -- @System: Open settings
hl.bind(mod .. " + ALT + B", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Bluetooth' -e angel bt")) -- @System: Open Bluetooth
hl.bind(mod .. " + ALT + N", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Network' -e angel net")) -- @System: Open network
-- Bar: start or raise the top bar (single instance, never a duplicate)
hl.bind(mod .. " + ALT + C", hl.dsp.exec_cmd("angel-bar")) -- @System: Start or raise the top bar
hl.bind(mod .. " + B", hl.dsp.exec_cmd("angelbg next")) -- @System: Switch to next wallpaper
hl.bind(mod .. " + SHIFT + B", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Backgrounds' -e angelbg status")) -- @System: Show wallpaper status
-- Desktop capture: screenshots (PRINT) and screen recording toggle (SUPER+SHIFT+R)
hl.bind("PRINT", hl.dsp.exec_cmd("angel-shot region")) -- @System: Screenshot a region
hl.bind(mod .. " + PRINT", hl.dsp.exec_cmd("angel-shot screen")) -- @System: Screenshot the full screen
hl.bind(mod .. " + SHIFT + PRINT", hl.dsp.exec_cmd("angel-shot window")) -- @System: Screenshot the active window
hl.bind(mod .. " + SHIFT + R", hl.dsp.exec_cmd("angel-record toggle")) -- @System: Toggle screen recording

-- ============================================================================
--  Media
-- ============================================================================

hl.bind(mod .. " + ALT + M", hl.dsp.exec_cmd(term .. " --title 'AngelPlayer' -e angel media")) -- @Media: Open AngelPlayer
hl.bind(mod .. " + ALT + A", hl.dsp.exec_cmd(term .. " --title 'AngelOS! Audio' -e angel audio")) -- @Media: Open audio mixer
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("angel-bar --osd volume up"), { locked = true, repeating = true }) -- @Media: Volume up
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd("angel-bar --osd volume down"), { locked = true, repeating = true }) -- @Media: Volume down
hl.bind("XF86AudioMute", hl.dsp.exec_cmd("angel-bar --osd volume mute"), { locked = true, repeating = true }) -- @Media: Mute audio output
hl.bind("XF86AudioMicMute", hl.dsp.exec_cmd("angel-bar --volume mic-mute"), { locked = true, repeating = true }) -- @Media: Mute microphone
hl.bind("XF86MonBrightnessUp", hl.dsp.exec_cmd("angel-bar --osd brightness up"), { locked = true, repeating = true }) -- @Media: Brightness up
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("angel-bar --osd brightness down"), { locked = true, repeating = true }) -- @Media: Brightness down
