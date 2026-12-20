# Native PostgreSQL branches on RustFS

This Linux deployment extends the running rootless Podman stack. Each experiment gets its own PostgreSQL 17 compute, login, loopback port, Neon timeline and lakeFS branch. The original PostgreSQL service continues to serve the application, Airflow and MLflow. Its `legal_cases` database supplies the initial seed. Later source writes enter the experiment environment only through a new seed. There is no automatic writeback.

## Using a branch

Run the following commands as the stack operator on the host. Each branch defaults to 24 hours. Names may contain letters, digits, dots, underscores, dashes and slashes.

```sh
omega create experiment/maps --ttl 2d
omega info experiment/maps
omega connect experiment/maps
# In psql, use \q to disconnect.
omega create agent/review --from experiment/maps --ttl 4h
omega status agent/review
omega list
```

`connect` uses a private libpq password file. For development over SSH, run `ssh -t HOST '~/.local/bin/omega connect experiment/maps'`. For a local SQL client, forward the port from `info` to the same port on the workstation and securely transfer only that branch's password file with mode 0600. Use the reported role, `127.0.0.1`, database `legal_cases` and `PGPASSFILE`. An agent should receive its own credentials and a restricted tunnel. Keep the operator account, parent login, Podman socket, RustFS keys and lakeFS administration credentials private.

`create` captures the source's committed lakeFS head and PostgreSQL WAL flush position separately. It asks the pageserver for a timeline with that exact ancestor and position. No PostgreSQL archive is made during a fork. Writes after the fork stay in the branch. To include Delta changes, commit them to lakeFS before forking. The pair of snapshots is not a distributed transaction. Pause application writers first if cross-store consistency matters. Only tables under `s3a://omega/<branch>/tables/` in the versioned repository participate. Use the reported `delta` path with an authorized lakeFS client. The SQL login does not convey S3 access or restrict an existing administrator's permissions. Avoid giving agents broad lakeFS keys.

## Expiration and removal

The user timer checks every minute. On expiry it stops and removes the stateless compute. Its timeline, password file, and Delta branch remain. A branch can be resumed on its original port while that port remains available.

```sh
omega expire
omega resume experiment/maps --ttl 1d
systemctl --user status omega-neon-expire.timer
```

Only run `omega delete agent/review --discard` after exporting anything you need. This removes the branch's compute, WAL timeline, pageserver timeline, password file and lakeFS reference, including access to uncommitted changes. Delete children first. The command protects `main`. Storage reclamation is asynchronous. A logical seed archive is retained even after a seeded branch is deleted.

## Installation and seeding

Use a single Linux host with Python 3.10+, rootless Podman, `psql`, the running Omega services named `omega-stack-postgres-1`, `omega-stack-rustfs-1` and `omega-stack-lakefs-1`, and an initialized `omega` lakeFS repository. The RustFS image must include the `rc` admin client. The operator needs permission to create an isolated bucket, policy and IAM user. Keep the original volume backups. The default state directory is `~/data/omega-stack/neon` with mode 0700. Keep this directory outside Git. To customize `OMEGA_NEON_HOME`, also configure that environment variable on the expiry service.

From the repository root, choose a new installation directory and ensure the command and units are unused. A deployment must have exactly one owner for the bucket, its pageserver and its safekeepers.

```sh
set -eu
umask 077
app="$HOME/data/omega-stack/ops/native"
mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user" "$(dirname "$app")"
mkdir "$app" "$app/neon"
cp deploy/neon/*.py deploy/neon/omega deploy/neon/omega-neon-expire.* "$app/neon/"
chmod 700 "$app/neon/omega"
ln -s "$app/neon/omega" "$HOME/.local/bin/omega"
export PATH="$HOME/.local/bin:$PATH"
omega seed main
systemctl --user link "$app/neon/omega-neon-expire.service" "$app/neon/omega-neon-expire.timer"
systemctl --user daemon-reload
systemctl --user enable --now omega-neon-expire.timer
```

`seed main` starts the private storage network, broker, single pageserver, static attachment service and three safekeepers. RustFS also joins this network. Only the pageserver and safekeepers receive the dedicated bucket credentials. The compute password policy permits the matching role on `legal_cases` with SCRAM. Internal `cloud_admin` access is restricted to compute-local maintenance. The parent port defaults to `55433`. Existing production services keep their ports. Enable user lingering for unattended operation. After the base stack starts, run `omega up` to bring back registered services. The timer only handles expiry.

The seed is a custom-format `pg_dump` with a SHA-256 digest. It is restored in a single transaction into an empty database. Existing roles, object ownership and ACLs are deliberately excluded. The branch login has public schema creation and table DML privileges. Some DDL requires object ownership. Extension versions come from the Neon compute image. The tested ARM64 image provides PostgreSQL 17.5, PostGIS 3.5.0 and pgvector 0.8.0. Confirm compatibility before importing features added in newer releases. A failed import leaves a provisioning record for inspection. `omega seed` refuses to overwrite an existing name. Use `omega seed refresh/december --ttl 7d` for a fresh, independent parent and then `omega create agent/new --from refresh/december`. This is the only workflow that copies the whole source database.

## Operations and recovery

Run `omega status main` and compare `timeline_id` to a child's `ancestor_timeline_id`. Compare `ancestor_lsn` with the fork record. After restart, `remote_consistent_lsn` may read `0/0` until another upload finishes. Check `remote_consistent_lsn_visible` for the previously published position known to the safekeepers. Use `podman logs omega-neon-pages`, `podman logs omega-neon-sk1` and `podman logs omega-neon-authority` to investigate storage issues. Preserve the entire private state directory, including manifests, credentials, attachment identity, seed archives, local pages and WAL. Take a consistent backup with computes and storage stopped. RustFS uploads are asynchronous and local WAL can be newer than uploaded objects. Never copy an active installation to run two pageservers against one bucket.

The attachment service recognizes one node, one unsharded tenant and generation 1. It validates that fixed assignment for layer cleanup. It cannot migrate or fence a second writer. The three safekeepers share one host, so this deployment cannot survive loss of the host without independent backups. This is a development deployment. It provides native Neon branching independently of the managed Databricks control plane. The portable logical checkpoint and fork commands remain separate.
