# Запуск Knowledge Portal

[Описание](README.md) · [Ресурсы кластера](../docs/teaching-cluster.md)

## Вход и проверка на стенде

В namespace **itmo-student-01** портал принимает токен через **POST /api/login** в теле JSON `{"token":"<токен портала>"}`. Сохраните cookie **portal_session** из ответа и вызовите **POST /api/ask** в той же сессии. Заголовок Authorization и параметр token у /api/ask не используются.

| Для чего | Kubernetes Secret | Ключ | Переменная в контейнере |
|---|---|---|---|
| Вход в портал | **knowledge-service** | **portal-token** | PORTAL_ACCESS_TOKEN |
| Портал → MCP | knowledge-service | mcp-token | MCP_SERVICE_TOKEN |
| Портал → GPU ПетрГУ | **knowledge-petrsu** | **api-key** | PETRSU_API_KEY |

### Проверка К01 одной командой

Выполните блок в Bash на машине с kubectl и доступом к учебному кластеру. Нужен доступ к pods/exec в своём namespace. Команда работает в запущенном портале, читает токен внутри контейнера и не печатает токен или cookie. Ключ ПетрГУ использует только backend.

```bash
kubectl -n itmo-student-01 exec -i deployment/knowledge-portal -- python - <<'PY'
import os
import httpx

question = {
    "query": "Сколько активных подписчиков помещается в закрытый канал сейчас? Влияют ли непринятые приглашения?",
    "statuses": ["Действует"],
    "private": False,
}
headers = {"X-Expected-Context-SHA256": "fbfb3cc1db456bc4826589efe0ae2841176197f047cc423e27d7cbc2450c9841"}
with httpx.Client(base_url="http://127.0.0.1:8000", timeout=220, trust_env=False) as portal:
    login = portal.post("/api/login", json={"token": os.environ["PORTAL_ACCESS_TOKEN"]})
    login.raise_for_status()
    result = portal.post("/api/ask", json=question, headers=headers)
    result.raise_for_status()
    data = result.json()
    print({k: data[k] for k in ("mode", "provider", "model", "reason", "calls", "latency_ms")})
    print(data["answer"])
    if not data["answer"] or data["mode"] == "search_only":
        raise SystemExit("Нет ответа модели")
PY
```

Для К01 ожидается лимит 5000 активных подписчиков. Непринятые приглашения места не занимают. Заголовок фиксирует [проверенный контекст К01](../docs/verification/lab3-privacy.json). При изменении контекста сервер вернёт 409 до вызова модели.

| Сценарий | Что проверить в ответе |
|---|---|
| Обычный запрос, ключ действует, лимит свободен | mode=cloud, provider=petrsu, model=assistant-fast, calls.cloud=1, calls.local=0 |
| Резерв при трёх уже отправленных запросах за минуту | При private=False следующий запрос получает mode=local, provider=ollama, reason=cloud_rpm_limit, calls.cloud=0, calls.local=1 |
| Проверка CPU без обращения в ПетрГУ | Поменяйте private на True. Ожидаются mode=local, reason=private_context, calls.local=1. Это проверяет CPU отдельно от переключения |

