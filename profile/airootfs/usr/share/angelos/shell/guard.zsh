# AngelShell – command guard
# Checks every entered line before submission. The guard sits in the
# accept-line widget: zsh ignores the return status of preexec hooks, so a
# preexec hook would still run rejected commands.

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
  local warn=${ANGEL_C[warn]:-#FFD28A}
  local err=${ANGEL_C[err]:-#FF8FA3}
  local dim=${ANGEL_C[dim]:-#8A93A8}
  {
    print -r -- ""
    print -P -- "  %F{$warn}⚠  AngelShell guard%f"
    print -r -- "     This command can damage data or the system:"
    print -P -- "     %F{$err}${command}%f"
    print -rn -- "     Run it anyway? [y/N] "
  } > /dev/tty
  read -r answer < /dev/tty || return 1
  [[ $answer == (y|Y|yes|Yes|YES) ]]
}

_angel_guard_check() {
  local command=$1 pattern
  local dim=${ANGEL_C[dim]:-#8A93A8}
  [[ ${ANGEL_CFG[GUARD]:-on} == off ]] && return 0

  for pattern in "${_ANGEL_GUARD_PATTERNS[@]}"; do
    if [[ $command =~ $pattern ]]; then
      if _angel_guard_prompt "$command"; then
        return 0
      fi
      print -P -- "     %F{$dim}Cancelled.%f" > /dev/tty
      return 1
    fi
  done

  if [[ ${SHELL_PROFILE:-} == recovery || ${ANGEL_CFG[SHELL_PROFILE]:-} == recovery || ${ANGEL_CFG[GUARD]:-on} == strict ]]; then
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
