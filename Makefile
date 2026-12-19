.DEFAULT_GOAL := help
CLUSTER_NAME ?= shortlink-platform
NAMESPACE ?= shortlink-dev
IMAGE_TAG ?= 0.1.0
API_IMAGE ?= ghcr.io/britnispirs/shortlink-api:$(IMAGE_TAG)
WORKER_IMAGE ?= ghcr.io/britnispirs/shortlink-worker:$(IMAGE_TAG)

.PHONY: help up down build load-images deploy argocd-apply verify test lint helm-lint tf-validate load-test port-forward-grafana port-forward-argocd

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'

up: ## Bootstrap kind cluster with Calico, ingress-nginx, Postgres/Redis, monitoring, Argo CD
	chmod +x scripts/*.sh
	./scripts/bootstrap-kind.sh

down: ## Delete local kind cluster
	./scripts/teardown-kind.sh

build: ## Build hardened API and worker Docker images locally
	docker build -f app/Dockerfile.api -t $(API_IMAGE) app
	docker build -f app/Dockerfile.worker -t $(WORKER_IMAGE) app

load-images: build ## Build and load images into kind cluster
	kind load docker-image $(API_IMAGE) --name $(CLUSTER_NAME)
	kind load docker-image $(WORKER_IMAGE) --name $(CLUSTER_NAME)

deploy: ## Deploy ShortLink Helm chart to shortlink-dev (with ServiceMonitor/PrometheusRule)
	helm upgrade --install shortlink deploy/charts/shortlink \
		--namespace $(NAMESPACE) \
		-f deploy/charts/shortlink/values.yaml \
		-f deploy/charts/shortlink/values-dev.yaml \
		--set api.image.tag=$(IMAGE_TAG) \
		--set worker.image.tag=$(IMAGE_TAG) \
		--set monitoring.serviceMonitor.enabled=true \
		--set monitoring.prometheusRule.enabled=true \
		--wait --timeout 3m

argocd-apply: ## Apply Argo CD App-of-Apps root application
	kubectl apply -f deploy/platform/argocd/project.yaml
	kubectl apply -f deploy/platform/argocd/root-app.yaml

verify: ## Run end-to-end smoke checks against the cluster
	./scripts/verify-cluster.sh

test: ## Run Python unit tests
	cd app && PYTHONPATH=src pytest -v

lint: ## Run ruff linter and Helm lint
	cd app && ruff check src tests
	$(MAKE) helm-lint

helm-lint: ## Lint and template Helm chart for dev and prod values
	helm lint deploy/charts/shortlink -f deploy/charts/shortlink/values-dev.yaml --strict
	helm lint deploy/charts/shortlink -f deploy/charts/shortlink/values-prod.yaml --strict

tf-validate: ## Format-check and validate Terraform module (no backend)
	cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false && terraform validate

load-test: ## Run k6 ramp-up load test against ingress
	k6 run tests/load/k6-shortlink.js

port-forward-grafana: ## Forward Grafana UI to http://127.0.0.1:3000
	kubectl -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80

port-forward-argocd: ## Forward Argo CD UI to https://127.0.0.1:8443
	kubectl -n argocd port-forward svc/argocd-server 8443:443
