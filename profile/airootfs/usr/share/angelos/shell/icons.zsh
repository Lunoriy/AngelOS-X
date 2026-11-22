# ─────────────────────────────────────────────────────────────
#  AngelShell · Icons (Nerd Font)   – Preset-Design
#  ANGELOS_ICONS=1: Nerd-Font-Icons · =0: Text-Kürzel
#  Dauerhaft umschalten: angel config set PRESET_ICONS 0
#  Übersicht: /usr/share/angelos/preset/ICONS.md
#  Test:      icons
# ─────────────────────────────────────────────────────────────
: ${ANGELOS_ICONS:=${ANGEL_CFG[PRESET_ICONS]:-1}}

typeset -gA AI
if [[ ${ANGELOS_ICONS:-1} == 1 ]]; then
  AI=(
    folder    $'\uf07b'
    home      $'\uf015'
    clock     $'\uf017'
    user      $'\uf007'
    root      $'\uf0e7'
    ssh       $'\uf233'
    jobs      $'\uf013'
    err       $'\uf00d'
    ok        $'\uf00c'
    warn      $'\uf071'
    lock      $'\uf023'
    key       $'\uf084'
    download  $'\uf019'
    upload    $'\uf093'
    terminal  $'\uf120'
    desktop   $'\uf108'
    de        $'\uf009'
    wm        $'\uf2d0'
    term      $'\ue795'
    font      $'\uf031'
    cpu       $'\uf2db'
    gpu       $'\uf0e4'
    ram       $'\uf1c0'
    swap      $'\uf0ec'
    disk      $'\uf0a0'
    display   $'\uf26c'
    globe     $'\uf0ac'
    wifi      $'\uf1eb'
    lan       $'\uf0e8'
    bt        $'\uf293'
    battery   $'\uf240'
    picture   $'\uf03e'
    cogs      $'\uf085'
    pkg       $'\uf1b2'
    music     $'\uf001'
    play      $'\uf04b'
    pause     $'\uf04c'
    volume    $'\uf028'
    power     $'\uf011'
    search    $'\uf002'
    refresh   $'\uf021'
    trash     $'\uf1f8'
    file      $'\uf15b'
    python    $'\ue73c'
    node      $'\ue718'
    js        $'\ue74e'
    ts        $'\ue628'
    rust      $'\ue7a8'
    go        $'\ue724'
    java      $'\ue738'
    ruby      $'\ue739'
    php       $'\ue73d'
    c         $'\ue61e'
    cpp       $'\ue61d'
    lua       $'\ue620'
    haskell   $'\ue777'
    swift     $'\ue755'
    scala     $'\ue737'
    perl      $'\ue769'
    html      $'\ue736'
    css       $'\ue749'
    sass      $'\ue74b'
    react     $'\ue7ba'
    markdown  $'\ue73e'
    json      $'\ue60b'
    vim       $'\ue7c5'
    git       $'\ue702'
    branch    $'\ue725'
    github    $'\uf09b'
    gitlab    $'\uf296'
    docker    $'\ue7b0'
    npm       $'\ue71e'
    make      $'\uf085'
    nix       $'\uf313'
    cloud     $'\uf0c2'
    aws       $'\ue7ad'
    db        $'\uf1c0'
    postgres  $'\ue76e'
    mysql     $'\ue704'
    mongodb   $'\ue7a4'
    redis     $'\ue76d'
    code      $'\uf121'
    bug       $'\uf188'
  )
else
  AI=(
    folder    'dir'
    home      '~'
    clock     't'
    user      'u'
    root      'root'
    ssh       'ssh'
    jobs      'jobs'
    err       'x'
    ok        'ok'
    warn      '!'
    lock      'lock'
    key       'key'
    download  'down'
    upload    'up'
    terminal  'sh'
    desktop   'pc'
    de        'de'
    wm        'wm'
    term      'term'
    font      'font'
    cpu       'cpu'
    gpu       'gpu'
    ram       'ram'
    swap      'swap'
    disk      'disk'
    display   'disp'
    globe     'ip'
    wifi      'wifi'
    lan       'lan'
    bt        'bt'
    battery   'bat'
    picture   'img'
    cogs      'cfg'
    pkg       'pkg'
    music     'mus'
    play      '>'
    pause     '||'
    volume    'vol'
    power     'on'
    search    '?'
    refresh   'r'
    trash     'x'
    file      'file'
    python    'py'
    node      'node'
    js        'js'
    ts        'ts'
    rust      'rs'
    go        'go'
    java      'java'
    ruby      'rb'
    php       'php'
    c         'c'
    cpp       'c++'
    lua       'lua'
    haskell   'hs'
    swift     'swift'
    scala     'scala'
    perl      'perl'
    html      'html'
    css       'css'
    sass      'sass'
    react     'react'
    markdown  'md'
    json      'json'
    vim       'vim'
    git       'git'
    branch    'git:'
    github    'gh'
    gitlab    'gl'
    docker    'docker'
    npm       'npm'
    make      'make'
    nix       'nix'
    cloud     'cloud'
    aws       'aws'
    db        'db'
    postgres  'pg'
    mysql     'mysql'
    mongodb   'mongo'
    redis     'redis'
    code      'code'
    bug       'bug'
  )
fi

# Distro-Icon aus /etc/os-release (ID und ID_LIKE); AngelOS & Unbekanntes -> Tux.
# Überschreiben: export ANGELOS_DISTRO_ICON=$'\uf31a'  (leer = kein Icon)
_angelos_distro() {
  [[ ${ANGELOS_ICONS:-1} == 1 ]] || return 0
  local icon=$'\uf31a' ids w
  if [[ $OSTYPE == darwin* ]]; then print -rn -- $'\uf302'; return 0; fi
  ids=$(. /etc/os-release 2>/dev/null; print -r -- "${ID:-} ${ID_LIKE:-}")
  for w in ${=ids}; do
    case $w in
      arch) icon=$'\uf303'; break ;;
      endeavouros) icon=$'\uf322'; break ;;
      manjaro) icon=$'\uf312'; break ;;
      debian) icon=$'\uf306'; break ;;
      ubuntu) icon=$'\uf31b'; break ;;
      linuxmint|mint) icon=$'\uf30e'; break ;;
      pop|pop_os) icon=$'\uf32a'; break ;;
      elementary) icon=$'\uf309'; break ;;
      kali) icon=$'\uf327'; break ;;
      raspbian|raspberrypi) icon=$'\uf315'; break ;;
      fedora) icon=$'\uf30a'; break ;;
      rhel) icon=$'\uf316'; break ;;
      centos) icon=$'\uf304'; break ;;
      opensuse*|suse) icon=$'\uf314'; break ;;
      nixos) icon=$'\uf313'; break ;;
      alpine) icon=$'\uf300'; break ;;
      gentoo) icon=$'\uf30d'; break ;;
      void) icon=$'\uf32e'; break ;;
    esac
  done
  print -rn -- $icon
}

ANGELOS_DISTRO_ICON=${ANGELOS_DISTRO_ICON-$(_angelos_distro)}
