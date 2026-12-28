# Stack progress

## 2026-12-28

### Completed

- Connected the registered HostUI solution to Keycloak. The gateway checks active sessions, role and audience. User state follows the issuer and persistent UUID across linked providers.
- Kept independent machine registration and the standalone trial. Closed the shared human token path on connected gateways and restricted public sign-in discovery to the two allowed native origins for CORS.
- Restarted 17 long-running Stack containers with existing volumes. Confirmed a linked user could execute readiness and recover a private query and notification. A second operator had no access to that query.
- Verified the 19 published TLS ports, PostgreSQL, Redis, both Kafka listeners, Bolt, Spark Connect, signed sharing and independent MLflow 3.19.0 Skills, traces and memory. The quality suite passed 39 Stack tests and four agent tests.
- Added the [code atlas](docs/CODE_ATLAS.md), [operator guide](docs/DEPLOYMENT.md) and [test plan](docs/TESTING_PLAN.md).

### In progress

The integrated development deployment uses one gateway replica. Kubernetes manifests and optional TLS routes have separate validation gates.

### Blockers

A worker cluster with storage and a network policy provider is required for end-to-end Kubernetes rollout testing. The local Podman deployment operates independently.

### Next

Rehearse restoration of matched data and object-store backups. Keep Gortex synchronization and Hindsight Local Memory behind the consent and isolation policy described in [agent integration](deploy/agents/README.md).
