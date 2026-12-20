# ShortLink

Небольшой сервис сокращения ссылок с асинхронным подсчётом кликов, завёрнутый в Kubernetes.
Делал проект, чтобы нормально попрактиковаться с Helm, Argo CD, сетевыми политиками, мониторингом, Terraform и проверками безопасности в CI.

## Как устроено

Внутри два Python-сервиса, база и очередь:

- `api` (FastAPI) создаёт ссылки, отдаёт редиректы и кидает события о кликах в Redis.
- `worker` забирает события из Redis и пишет их в PostgreSQL.
- `migrate` — отдельная Job, которая накатывает схему перед стартом.

Деплоится всё через Helm-чарт в `deploy/charts/shortlink` с отдельными конфигами для `dev` и `prod`. Сверху настроены Argo CD, Prometheus с Grafana, Loki, локальный кластер на `kind` с Calico и шаблон под Yandex Cloud на Terraform.

## Запуск локально

Нужны `docker`, `kind`, `kubectl`, `helm`, `openssl` и `python3`.

```bash
make up           # поднимает kind, Calico, ingress-nginx, Postgres, Redis, мониторинг и Argo CD
make load-images  # собирает образы и загружает их в кластер
make deploy       # ставит Helm-чарт в shortlink-dev
make verify       # прогоняет проверку: healthz, создание ссылки, редирект, клик в воркере
```

Если мониторинг и Argo CD не нужны:

```bash
INSTALL_OBSERVABILITY=false INSTALL_ARGOCD=false make up
```

Ещё из полезного:

```bash
make test                  # юнит-тесты Python
make lint                  # ruff и helm lint
make tf-validate           # проверка Terraform
make load-test             # нагрузочный тест на k6
make port-forward-grafana  # открыть Grafana на localhost:3000
make port-forward-argocd   # открыть Argo CD на localhost:8443
make down                  # удалить кластер
```

## Что проверяется в CI

При пуше и PR запускается GitHub Actions:

- линт и тесты приложения (`ruff`, `pytest`);
- проверка Dockerfile (`hadolint`), Helm-чарта, манифестов (`kubeconform`) и Terraform (`validate`, `tflint`);
- поиск секретов (`gitleaks`) и проверка конфигов (`trivy`).

Отдельный workflow при изменениях в `app/` собирает образы, сканирует их Trivy, сохраняет SBOM, пушит в GHCR, подписывает через Cosign и обновляет тег для `dev`.

## Папки

- `app/` — API, воркер, миграции, тесты и Dockerfile
- `deploy/charts/shortlink/` — Helm-чарт и values для dev/prod
- `deploy/kind/` — конфиг локального кластера
- `deploy/platform/` — неймспейсы, локальные Postgres/Redis, Argo CD, мониторинг
- `infra/terraform/` — Yandex Cloud Managed Kubernetes
- `scripts/` — скрипты поднятия, проверки и удаления кластера
- `tests/load/` — нагрузочный скрипт k6
- `docs/` — подробнее про архитектуру, безопасность и разборы сбоев

## Дополнительно

- [Архитектура](docs/architecture.md)
- [Безопасность](docs/security.md)
- [Секреты](deploy/platform/local-secrets/README.md)
- [Runbooks](docs/runbooks/) и [сценарии проверок](docs/postmortem-example.md)

Лицензия — [MIT](LICENSE).
