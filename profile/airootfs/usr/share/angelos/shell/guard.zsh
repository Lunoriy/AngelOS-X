# AngelShell – Befehlsschutz
# Prüft jede eingegebene Zeile vor dem Absenden. Der Schutz sitzt im
# accept-line-Widget: zsh ignoriert den Rückgabewert von preexec-Hooks,
# deshalb würde ein preexec-Hook abgelehnte Befehle trotzdem ausführen.

typeset -ga _ANGEL_GUARD_PATTERNS
_ANGEL_GUARD_PATTERNS=(
  'rm[[:space:]]+(-[^[:space:]]*[rR][^[:space:]]*[[:space:]]+)+/([[:space:]]|$)'
  'rm[[:space:]]+(-[^[:space:]]*[rR][^[:space:]]*[[:space:]]+)+(~|\$HOME)(/|[[:space:]]|$)'
  'rm[[:space:]]+(-[^[:space:]]*[rR][^[:space:]]*[[:space:]]+)+(\*|[[:space:]]+-[[:space:]]*\*)'
  'mkfs(\.[[:alnum:]]+)?[[:space:]]'
  'dd[[:space:]].*of=/dev/(sd|nvme|vd|hd|mmcblk)'
  '(>|of=)[[:space:]]*/dev/(sd|nvme|vd|hd|mmcblk)'
  'wipefs([[:space:]]|$)'
  'shred([[:space:]]|$)'
  'chmod[[:space:]]+-R[[:space:]]+777[[:space:]]+/'
  'chown[[:space:]]+-R[[:space:]]+[^[:space:]]+[[:space:]]+/'
  ':\(\)[[:space:]]*\{[^}]*:\|:'
)

typeset -ga _ANGEL_GUARD_STRICT
_ANGEL_GUARD_STRICT=(
  'systemctl[[:space:]]+(stop|disable|mask)[[:space:]]+systemd'
  'pacman[[:space:]]+-Rdd'
  'poweroff|reboot|shutdown|halt'
)

_angel_guard_prompt() {
  local command=$1
  local answer=""
  {
    print -r -- ""
    print -r -- $'\e[1;33m  ⚠  AngelShell-Schutz\e[0m'
    print -r -- "     Der Befehl kann Daten oder das System beschädigen:"
    print -r -- $'\e[38;2;255;107;129m'"     ${command}"$'\e[0m'
    print -rn -- "     Wirklich ausführen? [j/N] "
  } > /dev/tty
  read -r answer < /dev/tty || return 1
  [[ $answer == (j|J|ja|Ja|y|Y|yes) ]]
}

_angel_guard_check() {
  local command=$1 pattern
  [[ ${ANGEL_CFG[GUARD]:-on} == off ]] && return 0

  for pattern in "${_ANGEL_GUARD_PATTERNS[@]}"; do
    if [[ $command =~ $pattern ]]; then
      if _angel_guard_prompt "$command"; then
        return 0
      fi
      print -r -- $'\e[38;2;107;107;133m     Abgebrochen.\e[0m' > /dev/tty
      return 1
    fi
  done

  if [[ ${ANGEL_CFG[SHELL_PROFILE]:-} == recovery || ${ANGEL_CFG[GUARD]:-on} == strict ]]; then
    for pattern in "${_ANGEL_GUARD_STRICT[@]}"; do
      if [[ $command =~ $pattern ]]; then
        _angel_guard_prompt "$command" || return 1
        return 0
      fi
    done
  fi

  return 0
}

_angel_guard_accept_line() {
  if [[ -n $BUFFER ]] && ! _angel_guard_check "$BUFFER"; then
    BUFFER=""
    zle .reset-prompt
    return 0
  fi
  zle .accept-line
}

zle -N accept-line _angel_guard_accept_line
