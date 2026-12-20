#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
: "${REGISTRY:?Set REGISTRY to a registry and namespace}"
engine=${CONTAINER_ENGINE:-podman}
for image in omega-stack-postgres:17 omega-stack-opensharing:0.1.1 omega-stack-kafka:4.4.0 omega-tools:local \
    omega-stack-spark:4.2.0 omega-stack-airflow:local omega-stack-pipeline:local omega-stack-web:local; do
    target=${REGISTRY%/}/$image
    case ${1:-} in
      tag) "$engine" tag "$image" "$target" ;;
      push) "$engine" push "$target" ;;
      *) echo 'Expected tag or push' >&2; exit 2 ;;
    esac
done
