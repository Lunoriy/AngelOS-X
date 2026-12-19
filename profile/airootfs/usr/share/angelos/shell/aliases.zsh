# AngelShell - preset aliases
# ls, ll, la and tree come from listing.zsh (angel-ls / angel-tree).


# File manager via angel-files (Yazi in the glass kitty window, bash fallback)
if (( $+commands[angel-files] )); then
  alias files='angel-files'
  alias y='angel-files'
fi

alias grep='grep --color=auto'
alias ..='cd ..'
alias ...='cd ../..'
alias ff='fastfetch'
alias top='btop'
alias icons='bash /usr/share/angelos/preset/test-icons.sh'

# AngelOS! control center and the five terminal apps
alias center='angel center'
alias media='angel media'
alias bluetooth='angel bt'
alias network='angel net'
alias audio='angel audio'
alias settings='angel settings'
alias launcher='angel launcher'
