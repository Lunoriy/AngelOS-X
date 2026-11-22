# AngelShell – Login-Banner und fastfetch (Preset-Design)
# fastfetch erscheint nur in der ersten interaktiven Shell. Abschalten mit
# ANGELOS_NO_FETCH=1 oder dauerhaft: angel config set PRESET_FETCH off

_angel_fallback_banner() {
  local kernel_version=${ANGELOS_KERNEL_VERSION:-1.0}
  local kernel_codename=${ANGELOS_KERNEL_CODENAME:-Fable}
  local kernel_release
  kernel_release=$(uname -r)
  print -P -- ""
  print -P -- "  %F{255}✦%f  %B%F{255}${ANGELOS_NAME:-AngelOS!} ${ANGELOS_VERSION:-1.0}%f%b %F{250}(${ANGELOS_CODENAME:-Auriel})%f"
  print -P -- "     %F{248}AngelOS! Kernel ${kernel_version} (${kernel_codename}) · ${kernel_release} · ${ANGELOS_EDITION:-Terminal}%f"
  print -P -- "     %F{245}angel center · angel help · angel status%f"
  print -P -- ""
}

_angel_fetch() {
  local home_cfg=${XDG_CONFIG_HOME:-$HOME/.config}/fastfetch/config.jsonc
  local system_cfg=/usr/share/angelos/preset/fastfetch/config-system.jsonc

  if [[ ${ANGEL_CFG[PRESET_FETCH]:-on} == off || -n ${ANGELOS_NO_FETCH:-} ]]; then
    _angel_fallback_banner
    return 0
  fi

  if (( $+commands[fastfetch] )); then
    if [[ -r $home_cfg ]]; then
      fastfetch
      return 0
    elif [[ ${ANGELOS_ICONS:-1} != 0 && -r $system_cfg ]]; then
      fastfetch -c "$system_cfg"
      return 0
    fi
  fi

  _angel_fallback_banner
}

if [[ -o interactive && ${SHLVL:-1} -le 1 ]]; then
  _angel_fetch
fi
