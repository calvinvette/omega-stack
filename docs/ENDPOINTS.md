# Stack endpoints

Use the hostname on the external certificate. The [deployment guide](DEPLOYMENT.md) separates the encrypted network listeners from private Compose endpoints. The ports below are defaults. Check active mappings after applying overrides. Access to a TLS listener alone does not grant an application role.

## Client ports

| Port | Service | External client |
| --- | --- | --- |
| 3000 | HostUI and registered gateway | HTTPS `/` and `/health`. Use the configured sign-in origin. |
| 5000 | MLflow | HTTPS `/version` and tracking API. Restrict by network. |
| 5432 | PostgreSQL | libpq with `sslmode=verify-full` and trusted roots. Supports SSLRequest and direct TLS negotiation. |
| 6379 | Redis | `rediss://` with certificate verification and the configured password. |
| 7474, 7687 | Neo4j | HTTPS browser and `bolt+s://` driver with native credentials. |
| 8000 | lakeFS | HTTPS web, REST and scoped object requests. |
| 8001 | Pipeline | HTTPS `/health` for readiness. Keep machine credentials private. |
| 8081, 8082 | Spark master and worker | HTTPS monitoring UIs. |
| 8085 | Delta Sharing | HTTPS `/delta-sharing` with recipient authorization. |
| 8088 | Airflow | HTTPS UI and native login. |
| 8089 | Unity Catalog | HTTPS catalog API. |
| 8090 | OpenSharing | HTTPS provider and recipient APIs. Follow the [provider guide](../deploy/opensharing/README.md). |
| 9000, 9001 | RustFS | HTTPS S3 endpoint and `/rustfs/console/` on the console port. Anonymous requests to `/` can return 403. |
| 9092, 19092 | Kafka clients | `security.protocol=SSL` with verified hostnames. Both advertised listeners use the certificate name. |
| 15002 | Spark Connect | HTTP/2 over TLS, for example `sc://omega.example.org:15002/;use_ssl=true`. |

## Gateway contract

[The handler](../deploy/tools/status.py) distinguishes the web and pipeline processes. Use one bearer credential per authenticated request. Registration and internal runtime routes require the separate machine token. The [operator procedure](../deploy/HOSTUI.md) documents approval, lease and role checks.

| Method and path | Access and result |
| --- | --- |
| `GET /api/identity` | Public client metadata or 404 when unavailable. No secret. |
| `POST /v1/registrations` | Runtime load, renew and unload. HTTP 202 means durable acceptance. |
| `GET /v1/workspaces/stack/solutions` or `GET /api/registry` | Current principal, permissions, revision, allowed record IDs, available entries, optional realm subject and an `askScope` digest for authorized AskΩ users. |
| `GET /api/solutions/omega-stack/pipeline.readiness` | Authorized execution after live registration and manifest checks. |
| `GET /v1/workspaces/demo/ask` | [AskΩ](../deploy/ASK_OMEGA.md) agent and document catalog, available settings and account defaults. Requires `ask.use` on this and all chat routes. |
| `POST /v1/workspaces/demo/ask/preferences` | Set the launcher corner or save authorized per-agent options. |
| `POST /v1/workspaces/demo/ask/turns` | Create or continue a conversation with the current document IDs. Recheck access and revision before saving. |
| `GET /v1/workspaces/demo/ask/threads` and `GET /v1/workspaces/demo/ask/threads/{id}` | Current owner's accessible threads or turns, optionally `?before=` the returned cursor. |
| `GET, POST /v1/workspaces/demo/views` | List readable definitions or save an authorized view. |
| `GET, DELETE /v1/workspaces/demo/views/{id}` | Open or remove a view. Deletion checks the submitted version. |
| `POST /v1/workspaces/demo/views/{id}/share` | Owner updates the sharing flag at a specific version. |
| `GET /v1/workspaces/demo/locations` | Authorized location projection from the registered service. |
| `GET /v1/workspaces/demo/runs/R1` and `GET /v1/workspaces/demo/errors` | Run and error projections under current grants. |
| `GET /v1/workspaces/demo/errors/{eventId}/airflow` | Approved task URL when configured and permitted. |
| `GET, POST /v1/workspaces/demo/notifications` | Scoped receipts, opt-in and controlled event replay. |
| `GET /manifest` and `GET /locations` on the pipeline | Machine-only package verification and location data. |

The `omega.lifecycle.v1` and `omega.notifications.v1` topics carry asynchronous events. The browser obtains state through the gateway. Keep the Kafka controller and internal broker addresses off external networks.
