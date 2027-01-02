# Omega Stack code atlas

Stack runs the analysis services and the first registered HostUI solution. It owns its PostgreSQL, object storage, MLflow, memory and event data. Identity and Factory have independent databases. Use the [deployment procedure](DEPLOYMENT.md) for service order, [endpoints](ENDPOINTS.md) for ports and the [test plan](TESTING_PLAN.md) for checks.

## Services and state

![Client connections, service dependencies and storage](diagrams/architecture.png)

[Architecture source](diagrams/architecture.mmd)

Cluster deployments use private Service names. On a workstation the external TLS gateway forwards only known loopback mappings. The figure groups the data services by function. [Service defaults](../deploy/README.md#services-and-defaults) include port translations, independent catalog storage, authentication and startup requirements.

## Build and source map

![Make, configuration, platform renderers and application modules](diagrams/modules.png)

[Module diagram source](diagrams/modules.mmd)

| Responsibility | Source | Change checks |
| --- | --- | --- |
| Private values | [Manifest](../config/config-manifest.json), [manager](../scripts/config-manager) | Generate only missing values. Protect existing keys and backup compatibility. |
| Containers | [Compose](../compose.yml), [local tools](../deploy/local/), [Kubernetes](../deploy/k8s/) | Check both renderings and the Platform TLS catalog. Keep setup jobs idempotent. |
| Gateway and runtime | [Status handler](../deploy/tools/status.py), [registry](../deploy/tools/registry.py) | Maintain the same reviewed digest in the package, approval and HostUI client. |
| AskΩ | [Conversation store](../deploy/tools/ask.py), [policy](../deploy/tools/ask_policy.py), [agent and MCP](../deploy/tools/ask_agent.py) | Check [role grants, configuration and data flow](../deploy/ASK_OMEGA.md). Verify the owner, all source IDs and the agent on every continuation. |
| Individual access | [Identity](../deploy/tools/identity.py), [views](../deploy/tools/workspace.py), [alerts](../deploy/tools/alerts.py) | Exercise owner isolation, revocation, transient failures and retry. |
| Processing | [Airflow DAG](../dags/spark_delta_pipeline.py), [pipeline](../spark_pipelines/) | A smoke run writes Delta data. Use a disposable target. |
| Versioned data | [Branch tool](../deploy/tools/branch.py), [lake](../deploy/tools/lake.py), [optional Neon](../deploy/neon/) | Validate both PostgreSQL and lakeFS state. |
| Sharing | [Delta handler](../deploy/tools/sharing.py), [OpenSharing](../deploy/opensharing/) | Test scoped reads and every recipient-facing storage URL. |
| Agents | [Adapter](../deploy/agents/omega_agent.py), [database initialization](../deploy/tools/agent-init.sql) | Verify consent, expiry, redaction and separate Factory storage. |

## Register and execute

The pipeline owns its heartbeat. A lease, reviewed digest and matching live manifest are all required. The browser requests an action through the gateway. See the [trial](../deploy/HOSTUI.md) for credentials, package approval and replay.

![Durable registration, lease and readiness](diagrams/registration.png)

[Registration source](diagrams/registration.mmd)

## Authorize a person

The active issuer and realm subject determine ownership. A shared role alone cannot select another owner's data. The standalone trial has independent credentials. The connected web gateway rejects shared human tokens.

![Introspection, role and owner checks](diagrams/identity.png)

[Identity source](diagrams/identity.mmd)

## Deliver an issue

The event ID remains stable across retries. The recipient comes from the private gateway state. The recorded inbox is an internal trial destination.

![An unresolved issue reaches the authorized inbox](diagrams/events.png)

[Notification source](diagrams/events.mmd)

## Branch a paired dataset

The [portable checkpoint](../deploy/BRANCHES.md) pairs a logical backup and data commit. Coordinate concurrent writers before capturing either. Neon and managed Lakebase are optional alternatives with their own provisioning and recovery steps.

![Checkpoint and fork a paired dataset](diagrams/branches.png)

[Branching source](diagrams/branches.mmd)

## Trace a tool call and retain approved memory

Use the [agent policy](../deploy/agents/README.md). A trace does not grant consent to store a memory. Tool clients enforce the caller’s scope and use a dedicated database role. Gortex synchronization and Hindsight Local Memory remain future integrations.

![Redacted spans and independently consented memory](diagrams/agents.png)

[Agent source](diagrams/agents.mmd)

Run `make quality` and the relevant live checks from the [Make reference](MAKEFILE.md). Keep diagram sources, rendered PNGs and the [progress record](../PROGRESS.md) together in the same change.
