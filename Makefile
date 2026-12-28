.DEFAULT_GOAL := help
CONFIG_SCRIPT ?= ./scripts/config-manager
CONTAINER_ENGINE ?= podman
export CONTAINER_ENGINE
PY := .venv/bin/python
SRC := deploy/agents deploy/tools scripts/verify-agents deploy/local/build.py deploy/opensharing/start.py deploy/k8s/render.py tests scripts/config-manager scripts/verify-sharing scripts/verify-opensharing dags
.PHONY: help install configure-init configure-setup configure-setup-ci configure-status configure-edit configure-update dev docker-run docker-build docker-tag docker-push docker-build-push deploy-image deploy render test test-cov lint lint-fix format type-check quality clean down verify-sharing verify-agents

help: ## List commands
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z0-9_-]+:.*##/ {printf "  %-23s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
install: ## Install development tools with uv
	uv venv --allow-existing --python 3.12 .venv
	uv pip install --python $(PY) -r requirements-dev.txt
configure-init: ## Generate missing credentials and defaults
	$(CONFIG_SCRIPT) init
configure-setup: ## Review configuration interactively
	$(CONFIG_SCRIPT) init --interactive
configure-setup-ci: configure-init configure-status ## Initialize and validate configuration
configure-status: ## Check required variables
	$(CONFIG_SCRIPT) status
configure-edit: ## Open the local environment in EDITOR
	$(CONFIG_SCRIPT) edit
configure-update: ## Update KEY using VALUE
	@test -n "$$KEY" && test -n "$$VALUE"
	@$(CONFIG_SCRIPT) update -k "$$KEY" -v "$$VALUE"
dev: configure-init ## Start the local stack
	sh deploy/local/stack.sh up
down: ## Stop services while keeping volumes
	sh deploy/local/stack.sh down
docker-build: ## Build local images with the selected engine
	python3 deploy/local/build.py $(SERVICES)
docker-run: dev ## Build and start containers
docker-tag: ## Tag images for REGISTRY
	sh deploy/k8s/images.sh tag
docker-push: docker-tag ## Publish previously built images
	sh deploy/k8s/images.sh push
docker-build-push: docker-build ## Build, tag and publish images
	$(MAKE) docker-push
deploy-image: docker-build-push ## Publish all cluster images
render: ## Print Kubernetes manifests for REGISTRY
	@$(PY) deploy/k8s/render.py --registry "$${REGISTRY:?set REGISTRY}"
deploy: ## Apply to KUBE_CONTEXT and NAMESPACE using REGISTRY
	bash deploy/k8s/apply.sh
test: ## Check branch, sharing and deployment contracts
	$(PY) -m unittest discover -s tests -v
	$(PY) -m unittest discover -s deploy/agents -v
test-cov: ## Measure test coverage
	uv run --no-project --with coverage --python $(PY) --with-requirements requirements-dev.txt coverage run -m unittest discover -s tests
lint: ## Check Python syntax, imports and shell scripts
	.venv/bin/ruff check --isolated --select E9,F $(SRC)
	@for f in deploy/local/*.sh deploy/k8s/*.sh deploy/airflow-init.sh; do bash -n "$$f" || exit 1; done
lint-fix: ## Apply safe lint fixes
	.venv/bin/ruff check --isolated --select E9,F --fix $(SRC)
format: ## Format Python sources
	.venv/bin/ruff format $(SRC)
type-check: ## Type check the Kubernetes renderer
	uvx --with types-PyYAML mypy deploy/k8s/render.py
quality: lint test ## Run fast checks
verify-agents: configure-status ## Check Skills Registry, tool spans and isolated memory on the running stack
	python3 scripts/verify-agents
verify-sharing: ## Read the live table with the Delta Sharing client
	$(PY) scripts/verify-sharing
clean: ## Clear local test caches
	rm -rf .ruff_cache .coverage tests/__pycache__ deploy/agents/__pycache__ deploy/tools/__pycache__ deploy/k8s/__pycache__
