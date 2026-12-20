# Omega Stack

Omega Stack is a reusable development platform for PostgreSQL, geospatial and vector queries, Kafka, Spark, Delta Lake and Delta Sharing. RustFS supplies S3-compatible storage. lakeFS ties a Git branch name to versioned Delta data and a PostgreSQL snapshot.

## Start locally

Install Podman with Compose or export `CONTAINER_ENGINE=docker` for Docker Compose. Run these commands from the checkout.

```sh
make install
make dev
make verify-sharing
```

`make install` uses uv to set up the test and deployment tools. `make dev` generates local credentials in `.env`, builds the images and starts the services. Wait for the bootstrap jobs to finish before running the client check. Visit [the status page](http://127.0.0.1:3000). Use `make down` to retain volumes between runs.

## Guides

- [Services, local operation, security and persistence](deploy/README.md)
- [PostgreSQL and Delta branches, managed Lakebase and Delta Sharing](deploy/BRANCHES.md)
- [OpenSharing Server, catalog configuration and recipient grants](deploy/opensharing/README.md)
- [Kubernetes deployment and validation](deploy/k8s/README.md)
- [Build and test commands](docs/MAKEFILE.md)

The defaults target a trusted development network. Keep private applications, credentials, data and their Git history in separate projects. The sample table contains one illustrative location.
