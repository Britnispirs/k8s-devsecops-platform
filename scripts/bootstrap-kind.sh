#!/usr/bin/env bash
set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-shortlink-platform}"
CALICO_VERSION="${CALICO_VERSION:-v3.29.2}"
INGRESS_NGINX_VERSION="${INGRESS_NGINX_VERSION:-controller-v1.12.1}"
ARGOCD_VERSION="${ARGOCD_VERSION:-v2.14.2}"
INSTALL_OBSERVABILITY="${INSTALL_OBSERVABILITY:-true}"
INSTALL_ARGOCD="${INSTALL_ARGOCD:-true}"

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: required command '$1' is not installed." >&2
    exit 1
  fi
}

for cmd in docker kind kubectl helm openssl; do
  require_cmd "$cmd"
done

if kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  echo "kind cluster '${CLUSTER_NAME}' already exists."
else
  echo "Creating kind cluster '${CLUSTER_NAME}'..."
  kind create cluster --config deploy/kind/cluster.yaml
fi

echo "Installing Calico CNI (enforces Kubernetes NetworkPolicies)..."
kubectl apply -f "https://raw.githubusercontent.com/projectcalico/calico/${CALICO_VERSION}/manifests/calico.yaml"
kubectl -n kube-system rollout status daemonset/calico-node --timeout=240s
kubectl -n kube-system rollout status deployment/calico-kube-controllers --timeout=180s

echo "Installing ingress-nginx..."
kubectl apply -f "https://raw.githubusercontent.com/kubernetes/ingress-nginx/${INGRESS_NGINX_VERSION}/deploy/static/provider/kind/deploy.yaml"
kubectl -n ingress-nginx wait --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller --timeout=180s

echo "Applying namespaces (Pod Security Standards: restricted) and quotas..."
kubectl apply -f deploy/platform/namespaces.yaml

echo "Generating ephemeral runtime secrets for shortlink-dev (not stored in Git)..."
PG_PASSWORD="$(openssl rand -hex 16)"
IP_SALT="$(openssl rand -hex 24)"

kubectl -n shortlink-dev create secret generic shortlink-db-secret \
  --from-literal=POSTGRES_USER=shortlink \
  --from-literal=POSTGRES_PASSWORD="${PG_PASSWORD}" \
  --from-literal=POSTGRES_DB=shortlink \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl -n shortlink-dev create secret generic shortlink-runtime-secret \
  --from-literal=DATABASE_URL="postgresql://shortlink:${PG_PASSWORD}@postgres:5432/shortlink" \
  --from-literal=REDIS_URL="redis://redis:6379/0" \
  --from-literal=IP_HASH_SALT="${IP_SALT}" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "Deploying local PostgreSQL & Redis (with NetworkPolicies)..."
kubectl apply -k deploy/platform/postgres-redis
kubectl -n shortlink-dev rollout status statefulset/postgres --timeout=180s
kubectl -n shortlink-dev rollout status statefulset/redis --timeout=120s

if [[ "${INSTALL_OBSERVABILITY}" == "true" ]]; then
  echo "Installing kube-prometheus-stack & Loki in 'monitoring' namespace..."
  helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
  helm repo add grafana https://grafana.github.io/helm-charts >/dev/null 2>&1 || true
  helm repo update >/dev/null

  helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
    --namespace monitoring \
    -f deploy/platform/observability/kube-prometheus-values.yaml \
    --wait --timeout 5m

  helm upgrade --install loki grafana/loki \
    --namespace monitoring \
    -f deploy/platform/observability/loki-values.yaml \
    --wait --timeout 5m

  kubectl -n monitoring create configmap shortlink-grafana-dashboard \
    --from-file=shortlink-overview.json=deploy/platform/observability/grafana-dashboard-shortlink.json \
    --dry-run=client -o yaml \
    | kubectl label --local -f - grafana_dashboard="1" -o yaml \
    | kubectl apply -f -
fi

if [[ "${INSTALL_ARGOCD}" == "true" ]]; then
  echo "Installing Argo CD..."
  kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
  kubectl apply -n argocd -f "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml"
  kubectl -n argocd rollout status deployment/argocd-server --timeout=240s
  kubectl apply -f deploy/platform/argocd/project.yaml
fi

echo "Bootstrap complete! Run 'make load-images && make deploy' to start ShortLink."
