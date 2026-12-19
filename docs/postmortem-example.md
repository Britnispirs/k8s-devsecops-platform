# Chaos Drill & Postmortem Template

This document provides repeatable local resilience experiments you can execute in `kind` and a blameless postmortem template to record real results.

## Repeatable Drills

### Drill 1 — API Pod Kill (Self-Healing & Zero Downtime)
1. Start continuous traffic: `k6 run tests/load/k6-shortlink.js`
2. Kill one API pod: `kubectl -n shortlink-dev delete pod -l app.kubernetes.io/component=api --field-selector=status.phase=Running | head -n 1`
3. Observe: ReplicaSet recreates the pod, `preStop` sleep drains traffic, `http_req_failed` stays low, PDB guarantees `minAvailable: 1`.

### Drill 2 — HPA Scale-Out Under Load
1. Watch HPA: `kubectl -n shortlink-dev get hpa -w`
2. Run `k6` load test (`80` VUs) and observe CPU utilization rising past `65%` target and replica count scaling from `2` up to `5`, then stabilizing back down after `scaleDownStabilizationSeconds`.

### Drill 3 — NetworkPolicy Verification (Calico Enforcement)
1. Launch a temporary pod in `default` namespace (unauthorized source):
   ```bash
   kubectl run net-test --rm -it --image=busybox:1.36 -- wget -T 3 -qO- http://shortlink-api.shortlink-dev.svc.cluster.local/healthz
   ```
2. Expected result: connection **times out / fails** because `default` is not allowed by `shortlink-allow-api-ingress`.

### Drill 4 — GitOps Drift Self-Healing
1. Manually patch a ConfigMap or Deployment label in `shortlink-dev`.
2. Observe Argo CD detecting `OutOfSync` and reverting cluster state back to Git automatically (`selfHeal: true`).

---

## Blameless Postmortem Template

- **Incident Title / Date**: YYYY-MM-DD — ...
- **Severity / Duration**: ...
- **Customer Impact**: ...
- **Detection**: Which alert or check fired first?
- **Timeline (UTC)**:
  - `HH:MM` — ...
- **Root Cause**: ...
- **What Went Well**: ...
- **Action Items**:
  - [ ] ...
