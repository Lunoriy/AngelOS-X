#!/usr/bin/env bash
# shellcheck shell=bash
# Helper library sourced by angel-core (system data, themes, color mode).

readonly ANGEL_CLI_VERSION="1.0"
readonly ANGEL_ETC="${ANGELOS_ETC:-/etc/angelos}"
readonly ANGEL_SHARE="/usr/share/angelos"

# Release identity (name, version, codename, edition)
# shellcheck source=/dev/null
[[ -r /etc/angelos/release ]] && source /etc/angelos/release

# --- Paths -----------------------------------------------------------------
angel_home() {
  if [[ ${EUID} -eq 0 && -n ${SUDO_USER:-} ]]; then
    getent passwd "$SUDO_USER" | cut -d: -f6
  else
    printf '%s' "${HOME:-/root}"
  fi
}

angel_user_conf() {
  printf '%s' "${XDG_CONFIG_HOME:-$(angel_home)/.config}/angelos/settings.conf"
}

# --- Configuration ---------------------------------------------------------
get_setting() {
  local key=$1 default=${2:-} file line value
  for file in "$(angel_user_conf)" "$ANGEL_ETC/terminal.conf" "$ANGEL_ETC/boot.conf"; do
    [[ -r $file ]] || continue
    while IFS= read -r line; do
      [[ $line == "$key="* ]] || continue
      value=${line#*=}
      value=${value%$'\r'}
      value=${value#\"}
      value=${value%\"}
      printf '%s\n' "$value"
      return 0
    done < "$file"
  done
  printf '%s\n' "$default"
}

set_setting() {
  local key=$1 value=$2 conf tmp
  conf=$(angel_user_conf)
  mkdir -p "$(dirname "$conf")"
  touch "$conf"
  tmp=$(mktemp)
  grep -v "^${key}=" "$conf" > "$tmp" 2>/dev/null || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" "$conf"
}

# --- Theme -----------------------------------------------------------------
declare -A THEME=()

load_theme() {
  local name file key value
  name=$(get_setting THEME preset)
  file="$ANGEL_SHARE/themes/${name}/theme.conf"
  [[ -r $file ]] || file="$ANGEL_SHARE/themes/preset/theme.conf"
  THEME=()
  [[ -r $file ]] || return 0
  while IFS='=' read -r key value; do
    [[ -z $key || $key == \#* ]] && continue
    value=${value%$'\r'}
    value=${value#\"}
    value=${value%\"}
    THEME[$key]=$value
  done < "$file"
}

# --- Color mode -------------------------------------------------------------
# Single source of truth: ANGELOS_COLOR_MODE (env), COLOR_MODE in
# ~/.config/angelos/settings.conf, then /etc/angelos/terminal.conf.
# Unknown values -> mono; missing files or keys -> color (Dawn).
_conf_value() {
  local file=$1 key=$2 line value
  [[ -r $file ]] || return 1
  while IFS= read -r line; do
    [[ $line == "$key="* ]] || continue
    value=${line#*=}
    value=${value%$'\r'}
    value=${value#\"}
    value=${value%\"}
    if [[ -n $value ]]; then
      printf '%s\n' "$value"
      return 0
    fi
  done < "$file"
  return 1
}

_color_mode_parse() {
  local value=${1,,}
  [[ -n $value ]] || return 1
  case $value in
    color | colour | dawn) printf 'color\n' ;;
    *) printf 'mono\n' ;;
  esac
}

resolve_color_mode() {
  local value
  if [[ -n ${ANGELOS_COLOR_MODE:-} ]]; then
    _color_mode_parse "$ANGELOS_COLOR_MODE"
    return 0
  fi
  value=$(_conf_value "$(angel_user_conf)" COLOR_MODE || true)
  if [[ -z $value ]]; then
    value=$(_conf_value "${ANGEL_THEME_SYSTEM_CONF:-$ANGEL_ETC/terminal.conf}" COLOR_MODE || true)
  fi
  if [[ -z $value ]]; then
    printf 'color\n'
    return 0
  fi
  _color_mode_parse "$value"
}

_set_palette() {
  local mode=$1
  if [[ $mode == mono ]]; then
    P_HALO='#FFFFFF' P_SKY='#D8D8D8' P_TRACK='#333333'
    P_FG='#F2F2F2' P_DIM='#8C8C8C' P_OK='#FFFFFF'
    P_WARN='#C4C4C4' P_ERR='#FFFFFF' P_BG='#000000'
    P_ACCENT='#F2F2F2' P_ACCENT2='#8C8C8C' P_LOCK='#FFFFFF'
  else
    P_HALO='#FFF1CC' P_SKY='#8EC5FF' P_TRACK='#2A3040'
    P_FG='#E6EAF2' P_DIM='#8A93A8' P_OK='#8FE3B0'
    P_WARN='#FFD28A' P_ERR='#FF8FA3' P_BG='#10131A'
    P_ACCENT='#8EC5FF' P_ACCENT2='#FFF1CC' P_LOCK='#FFA3B5'
  fi
}

_hex_rgb() {
  local hex=${1#\#}
  printf '%d, %d, %d' "$((16#${hex:0:2}))" "$((16#${hex:2:2}))" "$((16#${hex:4:2}))"
}

_hex_rgba() {
  printf 'rgba(%s, %s)' "$(_hex_rgb "$1")" "${2:-1.0}"
}

# --- Colors ----------------------------------------------------------------
setup_colors() {
  local mode
  mode=$(resolve_color_mode)
  _set_palette "$mode"
  if [[ -t 1 && -z ${NO_COLOR:-} && ${TERM:-dumb} != dumb ]]; then
    local r g b
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_ACCENT:1:2})) $((16#${P_ACCENT:3:2})) $((16#${P_ACCENT:5:2})))"
    C_ACCENT=$'\e[38;2;'"$r;$g;${b}m"
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_ACCENT2:1:2})) $((16#${P_ACCENT2:3:2})) $((16#${P_ACCENT2:5:2})))"
    C_ACCENT2=$'\e[38;2;'"$r;$g;${b}m"
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_DIM:1:2})) $((16#${P_DIM:3:2})) $((16#${P_DIM:5:2})))"
    C_DIM=$'\e[38;2;'"$r;$g;${b}m"
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_OK:1:2})) $((16#${P_OK:3:2})) $((16#${P_OK:5:2})))"
    C_OK=$'\e[38;2;'"$r;$g;${b}m"
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_WARN:1:2})) $((16#${P_WARN:3:2})) $((16#${P_WARN:5:2})))"
    C_WARN=$'\e[38;2;'"$r;$g;${b}m"
    read -r r g b <<<"$(printf '%d %d %d' $((16#${P_ERR:1:2})) $((16#${P_ERR:3:2})) $((16#${P_ERR:5:2})))"
    C_ERR=$'\e[1;38;2;'"$r;$g;${b}m"
    C_BOLD=$'\e[1m'
    C_RESET=$'\e[0m'
  else
    C_ACCENT="" C_ACCENT2="" C_DIM="" C_OK="" C_WARN="" C_ERR=""
    C_BOLD="" C_RESET=""
  fi
}


color_mode() {
  resolve_color_mode
}

# --- System data -----------------------------------------------------------
uptime_human() {
  local seconds=${1:-0} days hours minutes
  days=$(( seconds / 86400 ))
  hours=$(( (seconds % 86400) / 3600 ))
  minutes=$(( (seconds % 3600) / 60 ))
  if (( days > 0 )); then
    printf '%dd %02dh %02dm' "$days" "$hours" "$minutes"
  elif (( hours > 0 )); then
    printf '%dh %02dm' "$hours" "$minutes"
  else
    printf '%dm' "$minutes"
  fi
}

bar() {
  local pct=${1:-0} width=${2:-12} filled i out=""
  (( pct < 0 )) && pct=0
  (( pct > 100 )) && pct=100
  filled=$(( pct * width / 100 ))
  for (( i = 0; i < width; i++ )); do
    if (( i < filled )); then out+="█"; else out+="░"; fi
  done
  printf '%s' "$out"
}

cpu_model() {
  awk -F': ' '/^model name/ { print $2; exit }' /proc/cpuinfo 2>/dev/null
}

gpu_driver() {
  local link name=""
  for link in /sys/class/drm/card*/device/driver; do
    [[ -e $link ]] || continue
    name=$(basename "$(readlink -f "$link")")
    break
  done
  printf '%s' "${name:-unknown}"
}

net_summary() {
  local out
  out=$(ip -4 -o addr show scope global 2>/dev/null |
    awk '{ print $2 " " $4 }' | paste -sd ',' - | sed 's/,/, /g')
  printf '%s' "${out:-offline}"
}

temp_celsius() {
  local zone raw
  for zone in /sys/class/thermal/thermal_zone*/temp; do
    [[ -r $zone ]] || continue
    raw=$(<"$zone")
    (( raw > 0 )) && printf '%d' $(( raw / 1000 )) && return 0
  done
  return 1
}

angel_status() {
  local brief=${1:-}
  local kernel version codename edition profile theme
  local uptime_s mem_total mem_avail mem_used mem_pct load cores
  local disk cpu gpu net session temperature
  local host kernel_label

  kernel=$(uname -r)
  kernel_label="AngelOS! Kernel"
  version=${ANGELOS_VERSION:-1.0}
  codename=${ANGELOS_CODENAME:-Auriel}
  edition=${ANGELOS_EDITION:-Terminal}
  profile=$(get_setting SHELL_PROFILE development)
  theme=$(get_setting THEME preset)

  read -r uptime_s _ < /proc/uptime
  uptime_s=${uptime_s%%.*}
  read -r load _ < /proc/loadavg
  cores=$(nproc 2>/dev/null || printf '1')

  mem_total=$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo)
  mem_avail=$(awk '/^MemAvailable:/ { print int($2 / 1024) }' /proc/meminfo)
  mem_used=$(( mem_total - mem_avail ))
  mem_pct=$(( mem_total > 0 ? mem_used * 100 / mem_total : 0 ))

  disk=$(df -h / 2>/dev/null | awk 'NR==2 { print $3 " / " $2 " (" $5 ")" }')
  cpu=$(cpu_model)
  gpu=$(gpu_driver)
  net=$(net_summary)
  session="${XDG_SESSION_TYPE:-tty}"
  [[ -n ${XDG_CURRENT_DESKTOP:-} ]] && session+=" · ${XDG_CURRENT_DESKTOP}"
  temperature=$(temp_celsius 2>/dev/null || true)
  host=$(uname -n)

  if [[ $brief == "--brief" ]]; then
    printf '%s  %s%s@%s%s  load %s  RAM %s%%  up %s%s\n' \
      "$C_ACCENT✦$C_RESET" "$C_ACCENT2" "${USER:-angel}" "$host" "$C_RESET" \
      "$load" "$mem_pct" "$(uptime_human "$uptime_s")" \
      "${temperature:+  ${temperature}°C}"
    return 0
  fi

  printf '\n'
  printf '  %s╭──────────╮%s   %s%s%s %s (%s)%s\n' \
    "$C_ACCENT" "$C_RESET" "$C_BOLD" "${ANGELOS_NAME:-AngelOS!}" "$C_RESET" "$version" "$codename" "$C_RESET"
  printf '  %s│    ✦     │%s   %s%s %s%s\n' "$C_ACCENT" "$C_RESET" "$C_DIM" "$kernel_label" "$kernel" "$C_RESET"
  printf '  %s╰──────────╯%s   %s%s Edition · %s%s\n' "$C_ACCENT" "$C_RESET" "$C_DIM" "$edition" "$(uname -m)" "$C_RESET"
  printf '\n'
  printf '  %s%-10s%s %s\n' "$C_DIM" "Host" "$C_RESET" "$host"
  printf '  %s%-10s%s %s (%s profile)\n' "$C_DIM" "User" "$C_RESET" "${USER:-angel}" "$profile"
  printf '  %s%-10s%s %s\n' "$C_DIM" "Session" "$C_RESET" "$session"
  printf '  %s%-10s%s %s\n' "$C_DIM" "Uptime" "$C_RESET" "$(uptime_human "$uptime_s")"
  printf '  %s%-10s%s %s  %s(%s cores)%s\n' "$C_DIM" "Load" "$C_RESET" "$load" "$C_DIM" "$cores" "$C_RESET"
  printf '  %s%-10s%s %s\n' "$C_DIM" "CPU" "$C_RESET" "${cpu:-unknown}"
  printf '  %s%-10s%s %s / %s MiB  %s%s%s %s%%%s\n' \
    "$C_DIM" "RAM" "$C_RESET" "$mem_used" "$mem_total" \
    "$C_ACCENT" "$(bar "$mem_pct")" "$C_RESET" "$mem_pct" "$C_RESET"
  printf '  %s%-10s%s %s\n' "$C_DIM" "Disk /" "$C_RESET" "${disk:-unknown}"
  printf '  %s%-10s%s %s\n' "$C_DIM" "GPU" "$C_RESET" "$gpu"
  printf '  %s%-10s%s %s\n' "$C_DIM" "Network" "$C_RESET" "$net"
  printf '  %s%-10s%s %s%s\n' "$C_DIM" "Theme" "$C_RESET" "$theme" "$([[ -n $temperature ]] && printf '  ·  %s°C' "$temperature")"
  printf '\n'
  printf '  %sangel monitor%s for live data · %sangel logs%s for system messages\n' "$C_ACCENT2" "$C_RESET" "$C_ACCENT2" "$C_RESET"
  printf '\n'
}

# --- Theme outputs ----------------------------------------------------------
kitty_dir() {
  printf '%s' "$(angel_home)/.config/kitty"
}

# Shared glass scale (angel_glass.py). Prints KEY=VALUE lines for hyprlock and
# kitty. The fallback only covers a sandbox without /usr/share/angelos.
glass_shell_values() {
  local script="$ANGEL_SHARE/angel_glass.py"
  if [[ -r $script ]] && command -v python3 >/dev/null 2>&1; then
    python3 "$script" --shell 2>/dev/null && return 0
  fi
  cat <<'EOF'
GLASS_BLUR_SIZE=8
GLASS_BLUR_PASSES=3
GLASS_VIBRANCY=0.0
GLASS_LOCK_ROUNDING=8
GLASS_LOCK_CLOCK_SIZE=72
GLASS_FONT_SIZE=12.0
GLASS_KITTY_PADDING=16
GLASS_KITTY_BLUR=8
GLASS_KITTY_OPACITY=0.82
EOF
}

# Write the generated parts of the shared scale: hypr/conf/glass.lua and
# kitty/angel-glass.conf. Skipped when angel_glass.py is not installed.
write_glass_configs() {
  local script="$ANGEL_SHARE/angel_glass.py" dir
  [[ -r $script ]] || return 0
  command -v python3 >/dev/null 2>&1 || return 0
  dir="$(angel_home)/.config/hypr/conf"
  mkdir -p "$dir"
  python3 "$script" --write lua "$dir/glass.lua" >/dev/null 2>&1 || true
  dir=$(kitty_dir)
  mkdir -p "$dir"
  python3 "$script" --write kitty "$dir/angel-glass.conf" >/dev/null 2>&1 || true
}

write_kitty_theme() {
  local dir conf opacity mode mode_name glass
  dir=$(kitty_dir)
  mkdir -p "$dir"
  conf="$dir/angel-theme.conf"
  opacity="$dir/angel-opacity.conf"
  mode=$(resolve_color_mode)
  _set_palette "$mode"
  mode_name="Dawn palette"
  [[ $mode == mono ]] && mode_name="Black-Grayscale-White"
  glass=$(glass_shell_values)

  cat > "$conf" <<EOF
# Generated by \`angel theme\`/\`angel color\` - do not edit manually.
# Color Mode: $mode_name
foreground            $P_FG
background            $P_BG
cursor                $P_ACCENT
cursor_text_color     $P_BG
selection_background  $P_DIM
selection_foreground  $P_BG
url_color             $P_ACCENT
active_border_color   $P_ACCENT
inactive_border_color $P_DIM
bell_border_color     $P_WARN
active_tab_background   $P_FG
active_tab_foreground   $P_BG
inactive_tab_background $P_TRACK
inactive_tab_foreground $P_DIM
EOF

  local default_opacity
  default_opacity=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_KITTY_OPACITY=//p')
  printf 'background_opacity %s\n' "$(get_setting TRANSPARENCY "${default_opacity:-0.82}")" > "$opacity"
}

write_hyprlock_theme() {
  local dir conf mode glass
  dir="$(angel_home)/.config/hypr"
  mkdir -p "$dir"
  conf="$dir/hyprlock.conf"
  mode=$(resolve_color_mode)
  _set_palette "$mode"
  glass=$(glass_shell_values)
  local blur_size blur_passes vibrancy rounding clock_size
  blur_size=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_BLUR_SIZE=//p')
  blur_passes=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_BLUR_PASSES=//p')
  vibrancy=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_VIBRANCY=//p')
  rounding=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_LOCK_ROUNDING=//p')
  clock_size=$(printf '%s\n' "$glass" | sed -n 's/^GLASS_LOCK_CLOCK_SIZE=//p')

  cat > "$conf" <<EOF
# Generated by \`angel color\` / \`angel theme\` – do not edit manually.
# Mode: $mode
# Glass values come from angel_glass.py.
general {
    hide_cursor = true
}

background {
    monitor =
    path = screenshot
    blur_size = ${blur_size:-8}
    blur_passes = ${blur_passes:-3}
    noise = 0.0117
    contrast = 0.8916
    brightness = 0.8172
    vibrancy = ${vibrancy:-0.0}
    vibrancy_darkness = 0.0
}

input-field {
    monitor =
    size = 20%, 5%
    outline_thickness = 2
    dots_size = 0.2
    dots_spacing = 0.3
    dots_center = true
    rounding = ${rounding:-8}
    outer_color = $(_hex_rgba "$P_ACCENT" 1.0)
    inner_color = $(_hex_rgba "$P_BG" 0.8)
    font_color = $(_hex_rgba "$P_FG" 1.0)
    font_family = JetBrainsMono Nerd Font
    fade_on_empty = false
    placeholder_text = Password
    fail_text = \$PAMFAIL
    halign = center
    valign = center
}

label {
    monitor =
    text = \$TIME
    font_family = JetBrainsMono Nerd Font
    font_size = ${clock_size:-72}
    color = $(_hex_rgba "$P_HALO" 1.0)
    position = 0, 80
    halign = center
    valign = center
}
EOF
}

write_btop_theme() {
  local dir conf theme mode src
  dir="$(angel_home)/.config/btop"
  conf="$dir/btop.conf"
  mkdir -p "$dir/themes"
  mode=$(resolve_color_mode)
  theme="angelos"
  [[ $mode == mono ]] && theme="angelos-mono"
  src="$ANGEL_SHARE/preset/btop"
  [[ -r $src/angelos.theme ]] && cp -f "$src/angelos.theme" "$dir/themes/angelos.theme"
  [[ -r $src/angelos-mono.theme ]] && cp -f "$src/angelos-mono.theme" "$dir/themes/angelos-mono.theme"
  [[ -e $conf ]] || printf 'theme_background = False\ntruecolor = True\n' > "$conf"
  if grep -q '^color_theme' "$conf"; then
    sed -i "s|^color_theme.*|color_theme = \"$theme\"|" "$conf"
  else
    printf 'color_theme = "%s"\n' "$theme" >> "$conf"
  fi
  if grep -q '^theme_background' "$conf"; then
    sed -i 's|^theme_background.*|theme_background = False|' "$conf"
  else
    printf 'theme_background = False\n' >> "$conf"
  fi
}

write_fastfetch_config() {
  local src="$ANGEL_SHARE/preset/fastfetch" dest_dir dest mode suffix kind
  dest_dir="$(angel_home)/.config/fastfetch"
  dest="$dest_dir/config.jsonc"
  mode=$(resolve_color_mode)
  suffix=""
  [[ $mode == mono ]] && suffix="-mono"
  kind="config"
  [[ $(get_setting PRESET_ICONS 1) == 0 ]] && kind="config-plain"
  if [[ ! -r $src/${kind}${suffix}.jsonc ]]; then
    kind="config"
    suffix=""
  fi
  [[ -r $src/${kind}${suffix}.jsonc ]] || return 0
  mkdir -p "$dest_dir"
  if [[ -e $dest ]]; then
    cp -a "$dest" "$dest.bak-$(date +%Y%m%d-%H%M%S)"
  fi
  cp -a "$src/${kind}${suffix}.jsonc" "$dest"
}

sync_color_outputs() {
  write_glass_configs
  write_kitty_theme
  write_hyprlock_theme
  write_btop_theme
  write_fastfetch_config
}

reload_session() {
  if command -v hyprctl >/dev/null 2>&1 && hyprctl version >/dev/null 2>&1; then
    hyprctl reload >/dev/null 2>&1 || true
  fi
  if command -v kitty >/dev/null 2>&1 && [[ -n ${KITTY_WINDOW_ID:-} ]]; then
    kitty @ set-background-opacity --match all "$(get_setting TRANSPARENCY "$(printf '%s\n' "$(glass_shell_values)" | sed -n 's/^GLASS_KITTY_OPACITY=//p')")" \
      >/dev/null 2>&1 || true
  fi
}
