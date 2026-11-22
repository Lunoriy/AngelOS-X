# AngelShell – Preset-Prompt (schwarz/weiß, transparent)
# Übernommen aus dem mitgelieferten AngelOS-Preset.
# Zwei Zeilen: Kontext oben, Eingabe unten; Fehler als weißer Block.

autoload -Uz add-zsh-hook vcs_info
zmodload zsh/datetime

zstyle ':vcs_info:git:*' formats       " %F{250}${AI[branch]} %b%f"
zstyle ':vcs_info:git:*' actionformats " %F{250}${AI[branch]} %b|%a%f"

_angelos_head=''
[[ -n $ANGELOS_DISTRO_ICON ]] && _angelos_head="%F{255}${ANGELOS_DISTRO_ICON}%f "
_angelos_ssh=''
[[ -n $SSH_CONNECTION ]] && _angelos_ssh=" %F{250}${AI[ssh]}%f"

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

#  ┌ <distro> user@host [ssh] [root]  <ordner> ~/pfad  <branch> main │ <python> <node> …  <uhr> 3s
#  └ ❯            (bei Fehler: weißer Block mit Icon + Exit-Code)
PROMPT='%F{250}┌%f ${_angelos_head}%B%F{255}%n%b%F{250}@%F{253}%m%f${_angelos_ssh}%(!. %F{255}${AI[root]}%f.)  %F{255}${AI[folder]} %~%f${vcs_info_msg_0_}${ANGELOS_CTX}${ANGELOS_DUR}%(1j. %F{250}${AI[jobs]} %j%f.)
%F{250}└%f %(?.%F{255}❯%f.%K{255}%F{16} ${AI[err]} %? %k%f %F{255}❯%f) '
PROMPT2='%F{250}  ❯%f '
RPROMPT='%F{248}${AI[clock]} %*%f'

# Fenstertitel: Benutzer@Host: Pfad
_angelos_title() { print -Pn "\e]2;%n@%m: %~\a" }
add-zsh-hook precmd _angelos_title
