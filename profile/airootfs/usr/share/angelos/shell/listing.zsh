# AngelShell – Dateilisten (ls, tree) über die AngelOS-Terminal-Suite.
# Die Logik liegt in angel-ls / angel-tree (Python, gleiche Rechteprüfung wie
# die Sitzung). Hier nur die Shell-Anbindung, damit ls/tree überall greifen.

if (( $+commands[angel-ls] )); then
  ls() { command angel-ls "$@" }
fi
if (( $+commands[angel-tree] )); then
  tree() { command angel-tree "$@" }
fi
alias ll='ls -l'
alias la='ls -la'
alias l='ls'
