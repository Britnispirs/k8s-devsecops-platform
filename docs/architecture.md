# Architecture Overview

## Runtime Topology

```mermaid
flowchart LR
  User["Client / k6"] -->|"HTTP/HTTPS"| Ingress["ingress-nginx"]
  Ingress -->|"NetworkPolicy: allow :8000"| API["shortlink-api\n(FastAPI, HPA 2-6, PDB)"]
  API -->|"TCP :5432"| PG["PostgreSQL 16\n(StatefulSet + PVC)"]
  API -->|"LPUSH click event :6379"| Redis["Redis 7\n(AOF queue + DLQ)"]
  Worker["shortlink-worker\n(BLMOVE + idempotent write)"] -->|"TCP :6379"| Redis
  Worker -->|"INSERT ON CONFLICT DO NOTHING"| PG
  Prom["Prometheus\n(kube-prometheus-stack)"] -->|"Scrape /metrics"| API
  Prom -->|"Scrape :9100/metrics"| Worker
  Prom --> Alert["Alertmanager"]
  Prom --> Grafana["Grafana Dashboard"]
  API -.->|"JSON stdout"| Loki["Loki"]
  Worker -.->|"JSON stdout"| Loki
```

## GitOps & DevSecOps Flow

```mermaid
flowchart TD
  Dev["git push / PR"] --> CI["GitHub Actions CI\nruff + pytest + hadolint\nhelm lint + kubeconform\nterraform validate + tflint\ngitleaks + trivy config"]
  CI --> Main["Merge to main"]
  Main --> Build["Build multi-stage images\n(non-root UID 10001)"]
  Build --> Scan["Trivy image scan\n(HIGH/CRITICAL gate)"]
  Scan --> SBOM["Syft SPDX SBOM artifact"]
  SBOM --> Push["Push to GHCR"]
  Push --> Sign["Cosign keyless OIDC sign"]
  Sign --> Bump["Bump values-dev.yaml tag"]
  Bump --> Argo["Argo CD App-of-Apps"]
  Argo -->|"auto-sync + prune + selfHeal"| DevEnv["shortlink-dev"]
  Argo -->|"manual approval"| ProdEnv["shortlink-prod"]
```

## Key Design Decisions & Trade-offs

| Decision | Rationale | Trade-off |
| --- | --- | --- |
| `disableDefaultCNI: true` + Calico in `kind` | Default `kindnet` ignores `NetworkPolicy` objects. Installing Calico ensures policies are genuinely enforced locally. | Adds ~40s to cluster bootstrap and slightly higher RAM usage. |
| Separate `api` and `worker` deployments | Redirects stay fast (`302`) and fail open for analytics if Redis hiccups; analytics writes scale and retry independently. | Eventually consistent `click_count` (seconds lag). |
| Per-pod Redis processing key (`BLMOVE`) + `event_id UUID UNIQUE` | Prevents two worker pods from stealing each other's in-flight events during rolling updates; guarantees idempotent `click_count` increments. | Requires periodic monitoring of DLQ / orphaned keys after hard node loss. |
| PreSync migration Job (`shortlink.migrate`) | Schema updates complete before new API/worker pods serve traffic, with idempotent DDL and retry backoff. | Backward-incompatible migrations still require expand/contract discipline. |
| Omitting `spec.replicas` when HPA is enabled + Argo CD `ignoreDifferences` | Prevents GitOps from fighting HPA over replica counts. | Initial replica count is governed by `hpa.minReplicas`. |
| `shortlink-dev` auto-sync vs `shortlink-prod` manual sync | Fast feedback in `dev`, explicit change control in `prod`. | Requires human promotion step for production releases. |
| Non-managed Postgres/Redis in `dev`, CIDR mode in `prod` | Zero cloud cost locally while keeping the Helm chart ready for managed cloud databases (`mode: cidr`). | Local StatefulSets are single-replica (not HA). |
