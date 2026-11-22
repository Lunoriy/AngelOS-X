# ─────────────────────────────────────────────────────────────
#  AngelOS · zsh preset · schwarz/weiß
#  Einbinden:  echo 'source ~/.config/angelos/angelos.zsh' >> ~/.zshrc
#  Für transparenten Hintergrund/Video: nur helle Graustufen (xterm 245–255),
#  keine dunklen Töne und keine Hintergrund-Abhängigkeit. Fehler = schwarz auf weiß.
#  Icons: Nerd Font nötig (ICONS.md). Ohne: export ANGELOS_ICONS=0 vor dem source.
# ─────────────────────────────────────────────────────────────

# ── Optionen ────────────────────────────────────────────────
setopt prompt_subst auto_cd interactive_comments
setopt hist_ignore_all_dups hist_ignore_space share_history inc_append_history
HISTFILE=${HISTFILE:-$HOME/.zsh_history}
HISTSIZE=50000
SAVEHIST=50000

# ── Icons (Nerd Font) ───────────────────────────────────────
#  ANGELOS_ICONS=0 (vor dem source in der .zshrc) schaltet auf Text-Kürzel um.
: ${ANGELOS_ICONS:=1}
source "${${(%):-%x}:A:h}/icons.zsh"
ANGELOS_DISTRO_ICON=${ANGELOS_DISTRO_ICON-$(_angelos_distro)}
_angelos_head=''
[[ -n $ANGELOS_DISTRO_ICON ]] && _angelos_head="%F{255}${ANGELOS_DISTRO_ICON}%f "
_angelos_ssh=''
[[ -n $SSH_CONNECTION ]] && _angelos_ssh=" %F{250}${AI[ssh]}%f"

# ── Git-Info im Prompt ──────────────────────────────────────
autoload -Uz vcs_info
zstyle ':vcs_info:*' enable git
zstyle ':vcs_info:git:*' formats       " %F{250}${AI[branch]} %b%f"
zstyle ':vcs_info:git:*' actionformats " %F{250}${AI[branch]} %b|%a%f"

# ── Kontext-Icons: Umgebung, Projekt-Typ, Befehlsdauer ──────
#  Erkennung nur über Dateien im aktuellen Ordner (kein Aufruf von node/python -> schnell).
autoload -Uz add-zsh-hook
zmodload zsh/datetime
_angelos_preexec() { _angelos_t0=$EPOCHSECONDS }
_angelos_precmd() {
  vcs_info
  local c='' d='' e
  [[ -n $VIRTUAL_ENV ]] && c+=" ${AI[python]} ${${VIRTUAL_ENV:t}//\%/%%}"
  [[ -z $VIRTUAL_ENV && ( -f pyproject.toml || -f requirements.txt || -f setup.py ) ]] && c+=" ${AI[python]}"
  [[ -f package.json ]]    && c+=" ${AI[node]}"
  [[ -f Cargo.toml ]]      && c+=" ${AI[rust]}"
  [[ -f go.mod ]]          && c+=" ${AI[go]}"
  [[ -f pom.xml || -f build.gradle || -f build.gradle.kts ]] && c+=" ${AI[java]}"
  [[ -f Gemfile ]]         && c+=" ${AI[ruby]}"
  [[ -f composer.json ]]   && c+=" ${AI[php]}"
  [[ -f CMakeLists.txt ]]  && c+=" ${AI[cpp]}"
  [[ -f Makefile ]]        && c+=" ${AI[make]}"
  [[ -f Dockerfile || -f compose.yaml || -f compose.yml || -f docker-compose.yml || -f docker-compose.yaml ]] && c+=" ${AI[docker]}"
  [[ -f flake.nix || -f shell.nix ]] && c+=" ${AI[nix]}"
  if [[ -n $c ]]; then ANGELOS_CTX=" %F{250}│${c}%f"; else ANGELOS_CTX=''; fi
  ANGELOS_DUR=''
  if [[ -n $_angelos_t0 ]]; then
    e=$(( EPOCHSECONDS - _angelos_t0 )); unset _angelos_t0
    if (( e >= 3 )); then
      if (( e >= 60 )); then d="$(( e / 60 ))m$(( e % 60 ))s"; else d="${e}s"; fi
      ANGELOS_DUR=" %F{250}${AI[clock]} ${d}%f"
    fi
  fi
}
add-zsh-hook preexec _angelos_preexec
add-zsh-hook precmd  _angelos_precmd

# ── Prompt ──────────────────────────────────────────────────
#  ┌ <distro> user@host [ssh] [root]  <ordner> ~/pfad  <branch> main │ <python> <node> <docker> …  <uhr> 3s
#  └ ❯            (bei Fehler: weißer Block mit Icon + Exit-Code)
PROMPT='%F{250}┌%f ${_angelos_head}%B%F{255}%n%b%F{250}@%F{253}%m%f${_angelos_ssh}%(!. %F{255}${AI[root]}%f.)  %F{255}${AI[folder]} %~%f${vcs_info_msg_0_}${ANGELOS_CTX}${ANGELOS_DUR}%(1j. %F{250}${AI[jobs]} %j%f.)
%F{250}└%f %(?.%F{255}❯%f.%K{255}%F{16} ${AI[err]} %? %k%f %F{255}❯%f) '
RPROMPT='%F{248}${AI[clock]} %*%f'

