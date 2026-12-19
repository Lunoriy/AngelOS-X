# AngelShell – Preset-Aliase
# ls, ll, la und tree kommen aus listing.zsh (angel-ls / angel-tree).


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
alias launcher='angel launcher'
