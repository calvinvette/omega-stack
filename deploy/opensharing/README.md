# OpenSharing Server

The `opensharing` service runs the [official OpenSharing Server 0.1.1](https://github.com/OpenSharing-IO/OpenSharing/releases/tag/server-v0.1.1) from Maven Central on Java 17. Its provider API owns share definitions, grants and recipient activation. It runs separately from the lightweight, read-only [Delta Sharing sample](../BRANCHES.md) on port 8085. Both run in Compose and Kubernetes. PostgreSQL, Unity Catalog and RustFS do not implement this server.

| Interface | Default location |
|---|---|
| Provider API | `http://127.0.0.1:8090/api/1.0/opensharing/provider` |
| Recipient profiles | `http://127.0.0.1:8090/api/1.0/opensharing` |
| One-time activation links | `http://127.0.0.1:8090/api/1.0/opensharing/activations/…` |
| Service DNS | `opensharing:8090` |
| Registry of shares and recipients | Flyway-managed H2 database on `opensharing-data` |

## Start and check

Run from the root after `make install`. Existing installations should run `./scripts/config-manager init` to add new settings. For a focused start use `podman compose up -d --build opensharing`. Inspect `podman compose ps` and run `.venv/bin/python scripts/verify-opensharing`. The check creates a unique temporary share and recipient, grants SELECT, redeems a one-time link, tests discovery, and removes both objects. It uses the provider key from `.env`. Never send that key to a recipient.

## Enable a Delta table

The default catalog has an operator and no data access. The upstream local connector can vend the credentials supplied in its environment. Give it a separate read-only identity that can list the intended prefix and read only that table, including its transaction log. Its real access scope and expiry come from the storage account. Never use an existing RustFS administrator or lakeFS administrator key. Use a different identity or instance for each trust boundary.

1. Run the Spark smoke pipeline or prepare a Delta table. Check its exact location in Spark. `OPENSHARING_TABLE_URI` defaults to `s3://lakehouse/warehouse/pipeline_smoke`.
2. In [RustFS IAM](https://docs.rustfs.com/en/security-compliance/iam), restrict a reader to `s3:GetObject` for `arn:aws:s3:::lakehouse/warehouse/pipeline_smoke/*`, prefix-limited `s3:ListBucket` and `s3:GetBucketLocation` for the bucket. Verify that it cannot read another prefix. Set `OPENSHARING_READ_ID` and `OPENSHARING_READ_SECRET` with `scripts/config-manager edit`. Supplying both registers the single asset `omega.default.pipeline_smoke`. Supplying only one fails startup.
3. Set `OPENSHARING_PUBLIC_URL` to the origin used by recipients, and `OPENSHARING_FILE_ENDPOINT` to the reachable RustFS origin. The internal Hadoop reader uses `http://rustfs:9000`. Use a path-style compatible endpoint and preserve signed hostnames. In Kubernetes configure `openSharingUrl` and `openSharingFileEndpoint` in [settings.yaml](../k8s/settings.yaml). Use TLS and separate ingress rules for providers and recipients.
4. Recreate the service and run `.venv/bin/python scripts/verify-opensharing --table` to include an authenticated client read. It does not retain or print a recipient profile. For long-lived grants, use the [provider API](https://github.com/OpenSharing-IO/OpenSharing/tree/server-v0.1.1/server) to create a named share, add the catalog asset, create a TOKEN recipient, grant SELECT, and deliver the single-use activation URL privately. Rotate or revoke access at the provider and at storage when retiring the reader identity.

The CI workflow uses newly generated keys against a disposable object store containing only synthetic test data. It never needs deployment secrets. Back up `opensharing-data` and the provider configuration before upgrading. Do not mount a 0.1.0 database into 0.1.1. Use a separate production catalog and identity system for federated access.
