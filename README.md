# Omega Stack

Omega Stack is a development platform for building data pipelines, running machine learning experiments, and sharing datasets. Run it locally with [Compose](compose.yml) or deploy it to [Kubernetes](deploy/k8s/README.md).

## Major components

### Databases and storage

| Component | Purpose |
| --- | --- |
| PostgreSQL | Stores application records and hosts separate databases for Airflow, MLflow and agent memory. |
| PostGIS | Adds spatial types and queries to PostgreSQL for mapping locations, measuring distances, and finding features within an area. |
| pgvector | Stores embeddings in PostgreSQL and finds similar records by vector distance. |
| Neo4j Community | Models relationships as a graph and supports queries that follow connections between entities. |
| Redis | Provides an authenticated in-memory data store with append-only persistence. Compose services connect to `redis:6379` using `REDIS_PASSWORD`. |
| RustFS | Provides S3-compatible object storage for the Spark warehouse, pipeline checkpoints, MLflow artifacts, Kafka segments, and lakeFS data. |
| Delta Lake | Adds transactions and table history to data files in object storage so readers can query a consistent table version. |
| lakeFS | Versions collections of objects in RustFS. A branch gives an experiment its own writable view of committed Delta tables. |

### Streaming, processing, and machine learning

| Component | Purpose |
| --- | --- |
| Apache Kafka | Streams events between producers and consumers. The Aiven tiered storage plugin moves closed log segments to RustFS while the broker keeps active segments locally. |
| Apache Spark and Spark Connect | The Spark master assigns work to workers. Spark Connect lets Python clients and Airflow submit jobs to the cluster remotely. |
| Apache Airflow | Schedules and monitors workflows. The [example DAG](dags/spark_delta_pipeline.py) runs a Spark pipeline that writes a Delta table. |
| MLflow 3.19.0 | Tracks experiments and nested agent tool calls, hosts the Skills Registry and serves RustFS artifacts. [Agent memory and tracing](deploy/agents/README.md) use a separate PostgreSQL login for opt-in memory. |
| Unity Catalog OSS | Provides a catalog API for organizing and discovering data assets by catalog, schema, and table. The example Spark pipeline uses Spark’s own catalog by default. |

### Sharing and application services

| Component | Purpose |
| --- | --- |
| Delta Sharing endpoint | Gives clients read-only access to the committed sample locations table through the Delta Sharing protocol on port `8085`. |
| OpenSharing Server | Lets providers create shares, grant access, and issue recipient profiles on port `8090`. Publishing a table requires scoped storage credentials. |
| Pipeline service | Provides a Python runtime for application code and checks that PostgreSQL can execute spatial and vector queries. |
| HostUI gateway | Serves the analysis workspace at [localhost:3000](http://127.0.0.1:3000) and the [registered Stack solution](deploy/HOSTUI.md) for pipeline readiness. |

## Database and dataset branches

- **Built-in snapshots** pair a PostgreSQL logical backup with a lakeFS commit. Forking restores the backup into a separate database and creates a matching Delta data branch.
- **Optional [self-hosted Neon](deploy/neon/README.md)** gives agents and experiments isolated PostgreSQL logins and writable copy-on-write branches. Neon shares unchanged pages with the parent and stores page layers and write-ahead logs in RustFS. Each fork gets a matching lakeFS branch. Install the Neon services separately on a Linux host running rootless Podman.
- **Optional [Databricks Lakebase](deploy/BRANCHES.md)** uses the Databricks CLI to create managed PostgreSQL branches in an existing Lakebase project.

## Start locally

Install Podman with a Docker Compose v2 provider or export `CONTAINER_ENGINE=docker` for Docker Compose with BuildKit. Initialize the `omega-hostui` sibling submodule or set `HOSTUI_SOURCE` to its checkout. The web image builds HostUI with Node.js 26. Run these commands from the Stack checkout.

```sh
make install
make dev
```

`make install` uses uv to set up the test and deployment tools. `make dev` generates local credentials in `.env`, builds the images and starts the services.

Wait for the five initialization jobs to exit successfully. They create the storage buckets (`rustfs-init`), seed the lakeFS repository (`branch-init`), configure the tiered topic and HostUI event topics (`kafka-init`), prepare Airflow (`airflow-init`) and provision the `omega_agent` database and login (`agent-init`).

Run `make verify-agents` to check a draft Skill upload and retrieval, nested tool traces and memory isolation on the running stack. For an existing installation, follow the [MLflow upgrade and rollback guide](deploy/README.md#upgrading-mlflow) before starting the new image.

Run `make verify-sharing` to test the Delta Sharing client. Use `make down` to stop the stack and retain its volumes.

## LAN and VPN access with Compose

Published ports default to `127.0.0.1`. Set `STACK_BIND_ADDRESS=0.0.0.0` in `.env` to listen on all IPv4 interfaces, or set it to a specific address on the host. Use the host’s LAN or VPN address when connecting. Limit access to trusted clients with your host firewall or VPN access rules. Spark Connect, Kafka and some HTTP endpoints are available without client authentication.

Set `KAFKA_ADVERTISED_HOST` to the LAN address for clients on `KAFKA_PORT` (default `9092`) and `KAFKA_VPN_ADVERTISED_HOST` to the VPN address for clients on `KAFKA_VPN_PORT` (default `19092`). Add only the extra client-facing Host headers to `MLFLOW_SERVER_ALLOWED_HOSTS`, including the port, for example `192.168.1.10:5000`. Compose includes local and internal hosts. Set `SHARING_FILE_ENDPOINT`, `OPENSHARING_PUBLIC_URL` and `OPENSHARING_FILE_ENDPOINT` to URLs the intended recipients can reach.

For an existing checkout, run `./scripts/config-manager init` to generate any missing credentials, including `REDIS_PASSWORD`. Apply `.env` changes by running `podman compose up -d --force-recreate` (or `docker compose up -d --force-recreate` with Docker).

## Guides

- [Services, local operation, security and persistence](deploy/README.md)
- [HostUI registration, credentials and trial walkthrough](deploy/HOSTUI.md)
- [PostgreSQL and Delta branches, managed Lakebase and Delta Sharing](deploy/BRANCHES.md)
- [OpenSharing Server, catalog configuration and recipient grants](deploy/opensharing/README.md)
- [Kubernetes deployment and validation](deploy/k8s/README.md)
- [Build and test commands](docs/MAKEFILE.md)

The defaults target a trusted development network. Keep private applications, credentials, data and their Git history in separate projects. The sample table contains one illustrative location.
