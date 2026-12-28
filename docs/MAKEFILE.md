# Make commands

Run `make help` from the root to list the targets. See the [deployment guide](../deploy/README.md) for service behavior and access controls.

| Task | Commands |
|---|---|
| Local setup | `make install` creates `.venv` with uv and Python 3.12. `make dev` initializes missing values, builds and starts Compose. `make down` retains volumes. |
| Configuration | `make configure-init`, `configure-setup`, `configure-setup-ci`, `configure-status` and `configure-edit` wrap the manifest manager. `make configure-update KEY=MLFLOW_PORT VALUE=5001` updates a setting. Use the editor for secrets. |
| Checks | `make quality` runs `lint` and `test`. `make verify-sharing` exercises a running server. `make verify-agents` checks the MLflow Skills Registry, nested tool traces and private memory on the local stack. `test-cov` and `type-check` use uv tools. `format` and `lint-fix` modify source. `clean` removes test caches. |
| Identity and HostUI | `make docker-build SERVICES="web pipeline"` builds the matched gateway and runtime. Use the separate [connection installer](../deploy/HOSTUI.md#connect-omega-identity) after the web container starts. |
| Images | `docker-build`, `docker-run`, `docker-tag`, `docker-push` and `docker-build-push` use `CONTAINER_ENGINE`, which defaults to Podman. Tagging and pushing require `REGISTRY`. |
| Kubernetes | `make render` prints YAML. `make deploy-image` publishes project images. `make deploy` applies the stack using `KUBE_CONTEXT`, `NAMESPACE` and `REGISTRY`. Review [cluster prerequisites](../deploy/k8s/README.md) first. |
