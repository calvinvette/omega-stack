# Data branches and Delta Sharing

## Branch a development database

A branch pairs a PostgreSQL database with a lakeFS reference. PostgreSQL keeps its live files on a filesystem volume. The `branch-init` tools container uses `pg_dump` to take a consistent logical snapshot, then uploads the archive through lakeFS to RustFS. A lakeFS commit records the archive checksum, Git ref and revision alongside every staged Delta change on that branch. Child Delta branches initially share the parent's data files. Restoring PostgreSQL makes a full independent database in the same cluster, so allow disk space and time proportional to its size.

Run the example from a checkout with a local `main` branch and an initialized stack. Use trusted data and quiesce writers to the source branch before taking a checkpoint. PostgreSQL and lakeFS do not participate in a distributed transaction. Only one writer should update a given Delta path at a time. The seed writer uses single-writer S3 semantics.

```sh
sh deploy/local/stack.sh checkpoint main
git switch -c feature/map
sh deploy/local/stack.sh fork feature/map --from main
sh deploy/local/stack.sh info feature/map
```

The output contains the lakeFS `branch`, PostgreSQL `database` and Delta `delta` prefix. The tool normalizes the Git name and adds a digest to distinguish names such as `a/b` and `a-b`. Set the application's `PGDATABASE` and Delta paths from the output. The application controls which branch it connects to. Switching Git alone never switches a running database. In another checkout, pass the exact Git revision to the container explicitly.

```sh
podman compose run --rm --no-deps -T branch-init checkpoint feature/map --revision "$(git rev-parse HEAD)"
podman compose run --rm --no-deps -T branch-init fork feature/review --from feature/map
```

`--from` also accepts the immutable 64-character lakeFS commit ID printed by `checkpoint`. The command verifies the archive before restoring it in one transaction. It refuses to overwrite an existing database or branch. A failed operation may leave staged objects or an orphaned branch if the connection fails at commit time. Inspect both sides before retrying. Never restore an archive from an untrusted writer. The administrative database connection can run code contained in a dump. Ownership, access grants, roles, other databases, Kafka and graph state are outside the snapshot.

For Spark use the returned URI with a table suffix, for example `spark.read.format('delta').load('s3a://omega/main/tables/locations')`. The Spark S3A configuration routes the `omega` repository to lakeFS and the warehouse to RustFS. Use a separate output path and streaming checkpoint for each branch. `checkpoint` includes pending lakeFS writes. Keep application schema migrations in Git and apply reviewed changes deliberately. Merging a Git branch does not merge PostgreSQL rows. Avoid merging independently modified Delta logs or database dumps as ordinary files. Retire disposable child databases and lakeFS refs separately after verifying their names and backups.

## Managed Lakebase option

[Databricks Lakebase](https://docs.databricks.com/aws/en/oltp/projects/branches) provides native copy-on-write PostgreSQL branches. The opt-in helper creates a seven-day branch in an existing managed project using the same name mapping. Install a Databricks CLI with `databricks postgres create-branch` support, run `make install` and select the account, project and parent explicitly. This command can incur cloud costs.

```sh
DATABRICKS_CONFIG_PROFILE=dev LAKEBASE_PROJECT=my-project LAKEBASE_PARENT=production \
  sh deploy/local/lakebase.sh feature/map
```

Use the returned managed branch in Databricks to configure a compute endpoint and database credentials. The helper does not upload local data, attach RustFS as a managed storage backend, or synchronize changes. Local branching functions without a cloud account.

## Share a committed Delta table

The [Delta Sharing protocol](https://github.com/delta-io/delta-sharing/blob/main/PROTOCOL.md) endpoint is `http://127.0.0.1:8085/delta-sharing`. The provider exposes `omega.default.locations` from the committed `main/tables/locations` path only. New writes stay private until committed. A request resolves the main head once, reads the transaction log through delta-rs and signs only allowed Parquet objects under that immutable commit. The recipient needs a bearer profile and network access to both the API and the lakeFS gateway. File URLs expire after five minutes.

```sh
make verify-sharing
```

The test expects HTTP 401 without authentication, lists tables and loads the sample using the official Python client. It uses a temporary profile. To create a recipient profile yourself, save this structure in a private file with mode 0600 and substitute the generated `SHARING_TOKEN`.

```json
{
  "shareCredentialsVersion": 1,
  "endpoint": "http://127.0.0.1:8085/delta-sharing",
  "bearerToken": "replace-with-local-token"
}
```

```python
import delta_sharing
frame = delta_sharing.load_as_pandas('recipient.share#omega.default.locations')
```

For a remote recipient, change the profile endpoint and set `SHARING_FILE_ENDPOINT` to the externally reachable lakeFS S3 origin before restarting the provider. Preserve the signed host, port and path through any proxy. Use TLS. Never distribute an administrator S3 key, `.env`, a PostgreSQL dump or a captured signed URL.

This provider implements read-only v1 discovery, table version, metadata and current-snapshot queries in Parquet format for the fixed, unpartitioned reader-version-1 table. It supports one token and one share. Historical queries, CDF, streaming, deletion vectors, partitioned tables, directory traversal, arbitrary object paths, credential vending and per-recipient policies are outside this implementation. Query hints may be ignored. Add a reviewed table mapping and tests before exposing another table. The service is separate from the Unity Catalog demonstration.