# ── Completion ──────────────────────────────────────────────
autoload -Uz compinit && compinit -d "${XDG_CACHE_HOME:-$HOME/.cache}/zcompdump"
zstyle ':completion:*' menu select
zstyle ':completion:*' matcher-list 'm:{a-z}={A-Z}'
zstyle ':completion:*:descriptions' format '%F{250}── %d ──%f'
zstyle ':completion:*:warnings' format '%F{250}── keine Treffer ──%f'

# ── Dateifarben (ls, eza, Completion) in Graustufen ─────────
export LS_COLORS='rs=0:no=38;5;252:fi=38;5;252:di=1;38;5;255:ln=4;38;5;254:mh=38;5;252:pi=38;5;248:so=38;5;248:do=38;5;248:bd=38;5;248:cd=38;5;248:or=9;38;5;246:mi=9;38;5;246:su=1;7;38;5;255:sg=1;7;38;5;255:ca=38;5;252:tw=1;38;5;255:ow=1;38;5;255:st=1;38;5;255:ex=1;38;5;255:*.tar=38;5;249:*.gz=38;5;249:*.zip=38;5;249:*.xz=38;5;249:*.zst=38;5;249:*.png=38;5;250:*.jpg=38;5;250:*.jpeg=38;5;250:*.svg=38;5;250:*.mp4=38;5;250:*.md=38;5;254:*.txt=38;5;252'
zstyle ':completion:*' list-colors "${(s.:.)LS_COLORS}"
export EZA_COLORS='uu=38;5;255:gu=38;5;255:un=38;5;250:gn=38;5;250:da=38;5;249:sn=38;5;252:sb=38;5;250:ur=38;5;252:uw=38;5;255:ux=38;5;255:ue=38;5;255:gr=38;5;252:gw=38;5;255:gx=38;5;255:tr=38;5;252:tw=38;5;255:tx=38;5;255'
# grep / less / man ebenfalls ohne Farbe
export GREP_COLORS='mt=1;38;5;255:fn=38;5;250:ln=38;5;248:se=38;5;246'
export LESS_TERMCAP_md=$'\e[1;38;5;255m' LESS_TERMCAP_us=$'\e[4;38;5;250m' LESS_TERMCAP_ue=$'\e[0m' LESS_TERMCAP_me=$'\e[0m'

# ── Aliase ──────────────────────────────────────────────────
if (( $+commands[eza] )); then
  _angelos_ez='--icons=never'; [[ $ANGELOS_ICONS == 1 ]] && _angelos_ez='--icons=always'
  alias ls="eza --group-directories-first $_angelos_ez"
  alias ll="eza -lah --group-directories-first $_angelos_ez"
  alias tree="eza --tree $_angelos_ez"
else
  alias ls='ls --color=auto --group-directories-first'
  alias ll='ls -lah'
fi
alias grep='grep --color=auto'
alias ..='cd ..'
alias ...='cd ../..'
alias ff='fastfetch'
alias top='btop'
alias icons='bash ~/.config/angelos/test-icons.sh'

# ── Plugins (falls installiert) ─────────────────────────────
for p in /usr/share/zsh/plugins/zsh-autosuggestions \
         /usr/share/zsh-autosuggestions \
         ${HOMEBREW_PREFIX:-/opt/homebrew}/share/zsh-autosuggestions; do
  [[ -r $p/zsh-autosuggestions.zsh ]] && { source $p/zsh-autosuggestions.zsh; break; }
done
ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE='fg=246'

for p in /usr/share/zsh/plugins/zsh-syntax-highlighting \
         /usr/share/zsh-syntax-highlighting \
         ${HOMEBREW_PREFIX:-/opt/homebrew}/share/zsh-syntax-highlighting; do
  [[ -r $p/zsh-syntax-highlighting.zsh ]] && { source $p/zsh-syntax-highlighting.zsh; break; }
done
if (( ${+ZSH_HIGHLIGHT_STYLES} )); then
  ZSH_HIGHLIGHT_STYLES[default]='fg=252'
  ZSH_HIGHLIGHT_STYLES[command]='fg=255,bold'
  ZSH_HIGHLIGHT_STYLES[builtin]='fg=255,bold'
  ZSH_HIGHLIGHT_STYLES[alias]='fg=255,bold'
  ZSH_HIGHLIGHT_STYLES[function]='fg=255,bold'
  ZSH_HIGHLIGHT_STYLES[precommand]='fg=255,underline'
  ZSH_HIGHLIGHT_STYLES[unknown-token]='fg=16,bg=255'
  ZSH_HIGHLIGHT_STYLES[path]='fg=254,underline'
  ZSH_HIGHLIGHT_STYLES[single-quoted-argument]='fg=250'
  ZSH_HIGHLIGHT_STYLES[double-quoted-argument]='fg=250'
  ZSH_HIGHLIGHT_STYLES[comment]='fg=246'
  ZSH_HIGHLIGHT_STYLES[globbing]='fg=254'
  ZSH_HIGHLIGHT_STYLES[commandseparator]='fg=248'
  ZSH_HIGHLIGHT_STYLES[redirection]='fg=248'
  ZSH_HIGHLIGHT_STYLES[arg0]='fg=255,bold'
fi

# ── fastfetch beim Start (nur oberste interaktive Shell) ────
if [[ -o interactive && $SHLVL -le 1 && -z $ANGELOS_NO_FETCH ]] && (( $+commands[fastfetch] )); then
  fastfetch
fi
