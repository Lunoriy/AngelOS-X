# AngelShell – theme object with two definitions
#   color : Dawn palette (dark, uniform for prompt, ls, tree, Wingline, kitty)
#   mono  : Black-Grayscale-White (black/gray/white only, results via ✓ ✗ –)
# Selection: ANGELOS_COLOR_MODE (env) > COLOR_MODE in
# ~/.config/angelos/settings.conf > COLOR_MODE in /etc/angelos/terminal.conf.
# Aliases: color|colour|dawn -> color; every other non-empty value -> mono.
# Missing files or keys fall back to color (Dawn).
# Depth: truecolor -> 256 -> 16 -> none (NO_COLOR, TERM=dumb, ANGELOS_COLOR_DEPTH).

typeset -gA ANGEL_THEMES ANGEL_C ANGEL_COLOR_MODE_NAMES
ANGEL_THEMES=(
  color-bg    "#10131A"
  color-track "#2A3040"
  color-fg    "#E6EAF2"
  color-dim   "#8A93A8"
  color-sky   "#8EC5FF"
  color-halo  "#FFF1CC"
  color-ok    "#8FE3B0"
  color-warn  "#FFD28A"
  color-err   "#FF8FA3"
  mono-bg     "#000000"
  mono-track  "#333333"
  mono-fg     "#F2F2F2"
  mono-dim    "#8C8C8C"
  mono-sky    "#D8D8D8"
  mono-halo   "#FFFFFF"
  mono-ok     "#FFFFFF"
  mono-warn   "#C4C4C4"
  mono-err    "#FFFFFF"
)

typeset -gA _ANGEL_ANSI256 _ANGEL_ANSI16
_ANGEL_ANSI256=(
  color-bg 233 color-track 238 color-fg 255 color-dim 103 color-sky 117
  color-halo 230 color-ok 115 color-warn 222 color-err 210
  mono-bg 16 mono-track 236 mono-fg 255 mono-dim 245 mono-sky 250
  mono-halo 231 mono-ok 231 mono-warn 250 mono-err 231
)
_ANGEL_ANSI16=(
  color-bg 40 color-track 90 color-fg 97 color-dim 90 color-sky 96
  color-halo 97 color-ok 92 color-warn 93 color-err 91
  mono-bg 40 mono-track 90 mono-fg 97 mono-dim 90 mono-sky 37
  mono-halo 97 mono-ok 97 mono-warn 37 mono-err 97
)

_angel_normalize_color_mode() {
  local value=${(L)1}
  [[ -n $value ]] || { print -r -- color; return; }
  case $value in
    color|colour|dawn) print -r -- color ;;
    *) print -r -- mono ;;
  esac
}

_angel_conf_value() {
  local file=$1 key=$2 line value
  [[ -r $file ]] || return 1
  while IFS= read -r line; do
    [[ $line == ${key}=* ]] || continue
    value=${line#*=}
    value=${value%$'\r'}
    value=${value#\"}
    value=${value%\"}
    if [[ -n $value ]]; then
      print -r -- "$value"
      return 0
    fi
  done < "$file"
  return 1
}

_angel_color_mode() {
  local user_conf=${ANGEL_THEME_USER_CONF:-${XDG_CONFIG_HOME:-$HOME/.config}/angelos/settings.conf}
  local system_conf=${ANGEL_THEME_SYSTEM_CONF:-/etc/angelos/terminal.conf}
  local value
  if [[ -n ${ANGELOS_COLOR_MODE:-} ]]; then
    _angel_normalize_color_mode "$ANGELOS_COLOR_MODE"
    return 0
  fi
  value=$(_angel_conf_value "$user_conf" COLOR_MODE) || value=''
  if [[ -n $value ]]; then
    _angel_normalize_color_mode "$value"
    return 0
  fi
  value=$(_angel_conf_value "$system_conf" COLOR_MODE) || value=''
  if [[ -n $value ]]; then
    _angel_normalize_color_mode "$value"
    return 0
  fi
  print -r -- color
}

_angel_color_depth() {
  # Evaluate environment only; the caller checks whether stdout is a TTY
  # (-t 1 would always be false inside $(...)).
  if [[ -n ${NO_COLOR:-} || -n ${ANGELOS_ASCII:-} || ${TERM:-dumb} == dumb ]]; then
    print -r -- none; return
  fi
  case ${ANGELOS_COLOR_DEPTH:-} in
    truecolor|24bit) print -r -- truecolor; return ;;
    256) print -r -- 256; return ;;
    16) print -r -- 16; return ;;
    none) print -r -- none; return ;;
  esac
  case ${COLORTERM:-} in truecolor|24bit) print -r -- truecolor; return ;; esac
  case ${TERM:-} in *256color) print -r -- 256; return ;; esac
  print -r -- 16
}

