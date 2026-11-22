# AngelShell – intelligente History

HISTFILE="${HISTFILE:-$HOME/.zsh_history}"
HISTSIZE=100000
SAVEHIST=100000

setopt EXTENDED_HISTORY        # Zeitstempel + Dauer pro Befehl
setopt INC_APPEND_HISTORY      # sofort schreiben (auch bei Absturz)
setopt SHARE_HISTORY           # mehrere Terminals teilen die History
setopt HIST_IGNORE_ALL_DUPS
setopt HIST_IGNORE_SPACE
setopt HIST_REDUCE_BLANKS
setopt HIST_VERIFY
HISTORY_IGNORE="(ls|ll|cd|pwd|exit|clear|history|:q)"

# fzf: Strg+R (History), Strg+T (Dateien), Alt+C (Verzeichnisse)
if [[ -r /usr/share/fzf/key-bindings.zsh ]]; then
  source /usr/share/fzf/key-bindings.zsh
  export FZF_DEFAULT_OPTS="--height 45% --reverse --border --prompt='  ✦ ' \
--color=fg:#f0f0f0,bg:-1,hl:#ffffff,fg+:#ffffff,bg+:#3a3a3a,hl+:#ffffff,\
border:#8a8a8a,info:#9e9e9e,prompt:#ffffff,pointer:#ffffff"
fi

# Pfeiltasten: Suche nach dem bereits getippten Präfix
bindkey '^[[A' history-search-backward
bindkey '^[[B' history-search-forward

angel_history() {
  local query=${1:-}
  fc -rl 1 | awk '{ $1=""; sub(/^ */, ""); print }' \
    | fzf --tac --no-sort --query="$query" --prompt='  ⟲ History: ' \
    | sed 's/^/ /'
}
