# Проверки и результаты

[Каталог проектов](../README.md) · [CI/CD](delivery.md) · [Учебный кластер](teaching-cluster.md)

## Iris и Runbook Search

[CI сборки](https://github.com/Ingaleee/itmo-mlops/actions/runs/44912169197) проверяет код, зависимости и опубликованные образы. [Поставка на учебный стенд](https://github.com/Ingaleee/itmo-mlops/actions/runs/44913702769) проверяет Iris, Search staging, production и восстановление после отказа качества в персональном namespace `itmo-student-01`.

| Проверка | Результат |
|---|---|
| Iris | 18 тестов; readiness, три класса и 5 внешних проверок невалидного ввода |
| Search | 37 тестов; API, индекс, оценка качества и корреляция через Gateway |
| Runtime-зависимости | 19 пакетов, 0 известных advisory; OpenTelemetry API 1.45.2 |
| Качество поиска | 8 запросов; MRR@3 = 0.9375, query hit rate@3 = 1.0 |
| Пороги задания | MRR@3 ≥ 0.85, Recall@3 ≥ 0.90 |
| Macro recall@3 | 0.875; отдельная метрика доли найденных релевантных документов |
| Docker Hub | OCI manifests совпадают по SHA-256 с исходными образами, включая SBOM/provenance |
| Deployment | Iris и оба Search доступны; образы закреплены по digest |
| Promotion | Staging и production используют одинаковые image, build revision, index и artifact SHA-256 |
| Reverse-кандидат | Readiness успешен; MRR и query hit rate равны 0; semantic smoke отклоняет релиз |
| Rollback | Восстановлена точная рабочая revision; повторный smoke успешен; история Helm сохранена |
| Финальное состояние | Оба Search используют `normal` и один digest |

`Recall@3` в исходном задании означает долю запросов с релевантным документом в top-3. Macro recall приведён отдельно, чтобы не смешивать определения.

### Доступные API

| Сервис | Интерфейс | Проверяемый ответ |
|---|---|---|
| Iris | [OpenAPI](http://iris.itmo-student-01.mlops.goctf.online/docs) | `/health`, `/predict` |
| Search staging | [OpenAPI](http://search-staging.itmo-student-01.mlops.goctf.online/docs) | `/meta`, `/v1/search` |
| Search production | [OpenAPI](http://search.itmo-student-01.mlops.goctf.online/docs) | `/meta`, `/v1/search` |

Прямой API сохраняет клиентский `X-Request-ID`. Общий Envoy назначает внешний UUID: Gateway-проверка требует его совпадения в заголовке и JSON. Оба пути сохраняют доказательства в `request-ids.json`; настройка общего Gateway не меняется.

Readiness подтверждает загрузку индекса и доступность процесса. Корректность результатов подтверждается отдельными контрольными запросами. Поэтому healthy reverse-кандидат проваливает semantic smoke и вызывает откат.

### Идентификаторы и доказательства

Build revision: `c4605187d09092a527499c8f5147c81b7db31f02`. Поставка использует эту сборку без пересборки.

```text
Iris
docker.io/inga1e/esolovev-iris@sha256:89cfda0d23e193c96b2d2d38338a9896359567f96f81cd71f7267d6582bf9114

Search staging и production
docker.io/inga1e/esolovev-search@sha256:acdae1d4573281058de83eb11c2b98c8e7cc340c13afa2872bf89156732eb5d1

Search index: 1eed508a1515
Artifact SHA-256: 3001846126ae94dd2da4d715f40fe8b178b25cf8eb4dfb2c3e40f5cce05063ed
```

| Отчёт | Что подтверждает |
|---|---|
| [Iris](verification/lab1.json) | HTTP-ответы, образ и credential store |
| [Search](verification/lab2.json) | Качество, promotion, отрицательный контроль и Helm history |
| [Поставка Docker Hub](verification/dockerhub-delivery.json) | Связь сборки, зеркалирования, учебного deployment и отката |
| [Тесты и аудит](verification/ci.json) | 55 тестов и результаты проверки runtime-зависимостей |
| [Ресурсы стенда](verification/teaching-workloads.json) | Снимок собственных Deployment и сохранённого PVC |

Полные artifacts запуска поставки: `dockerhub-staging-and-iris` и `dockerhub-production-and-rollback`. Они содержат `/meta`, Deployment, ответы API, quality reports, отказ кандидата, rollback и Helm history. Исходный CI сохраняет `quality-and-contracts`, `immutable-images` и `local-kubernetes-integration`.

`pass init`, Docker credential helper, login, зашифрованное хранение, authenticated pull и удаление временного credential подтверждены отдельно. В публичные отчёты входят только результаты. Docker Hub credential остаётся в локальном credential store, kubeconfig — в masked Actions secret.

## Knowledge Portal

### GPU ПетрГУ

[Результаты К01–К08](../lab3/DEMO.md#gpu-петргу) · [JSON](verification/lab3-gpu.json) · [Код](https://github.com/Ingaleee/itmo-mlops/commit/103dc879e35abec7fbbdee90e6f348f21f0b935d) · [CI](https://github.com/Ingaleee/itmo-mlops/actions/runs/51337123257)

Проверка из учебного namespace прошла на исходном корпусе. Для каждого вопроса проверены обязательные редакции среди первых пяти карточек, факты, ссылки на фрагменты, модель и фактическое число вызовов. Портал сверяет SHA-256 выбранного контекста до отправки. Проверяющий повторно вычисляет его по ответу. При подмене фрагмента запрос завершается с HTTP 409 до вызова модели.

### Предыдущие запуски CPU и llm7

[Проверка ЛР3 в GitHub Actions](https://github.com/Ingaleee/itmo-mlops/actions/runs/50913233497) привязана к [ревизии 3647342](https://github.com/Ingaleee/itmo-mlops/commit/3647342759b060bece74cb7285f3104b0091a305). Исходный корпус проверяется на учебном стенде и рабочей станции. В CI закрытая запись заменена синтетической.

| Проверка | Результат |
|---|---|
| Контракты и интеграция | 75 тестов, без ошибок и пропусков |
| Исходный корпус, локальный CPU | 8/8 контрольных ответов, 25.9–53.6 с |
| Исходный корпус, отдельный Linux Kubernetes | 8/8 ответов, 36.6–68.8 с; OOM отсутствует |
| Чистый Kubernetes в CI | Пустой PVC, проверка SHA-256 весов и 8/8 CPU-ответов за 30.4–47.1 с каждый |
| Пересоздание Pod | Новый UID; прежний SHA-256 весов; следующий контрольный ответ успешен |
| Очередь и отмена | Активный и ожидающий запросы отменяются; следующий ответ с фильтром прошёл на настоящей модели |
| Fault cloud → настоящий CPU → восстановление | После 429 и quota К04 получает фактически верный CPU-ответ с теми же сообщениями; следующая проба снова cloud. Облачный провайдер синтетический |
| Приватность | В CI используется публичный fixture; исходная закрытая карточка и credentials не публикуются |
| Внешний провайдер | Пять ответов llm7 с источниками. В отдельной проверке Gemma4 вернула quota_exceeded на К04 |
| Обычный запрос во время паузы | [Портал на компьютере и k3d](verification/lab3-hybrid.json). Проверка с сохранённой паузой на исходной базе и [отдельно К01–К08 с имитацией паузы в CI](verification/lab3-kubernetes-ci.json) |
| Учебный Kubernetes, исходный корпус | 8/8 CPU-ответов, 43.4–68.0 с; MCP, очередь, отмена и ответ после пересоздания Pod прошли |

[CPU-приёмка на учебном стенде](https://github.com/Ingaleee/itmo-mlops/actions/runs/45368980625) использует опубликованные Docker Hub images без пересборки. [Отчёт](verification/lab3-teaching.json) сохраняет ответы, точные источники, разные UID Pod, совпавший SHA-256 весов и cgroup: OOM и неожиданных перезапусков нет. ЛР1, ЛР2 и CPU-часть ЛР3 приняты как отдельные результаты. После CPU-проверки третий профиль был остановлен, первые два восстановлены и проверены. Затем принятые Iris и оба Search [остановлены для освобождения квоты](verification/accepted-labs-parked.json): их Pod отсутствуют, Pod templates, Helm-релизы и storage сохранены.

CPU-стек укладывается в лимиты `2200m` и `3712Mi`, ниже фактической квоты `4G`. Он запускается отдельным профилем: совместный запуск всех трёх работ превышает квоту памяти. Ключ llm7 не установлен в учебный кластер, поэтому облачный маршрут там не подтверждён. На загруженном ноутбуке дополнительный фильтрованный запрос может превышать CPU-бюджет и возвращать `search_only`; этот результат не считается успешной генерацией.

[Два маршрута на исходной базе](../lab3/DEMO.md#облако-и-резерв) проверены в отдельных запусках. [Запись ответов llm7](verification/lab3-cloud.json) сохраняет К01–К05 от Gemma-3 и три результата search_only. Текущий профиль gemma4:31b прошёл короткий запрос, а на контрольный К04 получил quota_exceeded и Retry-After 87 599 с. Качество Gemma4 на вопросах базы пока не подтверждено.

Портал восстановил время следующей попытки из локального файла, подготовленного по сохранённому ответу провайдера. [Отчёт запуска с k3d](verification/lab3-hybrid.json) сохраняет ответы CPU и попытки, где ожидание истекло. Для К04 совпал хеш контекста, но при загрузке ноутбука истекло время генерации. Для К06–К08 в разных попытках зафиксированы ответы Ollama с причиной cloud_quota. Ключ остаётся на компьютере. Возврат к внешнему llm7 после снятия ограничения в этом запуске не проверялся.

Повторная [проверка исходящего HTTPS](https://github.com/Ingaleee/itmo-mlops/actions/runs/50892529221) из временного Job не получила ответ от api.llm7.io за 5.3 с, при этом ya.ru вернул HTTP 200 с проверенным TLS. [Сетевой отчёт](verification/lab3-egress.json) не содержит credentials или тел ответов; Job удалён. Это ограничение учебного окружения проверяется отдельно от качества модели и бюджета аккаунта.

Актуальный [локальный аудит приватности](verification/lab3-privacy.json) подтверждает все восемь контекстов, точные редакции, число токенов текущего промпта и исключение опасной цитаты без внешних запросов. Исторические fingerprints рядом с медиа сохраняются как доказательства соответствующего выпуска.

[Отчёт переключения](verification/lab3-failover.json) фиксирует время ответа CPU на К04 после ошибки 429 (46.2 с) и после сигнала quota (14.7 с). Оба раза проверены расчёты, пороги и отсутствие открытого SEV-1. Хеши сообщений для обоих маршрутов совпадают, до переключения выполнена ровно одна попытка. Облачный имитатор успешно принял следующий запрос после паузы.

Отчёты: [локальный CPU](verification/lab3-local.json), [Linux Kubernetes и PVC](verification/lab3-kubernetes-local.json), [полный Kubernetes CI](verification/lab3-kubernetes-ci.json). Команды запуска и переключения профилей — в [RUNBOOK](../lab3/RUNBOOK.md).

## Визуальные материалы

[Iris](../lab1/DEMO.md), [Search](../lab2/DEMO.md) и [Knowledge Portal](../lab3/DEMO.md) содержат реальные снимки и видеообзоры. Источник и проверяемый выпуск указаны в подписях: сохранённый снимок не является мониторингом кластера. [Манифест](media/manifest.json) содержит SHA-256 медиа.

Технические проверки подтверждают указанные ревизии и сценарии. Отметку о приёмке выставляет преподаватель.
