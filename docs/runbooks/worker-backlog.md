# Runbook: Worker Queue Backlog / DLQ Non-Empty

Triggered by: `ShortLinkWorkerBacklog` (`shortlink_worker_queue_depth > 100` for 5m) or `ShortLinkWorkerDLQNonEmpty` (`shortlink_worker_dlq_depth > 0`).

## 1. Triage

```bash
kubectl -n shortlink-dev get pods -l app.kubernetes.io/component=worker
kubectl -n shortlink-dev logs -l app.kubernetes.io/component=worker --tail=100
kubectl -n shortlink-dev exec statefulset/redis -- redis-cli LLEN shortlink:clicks
kubectl -n shortlink-dev exec statefulset/redis -- redis-cli LLEN shortlink:clicks:dlq
```

## 2. Diagnose

- **Worker unavailable / CrashLooping**: check `describe pod`, `last_loop_timestamp` metric, and `/readyz`.
- **PostgreSQL slow or unreachable**: inspect worker JSON logs for DB connection errors.
- **Poison message in DLQ**: inspect the head item safely without deleting:
  ```bash
  kubectl -n shortlink-dev exec statefulset/redis -- redis-cli LRANGE shortlink:clicks:dlq 0 2
  ```

## 3. Remediation

- If PostgreSQL recovered and backlog is valid, scale workers temporarily (`replicaCount` bump in GitOps; safe thanks to per-pod processing keys and idempotent `event_id` writes).
- After fixing the root cause of DLQ messages, replay only validated payloads and clear processed entries.
