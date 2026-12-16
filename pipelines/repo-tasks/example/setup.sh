#!/usr/bin/env bash
# Makes the example's throwaway repository in .work/repo from project/. To start over, delete .work yourself first.
#   --bases   also tag the commit each task starts from (base-01, base-02, ...), for measuring with --eval
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if [ -e .work ]; then echo "$PWD/.work already exists: delete it to start over."; exit 1; fi
mkdir -p .work
cp -R project .work/repo
git_() { git -C .work/repo -c user.name=example -c user.email=example@localhost -c commit.gpgsign=false "$@"; }
git_ init -q -b main
git_ config user.name example
git_ config user.email example@localhost
git_ add -A
git_ commit -q -m "Start of the example project"
if [ "${1:-}" = "--bases" ]; then
  git_ checkout -q -b reference
  for solution in solutions/*/; do
    id="$(basename "$solution")"
    git_ tag "base-$id"
    cp -R "$solution". .work/repo/
    git_ add -A
    git_ commit -q -m "Reference solution of task $id"
  done
  git_ checkout -q main
fi
echo "Ready: $PWD/.work/repo"
