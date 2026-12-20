# AngelShell - shell key bindings
# (Global window shortcuts live in ~/.config/hypr/conf/keybinds.lua)

bindkey -e   # Emacs mode

# Jump by word
bindkey '^[[1;5C' forward-word
bindkey '^[[1;5D' backward-word
bindkey '^[[1;3C' forward-word
bindkey '^[[1;3D' backward-word

# Home/End
bindkey '^[[H' beginning-of-line
bindkey '^[[F' end-of-line

# Insert last argument of the previous command
bindkey '^[.' insert-last-word

# Discard line
bindkey '^U' backward-kill-line

# Quick access to the angel dashboard
_angel_monitor_widget() {
  zle -I
  angel monitor
  zle reset-prompt
}
zle -N _angel_monitor_widget
bindkey '^X^M' _angel_monitor_widget
