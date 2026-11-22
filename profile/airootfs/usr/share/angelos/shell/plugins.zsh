# AngelShell – Vervollständigung, Vorschläge, Syntaxfarben

# --- Vervollständigung -----------------------------------------------------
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
  ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE="fg=#9e9e9e"
  ZSH_AUTOSUGGEST_STRATEGY=(history completion)
  ZSH_AUTOSUGGEST_BUFFER_MAX_SIZE=40
  source /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
fi

# Tab übernimmt den Vorschlag, sonst normale Vervollständigung.
_angel_tab() {
  if (( $+widgets[autosuggest-accept] )) && [[ -n $POSTDISPLAY ]]; then
    zle autosuggest-accept
  else
    zle expand-or-complete
  fi
}
zle -N _angel_tab
bindkey '^I' _angel_tab

# --- Syntax-Highlighting ---------------------------------------------------
if [[ -r /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh ]]; then
  typeset -gA ZSH_HIGHLIGHT_STYLES
  ZSH_HIGHLIGHT_STYLES[default]='fg=#f0f0f0'
  ZSH_HIGHLIGHT_STYLES[command]='fg=#ffffff,bold'
  ZSH_HIGHLIGHT_STYLES[builtin]='fg=#ffffff,bold'
  ZSH_HIGHLIGHT_STYLES[alias]='fg=#ffffff,bold'
  ZSH_HIGHLIGHT_STYLES[function]='fg=#ffffff,bold'
  ZSH_HIGHLIGHT_STYLES[precommand]='fg=#f0f0f0,underline'
  ZSH_HIGHLIGHT_STYLES[path]='fg=#d0d0d0,underline'
  ZSH_HIGHLIGHT_STYLES[globbing]='fg=#d0d0d0'
  ZSH_HIGHLIGHT_STYLES[unknown-token]='fg=#000000,bg=#ffffff'
  ZSH_HIGHLIGHT_STYLES[commandseparator]='fg=#9e9e9e'
  ZSH_HIGHLIGHT_STYLES[redirection]='fg=#c6c6c6'
  ZSH_HIGHLIGHT_STYLES[single-quoted-argument]='fg=#d0d0d0'
  ZSH_HIGHLIGHT_STYLES[double-quoted-argument]='fg=#d0d0d0'
  ZSH_HIGHLIGHT_STYLES[comment]='fg=#9e9e9e,italic'
  ZSH_HIGHLIGHT_STYLES[reserved-word]='fg=#ffffff,bold'
  source /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
fi
