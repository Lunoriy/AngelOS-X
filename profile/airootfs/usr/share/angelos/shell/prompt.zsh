# AngelShell – Prompt (Wingline-Look)
#   ╭─ <machine>@<user> in <folder-icon> <cwd> [status]
#   ╰─❯ <command>
# Status: roter Lock, wenn das Arbeitsverzeichnis nicht beschreibbar ist;
# sonst "via <tool-icon> <tool> <version>" für das erkannte Projekt/Werkzeug.
# Ohne Nerd Font (ANGELOS_ICONS=0 / ASCII): Klartext-Toolname und [no write].

autoload -Uz add-zsh-hook

_ANGELOS_TOOL_VER=()
_ANGELOS_LOCK_ICON=$'\uf023'
_ANGELOS_FOLDER_ICON=$'\U000F04CB'
_ANGELOS_PY_ICON=$'\ue73c'

_angelos_icons_on() {
  [[ ${ANGELOS_ICONS:-1} == 1 && -z ${ANGELOS_ASCII:-} && ${TERM:-} != linux && ${TERM:-} != dumb ]]
}

# Verzeichnis-Schreibprüfung mit den Regeln des Anlegens (w+x auf dem Ordner),
# nicht die Datei-Hilfe writable_as. Modus-String bleibt separat.
_angelos_dir_writable() {
  local dir=${1:-$PWD}
  [[ -d $dir && -w $dir && -x $dir ]]
}

_angelos_tool_version() {
  local tool=$1 out
  if [[ -n ${_ANGELOS_TOOL_VER[$tool]:-} ]]; then
    print -r -- "${_ANGELOS_TOOL_VER[$tool]}"
    return 0
  fi
  case $tool in
    Python)
      if [[ -n ${VIRTUAL_ENV:-} && -r $VIRTUAL_ENV/pyvenv.cfg ]]; then
        out=$(sed -n 's/^version[[:space:]]*=[[:space:]]*//p' "$VIRTUAL_ENV/pyvenv.cfg" 2>/dev/null | head -n 1)
      fi
      [[ -z $out ]] && out=$(python3 --version 2>/dev/null || python --version 2>/dev/null)
      out=${out#Python }
      ;;
    Node)   out=$(node --version 2>/dev/null); out=${out#v} ;;
    Rust)   out=$(rustc --version 2>/dev/null); out=${out#rustc }; out=${out%% *} ;;
    Go)     out=$(go version 2>/dev/null); out=${out#go version }; out=${out%% *} ;;
    Java)   out=$(java -version 2>&1 | head -n 1); out=${out#*\"}; out=${out%%\"*} ;;
    Ruby)   out=$(ruby --version 2>/dev/null); out=${out#ruby }; out=${out%% *} ;;
    PHP)    out=$(php --version 2>/dev/null | head -n 1); out=${out#PHP }; out=${out%% *} ;;
    C++)    out=$(c++ --version 2>/dev/null | head -n 1 | sed -n 's/.*[^0-9.]\([0-9][0-9.]*\).*/\1/p') ;;
    make)   out=$(make --version 2>/dev/null | head -n 1 | sed -n 's/.*[^0-9.]\([0-9][0-9.]*\).*/\1/p') ;;
    Docker) out=$(docker --version 2>/dev/null | sed -n 's/.*version[[:space:]]*\([0-9][0-9.]*\).*/\1/p') ;;
    Nix)    out=$(nix --version 2>/dev/null | sed -n 's/.*[^0-9.]\([0-9][0-9.]*\).*/\1/p') ;;
    *)      out="" ;;
  esac
  [[ -n $out ]] && _ANGELOS_TOOL_VER[$tool]=$out
  print -r -- "$out"
}

