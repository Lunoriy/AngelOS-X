# AngelShell – completion, suggestions, syntax colors

# --- Completion ------------------------------------------------------------
autoload -Uz compinit
mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}/zsh"
compinit -d "${XDG_CACHE_HOME:-$HOME/.cache}/zsh/zcompdump"
zstyle ':completion:*' menu select
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}' 'r:|[._-]=* r:|=*'
zstyle ':completion:*' list-colors ''
zstyle ':completion:*' use-cache on
zstyle ':completion:*' cache-path "${XDG_CACHE_HOME:-$HOME/.cache}/zsh"

# --- Autosuggestions -------------------------------------------------------
if [[ -r /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh ]]; then
  ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE="fg=${ANGEL_C[dim]:-#8A93A8}"
  ZSH_AUTOSUGGEST_STRATEGY=(history completion)
  ZSH_AUTOSUGGEST_BUFFER_MAX_SIZE=40
  source /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
fi

# Tab accepts the suggestion, otherwise normal completion.
_angel_tab() {
  if (( $+widgets[autosuggest-accept] )) && [[ -n $POSTDISPLAY ]]; then
    zle autosuggest-accept
  else
    zle expand-or-complete
  fi
}
zle -N _angel_tab
bindkey '^I' _angel_tab

# --- Syntax highlighting ---------------------------------------------------
if [[ -r /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh ]]; then
  typeset -gA ZSH_HIGHLIGHT_STYLES
  fg=${ANGEL_C[fg]:-#E6EAF2}
  dim=${ANGEL_C[dim]:-#8A93A8}
  accent=${ANGEL_C[accent]:-#8EC5FF}
  accent2=${ANGEL_C[accent2]:-#FFF1CC}
  warn=${ANGEL_C[warn]:-#FFD28A}
  err=${ANGEL_C[err]:-#FF8FA3}
  bg=${ANGEL_C[bg]:-#0B0E14}
  ZSH_HIGHLIGHT_STYLES[default]="fg=$fg"
  ZSH_HIGHLIGHT_STYLES[command]="fg=$accent,bold"
  ZSH_HIGHLIGHT_STYLES[builtin]="fg=$accent,bold"
  ZSH_HIGHLIGHT_STYLES[alias]="fg=$accent,bold"
  ZSH_HIGHLIGHT_STYLES[function]="fg=$accent,bold"
  ZSH_HIGHLIGHT_STYLES[precommand]="fg=$fg,underline"
  ZSH_HIGHLIGHT_STYLES[path]="fg=$accent2,underline"
  ZSH_HIGHLIGHT_STYLES[globbing]="fg=$accent2"
  ZSH_HIGHLIGHT_STYLES[unknown-token]="fg=$bg,bg=$err"
  ZSH_HIGHLIGHT_STYLES[commandseparator]="fg=$dim"
  ZSH_HIGHLIGHT_STYLES[redirection]="fg=$warn"
  ZSH_HIGHLIGHT_STYLES[single-quoted-argument]="fg=$accent2"
  ZSH_HIGHLIGHT_STYLES[double-quoted-argument]="fg=$accent2"
  ZSH_HIGHLIGHT_STYLES[comment]="fg=$dim,italic"
  ZSH_HIGHLIGHT_STYLES[reserved-word]="fg=$accent,bold"
  source /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
fi