[Результаты переключения ПетрГУ → Ollama → ПетрГУ](DEMO.md#переключение-с-петргу-на-ollama) включают время и число вызовов для каждого запроса.

Для автоматического перехода на CPU нужны три готовых Deployment - knowledge-portal, kb-mcp и llm-local. После освобождения лимита следующий обычный запрос снова может уйти в ПетрГУ. При истёкшем ключе обновите knowledge-petrsu и перезапустите knowledge-portal, чтобы контейнер прочитал новое значение. Не публикуйте значения секретов и cookie.

## Подготовка

Python 3.12, отдельное окружение, `pip install -r requirements-dev.txt`. Команды выполняются из `lab3`:

```bash
python model/fetch_tokenizer.py
python model/fetch_model.py --directory /private/models
python scripts/inspect_corpus.py /private/corpus.json
python scripts/check_privacy.py /private/corpus.json
```

Перед E2E пересчитывайте evidence/privacy.json проверяемой версией кода. Одинаковые отрывки при разных инструкциях могут давать разное число токенов. [Текущий аудит](../docs/verification/lab3-privacy.json) относится к последнему порталу. Для закреплённого образа на учебном стенде сохранён [аудит той версии](../docs/verification/lab3-teaching-privacy.json). У К06 изменился только текст инструкции, набор источников совпадает.

GGUF требует около 2,5 ГБ свободного места без runtime. Файл сохраняется под content-addressed именем; повторный запуск сверяет SHA-256 и использует существующие веса. Не включайте их в публичный build context. Fingerprints — в [runtime.json](model/runtime.json).

CPU-контейнер переносит бинарный файл и библиотеки из закреплённого официального Ollama, исключая GPU payload и AMX backend. На CPU с AMX этот backend перепаковывает веса и превысил лимит 3 ГиБ в чистом CI. Остальные официальные CPU-варианты сохраняют автоматический выбор инструкций. Веса и корпус доставляются отдельно.

## Локальные сервисы

Создайте два случайных токена не короче 24 символов: MCP и вход в портал. Храните их и ключ llm7 вне Git. Значения задавайте в окружении backend, не вставляя в отчёт или историю команд.

| Переменная | Назначение |
|---|---|
| KB_CORPUS | Исходный корпус при старте MCP |
| KB_DATABASE | SQLite snapshot, default artifacts/knowledge.db |
| MCP_SERVICE_TOKEN | Общий секрет portal → MCP |
| PORTAL_ACCESS_TOKEN | Вход пользователя |
| MCP_URL | Например http://127.0.0.1:18080/mcp |
| LLM7_API_KEY | Бесплатный API token, только backend |
| CLOUD_MODEL | gemma4:31b в профиле Kubernetes и в scripts/hybrid.py. При ручном запуске укажите модель явно |
| CLOUD_QUOTA_CODES | Учебный профиль: quota_exceeded, подтверждённый ответом llm7.io |
| CLOUD_QUOTA_FILE | Необязательный файл одного локального процесса. Хранит только момент следующей разрешённой попытки после ошибки квоты |
| MCP_TIMEOUT_SECONDS | Допустимо 1–15 с. Внутри кластера 2 с, через локальный проброс 10 с |
| LOCAL_BASE_URL | Например http://127.0.0.1:11440/v1 |
| LOCAL_MODEL | line-local |
| LOCAL_BUDGET_SECONDS | CPU вместе с очередью. В кластере 105 с, на рабочей станции через проброс 360 с. Допустимо 15–360 с |

```bash
python -m uvicorn app.mcp_server:create_app --factory --host 127.0.0.1 --port 18080 --no-access-log
python -m uvicorn app.portal:create_app --factory --host 127.0.0.1 --port 18081 --no-access-log
```

Запустите Ollama с одним параллельным слотом, CPU и контекстом 2048. Импортируйте [Modelfile](model/Modelfile), подставив локальное расположение проверенного GGUF вместо `/weights/blobs/...`. Портал: http://127.0.0.1:18081; токен вводится в форме, не в URL.

## Портал на компьютере

Если из Pod недоступен llm7, запустите [backend на рабочей станции](scripts/hybrid.py). Ключ остаётся на компьютере. Браузер работает с локальным порталом, backend напрямую вызывает llm7 и через два проброса на 127.0.0.1 обращается к сервисам Kubernetes. Скрипт не изменяет ресурсы кластера.

Нужны готовые kb-mcp и llm-local в namespace itmo-student-01, исходный проиндексированный корпус, загруженная модель line-local, kubectl и локальный токенизатор. Сервисный токен должен соответствовать kb-mcp. Вход в портал защищает другой токен. Укажите отдельные пути к файлам вне Git. Файл состояния квоты создаёт сам backend при подтверждённой ошибке. Каталог для него должен существовать.

Пример для PowerShell из каталога lab3 в активном окружении Python. Папка private в примере содержит только локальные настройки и ключи.

```powershell
$private = Join-Path $HOME 'private'
$config = Join-Path $private 'local.kubeconfig'
$profileArgs = @(
  '--kubeconfig', $config,
  '--mcp-token', (Join-Path $private 'mcp.token'),
  '--portal-token', (Join-Path $private 'portal.token'),
  '--cloud-key', (Join-Path $private 'llm7.token'),
  '--quota-file', (Join-Path $private 'llm7-quota.json')
)
kubectl --kubeconfig $config -n itmo-student-01 get deploy,svc
python scripts/hybrid.py @profileArgs
```

Откройте http://127.0.0.1:18081, войдите и задайте К04 без приватного режима. После демонстрации нажмите Ctrl+C. Для автоматической проверки выберите **одну** команду по состоянию квоты. Используйте тот же файл состояния и один процесс портала на профиль.

| Когда запускать | Команда из каталога lab3 | Критерий |
|---|---|---|
| После паузы, при доступном бесплатном лимите | `python scripts/hybrid.py @profileArgs --check cloud --cases K04 --output evidence/llm7.json` | Ровно одна попытка llm7, ответ cloud с числами и источниками |
| Во время подтверждённой паузы | `python scripts/hybrid.py @profileArgs --check quota --cases K04 K06 K07 K08 --output evidence/quota.json` | По одному вызову CPU на вопрос, причина cloud_quota, ноль вызовов llm7 |

Проверка с параметром quota не создаёт искусственную ошибку. При отсутствии сохранённой паузы или слишком близком её окончании скрипт останавливается до запуска портала. Проверка cloud во время паузы также завершается сразу. Платные модели и модели без JSON исключаются при выборе через каталог. Каталог не гарантирует остаток токенов.

В режиме проверки скрипт использует свободный локальный порт, сверяет документы и контекст с [аудитом исходного корпуса](../docs/verification/lab3-privacy.json) и завершает оба проброса. Для другого корпуса передайте его аудит через --privacy-audit. Отчёт считается успешным только при коде выхода 0 и наличии всех запрошенных ответов. Ограничение ожидания backend составляет 385 с на рабочей станции и 122 с в учебном профиле.

В [CI](scripts/ci_integration.sh) для нового процесса создаются тестовая пауза и фиктивный ключ. К01–К08 отправляются без приватного режима. Каждому вопросу соответствует один вызов Ollama. Проверка отклонит лишнюю попытку, обращение к облаку, неверную версию источника и выдачу одних документов вместо ответа. В артефакте knowledge-cpu-kubernetes результаты этого этапа находятся в kubernetes/simulated-pause.json.

Для остановки завершайте только процессы лабораторной. Веса и SQLite можно сохранить. Общий Docker Desktop и другие проекты перезапускать не требуется.

## Kubernetes

Профиль — itmo-student-01. Kubeconfig указывается явно; глобальный context не меняется.

Для CPU-приёмки установленного профиля доступен ручной workflow [ЛР3 — CPU-приёмка на стенде](../.github/workflows/lab3-teaching.yml). Он использует уже настроенный `KUBE_CONFIG_B64`, проверяет Docker Hub mirrors по точным SHA-256, временно останавливает только собственные Iris/Search и запускает HTTP-проверки внутри Pod портала. Затем проверяет восемь ответов, очередь, отмену и сохранность весов после пересоздания Pod; восстанавливает прежние replicas и сохраняет `knowledge-teaching-cpu` artifact.

Закрытый корпус и сервисные токены уже находятся в namespace. Workflow не считывает их в runner: тест входит в портал с токеном из существующего окружения того же Pod. Наружу сохраняются только результаты открытых контрольных вопросов и диагностика ресурсов. Облачный ключ этому workflow не передаётся. Общая concurrency group сериализует его с поставкой первых двух работ.

| Deployment | CPU requests / limits | Memory requests / limits |
|---|---|---|
| llm-local | 1000m / 1800m | 2560Mi / 3200Mi, с ПетрГУ 2048Mi / 3200Mi |
| kb-mcp | 100m / 200m | 128Mi / 256Mi |
| knowledge-portal | 100m / 200m | 128Mi / 256Mi, с ПетрГУ 128Mi / 320Mi |
| Всего | 1200m / 2200m | 2816Mi / 3712Mi, с ПетрГУ 2304Mi / 3776Mi |

Сумма ниже quota 2600m / 4G. Полные профили всех лабораторных одновременно не помещаются в память квоты. Принятые ЛР1/2 оставляются с replicas=0; шаблоны, Helm history и storage сохраняются. Ручной [workflow освобождения квоты](../.github/workflows/park-accepted-labs.yml) проверяет отсутствие их Pod. CPU acceptance временно сохраняет и восстанавливает фактическое исходное число реплик, включая ноль. После демонстрации остановите профиль ЛР3, если постоянная работа не требуется. Namespace, квота и чужие ресурсы не удаляются.

1. Получите knowledge-images.json из workflow **Knowledge Portal**. Адреса должны содержать digest. На учебном стенде используется Docker Hub mirror: перед установкой сверяются исходный и зеркальный OCI manifest. Конкретные проверенные ссылки — в [отчёте CI](../docs/verification/lab3-kubernetes-ci.json).
2. Установите корпус и credentials напрямую с локального компьютера:

```bash
python scripts/prepare_secrets.py --kubeconfig /private/student.kubeconfig \
  --corpus /private/corpus.json --mcp-token /private/mcp.token \
  --portal-token /private/portal.token
```

Перед облачным запуском проверьте [живой каталог](https://api.llm7.io/v1/models): конкретная модель должна поддерживать JSON и не иметь `usage_based_only: true`. Gemma-3 стала paid-only, Codestral отсутствует в актуальном каталоге. В профиле выбрана gemma4:31b с подходящими флагами каталога; короткая генерация прошла, полный RAG пока получил ошибку квоты. Каталог не гарантирует бесплатный бюджет аккаунта. [Отчёт облачного маршрута](../docs/verification/lab3-cloud.json) сохраняет эту границу; качество нового профиля нельзя выводить из старых ответов другой модели.

Для облачного профиля после разрешения на передачу ключа добавьте `--cloud-key /private/llm7.token`. CPU-профиль работает без него. Наличие credentials не заменяет доступность HTTPS до llm7 из Pod и доступный бюджет аккаунта.

3. Проверьте admission, затем повторите с `--apply` для установки:

```bash
python scripts/deploy.py --kubeconfig /private/student.kubeconfig \
  --app-image docker.io/inga1e/esolovev-knowledge@sha256:FULL_DIGEST \
  --ollama-image docker.io/inga1e/esolovev-ollama-cpu@sha256:FULL_DIGEST
```

PVC knowledge-models хранит веса и manifest Ollama. Init containers проверяют SHA, регистрируют модель и проверяют её чтение до read-only монтажа в основном контейнере. OLLAMA_NOPRUNE предотвращает удаление ещё не зарегистрированного GGUF при первом старте. MCP получает корпус из Secret и строит индекс. Recreate не требует дополнительного Pod.

Startup probe [предзагружает модель](https://docs.ollama.com/faq#how-can-i-preload-a-model-into-ollama-to-get-faster-response-times) до готовности Pod. Базовый профиль удерживает модель в памяти. В профиле ПетрГУ Ollama выгружает модель через 90 с бездействия и загружает с тома при следующем обращении к CPU. Pod остаётся запущенным. Во время генерации потребление может превышать запрос 2048Mi вплоть до лимита 3200Mi. LLAMA_ARG_CACHE_RAM=0 отключает кеш завершённых промптов. Контекст активного запроса составляет 2048 токенов.

4. Откройте портал через localhost:

```bash
kubectl --kubeconfig /private/student.kubeconfig -n itmo-student-01 \
  port-forward --address=127.0.0.1 service/knowledge-portal 18081:8000
```

5. Выполните MCP probe через временный port-forward и E2E каждого настоящего провайдера. Пересоздайте собственный Pod модели, дождитесь readiness и повторите генерацию. Снимите ресурсы в idle и под нагрузкой. Одних probes недостаточно.

`python scripts/verify_runtime.py --portal-token-file /private/portal.token --output evidence/runtime.json` проверяет настоящую CPU-очередь: одно активное место, одно ожидающее, отказ третьему запросу, отмену обоих и следующий ответ на К01 с фильтром по подразделу. Для него требуется уже готовая модель; облачные запросы не выполняются.

Публичный HTTP Gateway для закрытой базы не создаётся. Для внешней публикации нужен TLS-профиль и проверка доступа.

## GPU ПетрГУ

Штатный провайдер портала — llm7. Профиль `--provider petrsu` переключает только backend на совместимый API ПетрГУ. В кластере по-прежнему работают MCP и резервная Ollama на CPU. Отдельный GPU в namespace не требуется.

1. Сохраните действующий ключ в отдельном файле без переноса строки. Загрузите его с доверенного компьютера в свой namespace. Секрет читает только контейнер портала.

   ```bash
   kubectl --kubeconfig /private/student.kubeconfig -n itmo-student-01 \
     create secret generic knowledge-petrsu --from-file=api-key=/private/petrsu.token
   ```

2. Для ручного развёртывания добавьте `--provider petrsu` к команде deploy.py выше. Дождитесь готовности трёх Pod и откройте локальный port-forward. Пересчитайте аудит исходной базы той же версией кода.

   ```bash
   python scripts/check_privacy.py /private/corpus.json
   python scripts/verify_portal.py --route cloud --expected-provider petrsu \
     --expected-model assistant-fast --min-interval 22 \
     --portal-token-file /private/portal.token --output evidence/remote.json
   ```

3. Для автоматической проверки вместо ручного развёртывания запустите [учебный workflow](../.github/workflows/lab3-teaching.yml) из main. Укажите номер успешного запуска Knowledge Portal в `ci_run_id`, реестр с идентичными OCI-манифестами и `verify_petrsu=true`. До запуска все три Deployment ЛР3 должны существовать с нулём реплик. В конце восстанавливается исходное число реплик всех шести Deployment. Том с весами сохраняется.

Если профиль ПетрГУ уже установлен, для отдельной сдачи GPU выберите `verify_petrsu=true` и `gpu_only=true`. Эта проверка сверяет digest установленных образов, поднимает только MCP и портал, проверяет восемь ответов и возвращает реплики к нулю. Артефакт `knowledge-teaching-gpu` содержит ответы и результат восстановления. Ollama остаётся остановленной. Сценарий резерва проверяется в полном CI с настоящей CPU-моделью.

Для К01–К08 проверяются модель, провайдер, факты, ссылки на требуемые редакции и ровно один удалённый вызов без локального. Перед генерацией портал сравнивает выбранные фрагменты с проверенным SHA-256. При расхождении возвращает HTTP 409 до вызова модели. Отчёт содержит маршруты и ссылки без текстов документов.

Лимит профиля — три вызова за скользящую минуту в одном экземпляре портала. При HTTP 429 запрос получает ответ от CPU, срок паузы определяется Retry-After. Такой результат не проходит проверку GPU. После истечения временного ключа для нового запуска нужен действующий ключ.

## Диагностика

| Симптом | Действие |
|---|---|
| ImagePullBackOff | Events собственного Pod: DNS, TLS, registry, digest; токен приложения не исправляет сеть узла |
| MCP 401 / 403 | Сервисные токены и допустимый Origin; Authorization не выводить |
| Tool error | Проверить ID и точную version, не подменять текущей |
| search_only | reason и request_id, контекст, модель, очередь и provider errors |
| Rate limit | Одна попытка, пауза Retry-After, затем одна проба |
| Медленный CPU | Фактические RAM, CPU, prompt tokens и latency |

Fault-provider `testing/cloud_mock.py` запускается только изолированно с mock-key-not-secret. Настоящий API token ему не передаётся. У llm7.io подтверждён HTTP 429 с `error.type=insufficient_quota`, `error.code=quota_exceeded` и `Retry-After`. Профиль явно задаёт этот код через `CLOUD_QUOTA_CODES`; неизвестный 429 остаётся ограничением частоты. Пауза берётся из заголовка, без него quota использует 30 минут. Не расходуйте бесплатный бюджет намеренно и не подключайте платный тариф ради теста.

CI дополнительно запускает `scripts/verify_real_failover.py`: настоящий MCP и Ollama работают в изолированном Kubernetes, отдельный портал и облачный имитатор — на loopback runner. После 429 и quota запрос К04 получает фактически верный ответ от CPU. Проверка сравнивает хеши сообщений на обеих границах вызова, единственность облачной попытки, неизменность контекста и возврат в cloud после восстановления. В отчёте явно указано, что cloud синтетический: он не подтверждает доступ к llm7.

Для повторения в изолированном окружении с синтетическим корпусом подготовьте loopback port-forward MCP и Ollama, затем выполните:

```bash
python scripts/verify_real_failover.py \
  --local-base-url http://127.0.0.1:18083/v1 \
  --mcp-url http://127.0.0.1:18080/mcp \
  --mcp-token-file /private/mcp.token \
  --portal-token-file /private/portal.token \
  --output evidence/real-cpu-failover.json
```

Исходящий HTTPS проверяет [диагностика доступа к llm7](../.github/workflows/lab3-egress.yml). Временный Job с лимитом 100m/64Mi запускается без ключей, документов и ServiceAccount token. После сохранения статуса, класса ошибки и задержки Job удаляется. Ошибка соединения блокирует вызов из Pod. В этом случае доступен [локальный запуск портала](#портал-на-компьютере).

| Workflow | Что означает успешный запуск |
|---|---|
| ЛР3 — CPU-приёмка на стенде | Пройдены CPU-контроли, очередь, отмена, пересоздание Pod и восстановление первых двух работ |
| Диагностика — ЛР3: ресурсы стенда | Получены состояние Deployment/Pod и числовые счётчики ресурсов |
| Диагностика — ЛР3: HTTPS к llm7 | Публичный каталог llm7 доступен из namespace по HTTPS |

Доступность HTTPS позволяет перейти к облачным запросам; полный RAG-маршрут с действующим бюджетом и качественными ответами требует отдельного подтверждения.
