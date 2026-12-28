# Stack deployment and external TLS

## Choose a topology

For an isolated local trial follow [local startup](../deploy/README.md#local-startup). Stack runs without Factory and can run without Identity. For a registered installation use a recursive Platform checkout with matched `omega-hostui`, `omega-stack` and `omega-identity` revisions. Use the parent Linux TLS helper for Podman. A Kubernetes installation uses [cluster resources](../deploy/k8s/README.md) and its own certificate Secret.

## Prepare a Podman installation

Set up the [registered solution](../deploy/HOSTUI.md#set-up-a-local-installation) and retain the original Compose project name. Back up state and private configuration before any upgrade. For an existing tracking database follow the [MLflow migration procedure](../deploy/README.md#upgrading-mlflow). Keep the tracking server, Skills, memory and credentials independent of Factory.

Generate private settings with `make configure-setup-ci`. Use `./scripts/config-manager edit` to set values appropriate to the installation. The example assumes the standard ports and a certificate for `omega.example.org`.

| Private configuration | Example |
| --- | --- |
| `STACK_BIND_ADDRESS` | `127.0.0.1` |
| `KAFKA_ADVERTISED_HOST`, `KAFKA_VPN_ADVERTISED_HOST` | `omega.example.org` |
| `MLFLOW_SERVER_ALLOWED_HOSTS` | Include `omega.example.org:5000` and required local hosts. |
| `SHARING_FILE_ENDPOINT` | `https://omega.example.org:8000` |
| `OPENSHARING_PUBLIC_URL` | `https://omega.example.org:8090` |
| `OPENSHARING_FILE_ENDPOINT` | `https://omega.example.org:9000` |

Keep `kafka:29092` and private service URLs unchanged. Match the DNS name on both networks. Signed URLs include the host and port. Issue new recipient profiles after an endpoint change. Restrict network access to trusted clients before opening listeners, especially MLflow, Spark Connect and Kafka.

## Start and verify

1. From `omega-stack`, run `make dev` on a new checkout. For a matching existing image set run `podman compose up -d --no-build`. Confirm the five [initialization jobs](../README.md#start-locally) exited successfully. Check service health and HTTP on loopback.
2. From the Platform root ensure the certificate chain and matching private key are readable at `/etc/ssl/certs/<fqdn>.crt` and `.key` or set absolute `TLS_CERT_FILE` and `TLS_KEY_FILE`. Keep the key private, preferably mode 0600. Run the following as the rootless Podman operator.

```sh
export TLS_HOST=omega.example.org
python3 -B deploy/tls/manage.py build
python3 -B deploy/tls/manage.py preview --project stack --host "$TLS_HOST"
python3 -B deploy/tls/manage.py up --project stack --host "$TLS_HOST"
python3 -B deploy/tls/manage.py verify --project stack --host "$TLS_HOST"
```

The default reads Stack mappings through the selected Podman connection and runs the proxy on the host. Add `--native-stack` to the Stack commands for a native Linux backend. Pass repeated `--bind` options for specific interface addresses. By default all active global IPv4 addresses are selected. Preview uses temporary loopback ports. Verify tests the served certificate on each listener.

3. Start Identity with the same hostname, configure its canonical web origin and [install the Stack client](../deploy/HOSTUI.md#connect-omega-identity). Test a viewer and an operator. Keep native administration services behind their own network and authentication controls.
4. Run the [protocol and service checks](TESTING_PLAN.md). For certificate renewal use `preview`, `reload` and `verify` with the same options. Renew the Identity proxy separately.

## Maintenance and recovery

Stop the Stack edge from the parent with `python3 -B deploy/tls/manage.py stop --project stack`, then run `podman compose stop -t 60` in this repository. Retain volumes and record the exact image IDs. Restore the matched deployment, state and configuration before restoring network access. Validate the registry lease, one signed file read and one user’s saved view. Never replace data with a fresh installation to clear an authentication error.

For Kubernetes, the optional TLS renderer creates a private gateway for explicitly selected services. Keep the private `identity.json` mounted with restrictive permissions on the web container only when integrating a separately provisioned realm. The default renderer does not provision a realm or publish an ingress. Test client trust independently of TCP readiness and review all matching namespace policies.
