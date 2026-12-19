# ShortLink — Kubernetes DevSecOps & GitOps Platform

![CI](https://github.com/Britnispirs/k8s-devsecops-platform/actions/workflows/ci.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Kubernetes](https://img.shields.io/badge/Kubernetes-1.30-326CE5?logo=kubernetes&logoColor=white)
![Helm](https://img.shields.io/badge/Helm-3-0F1689?logo=helm&logoColor=white)
![Argo CD](https://img.shields.io/badge/GitOps-Argo%20CD-EF7B4D?logo=argo&logoColor=white)
![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform&logoColor=white)

> Production-style Kubernetes platform wrapping a real microservice (**URL Shortener + Async Click Analytics**) with **Helm**, **GitOps (Argo CD)**, **Pod Security Standards (`restricted`)**, **Calico NetworkPolicies**, **Observability (Prometheus + Grafana + Loki)**, **Terraform (Yandex Cloud)**, and a **DevSecOps supply-chain pipeline (Gitleaks, Hadolint, Trivy, Syft SBOM, Cosign)**.

Портфолио-проект уровня мини-прода для демонстрации практических навыков **DevOps / DevSecOps / Kubernetes**: вместо учебного `nginx.yaml` — цельная платформа, которую можно поднять локально в `kind` одной командой и развернуть в Yandex Cloud через Terraform + GitOps.

## Архитектура

```mermaid
flowchart LR
  User["Client / k6"] -->|"HTTP/HTTPS"| Ingress["ingress-nginx"]
  Ingress -->|"NetworkPolicy :8000"| API["shortlink-api\n(FastAPI, HPA, PDB)"]
  API -->|"TCP :5432"| PG["PostgreSQL 16\n(StatefulSet + PVC)"]
  API -->|"LPUSH :6379"| Redis["Redis 7\n(AOF Queue + DLQ)"]
  Worker["shortlink-worker\n(BLMOVE + idempotent SQL)"] -->|"TCP :6379"| Redis
  Worker -->|"INSERT ON CONFLICT DO NOTHING"| PG
  Prom["Prometheus"] -->|"Scrape /metrics"| API
  Prom -->|"Scrape :9100/metrics"| Worker
  Prom --> Grafana["Grafana + Alertmanager"]
  API -.->|"JSON stdout"| Loki["Loki"]
  Worker -.->|"JSON stdout"| Loki
```

Подробнее о потоке GitOps, DevSecOps-конвейере и инженерных компромиссах — в [docs/architecture.md](docs/architecture.md).

## Что внутри

| Направление | Реализация |
| --- | --- |
| **Приложение** | FastAPI API (`POST /api/v1/links`, `GET /{code}`, `GET /api/v1/links/{code}/stats`, `DELETE`, `/healthz`, `/readyz`, `/metrics`) + отдельный async-воркер (`BLMOVE`, per-pod processing queue, retries + DLQ, идемпотентный `event_id UUID UNIQUE`, graceful `SIGTERM`) + PreSync Job миграций. |
| **Kubernetes & Helm** | Чарт `deploy/charts/shortlink` с `values-dev.yaml` и `values-prod.yaml`, RollingUpdate (`maxUnavailable: 0`), `preStop` sleep, `startup`/`readiness`/`liveness` probes, `requests`/`limits`, `HPA (autoscaling/v2)`, `PDB`, `topologySpreadConstraints`, `checksum/config`. |
| **GitOps (Argo CD)** | App-of-Apps (`deploy/platform/argocd/`), ограниченный `AppProject`, `shortlink-dev` с `automated` + `prune` + `selfHeal`, `shortlink-prod` с ручным апрувом, `ignoreDifferences` для HPA. |
| **Security / DevSecOps** | Namespace с `pod-security.kubernetes.io/enforce: restricted`, non-root UID `10001`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`, default-deny `NetworkPolicy` (реально работает благодаря **Calico** вместо `kindnet`), HTTP security headers, строгая валидация URL (защита от `javascript:`/`data:`/CRLF/userinfo), солёное хеширование IP, никаких секретов в Git. |
| **Supply-chain CI/CD** | `ci.yml`: `ruff`, `pytest`, `hadolint`, `helm lint --strict`, `kubeconform`, `terraform fmt/validate`, `tflint`, **Gitleaks**, **Trivy config**. `build-release.yml`: сборка multi-stage образов → **Trivy image gate** → **Syft SPDX SBOM** → push в GHCR → **Cosign keyless OIDC sign** → обновление тега для GitOps `dev`. |
| **Observability** | Структурированные JSON-логи с `X-Request-ID`, Prometheus-метрики без взрыва кардинальности (`route` template), `ServiceMonitor`, `PrometheusRule` (5 алертов со ссылками на runbooks), готовый дашборд [grafana-dashboard-shortlink.json](deploy/platform/observability/grafana-dashboard-shortlink.json), лёгкие values для `kube-prometheus-stack` и `Loki`. |
| **IaC (Terraform)** | `infra/terraform/`: VPC, private subnet с NAT Gateway (для egress приватных нод), Security Group, KMS `AES_256` для шифрования Secrets, раздельные IAM Service Accounts, Yandex Container Registry, Managed Kubernetes (`CALICO`), autoscaled Node Group. |
| **Операционка** | Нагрузочный тест [k6-shortlink.js](tests/load/k6-shortlink.js), 3 runbook’а ([high-error-rate](docs/runbooks/high-error-rate.md), [worker-backlog](docs/runbooks/worker-backlog.md), [db-connection-failure](docs/runbooks/db-connection-failure.md)) и сценарии chaos-учений в [postmortem-example.md](docs/postmortem-example.md). |

## Быстрый старт (локально в `kind`)

Необходимые инструменты: `docker`, `kind`, `kubectl`, `helm`, `openssl`, `python3` (опционально: `k6`, `terraform`, `tflint`, `trivy`).

```bash
# 1. Поднять kind (1 control-plane + 2 workers, Calico, ingress-nginx, Postgres/Redis, Prometheus/Grafana/Loki, Argo CD)
make up

# (опционально, без monitoring и Argo CD для быстрого теста)
# INSTALL_OBSERVABILITY=false INSTALL_ARGOCD=false make up

# 2. Собрать образы и загрузить их в kind
make load-images

# 3. Задеплоить ShortLink через Helm (с ServiceMonitor и PrometheusRule)
make deploy

# 4. Прогнать сквозную smoke-проверку: healthz/readyz -> POST -> 302 redirect -> async worker -> click_count -> DELETE
make verify
```

### Полезные команды

```bash
make test                  # Unit-тесты Python (без внешней БД и Redis)
make lint                  # ruff + helm lint --strict (dev и prod)
make tf-validate           # terraform fmt -check + init -backend=false + validate
make load-test             # Нагрузочный тест k6 (до 80 VU) для проверки HPA и p95
make port-forward-grafana  # http://127.0.0.1:3000
make port-forward-argocd   # https://127.0.0.1:8443
make down                  # Удалить локальный кластер kind
```

## Структура репозитория

```text
.
├── .github/workflows/          # ci.yml, build-release.yml (+ dependabot.yml)
├── app/                        # FastAPI API, async worker, migrate.py, Dockerfiles, pytest
├── deploy/
│   ├── charts/shortlink/       # Helm-чарт + values-dev.yaml / values-prod.yaml
│   ├── kind/                   # Конфиг кластера (disableDefaultCNI: true)
│   └── platform/               # Namespaces (PSS restricted), Postgres/Redis, Argo CD, Observability
├── docs/                       # architecture.md, security.md, runbooks/, postmortem-example.md
├── infra/terraform/            # Yandex Cloud Managed Kubernetes IaC
├── scripts/                    # bootstrap-kind.sh, verify-cluster.sh, teardown-kind.sh
├── tests/load/                 # k6 нагрузочный скрипт
└── Makefile
```

## Документация

- [Архитектура и компромиссы](docs/architecture.md)
- [Модель угроз, PSS, NetworkPolicy и проверка подписи Cosign](docs/security.md)
- [Управление секретами (dev vs External Secrets / Sealed Secrets)](deploy/platform/local-secrets/README.md)
- [Runbooks](docs/runbooks/) и [Chaos-сценарии / Postmortem](docs/postmortem-example.md)

## Лицензия

[MIT](LICENSE)
