# Runbook: High Error Rate / High Latency

Triggered by: `ShortLinkHighErrorRate` (> 5% HTTP 5xx for 3m) or `ShortLinkHighLatencyP95` (> 500ms for 5m).

## 1. Triage

```bash
kubectl -n shortlink-dev get pods,hpa,events --sort-by=.lastTimestamp
kubectl -n shortlink-dev logs -l app.kubernetes.io/component=api --tail=100
```

## 2. Common Causes & Checks

- **Recent rollout regression**:
  ```bash
  kubectl -n shortlink-dev rollout history deployment/shortlink-api
  ```
  If errors started right after an image bump, revert the GitOps tag commit in Git (or roll back in Argo CD).
- **Database saturation / downtime**: check `shortlink-api` `/readyz` response and PostgreSQL pod status (see `db-connection-failure.md`).
- **Traffic spike / HPA lag**: check `kubectl -n shortlink-dev get hpa` and pod CPU throttling in Grafana.

## 3. Mitigation

1. Roll back to the previous known-good revision in Git so Argo CD reconciles cleanly (avoid leaving manual `kubectl edit` drift).
2. Confirm 5xx ratio returns below 1% and p95 latency stabilizes in Grafana.
3. Capture timeline and root cause in a postmortem.
