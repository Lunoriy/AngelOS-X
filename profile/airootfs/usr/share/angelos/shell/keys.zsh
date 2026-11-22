# AngelShell – Tastenkürzel in der Shell
# (Globale Fenster-Shortcuts liegen in ~/.config/hypr/conf/keybinds.lua)

bindkey -e   # Emacs-Modus

# Wortweise springen
bindkey '^[[1;5C' forward-word
bindkey '^[[1;5D' backward-word
bindkey '^[[1;3C' forward-word
bindkey '^[[1;3D' backward-word

# Home/End
bindkey '^[[H' beginning-of-line
bindkey '^[[F' end-of-line

# Letztes Argument des vorherigen Befehls einfügen
bindkey '^[.' insert-last-word

# Zeile verwerfen
bindkey '^U' backward-kill-line

# Schnellzugriff auf das Angel-Dashboard
_angel_monitor_widget() {
  zle -I
  angel monitor
  zle reset-prompt
}
zle -N _angel_monitor_widget
bindkey '^X^M' _angel_monitor_widget
