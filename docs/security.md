# Security Model & Controls

## Defense-in-Depth Summary

| Layer | Control | Implementation |
| --- | --- | --- |
| Source Code | Secret leak prevention | Gitleaks in CI (`.gitleaks.toml`) |
| Application | Input & redirect validation | Strict `http`/`https`-only URL check; blocks `javascript:`, `data:`, `file:`, control chars, embedded credentials; reserved short codes blocked |
| Application | SQL injection & privacy | Parameterized `psycopg3` queries everywhere; client IPs stored only as salted SHA-256 prefix |
| Application | HTTP hardening headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`; `/docs` disabled in `prod` |
| Container | Minimal attack surface | Multi-stage `python:3.12-slim`, no compiler/tooling in runtime image, pinned `requirements.txt`, `hadolint` in CI |
| Container | Supply-chain integrity | Trivy image scan (`HIGH`/`CRITICAL` gate), Syft SPDX SBOM artifact, Cosign keyless OIDC image signing |
| Kubernetes Pod | Pod Security Standards | `shortlink-dev` and `shortlink-prod` enforce `pod-security.kubernetes.io/enforce: restricted` |
| Kubernetes Pod | Runtime container context | `runAsNonRoot: true`, numeric UID/GID `10001`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false` |
| Kubernetes Network | Least-privilege egress/ingress | Default-deny `NetworkPolicy` for app & data plane; explicit rules for DNS, Ingress, Prometheus, Postgres `:5432`, Redis `:6379` (enforced by Calico) |
| Kubernetes Access | RBAC & GitOps isolation | Dedicated ServiceAccount without API permissions; optional read-only `observer` Role; restricted Argo CD `AppProject` |
| Cloud IaC | Encryption & network isolation | Yandex Cloud private nodes (`nat = false` + NAT Gateway), restricted API CIDRs, KMS `AES_256` Secrets encryption at rest, separate control-plane & node service accounts |

## NetworkPolicy Matrix (`shortlink-dev`)

| Source | Destination | Port | Allowed |
| --- | --- | --- | --- |
| `ingress-nginx` namespace | `shortlink-api` | TCP `8000` | Yes |
| `monitoring` namespace | `shortlink-api` | TCP `8000` | Yes |
| `monitoring` namespace | `shortlink-worker` | TCP `9100` | Yes |
| `shortlink-*` pods | `kube-system` (`kube-dns`) | UDP/TCP `53` | Yes |
| `shortlink-*` pods | `postgres` | TCP `5432` | Yes |
| `shortlink-*` pods | `redis` | TCP `6379` | Yes |
| Any other pod / namespace | `shortlink-*`, `postgres`, `redis` | Any | **Denied** |

## Intentional Dev-vs-Prod Boundaries

1. **Redis authentication**: local `shortlink-dev` Redis relies on `NetworkPolicy` isolation inside `kind`. In production, use Managed Redis with TLS (`rediss://...`) and authentication enabled via External Secrets / Yandex Lockbox.
2. **Ingress TLS**: disabled in local `kind` (`http://shortlink.local`); enabled in `values-prod.yaml` with `cert-manager` annotations and `ssl-redirect: "true"`.
3. **Secrets controller**: local bootstrap creates ephemeral random Kubernetes Secrets in memory via `scripts/bootstrap-kind.sh`. Production should use External Secrets Operator (or Sealed Secrets).

## Verifying Image Signatures

```bash
cosign verify \
  --certificate-identity-regexp="https://github.com/Britnispirs/k8s-devsecops-platform/.*" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  ghcr.io/britnispirs/shortlink-api:latest
```
