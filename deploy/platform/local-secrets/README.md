# Secrets Management Strategy

Plaintext secrets are **never** committed to Git.

## Local `kind` (`shortlink-dev`)

`scripts/bootstrap-kind.sh` generates ephemeral random credentials at runtime and applies them directly to the cluster without saving them to disk:

- `shortlink-db-secret` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`)
- `shortlink-runtime-secret` (`DATABASE_URL`, `REDIS_URL`, `IP_HASH_SALT`)

## Production Options

Choose one declarative controller in production clusters:

1. **External Secrets Operator (recommended with Yandex Cloud)**
   - Store credentials in Yandex Lockbox (or HashiCorp Vault / AWS Secrets Manager).
   - Sync into Kubernetes Secrets via an `ExternalSecret` custom resource.
2. **Bitnami Sealed Secrets**
   - Encrypt secrets locally with `kubeseal` against the cluster's public certificate.
   - Commit only the `SealedSecret` manifest to GitOps.

### Example `ExternalSecret` (reference only)

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: shortlink-runtime-secret
  namespace: shortlink-prod
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: yandex-lockbox
    kind: ClusterSecretStore
  target:
    name: shortlink-runtime-secret
    creationPolicy: Owner
  data:
    - secretKey: DATABASE_URL
      remoteRef:
        key: shortlink/prod/database-url
    - secretKey: REDIS_URL
      remoteRef:
        key: shortlink/prod/redis-url
    - secretKey: IP_HASH_SALT
      remoteRef:
        key: shortlink/prod/ip-hash-salt
```
