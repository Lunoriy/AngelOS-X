# AngelShell – Shell-Profile

typeset -ga ANGEL_PROFILES
ANGEL_PROFILES=(development admin monitoring recovery)

_angel_profile_apply() {
  local profile=${ANGEL_CFG[SHELL_PROFILE]:-development}
  ANGEL_PROFILE_TAG=""

  case $profile in
    development)
      alias gs='git status -sb'
      alias gd='git diff'
      alias gl='git log --oneline --graph --decorate -20'
      ;;
    admin)
      alias sys='systemctl'
      alias syu='sudo pacman -Syu'
      alias units='systemctl list-units --type=service --state=running'
      alias ports='ss -tulpn'
      ANGEL_PROFILE_TAG="admin"
      ;;
    monitoring)
      alias logs='angellog -f'
      alias errors='angellog -p err -b'
      alias top='btop'
      alias temp='sensors'
      ANGEL_PROFILE_TAG="monitor"
      ;;
    recovery)
      ANGEL_PROFILE_TAG="recovery"
      ANGEL_CFG[GUARD]=strict
      alias mnt='sudo mount'
      alias fsckroot='sudo fsck -f /dev/'
      ;;
    *)
      print -r -- "Unbekanntes Profil: $profile" >&2
      ;;
  esac
}

_angel_profile_apply

angel_profiles() {
  local profile
  print -r -- "AngelShell-Profile:"
  for profile in "${ANGEL_PROFILES[@]}"; do
    if [[ $profile == ${ANGEL_CFG[SHELL_PROFILE]:-development} ]]; then
      print -r -- "  * $profile"
    else
      print -r -- "    $profile"
    fi
  done
  print -r -- ""
  print -r -- "Wechseln mit: angel profile <name>  (danach `exec zsh`)"
}
