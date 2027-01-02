# Running the registered Stack solution

The [web image](Web.Containerfile) builds the sibling [Omega HostUI](https://github.com/calvinvette/omega-hostui) application on Node.js 26. The [pipeline image](Pipeline.Containerfile) provides the `omega-stack` solution. Its `pipeline.readiness` action checks PostgreSQL, PostGIS and pgvector. The browser has no connection to Kafka or PostgreSQL.

This is an interoperability trial for one installation on a private development network. The web gateway provides a small registry, role checks, saved views, fictional R1 data and a recording inbox. Omega Identity adds individual sign-in and roles. Package signing, a replicated Core registry and external notification delivery remain separate work.

## Set up a local installation

1. Initialize both submodules in the parent, or place an approved HostUI checkout next to this repository. Set `HOSTUI_SOURCE` to the checkout directory if it lives elsewhere.
2. From `omega-stack`, run `make install`, `./scripts/config-manager init` and `./scripts/config-manager edit`. The trial credentials and digest start empty. Leaving them empty serves the demo without enabling the solution.
3. Generate independent random values with a password manager or run `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'` once per token. Store them in the private `.env` file. Reused credentials fail authorization. Keep the machine token out of browsers and client bundles.
4. Review [the manifest and action](tools/status.py) and the matching HostUI `src/registry/client.ts` pin. To approve the bundled `1.0.0` action, set `HOSTUI_STACK_DIGEST` to `sha256:88399e34e4c249997887d8e2af0509c36a90ff19162c7ae88b409ec73c34b747`. This value identifies the canonical manifest. Review the actual build inputs and images separately.
5. Run `./scripts/config-manager status` and `make dev`. On a configured installation, `make docker-build SERVICES="web pipeline"` rebuilds just the two images. The [local builder](local/build.py) passes the HostUI context directly to Podman because the classic Compose builder cannot handle additional contexts. Docker uses Compose with BuildKit.

| Setting | Scope |
| --- | --- |
| `HOSTUI_RUNTIME_TOKEN` | Pipeline and web only. Authorizes registration, manifest verification and the internal location request. |
| `HOSTUI_STACK_TOKEN` | Operator session. Runs readiness, manages views and sharing, sees demo errors and can opt into alerts. |
| `HOSTUI_VIEWER_TOKEN` | Optional read-only session. Shared queries are evaluated against M01 and M02. No execution, error details or sharing. |
| `HOSTUI_GENERATION` | Positive integer starting at 1 on both services. Increase it for a new activation, including a rollback. |
| `HOSTUI_RENEW_SECONDS` and `HOSTUI_LEASE_SECONDS` | Heartbeats default to 5 seconds and leases to 30 seconds. Use a positive interval shorter than the lease. |
| `HOSTUI_AIRFLOW_TASK_URL` | Optional operator mapping for `ev-45`. Use an approved task URL without credentials or secret parameters. Airflow still enforces its own session. |

## Connect Omega Identity

Use the [HTTPS installation](../docs/DEPLOYMENT.md) and the matching sibling `omega-identity`. Keep the machine token and approved digest. Leave the shared operator and viewer tokens empty on a new Identity installation. With the default `omega-stack-web-1` running, execute the following from `omega-stack`.

```sh
(cd ../omega-identity && python3 -B -m deploy.connect stack)
podman compose restart web
```

The installer checks the project and writes a private `identity.json` into the persistent HostUI volume. Keep this volume and its backups private. A configured gateway rejects shared human tokens, including when the file is unreadable or invalid. An explicitly supplied `HOSTUI_OIDC_FILE` selects Identity even if the path is missing. Remove legacy human token values from the installation after migration so a fresh volume cannot reactivate them. Retain an isolated token trial for backward compatibility checks.

Use the registered HTTPS origin and choose **Sign in**. Verify email and enroll a time-based authenticator. Grant `stack-operator` or `stack-viewer` by realm UUID. The owner key is issuer plus subject. Linking a provider in the account console preserves ownership. Two operators have different private views and inboxes. Existing token-owned records are never silently reassigned. An operator must have authenticated recently for a new issue to be delivered. An existing receipt survives a restart. Factory grants do not authorize Stack actions.

## Enable document conversations

The same gateway serves [AskΩ](ASK_OMEGA.md). Operators can try the local reader without model credentials. For an agent, mount its private configuration and service credentials on `web` only. The gateway stores conversations and preferences in `hostui-state`.

## Verify the trial

- Use the HTTPS origin and the assigned operator role. For a standalone trial open [HostUI](http://127.0.0.1:3000/) on the host and submit the operator token in **Solutions**. Expect a single **Omega Stack** entry. Choose **Check pipeline** and look for **Pipeline ready**. The public `/health` probe returns only a status. Registration and execution each require their own permission.
- Save a query in **Worklist**, share it and open the link in a separate browser or tablet. Sign in with a viewer account or the standalone viewer token. Confirm the limited rows and absence of the readiness action. Stop sharing or delete the query. The other client should close it at its next refresh.
- As an operator select **Intake confirmation** and open **Ω**. Ask about the review. Inspect the citation, reconnect and reopen the thread in **Chat history**. Verify a viewer cannot open the dialog under the default policy.
- Open **Map**. Look for **PostGIS · Demo observations** and four timestamped fixes. The service uses fictional coordinates and filters by authorized record IDs. The offline coordinate plot remains available without a Google key.
- In **Pipeline monitor**, clear **Active only**, opt into pipeline alerts and choose **Replay R1 alert** twice. The first permitted delivery records one issue. **Review R1** opens the worklist filtered to `corr-7`. The replay exercises delivery for a historical resolved error. Normal observation queues unresolved errors only.
- On a disposable trial, stop `pipeline` and confirm the entry disappears while the other panels keep working. Restart it and verify the new lease. An abrupt exit expires after the lease duration. Keep the state volume to test gateway restarts.

## How it works

The [runtime](tools/registry.py) sends `load`, `renew` and `unload` to `POST /v1/registrations`. A `202` acknowledges durable acceptance. A lost response retries the identical event ID and body. The registry tracks generation, instance, sequence and expiry, with an outbox for `omega.lifecycle.v1`. It rejects conflicting receipts and rejects a renewal after expiry. An unclean shutdown needs no final broker message.

HostUI refreshes `GET /v1/workspaces/stack/solutions` every five seconds. The gateway checks the approved digest, lease, live manifest and caller. `GET /api/solutions/omega-stack/pipeline.readiness` repeats the check. An approved browser never receives the runtime token. Missing or mismatched pins remove the action. The two local Capacitor origins may read public sign-in settings with GET and request workspace and readiness routes over HTTPS using bearer authorization. Registration has no cross-origin grant.

[Saved queries](tools/workspace.py) and [notification receipts](tools/alerts.py) share the `hostui-state` volume with registry state. The trial uses SQLite on one gateway replica. `kafka-init` creates `omega.lifecycle.v1` and `omega.notifications.v1` with seven-day retention when new. The inbox checks the exact outbound envelope and current opt-in before recording delivery. The gateway retries pending sends after broker outages. The browser sees only authorized issues.

Use this trial with fictional data. The bundled R1 search and error projection comes from `omega-hostui/src/pipeline/r1.json`. The Stack readiness probe and broker round trip are live. Keep Compose ports private, use HTTPS for mobile access, and protect the local database and backups. Never share resolved Compose configuration, bearer tokens or saved-view links in logs.
