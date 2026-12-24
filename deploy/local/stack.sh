#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
engine=${CONTAINER_ENGINE:-podman}
compose() { "$engine" compose "$@"; }
case ${1:-help} in
  init) ./scripts/config-manager init ;;
  up) ./scripts/config-manager status && python3 deploy/local/build.py && compose up -d --no-build ;;
  down) compose down ;;
  ps) compose ps ;;
  checkpoint|fork|info)
    action=$1
    shift
    ref=${1:-$(git symbolic-ref --short HEAD)}
    if [ "$#" -gt 0 ]; then shift; fi
    if [ "$action" = checkpoint ]; then
        revision=$(git rev-parse --verify --end-of-options "refs/heads/$ref^{commit}") || exit 1
        set -- "$@" --revision "$revision"
    fi
    compose run --rm --no-deps -T branch-init "$action" "$ref" "$@" ;;
  *) echo 'Usage: stack.sh init|up|down|ps|checkpoint [ref]|fork [ref] [--from source]|info [ref]' >&2; exit 2 ;;
esac
