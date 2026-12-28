# Deploying to Kubernetes

[settings.yaml](settings.yaml) defines ports, persistent claims, the recipient gateway and startup order. [render.py](render.py) combines those settings with the root Compose file to generate native Kubernetes YAML. No Compose provider, host bind mounts or environment files are required on cluster nodes. The renderer emits 17 single-replica Deployments, five Jobs, 16 Services and 11 persistent volume claims. Images package SQL, PySpark transformations, the Airflow DAG and bootstrap scripts.

## Prepare

Use an isolated namespace, a cluster with DNS, a default dynamic StorageClass, a registry reachable from all nodes and a compatible container architecture. All services are internal. Configure registry pull credentials on the namespace's default service account if needed. Airflow shares logs across pods and defaults to `ReadWriteMany`. Select `ReadWriteOnce` in `settings.yaml` only when the Airflow pods will run on a single node. Budget extra memory for concurrent workloads. Permit Maven access for Spark dependency resolution.

Run from the repository root. Use a new registry prefix per release so the versioned image paths change when rebuilding. The example namespace and context must already exist.

```sh
export KUBE_CONTEXT=my-dev-cluster NAMESPACE=omega-dev
export REGISTRY=registry.example.org/platform/release-1
make install
make configure-setup-ci
make render > /tmp/omega.yaml
kubeconform -strict -summary -kubernetes-version 1.34.0 /tmp/omega.yaml
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" apply --dry-run=server -f /tmp/omega.yaml
```

The render has references to an `omega-env` Secret. It contains no resolved credentials. Use an environment file dedicated to this cluster. `make deploy` creates or updates the Secret from `.env` without storing generated Secret YAML in the repository. Only referenced keys are injected into each container. Enable Kubernetes Secret encryption at rest and restrict namespace access. Do not pass an application environment containing unrelated secrets.

## Publish images and apply

```sh
make deploy-image
make deploy
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get deployments,jobs,services,pvc
```

`deploy-image` builds and pushes the eight project images. `deploy` applies six stages and waits for rollout or Job completion at each stage. Use the staged installer for a new cluster. The combined render is intended for review, schema validation and deployment systems that manage dependencies. Namespace-local DNS provides `postgres`, `rustfs`, `lakefs`, `kafka`, `spark-master` and other client addresses. Kafka uses `kafka:29092` and no host listener. Pod service-account token mounts are disabled.

Jobs have immutable pod templates. Before changing an initializer image, confirm the old Job completed, archive its logs and delete just the relevant completed Job in the chosen namespace. Run the installer again. After rotating a secret restart affected Deployments and coordinate credentials with each stateful system. Inspect `kubectl describe pod`, `kubectl logs job/branch-init` or `kubectl logs deployment/delta-sharing` in the selected namespace on failure.

## Optional Platform TLS gateway

Use the parent `deploy/tls/kubernetes.py` renderer with a list of actual ClusterIP Services, a pinned gateway image and a read-only TLS Secret in this namespace. See [external deployment](../../docs/DEPLOYMENT.md). Keep Kafka clients on `kafka:29092` inside the cluster. External publication needs separate advertised listeners and routing. The controller port is private. Verify the full chain, hostname and application protocol at each routed port.

## Agent clients

Stage 1 runs `agent-init` after PostgreSQL becomes ready. Use the rebuilt tools image and generate `AGENT_DATABASE_PASSWORD` with `make configure-setup-ci`. For upgrades, follow the [MLflow backup and rollback procedure](../README.md#upgrading-mlflow) using a scaled-down MLflow Deployment and a private database backup. Keep the PostgreSQL and RustFS claims.

The MLflow 3.19.0 service accepts `http://mlflow:5000` and `http://mlflow.<namespace>.svc.cluster.local:5000`. Inside a trusted client Pod, use the same MLflow image as the Deployment. Supply only the `AGENT_DATABASE_PASSWORD` key from `omega-env` via `secretKeyRef`. For the generated hexadecimal password, declare `AGENT_DATABASE_URI` as `postgresql://omega_agent:$(AGENT_DATABASE_PASSWORD)@postgres:5432/omega_agent` after that key and `MLFLOW_TRACKING_URI` as `http://mlflow:5000`. Run `kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" exec -i <client-pod> -- python - verify < deploy/agents/omega_agent.py` from the checkout to verify [agent memory, tool traces and the Skills Registry](../agents/README.md).

## Consume and administer

By default, readers run inside the namespace using `http://delta-sharing:8085/delta-sharing` and `http://lakefs:8000`. To use a workstation client, set `sharingFileEndpoint` to `http://127.0.0.1:8000` before deployment. Forward both Services in separate terminals.

```sh
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" port-forward svc/delta-sharing 8085:8085
kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" port-forward svc/lakefs 8000:8000
```

Run `make verify-sharing` with the cluster's `.env`. For a database checkpoint use a new Job with the `branch-init` pod template and replace `args: [init]` with `[checkpoint, main, --revision, <git-sha>]`. To fork, use `[fork, feature/map, --from, main]`. Supply a unique Job name for each operation. [Branch semantics and recovery](../BRANCHES.md) also apply on Kubernetes.

This is a development topology. Recreate upgrades interrupt a single replica. There is no automatic failover, ingress, certificate management, namespace isolation policy or backup controller. Add those controls before handling sensitive or production traffic. Back up all persistent claims and encryption keys together. Deleting the namespace or deleting the full rendered manifest can remove the claims and their data.
