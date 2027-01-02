# Stack test plan

## Before starting services

Run `make install` then `make quality`. The [workflow](../.github/workflows/verify.yml) also builds the standalone pipeline, checks the packaged manifest, validates configuration and Kubernetes rendering and exercises an isolated OpenSharing provider. Never point the sample table writer at production storage.

| Area | Reproducible checks |
| --- | --- |
| Approval and lease | [Registry](../tests/test_registry.py), [settings](../tests/test_registration_settings.py) and [trial](../deploy/HOSTUI.md#verify-the-trial). Exercise load, duplicate, renewal, expiry and a mismatched digest. |
| Authentication and ownership | [Claims](../tests/test_identity.py), [gateway](../tests/test_oidc_gateway.py) and [inbox](../tests/test_alerts.py). Verify wrong audience, expired session, two operators, missing role, invalid configuration, separate machine credentials and allowed native origins. |
| Data services | [Stack tests](../tests/test_stack.py), [OpenSharing](../tests/test_opensharing.py) and [optional Neon](../tests/test_neon.py). Check initialization on new and retained state separately. |
| AskΩ | [Agent fixtures](../tests/test_ask_agent.py) exercise HTTP agents, two MCP servers, tool selection and citations. [Gateway tests](../tests/test_oidc_gateway.py) check account isolation, stale revisions, access changes and invalid overrides. Run the Platform container test to reopen a saved conversation after gateway replacement. |
| Agent policy | [Client tests](../deploy/agents/test_omega_agent.py) cover consent, redaction, retention, scope and nested calls. |

## Running installation

1. Check `podman compose ps -a`. Confirm successful completion of all setup jobs and probe endpoints without a container health check. Record volumes, revisions and image IDs before restart.
2. Run `make verify-sharing` and `make verify-agents`. Confirm a recipient download follows an encrypted signed URL, a draft Skill can be retrieved, nested spans are redacted and a memory cannot be read outside its scope. Confirm deletion.
3. Use the [HostUI walkthrough](../deploy/HOSTUI.md) to register and execute the pipeline. Check a saved query and one duplicate replay. Restart without deleting volumes and reopen through another linked provider. Confirm a second operator cannot read the original private view. Repeat with no connected Identity in an isolated token fixture.
4. Run the Platform TLS verification and a real client check for each [transport](ENDPOINTS.md). Use a verified SQL query, authenticated Redis PING, both Kafka metadata listeners, a Bolt query, Spark Connect SQL and the relevant HTTPS paths. Check for hostname mismatches, plaintext acceptance and redirects to internal addresses. Reject unapproved ports.
5. For cluster changes, validate the [rendered resources](../deploy/k8s/README.md#prepare) and use a server dry run. On a worker cluster also verify storage, namespace policy enforcement and actual client traffic. A server dry run alone cannot establish runtime behavior.

Keep logs, mail, signed URLs, database snapshots and browser recordings private. Remove only isolated test identities and data. Preserve the development accounts and the trial registration.
