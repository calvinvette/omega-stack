# Operating Omega Stack

Use [Compose](../compose.yml) for a workstation or the [Kubernetes guide](k8s/README.md) for a cluster. Both use the same service definitions and eight custom images. The [branching and sharing guide](BRANCHES.md) covers data isolation, the managed Lakebase option and recipient setup.

For LAN or VPN use follow [external TLS deployment](../docs/DEPLOYMENT.md). The host addresses and unencrypted URLs below are private backend examples. [Stack endpoints](../docs/ENDPOINTS.md) lists public protocols and authentication requirements.

## Local startup

Use Git, Python 3.11 or newer, uv, Make and Podman with a Docker Compose v2 provider. Docker Compose with BuildKit works through `CONTAINER_ENGINE=docker`. The [HostUI build](HOSTUI.md) needs a sibling `omega-hostui` checkout or a `HOSTUI_SOURCE` path. Start with four cores, 8 GiB RAM and 30 GiB free disk for development. Allow more for concurrent Spark jobs. The first build downloads container images and dependencies. Spark Connect resolves Delta and Hadoop packages from Maven on startup.

```sh
make install
sh deploy/local/stack.sh init
./scripts/config-manager status
sh deploy/local/stack.sh up
sh deploy/local/stack.sh ps
podman compose logs rustfs-init branch-init kafka-init airflow-init agent-init
```

The five initialization jobs should exit with code 0. `agent-init` provisions the dedicated `omega_agent` memory login and database on both new and existing clusters. Bucket creation precedes lakeFS, MLflow, Spark and Kafka. The database initializes before Airflow migrations and the branch utility. `branch-init` creates the lakeFS repository and commits sample data. `kafka-init` creates the tiered topic and both HostUI event topics. `airflow-init` migrates the metadata database and creates the initial administrator if absent. The [Stack solution](HOSTUI.md) checks the pipeline database. Check the other services separately.

## Services and defaults

All published Compose ports bind to `127.0.0.1`. Service names are DNS names inside the network. In Kubernetes use the internal ports.

| Component | Host port | Container endpoint and role |
|---|---:|---|
| PostgreSQL 17 | 5432 | `postgres:5432` hosts `omega`, `mlflow`, `airflow` and `omega_agent`. Only the application database starts with PostGIS and pgvector. |
| RustFS | 9000, 9001 | `rustfs:9000` handles path-style S3 in `us-east-1`. The web console uses 9001. |
| lakeFS 1.89.0 | 8000 | `lakefs:8000` serves the UI, REST API and S3 gateway. Its local metadata store uses `lakefs-data`. |
| [OpenSharing Server](opensharing/README.md) | 8090 | `opensharing:8090` runs the official provider, activation and recipient APIs. |
| Delta Sharing | 8085 | `delta-sharing:8085/delta-sharing` serves the committed locations table with bearer authentication. |
| Kafka 4.4.0 | 9092 | `kafka:29092` handles internal clients. A single KRaft node uses controller port 9093. |
| Neo4j Community 5 | 7474, 7687 | `neo4j:7474` serves Browser. Use `bolt://neo4j:7687` with user `neo4j`. |
| Unity Catalog OSS 0.8 | 8080 | `unity-catalog:8080` provides a separate catalog API. Its database and data directories persist. The example uses Spark's own catalog. |
| Spark 4.2 | 8081 | The master listens at `spark://spark-master:7077` with UI on 8080. `spark-worker` executes tasks. Clients use `sc://spark-connect:15002`. |
| Airflow 2.11 | 8088 | `airflow-webserver:8080` and `airflow-scheduler` use LocalExecutor, shared logs and `spark_default` for Spark Connect. |
| MLflow 3.19.0 | 5000 | `mlflow:5000` stores runs, traces and registry metadata in PostgreSQL and serves Skills and other artifacts from RustFS. Override `MLFLOW_PORT` if port 5000 is busy. |
| Pipeline | 8001 | `pipeline:8000/health` checks PostGIS and vector queries. The image includes psycopg and the Spark Connect client. Pass `SPARK_CONNECT_URL` to `SparkSession.builder.remote()`. |
| HostUI | 3000 | `web:3000` serves the shell, authorized API and registration endpoint. `/health` returns the pipeline readiness probe. |

