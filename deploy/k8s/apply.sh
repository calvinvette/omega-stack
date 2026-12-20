#!/usr/bin/env bash
# Deploy each dependency stage to an explicitly selected context and namespace.
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${KUBE_CONTEXT:?set KUBE_CONTEXT}" "${NAMESPACE:?set NAMESPACE}" "${REGISTRY:?set REGISTRY}"
k() { kubectl --context "$KUBE_CONTEXT" --namespace "$NAMESPACE" "$@"; }
./scripts/config-manager status
k get namespace "$NAMESPACE" >/dev/null
k create secret generic omega-env --from-env-file=.env --dry-run=client -o yaml | k apply --server-side -f -
for stage in 0 1 2 3 4 5; do
  render() { .venv/bin/python deploy/k8s/render.py --registry "$REGISTRY" --stage "$stage"; }
  render | k apply -f -
  for resource in $(render | .venv/bin/python -c '
import sys, yaml
for obj in yaml.safe_load_all(sys.stdin):
    if obj["kind"] in ("Job", "Deployment"):
        print(obj["kind"].lower() + "/" + obj["metadata"]["name"])'); do
    case $resource in
      job/*) k wait --for=condition=complete "$resource" --timeout=15m ;;
      deployment/*) k rollout status "$resource" --timeout=15m ;;
    esac
  done
done
