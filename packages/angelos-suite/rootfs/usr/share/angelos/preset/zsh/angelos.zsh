# ─────────────────────────────────────────────────────────────
#  AngelOS · zsh preset · Color (Dawn) and Mono
#  Enable:  echo 'source ~/.config/angelos/angelos.zsh' >> ~/.zshrc
#  Color mode comes from ANGELOS_COLOR_MODE, then COLOR_MODE in
#  ~/.config/angelos/settings.conf, then /etc/angelos/terminal.conf.
#  Unknown values fall back to Mono; missing files default to Color (Dawn).
#  Icons need a Nerd Font (ICONS.md). Without: export ANGELOS_ICONS=0 before sourcing.
# ─────────────────────────────────────────────────────────────

# ── Color mode ──────────────────────────────────────────────
typeset -gA ANGEL_C ANGEL_STYLE

_angelos_conf_value() {
  local file=$1 key=$2 line value
  [[ -r $file ]] || return 1
  while IFS= read -r line; do
    [[ $line == ${key}=* ]] || continue
    value=${line#*=}
    value=${value%$'\r'}
    value=${value#\"}
    value=${value%\"}
    print -r -- "$value"
    return 0
  done < "$file"
  return 1
}

_angelos_mode_parse() {
  local value=${(L)1}
  [[ -n $value ]] || return 1
  case $value in
    color | colour | dawn) print -r -- color ;;
    *) print -r -- mono ;;
  esac
}

_angelos_mode_resolve() {
  local user_conf=${ANGEL_THEME_USER_CONF:-${XDG_CONFIG_HOME:-$HOME/.config}/angelos/settings.conf}
  local system_conf=${ANGEL_THEME_SYSTEM_CONF:-/etc/angelos/terminal.conf}
  local value
  if [[ -n ${ANGELOS_COLOR_MODE:-} ]]; then
    _angelos_mode_parse "$ANGELOS_COLOR_MODE"
    return 0
  fi
  value=$(_angelos_conf_value "$user_conf" COLOR_MODE) || value=''
  if [[ -n $value ]]; then
    _angelos_mode_parse "$value"
    return 0
  fi
  value=$(_angelos_conf_value "$system_conf" COLOR_MODE) || value=''
  if [[ -n $value ]]; then
    _angelos_mode_parse "$value"
    return 0
  fi
  print -r -- color
}

ANGEL_COLOR_MODE=$(_angelos_mode_resolve)

_angelos_theme_fallback() {
  ANGEL_C=()
  ANGEL_STYLE=()
  if [[ $ANGEL_COLOR_MODE == mono ]]; then
    ANGEL_C=(halo '#FFFFFF' sky '#D8D8D8' track '#333333' fg '#F2F2F2' dim '#8C8C8C'
      ok '#FFFFFF' warn '#C4C4C4' err '#FFFFFF' bg '#000000' accent '#FFFFFF'
      accent2 '#D8D8D8' lock '#FFFFFF')
    ANGEL_STYLE=(prompt_line '#8C8C8C' prompt_text '#F2F2F2' prompt_host '#FFFFFF'
      prompt_user '#F2F2F2' prompt_dir '#F2F2F2' prompt_tool '#F2F2F2' lock '#FFFFFF'
      ls_dir '#F2F2F2' ls_exec '#F2F2F2' ls_link '#8C8C8C' ls_file '#F2F2F2'
      tree_dir '#F2F2F2' tree_file '#F2F2F2')
  else
    ANGEL_C=(halo '#FFF1CC' sky '#8EC5FF' track '#2A3040' fg '#E6EAF2' dim '#8A93A8'
      ok '#8FE3B0' warn '#FFD28A' err '#FF8FA3' bg '#10131A' accent '#8EC5FF'
      accent2 '#FFF1CC' lock '#FF8FA3')
    ANGEL_STYLE=(prompt_line '#8EC5FF' prompt_text '#E6EAF2' prompt_host '#8EC5FF'
      prompt_user '#E6EAF2' prompt_dir '#8EC5FF' prompt_tool '#FFF1CC' lock '#FF8FA3'
      ls_dir '#8EC5FF' ls_exec '#8FE3B0' ls_link '#FFD28A' ls_file '#E6EAF2'
      tree_dir '#8EC5FF' tree_file '#E6EAF2')
  fi
}

(( ${#ANGEL_C} )) || _angelos_theme_fallback
(( ${#ANGEL_STYLE} )) || _angelos_theme_fallback

_angelos_fg() {
  local h=${1#\#}
  printf '38;2;%d;%d;%d' "$((16#${h[1,2]}))" "$((16#${h[3,4]}))" "$((16#${h[5,6]}))"
}

# ── Options ─────────────────────────────────────────────────
setopt prompt_subst auto_cd interactive_comments
setopt hist_ignore_all_dups hist_ignore_space share_history inc_append_history
HISTFILE=${HISTFILE:-$HOME/.zsh_history}
HISTSIZE=50000
SAVEHIST=50000

# ── Icons (Nerd Font) ───────────────────────────────────────
#  ANGELOS_ICONS=0 (before sourcing in .zshrc) switches to text labels.
: ${ANGELOS_ICONS:=1}
source "${${(%):-%x}:A:h}/icons.zsh"
ANGELOS_DISTRO_ICON=${ANGELOS_DISTRO_ICON-$(_angelos_distro)}
_accent=${ANGEL_STYLE[prompt_host]:-#8EC5FF}
_line=${ANGEL_STYLE[prompt_line]:-#8EC5FF}
_user=${ANGEL_STYLE[prompt_user]:-#E6EAF2}
_dir=${ANGEL_STYLE[prompt_dir]:-#8EC5FF}
_tool=${ANGEL_STYLE[prompt_tool]:-#FFF1CC}
_dim=${ANGEL_C[dim]:-#8A93A8}
_lock=${ANGEL_STYLE[lock]:-#FF8FA3}
_err=${ANGEL_C[err]:-#FF8FA3}
_bg=${ANGEL_C[bg]:-#0B0E14}
_angelos_head=''
[[ -n $ANGELOS_DISTRO_ICON ]] && _angelos_head="%F{$_accent}${ANGELOS_DISTRO_ICON}%f "
_angelos_ssh=''
[[ -n $SSH_CONNECTION ]] && _angelos_ssh=" %F{$_dim}${AI[ssh]}%f"

# ── Git info in the prompt ──────────────────────────────────
autoload -Uz vcs_info
zstyle ':vcs_info:*' enable git
zstyle ':vcs_info:git:*' formats       " %F{$_dim}${AI[branch]} %b%f"
zstyle ':vcs_info:git:*' actionformats " %F{$_dim}${AI[branch]} %b|%a%f"

# ── Context icons: environment, project type, command duration ──
#  Detected only from files in the current directory (no node/python call -> fast).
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
  if [[ -n $c ]]; then ANGELOS_CTX=" %F{$_dim}│${c}%f"; else ANGELOS_CTX=''; fi
  ANGELOS_DUR=''
  if [[ -n $_angelos_t0 ]]; then
    e=$(( EPOCHSECONDS - _angelos_t0 )); unset _angelos_t0
    if (( e >= 3 )); then
      if (( e >= 60 )); then d="$(( e / 60 ))m$(( e % 60 ))s"; else d="${e}s"; fi
      ANGELOS_DUR=" %F{$_dim}${AI[clock]} ${d}%f"
    fi
  fi
}
add-zsh-hook preexec _angelos_preexec
add-zsh-hook precmd  _angelos_precmd

# ── Prompt ──────────────────────────────────────────────────
PROMPT='%F{$_line}┌%f ${_angelos_head}%B%F{$_user}%n%b%F{$_line}@%F{$_dir}%m%f${_angelos_ssh}%(!. %F{$_accent}${AI[root]}%f.)  %F{$_dir}${AI[folder]} %~%f${vcs_info_msg_0_}${ANGELOS_CTX}${ANGELOS_DUR}%(1j. %F{$_line}${AI[jobs]} %j%f.)
%F{$_line}└──%f %(?.%F{$_accent}❯%f.%K{$_err}%F{$_bg} ${AI[err]} %? %k%f %F{$_accent}❯%f) '
PROMPT2='%F{$_line}  ❯%f '
RPROMPT='%F{$_dim}${AI[clock]} %*%f'

# ── Completion ──────────────────────────────────────────────
autoload -Uz compinit && compinit -d "${XDG_CACHE_HOME:-$HOME/.cache}/zcompdump"
zstyle ':completion:*' menu select
zstyle ':completion:*' matcher-list 'm:{a-z}={A-Z}'
zstyle ':completion:*:descriptions' format "%F{$_dim}── %d ──%f"
zstyle ':completion:*:warnings' format "%F{$_dim}── no matches ──%f"

# ── File colors (ls, eza, completion) from the active palette ──
_c_fg=$(_angelos_fg "${ANGEL_C[fg]:-#E6EAF2}")
_c_dim=$(_angelos_fg "${ANGEL_C[dim]:-#8A93A8}")
_c_accent=$(_angelos_fg "${ANGEL_C[accent]:-#8EC5FF}")
_c_accent2=$(_angelos_fg "${ANGEL_C[accent2]:-#FFF1CC}")
_c_ok=$(_angelos_fg "${ANGEL_C[ok]:-#8FE3B0}")
_c_warn=$(_angelos_fg "${ANGEL_C[warn]:-#FFD28A}")
_c_err=$(_angelos_fg "${ANGEL_C[err]:-#FF8FA3}")
export LS_COLORS="rs=0:no=${_c_fg}:fi=${_c_fg}:di=1;${_c_accent}:ln=4;${_c_warn}:mh=${_c_fg}:pi=${_c_dim}:so=${_c_dim}:do=${_c_dim}:bd=${_c_dim}:cd=${_c_dim}:or=${_c_err}:mi=${_c_err}:su=1;7;${_c_accent}:sg=1;7;${_c_accent}:ca=${_c_accent2}:tw=1;${_c_accent}:ow=1;${_c_accent}:st=1;${_c_accent}:ex=1;${_c_ok}:*.tar=${_c_dim}:*.gz=${_c_dim}:*.zip=${_c_dim}:*.xz=${_c_dim}:*.zst=${_c_dim}:*.png=${_c_warn}:*.jpg=${_c_warn}:*.jpeg=${_c_warn}:*.svg=${_c_warn}:*.mp4=${_c_warn}:*.md=${_c_fg}:*.txt=${_c_fg}"
zstyle ':completion:*' list-colors "${(s.:.)LS_COLORS}"
export EZA_COLORS="uu=${_c_accent}:gu=${_c_accent}:un=${_c_warn}:gn=${_c_warn}:da=${_c_dim}:sn=${_c_fg}:sb=${_c_warn}:ur=${_c_fg}:uw=${_c_accent}:ux=${_c_accent}:ue=${_c_accent}:gr=${_c_fg}:gw=${_c_accent}:gx=${_c_accent}:tr=${_c_fg}:tw=${_c_accent}:tx=${_c_accent}"
export GREP_COLORS="mt=1;${_c_accent}:fn=${_c_warn}:ln=${_c_dim}:se=${_c_dim}"
export LESS_TERMCAP_md=$'\e[1m'"${_c_accent}m" LESS_TERMCAP_us=$'\e[4m'"${_c_warn}m" LESS_TERMCAP_ue=$'\e[0m' LESS_TERMCAP_me=$'\e[0m'

# ── Aliases ─────────────────────────────────────────────────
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

# ── Plugins (if installed) ──────────────────────────────────
for p in /usr/share/zsh/plugins/zsh-autosuggestions \
         /usr/share/zsh-autosuggestions \
         ${HOMEBREW_PREFIX:-/opt/homebrew}/share/zsh-autosuggestions; do
  [[ -r $p/zsh-autosuggestions.zsh ]] && { source $p/zsh-autosuggestions.zsh; break; }
done
ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE="fg=${ANGEL_C[dim]:-#8A93A8}"

for p in /usr/share/zsh/plugins/zsh-syntax-highlighting \
         /usr/share/zsh-syntax-highlighting \
         ${HOMEBREW_PREFIX:-/opt/homebrew}/share/zsh-syntax-highlighting; do
  [[ -r $p/zsh-syntax-highlighting.zsh ]] && { source $p/zsh-syntax-highlighting.zsh; break; }
done
if (( ${+ZSH_HIGHLIGHT_STYLES} )); then
  local _fg=${ANGEL_C[fg]:-#E6EAF2}
  local _hl=${ANGEL_C[accent]:-#8EC5FF}
  local _hl2=${ANGEL_C[accent2]:-#FFF1CC}
  local _hdir=${ANGEL_C[dim]:-#8A93A8}
  local _herr=${ANGEL_C[err]:-#FF8FA3}
  local _hbg=${ANGEL_C[bg]:-#0B0E14}
  ZSH_HIGHLIGHT_STYLES[default]="fg=$_fg"
  ZSH_HIGHLIGHT_STYLES[command]="fg=$_hl,bold"
  ZSH_HIGHLIGHT_STYLES[builtin]="fg=$_hl,bold"
  ZSH_HIGHLIGHT_STYLES[alias]="fg=$_hl,bold"
  ZSH_HIGHLIGHT_STYLES[function]="fg=$_hl,bold"
  ZSH_HIGHLIGHT_STYLES[precommand]="fg=$_fg,underline"
  ZSH_HIGHLIGHT_STYLES[unknown-token]="fg=$_hbg,bg=$_herr"
  ZSH_HIGHLIGHT_STYLES[path]="fg=$_hl2,underline"
  ZSH_HIGHLIGHT_STYLES[single-quoted-argument]="fg=$_hl2"
  ZSH_HIGHLIGHT_STYLES[double-quoted-argument]="fg=$_hl2"
  ZSH_HIGHLIGHT_STYLES[comment]="fg=$_hdir"
  ZSH_HIGHLIGHT_STYLES[globbing]="fg=$_hl2"
  ZSH_HIGHLIGHT_STYLES[commandseparator]="fg=$_hdir"
  ZSH_HIGHLIGHT_STYLES[redirection]="fg=$_hdir"
  ZSH_HIGHLIGHT_STYLES[arg0]="fg=$_hl,bold"
fi

# ── fastfetch at startup (only the top interactive shell) ────
if [[ -o interactive && $SHLVL -le 1 && -z $ANGELOS_NO_FETCH ]] && (( $+commands[fastfetch] )); then
  fastfetch
fi
