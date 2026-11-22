# AngelShell – Theme-Helfer
# Farbpaletten stammen aus /usr/share/angelos/themes/<name>/theme.conf

typeset -gA ANGEL_C

_angel_colors_refresh() {
  ANGEL_C=(
    accent  "${ANGEL_THEME[ACCENT]:-#f0f0f0}"
    accent2 "${ANGEL_THEME[ACCENT2]:-#d0d0d0}"
    fg      "${ANGEL_THEME[FG]:-#f0f0f0}"
    dim     "${ANGEL_THEME[DIM]:-#9e9e9e}"
    ok      "${ANGEL_THEME[OK]:-#ffffff}"
    warn    "${ANGEL_THEME[WARN]:-#c6c6c6}"
    err     "${ANGEL_THEME[ERR]:-#ffffff}"
    bg      "${ANGEL_THEME[BG]:-#000000}"
  )
}
_angel_colors_refresh

angel_themes() {
  local dir=/usr/share/angelos/themes theme name
  print -r -- "Verfügbare AngelShell-Themes:"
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
  print -r -- "Wechseln mit: angel theme <name>"
}
