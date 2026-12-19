#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${NAMESPACE:-shortlink-dev}"
BASE_URL="${BASE_URL:-http://127.0.0.1}"
HOST_HEADER="${HOST_HEADER:-shortlink.local}"

echo "==> Checking pods, HPA, PDB, Ingress, NetworkPolicies in ${NAMESPACE}"
kubectl -n "${NAMESPACE}" get pods,svc,ingress,hpa,pdb,networkpolicy

echo "==> Verifying PSS restricted container securityContext"
kubectl -n "${NAMESPACE}" get pods -l app.kubernetes.io/part-of=shortlink \
  -o jsonpath='{range .items[*]}{.metadata.name}{"  runAsNonRoot="}{.spec.securityContext.runAsNonRoot}{"  readOnlyRootFS="}{.spec.containers[0].securityContext.readOnlyRootFilesystem}{"\n"}{end}'

echo "==> Checking /healthz and /readyz via Ingress"
curl -fsS -H "Host: ${HOST_HEADER}" "${BASE_URL}/healthz" && echo
curl -fsS -H "Host: ${HOST_HEADER}" "${BASE_URL}/readyz" && echo

CODE="smoke-$(date +%s)"
echo "==> Creating short link '${CODE}'"
curl -fsS -X POST "${BASE_URL}/api/v1/links" \
  -H "Host: ${HOST_HEADER}" \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://kubernetes.io/docs/\",\"custom_code\":\"${CODE}\"}" && echo

echo "==> Triggering redirect"
STATUS=$(curl -sS -o /dev/null -w "%{http_code}" -H "Host: ${HOST_HEADER}" "${BASE_URL}/${CODE}")
echo "Redirect HTTP status: ${STATUS}"
if [[ "${STATUS}" != "302" ]]; then
  echo "ERROR: expected 302 redirect, got ${STATUS}" >&2
  exit 1
fi

echo "==> Waiting for async worker to persist click event"
CLICKS=0
for _ in $(seq 1 15); do
  CLICKS=$(curl -fsS -H "Host: ${HOST_HEADER}" "${BASE_URL}/api/v1/links/${CODE}/stats" \
    | python3 -c "import sys, json; print(json.load(sys.stdin)['click_count'])")
  if [[ "${CLICKS}" -ge 1 ]]; then
    break
  fi
  sleep 1
done

echo "Recorded clicks: ${CLICKS}"
if [[ "${CLICKS}" -lt 1 ]]; then
  echo "ERROR: worker did not record click event in time." >&2
  exit 1
fi

echo "==> Cleaning up smoke-test link"
curl -fsS -X DELETE -H "Host: ${HOST_HEADER}" "${BASE_URL}/api/v1/links/${CODE}"

echo "ALL SMOKE CHECKS PASSED."