## Agent clients

Stack owns the production-side analysis registry. Keep development runs, models, Skills, traces and memory in Factory's separate MLflow and PostgreSQL installation. Use `http://mlflow:5000` inside Stack Compose or `http://127.0.0.1:5000` from the workstation. The pinned full image supports the Skills Registry (MLflow 3.18 or newer). The development server uses one HTTP worker with background job execution disabled. Tool tracing and Skill registration work without the job executor. For a LAN or VPN endpoint, include the exact `host:port` in `MLFLOW_SERVER_ALLOWED_HOSTS`. Host checks do not authenticate callers. Keep this service private.

`make verify-agents` runs an ephemeral client using the same image and project network. It verifies a draft Skill artifact, nested redacted tool spans and scoped memory, including deletion. The client gets `MLFLOW_TRACKING_URI` and an `AGENT_DATABASE_URI` built from `AGENT_DATABASE_PASSWORD`. It needs neither the PostgreSQL administrator credential nor storage keys. `agent-init` grants the `omega_agent` login only CONNECT on its memory database and USAGE and CREATE on its public schema. Review existing cluster-wide PUBLIC grants separately. It refuses unrelated roles or databases with the same name. Changing the password in `.env` alone cannot rotate an existing login.

See the [agent adapter](agents/README.md) for opt-in retrieval and storage, tracing a model's tool calls and the Gortex synchronization and Hindsight Local Memory TODOs. The adapter runs in the calling application. Keep database credentials out of browser clients and model inputs.

## Upgrading MLflow

1. Preserve the previous release, private configuration and pinned image. Run `make configure-setup-ci` to generate the agent secret. Add the port to existing client-facing host entries. Rebuild the tools image with `make docker-build SERVICES=branch-init`, then run `podman compose run --rm --no-deps -T agent-init` against the running PostgreSQL service. Pull the new image with `podman compose pull mlflow`.
2. Quiesce MLflow writers, preserve the matching RustFS bucket and take a private database archive. Rehearse the migration and restore on an isolated PostgreSQL 17 copy. The following commands stop only MLflow and check the archive contents.

```sh
set -eu
umask 077
backup=$(mktemp -d "$HOME/omega-mlflow-XXXXXXXX")
podman compose stop mlflow
podman compose exec -T postgres sh -ec 'pg_dump -U "$POSTGRES_USER" -Fc mlflow' > "$backup/mlflow.dump"
podman compose exec -T postgres pg_restore --list < "$backup/mlflow.dump" >/dev/null
(cd "$backup" && sha256sum mlflow.dump > SHA256SUMS && sha256sum -c SHA256SUMS)
```

3. After a successful restore rehearsal, run `podman compose up -d --no-deps --no-build mlflow`. The server migrates its backend schema on startup. Check `/version`, read an existing experiment and run `make verify-agents` before resuming writes.
4. To roll back, stop MLflow and retain any newer records separately. Restore the archive with `pg_restore --exit-on-error --single-transaction` into an empty database owned by the original user. From `postgres`, with writers disconnected, rename the upgraded database aside and the restored copy to `mlflow` in one transaction. Restore the matching artifacts if necessary. Start only MLflow from the previous release with its original configuration and check existing records. An older server needs its matching schema. Leave the shared PostgreSQL and RustFS volumes in place.

## Storage and processing

The `lakehouse` bucket holds the default Spark warehouse and pipeline checkpoints. The `omega-branches` bucket belongs exclusively to lakeFS. Access it through `s3a://omega/<branch>/tables/` with the lakeFS gateway. `omega` is a logical repository. Direct writes to the backing bucket bypass versioning and can corrupt references. If you change the lakehouse bucket, also update `storage` in [the pipeline spec](../spark_pipelines/spark-pipeline.yml) and the Spark defaults before rebuilding.

[The Airflow DAG](../dags/spark_delta_pipeline.py) runs the Spark Declarative Pipeline on demand. It materializes `default.pipeline_smoke` using Delta Lake 4.4.1. This test performs a real write. Check Spark master and worker availability before running it.

