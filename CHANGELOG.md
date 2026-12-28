# Changelog

## Unreleased

### 2026-12-28

- Added optional Omega Identity sign-in to the Stack gateway, individual ownership of saved views and inbox state, and audience and session validation. Retained private registration and standalone token-based trials.
- Enabled public client discovery for the two supported Capacitor origins. Connected deployments reject shared operator and viewer tokens.
- Updated analysis tracking to MLflow 3.19.0 with a dedicated PostgreSQL memory role, scoped retention, nested tool spans, Skills verification and an upgrade procedure.
- Documented [external TLS](docs/DEPLOYMENT.md), [client routes](docs/ENDPOINTS.md), [Kubernetes](deploy/k8s/README.md), [code structure](docs/CODE_ATLAS.md) and [verification](docs/TESTING_PLAN.md).
