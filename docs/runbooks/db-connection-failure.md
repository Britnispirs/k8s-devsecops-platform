# Runbook: Pod CrashLoop / Database Connection Failure

Triggered by: `ShortLinkPodCrashLooping` (>= 3 restarts in 15m) or failing `/readyz` checks.

## 1. Inspect Failing Pod & Dependencies

```bash
kubectl -n shortlink-dev describe pod -l app.kubernetes.io/part-of=shortlink
kubectl -n shortlink-dev logs -l app.kubernetes.io/part-of=shortlink --previous --tail=100
kubectl -n shortlink-dev get statefulset,pvc,networkpolicy
```

## 2. Checklist

- **Secret mismatch**: verify `shortlink-runtime-secret` keys (`DATABASE_URL`, `REDIS_URL`, `IP_HASH_SALT`) exist in the namespace.
- **Migration Job failure**: check `kubectl -n shortlink-dev get jobs` and logs of the latest `shortlink-migrate-*` pod.
- **NetworkPolicy block**: confirm `postgres` and `redis` carry labels `app.kubernetes.io/name: postgres` / `redis` and Calico pods in `kube-system` are healthy.
- **OOMKilled**: check `lastState.terminated.reason` and tune `resources.limits.memory`.
- **PVC / Disk pressure**: `kubectl -n shortlink-dev get pvc` and check PostgreSQL logs.

## 3. Recovery

Once root cause is resolved via Git/secret rotation, verify `/readyz` returns HTTP `200` and rerun `./scripts/verify-cluster.sh`.
