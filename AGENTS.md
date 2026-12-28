# Stack deployment conventions

Run Stack services as containers. Keep the private service network compatible with current workers, probes, agents and registration leases. Preserve the HostUI, database and artifact volumes during upgrades. Check which Podman machine owns the services.

For an external deployment set `STACK_BIND_ADDRESS=127.0.0.1`. Publish every protocol through the Platform TLS container or an equivalent protocol-aware cluster gateway. Use the host's external `TLS_CERT_FILE` and `TLS_KEY_FILE` read-only at the terminating proxy. Keep keys out of images and out of the guest VM. Do not disable client certificate verification. Set both external Kafka advertised hosts, public links and redirects to the certificate DNS name. Keep `kafka:29092` and other private service addresses unchanged.

When adding a port, update the Platform `deploy/tls/manage.py` catalog, Kubernetes mapping and protocol tests. Exercise real clients after certificate reload and verify that raw network connections cannot reach the backend. Do the same for any dynamically created compute that publishes externally.

Use human OIDC subjects for record ownership. Preserve the separate registration token and package approval. Check for cross-user reads, revoked roles and notification leakage before release. A malformed Identity configuration must never restore shared human tokens. Test the connected and standalone gateways separately. Keep the [code atlas](docs/CODE_ATLAS.md) and [API guide](docs/ENDPOINTS.md) in sync with each route or deployment change.
