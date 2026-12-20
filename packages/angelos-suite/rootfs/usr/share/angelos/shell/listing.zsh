# AngelShell - file listings (ls, tree) through the AngelOS terminal suite.
# The logic lives in angel-ls / angel-tree (Python, same permission check as
# the session). Only the shell binding is here so ls/tree work everywhere.

if (( $+commands[angel-ls] )); then
  ls() { command angel-ls "$@" }
fi
if (( $+commands[angel-tree] )); then
  tree() { command angel-tree "$@" }
fi
alias ll='ls -l'
alias la='ls -la'
alias l='ls'
