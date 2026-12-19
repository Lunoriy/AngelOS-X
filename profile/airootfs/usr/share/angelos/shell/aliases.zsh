# AngelShell - preset aliases
# eza is preinstalled in the live system and in installed systems.

if (( $+commands[eza] )); then
  _angel_eza='--icons=never'
  [[ ${ANGELOS_ICONS:-1} == 1 ]] && _angel_eza='--icons=always'
  alias ls="eza --group-directories-first $_angel_eza"
  alias ll="eza -lah --group-directories-first $_angel_eza"
  alias la="eza -lah --group-directories-first $_angel_eza"
  alias tree="eza --tree $_angel_eza"
fi

# Yazi file manager (installed in the base system)
if (( $+commands[yazi] )); then
  alias files='yazi'
  alias y='yazi'
fi

alias grep='grep --color=auto'
alias ..='cd ..'
alias ...='cd ../..'
alias ff='fastfetch'
alias top='btop'
alias icons='bash /usr/share/angelos/preset/test-icons.sh'

# AngelOS!-Kontrollzentrum und die fünf Terminal-Apps
alias center='angel center'
alias media='angel media'
alias bluetooth='angel bt'
alias network='angel net'
alias audio='angel audio'
alias settings='angel settings'
