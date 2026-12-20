# AngelShell – smart history

HISTFILE="${HISTFILE:-$HOME/.zsh_history}"
HISTSIZE=100000
SAVEHIST=100000

setopt EXTENDED_HISTORY        # timestamp + duration per command
setopt INC_APPEND_HISTORY      # write immediately (also after a crash)
setopt SHARE_HISTORY           # share history across terminals
setopt HIST_IGNORE_ALL_DUPS
setopt HIST_IGNORE_SPACE
setopt HIST_REDUCE_BLANKS
setopt HIST_VERIFY
HISTORY_IGNORE="(ls|ll|cd|pwd|exit|clear|history|:q)"

# fzf: Ctrl+R (history), Ctrl+T (files), Alt+C (directories)
if [[ -r /usr/share/fzf/key-bindings.zsh ]]; then
  source /usr/share/fzf/key-bindings.zsh
  export FZF_DEFAULT_OPTS="--height 45% --reverse --border --prompt='  ✦ ' \
--color=fg:${ANGEL_C[fg]:-#E6EAF2},bg:-1,hl:${ANGEL_C[accent]:-#8EC5FF},fg+:${ANGEL_C[accent]:-#8EC5FF},bg+:${ANGEL_C[track]:-#2A3040},hl+:${ANGEL_C[halo]:-#FFF1CC},\
border:${ANGEL_C[dim]:-#8A93A8},info:${ANGEL_C[dim]:-#8A93A8},prompt:${ANGEL_C[accent]:-#8EC5FF},pointer:${ANGEL_C[accent2]:-#FFF1CC}"
fi

# Arrow keys: search for the already typed prefix
bindkey '^[[A' history-search-backward
bindkey '^[[B' history-search-forward

angel_history() {
  local query=${1:-}
  fc -rl 1 | awk '{ $1=""; sub(/^ */, ""); print }' \
    | fzf --tac --no-sort --query="$query" --prompt='  ⟲ History: ' \
    | sed 's/^/ /'
}