```sh
podman compose exec airflow-scheduler airflow dags list
podman compose exec airflow-scheduler airflow tasks test omega_spark_delta run_delta_pipeline 2026-01-01
podman compose exec postgres psql -U omega -d omega -c "SELECT ST_AsGeoJSON(ST_SetSRID(ST_Point(-83.0458,42.3314),4326)), '[1,2]'::vector <-> '[4,6]'::vector;"
```

The SQL example uses longitude then latitude and should return a GeoJSON point and distance 5. An existing PostgreSQL volume skips first-boot scripts. After rebuilding, enable each missing extension with `CREATE EXTENSION IF NOT EXISTS vector;` and `CREATE EXTENSION IF NOT EXISTS postgis;` in the target database. Provision the `airflow` and `mlflow` databases if absent.

## Native PostgreSQL branches

For isolated experiments on a Linux Podman host, follow the [Neon installation and operations guide](neon/README.md). Seed a separate PostgreSQL parent from `legal_cases` once. Then use `omega create experiment/maps --ttl 24h` for a writable copy-on-write timeline paired with a lakeFS branch. The existing PostgreSQL service stays online. The portable logical checkpoint workflow remains available.

## Kafka tiering

The [Aiven 1.2.1 plugin](https://github.com/Aiven-Open/tiered-storage-for-apache-kafka/releases/tag/v1.2.1) loads from a separate classpath. The build verifies both downloads. Active logs, cluster state and the remote metadata topic stay on `kafka-data`. Closed segments, manifests and indexes upload to the `kafka` bucket. Keep both storage tiers together. The default `omega-events` topic has one partition, replication factor one, an hour of local retention and seven days total. A later write rolls a segment at five minutes or 16 MiB. A quiet topic may have no remote objects.

```sh
podman compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 --describe --topic omega-events
podman compose run --rm --no-deps -T --entrypoint /bin/sh rustfs-init -c 'aws --endpoint-url http://rustfs:9000 s3 ls "s3://$RUSTFS_KAFKA_BUCKET/" --recursive'
```

Use `--config remote.storage.enable=true` on each additional tiered topic. Set local retention below total retention. Changing defaults in `.env` does not reconfigure an existing topic. Use the Kafka admin tools to inspect or change topic settings.

## Configuration, upgrades and recovery

- [The manifest](../config/config-manifest.json) defines every setting. `scripts/config-manager init` generates missing secrets, including an Airflow Fernet key. Use `init --interactive`, `edit`, `status`, or `update -k MLFLOW_PORT -v 5001`. Preview with `--dry-run`. Keep `.env` private. Use URL-safe database passwords. Preserve the Fernet and lakeFS encryption keys with the backups. Changing a password in the file alone cannot rotate an existing database password.
- The images package SQL, DAGs, settings and utilities. Rebuild after changes. `make down` keeps the volumes for HostUI state, OpenSharing, PostgreSQL, Redis, RustFS, lakeFS metadata, Kafka, Neo4j, Unity Catalog database and data, and Airflow logs. Back up these volumes consistently before upgrades. Restoring a PostgreSQL branch does not recover the other services. Removing volumes destroys local state.
- Keep the network private. Internal Kafka uses plaintext. External clients must use the certificate gateway and TLS. Several development APIs rely on network isolation. Apply ingress controls, workload identities, dedicated storage credentials and backups before allowing outside access. The shared administrator credentials are suitable only for mutually trusted local operators. Do not publish resolved Compose output or signed URLs.
- To integrate an application, pass `OMEGA_ENV_FILE` pointing to its own environment and `OMEGA_CONFIG_OVERLAY` pointing to a JSON object with `defaults` and optional additional manifest `variables`. Run the shared config manager, then use `podman compose --env-file /path/to/app/.env -p app -f /path/to/omega-stack/compose.yml -f /path/to/app/compose.yml up -d`. Use absolute paths for application build contexts and mounts. Preserve the original project name when reusing volumes. Choose distinct ports for simultaneous projects.

See [Make commands](../docs/MAKEFILE.md) for tests and image publication.