_angel_hex_to_rgb() {
  local h=${1#\#}
  REPLY="$(( 16#${h[1,2]} ));$(( 16#${h[3,4]} ));$(( 16#${h[5,6]} ))"
}

_angel_color_refresh() {
  local mode depth role key keyvar hex
  mode=$(_angel_color_mode)
  if [[ -t 1 ]]; then
    depth=$(_angel_color_depth)
  else
    depth=none
  fi
  export ANGELOS_COLOR_MODE=$mode
  ANGEL_C=(
    mode "$mode"
    depth "$depth"
    bold $'\e[1m'
    reset $'\e[0m'
  )
  for role in fg dim track sky halo ok warn err bg accent accent2; do
    case $role in
      accent) key=fg ;;
      accent2) key=dim ;;
      *) key=$role ;;
    esac
    keyvar="${mode}-${key}"
    hex=${ANGEL_THEMES[$keyvar]}
    case $depth in
      none) ANGEL_C[$role]=''; continue ;;
      truecolor)
        _angel_hex_to_rgb "$hex"
        ANGEL_C[$role]=$'\e[38;2;'"${REPLY}m"
        ;;
      256) ANGEL_C[$role]=$'\e[38;5;'"${_ANGEL_ANSI256[$keyvar]}m" ;;
      16)  ANGEL_C[$role]=$'\e['"${_ANGEL_ANSI16[$keyvar]}m" ;;
    esac
  done
  if [[ $mode == color ]]; then
    ANGEL_COLOR_MODE_NAMES=(color "Color Mode (Dawn)" mono "Black-Grayscale-White")
  fi
  return 0
}

_angel_colors_refresh() {
  _angel_color_refresh
  ANGEL_COLOR_MODE=$ANGEL_C[mode]
  local m=${ANGEL_C[mode]}
  local -a palette=(
    accent  "${ANGEL_THEMES[$m-fg]}"
    accent2 "${ANGEL_THEMES[$m-dim]}"
    fg      "${ANGEL_THEMES[$m-fg]}"
    dim     "${ANGEL_THEMES[$m-dim]}"
    track   "${ANGEL_THEMES[$m-track]}"
    sky     "${ANGEL_THEMES[$m-sky]}"
    halo    "${ANGEL_THEMES[$m-halo]}"
    ok      "${ANGEL_THEMES[$m-ok]}"
    warn    "${ANGEL_THEMES[$m-warn]}"
    err     "${ANGEL_THEMES[$m-err]}"
    bg      "${ANGEL_THEMES[$m-bg]}"
  )
  # Compatibility: legacy theme colors stay available as hex values.
  local i
  for (( i = 1; i <= $#palette; i += 2 )); do
    ANGEL_C[hex-${palette[i]}]=${palette[i+1]}
  done
}
_angel_colors_refresh

angel_color() {
  local action=${1:-show} value=${2:-}
  case $action in
    show) _angel_color_mode ;;
    set)
      case ${(L)value} in
        color|dawn|colour) value=color ;;
        mono|bw|'b&w'|black|gray|grey|grayscale|greyscale|black-grayscale-white|black_grayscale_white|blackgrayscalewhite) value=mono ;;
        *) print -ru2 -- "Usage: angel color [show|list|set color|mono]"; return 1 ;;
      esac
      if command -v angel >/dev/null 2>&1; then
        angel color set "$value"
      else
        export ANGELOS_COLOR_MODE=$value
        _angel_colors_refresh
      fi
      ;;
    *) print -ru2 -- "Usage: angel color [show|list|set color|mono]"; return 1 ;;
  esac
}

angel_themes() {
  local dir=/usr/share/angelos/themes theme name
  print -r -- "Available AngelShell themes:"
  for dir in /usr/share/angelos/themes/*(N/); do
    theme=${dir:t}
    name=""
    [[ -r $dir/theme.conf ]] && name=$(grep -m1 '^THEME_NAME=' "$dir/theme.conf" | cut -d= -f2- | tr -d '"')
    if [[ $theme == ${ANGEL_CFG[THEME]:-preset} ]]; then
      print -r -- "  * ${theme}  ${name}"
    else
      print -r -- "    ${theme}  ${name}"
    fi
  done
  print -r -- ""
  print -r -- "Color mode: $(_angel_color_mode)  (angel color set color|mono)"
  print -r -- "Switch with: angel theme <name>"
}