# Liefert "<tool>\t<icon-name>" für das erste passende Projekt/Werkzeug.
_angelos_detect_tool() {
  local tool="" icon=""
  if [[ -n ${VIRTUAL_ENV:-} || -f pyproject.toml || -f requirements.txt || -f setup.py ]]; then
    tool=Python icon=python
  elif [[ -f package.json ]]; then
    tool=Node icon=node
  elif [[ -f Cargo.toml ]]; then
    tool=Rust icon=rust
  elif [[ -f go.mod ]]; then
    tool=Go icon=go
  elif [[ -f pom.xml || -f build.gradle || -f build.gradle.kts ]]; then
    tool=Java icon=java
  elif [[ -f Gemfile ]]; then
    tool=Ruby icon=ruby
  elif [[ -f composer.json ]]; then
    tool=PHP icon=php
  elif [[ -f CMakeLists.txt ]]; then
    tool="C++" icon=cpp
  elif [[ -f Makefile ]]; then
    tool=make icon=make
  elif [[ -f Dockerfile || -f compose.yaml || -f compose.yml || -f docker-compose.yml || -f docker-compose.yaml ]]; then
    tool=Docker icon=docker
  elif [[ -f flake.nix || -f shell.nix ]]; then
    tool=Nix icon=nix
  fi
  [[ -n $tool ]] && print -rn -- "${tool}"$'\t'"${icon}"
}

_angelos_prompt_status() {
  local mode=${ANGEL_C[mode]:-color} st='' tool icon ver
  local c_err=${ANGEL_C[err]} c_ok=${ANGEL_C[ok]} c_dim=${ANGEL_C[dim]}
  local c_fg=${ANGEL_C[fg]} c_bold=${ANGEL_C[bold]} c_reset=${ANGEL_C[reset]}

  if ! _angelos_dir_writable "$PWD"; then
    if _angelos_icons_on; then
      # Dawn: roter Lock. Mono: helle/bold Glyphe, damit der Lock sichtbar bleibt.
      if [[ $mode == mono ]]; then
        st=" ${c_bold}${c_err}${_ANGELOS_LOCK_ICON}${c_reset}"
      else
        st=" ${c_err}${_ANGELOS_LOCK_ICON}${c_reset}"
      fi
    else
      st=" ${c_err}${c_bold}[no write]${c_reset}"
    fi
    print -rn -- "$st"
    return 0
  fi

  local detected=$(_angelos_detect_tool)
  if [[ -n $detected ]]; then
    tool=${detected%%$'\t'*}
    icon=${detected##*$'\t'}
    ver=$(_angelos_tool_version "$tool")
    local label=$tool
    [[ -n $ver ]] && label="$tool $ver"
    if _angelos_icons_on; then
      local glyph=${AI[$icon]:-$icon}
      st=" ${c_dim}via${c_reset} ${c_ok}${glyph} ${label}${c_reset}"
    else
      st=" ${c_dim}via${c_reset} ${c_ok}${label}${c_reset}"
    fi
  fi
  print -rn -- "$st"
}

_angelos_build_prompt() {
  local c_track=${ANGEL_C[track]} c_fg=${ANGEL_C[fg]} c_dim=${ANGEL_C[dim]}
  local c_reset=${ANGEL_C[reset]} st folder host='%m' user='%n' path='%~'
  local icons_on=0
  _angelos_icons_on && icons_on=1
  if (( icons_on )); then
    folder="${ANGEL_C[sky]}${_ANGELOS_FOLDER_ICON}${c_reset} "
  else
    folder=""
  fi
  st=$(_angelos_prompt_status)
  PROMPT="${c_track}╭─${c_reset} ${c_fg}${host}@${user}${c_reset} ${c_dim}in${c_reset} ${folder}${c_fg}${path}${c_reset}${st}
${c_track}╰─❯${c_reset} "
  PROMPT2=''
  RPROMPT=''
  # Kein Prompt-Präfix vor der Ausgabe; Zeilen beginnen linksbündig.
  PROMPT_EOL_MARK=''
}

_angelos_prompt_precmd() {
  _angelos_build_prompt
}

_angelos_prompt_title() {
  print -Pn "\e]2;%n@%M: %~\a"
}

add-zsh-hook precmd _angelos_prompt_precmd
add-zsh-hook preexec _angelos_prompt_title
_angelos_build_prompt
