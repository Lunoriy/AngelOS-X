# AngelShell – login banner and fastfetch (preset design)
# fastfetch appears only in the first interactive shell. Disable it with
# ANGELOS_NO_FETCH=1 or permanently: angel config set PRESET_FETCH off

_angel_fallback_banner() {
  local kernel_version=${ANGELOS_KERNEL_VERSION:-1.0}
  local kernel_codename=${ANGELOS_KERNEL_CODENAME:-Fable}
  local kernel_release accent=${ANGEL_C[accent]:-#8EC5FF}
  local fg=${ANGEL_C[fg]:-#E6EAF2} dim=${ANGEL_C[dim]:-#8A93A8}
  local accent2=${ANGEL_C[accent2]:-#FFF1CC}
  kernel_release=$(uname -r)
  print -P -- ""
  print -P -- "  %F{$accent}✦%f  %B%F{$accent}${ANGELOS_NAME:-AngelOS!} ${ANGELOS_VERSION:-1.0}%f%b %F{$dim}(${ANGELOS_CODENAME:-Auriel})%f"
  print -P -- "     %F{$dim}AngelOS! Kernel ${kernel_version} (${kernel_codename}) · ${kernel_release} · ${ANGELOS_EDITION:-Terminal}%f"
  print -P -- "     %F{$fg}angel center · angel help · angel status%f"
  print -P -- "     %F{$accent2}Color mode: ${ANGEL_COLOR_MODE:-color} · angel color [color|mono]%f"
  print -P -- ""
}

_angel_fetch() {
  local home_cfg=${XDG_CONFIG_HOME:-$HOME/.config}/fastfetch/config.jsonc
  local suffix=""
  [[ ${ANGEL_COLOR_MODE:-color} == mono ]] && suffix="-mono"
  local system_cfg="/usr/share/angelos/preset/fastfetch/config-system${suffix}.jsonc"
  [[ -r $system_cfg ]] || system_cfg=/usr/share/angelos/preset/fastfetch/config-system.jsonc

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
