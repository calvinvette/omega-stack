# Stack developer quickstart

Use Git, Python 3.11 or later, uv, Make, rootless Podman and a Compose v2 provider. A complete local build requires a sibling `omega-hostui` checkout or `HOSTUI_SOURCE` pointing at it. The web build uses Node 26. Keep the existing project name if reusing any volumes.

## Start with the offline checks

```sh
make install
make quality
```

Read the [code atlas](CODE_ATLAS.md) and [Make reference](MAKEFILE.md). For a new workstation, initialize only missing private settings, review port conflicts and start Compose.

```sh
make configure-setup-ci
./scripts/config-manager status
make dev
podman compose ps -a
```

Keep `.env`, recipient profiles, signed links, backups and resolved Compose output private. Wait for the five setup jobs described in [local startup](../deploy/README.md#local-startup). Open the loopback HostUI demo at `http://127.0.0.1:3000/`. To enable the registered action, use the [package approval and connection instructions](../deploy/HOSTUI.md). For LAN or VPN use start with [external TLS](DEPLOYMENT.md).

## Change a service

1. Update the source, its image inputs and any matching cluster settings. Keep deployment and test configuration separate.
2. Run `make quality` and the relevant [test plan](TESTING_PLAN.md) rows. Inspect the generated cluster manifests in a private scratch directory.
3. For a targeted application rebuild use `make docker-build SERVICES="web pipeline"` followed by `podman compose up -d --no-build web pipeline`. Confirm the actual deployed image IDs.
4. Stop with `podman compose stop -t 60`. `make down` removes containers and networks while retaining named volumes. Avoid volume removal during routine upgrades.
