# Эксплуатация систем машинного обучения

![MLOps Labs — классификация, поиск и RAG](docs/assets/cover.svg)

[![Iris & Search CI](https://github.com/Ingaleee/itmo-mlops/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/Ingaleee/itmo-mlops/actions/workflows/ci-cd.yml)
[![Teaching delivery](https://github.com/Ingaleee/itmo-mlops/actions/workflows/teaching-deploy.yml/badge.svg)](https://github.com/Ingaleee/itmo-mlops/actions/workflows/teaching-deploy.yml)
[![Knowledge Portal CI](https://github.com/Ingaleee/itmo-mlops/actions/workflows/lab3.yml/badge.svg)](https://github.com/Ingaleee/itmo-mlops/actions/workflows/lab3.yml)
[![Knowledge Portal · учебный Kubernetes](https://github.com/Ingaleee/itmo-mlops/actions/workflows/lab3-teaching.yml/badge.svg)](https://github.com/Ingaleee/itmo-mlops/actions/workflows/lab3-teaching.yml)

Практические проекты MLOps: классификация Iris, поиск по инженерной базе знаний и RAG-портал с MCP и CPU-моделью. В каждом проекте есть приложение, воспроизводимая сборка, Kubernetes-профиль и доказательства работы.

**[Лабораторные](#лабораторные)** · **[Результаты проверок](docs/validation.md)** · **[Запуск](docs/development.md)** · **[CI/CD](docs/delivery.md)** · **[Скриншоты и видео](docs/media/README.md)**

## Лабораторные

| № | Проект | Что проверено | Материалы |
|:--:|---|---|---|
| **01** | **[Iris Classifier](lab1/README.md)**<br>Модель → HTTP API → Kubernetes | 18 тестов, три класса, валидация ввода и учебный deployment | [Условия](lab1/ASSIGNMENT.md) · [Галерея](lab1/DEMO.md) · [Отчёт](docs/verification/lab1.json) |
| **02** | **[Runbook Search](lab2/README.md)**<br>Retrieval → quality gate → promotion | 37 тестов, MRR@3 = 0.9375, один digest в staging/production и настоящий rollback | [Условия](lab2/ASSIGNMENT.md) · [Галерея](lab2/DEMO.md) · [Отчёт](docs/verification/lab2.json) |
| **03** | **[Knowledge Portal](lab3/README.md)**<br>MCP → RAG → GPU / CPU | К01–К08 через GPU ПетрГУ и Ollama CPU. Отдельно проверены llm7, переключение при сбое и возврат после паузы | [GPU](lab3/DEMO.md#gpu-петргу) · [Учебный запуск](https://github.com/Ingaleee/itmo-mlops/actions/runs/51350313745) · [Ответы и источники](docs/verification/lab3-gpu-teaching.json) · [Галерея](lab3/DEMO.md#видеообзор) |

**[Проверить ЛР3 на стенде](lab3/RUNBOOK.md#вход-и-проверка-на-стенде)** · Вход через knowledge-service / portal-token. Пример выполняет вход и запрос К01 в одной сессии. [Результаты по восьми вопросам](lab3/DEMO.md#gpu-петргу) содержат маршрут, число вызовов, время генерации и ссылки на разделы документов.

## Посмотреть реализацию

| Iris Classifier | Runbook Search | Knowledge Portal |
|:--:|:--:|:--:|
| [![Iris: ответ API](docs/media/lab1/setosa.jpg)](lab1/DEMO.md) | [![Search: проверка качества](docs/media/lab2/quality-normal.jpg)](lab2/DEMO.md) | [![RAG: ответ CPU-модели](docs/media/lab3/local-answer.jpg)](lab3/DEMO.md) |
| [API, модель и доставка](lab1/DEMO.md) | [Поиск, promotion и rollback](lab2/DEMO.md) | [Портал, источники и CPU](lab3/DEMO.md) |

Галереи содержат **37 реальных скриншотов и 5 видеообзоров**. У каждого материала указаны источник и проверяемый результат; SHA-256 сохранены в [манифесте](docs/media/manifest.json).

## Проверить результат

| Проверка | Доказательство |
|---|---|
| Iris и Search на учебном стенде | [Pipeline поставки](https://github.com/Ingaleee/itmo-mlops/actions/runs/44913702769) · [Отчёт о deployment и rollback](docs/verification/dockerhub-delivery.json) |
| Knowledge Portal на CPU, исходный корпус | [Pipeline приёмки](https://github.com/Ingaleee/itmo-mlops/actions/runs/45368980625) · [Ответы, ресурсы и сохранность весов](docs/verification/lab3-teaching.json) |
| Внешний llm7 и резервный маршрут на рабочей станции | [Ответы Gemma-3](docs/verification/lab3-cloud.json) · [Проверка с сохранённой паузой llm7](docs/verification/lab3-hybrid.json) |
| Ошибка облачного имитатора → Ollama CPU → восстановление | [Pipeline проверки](https://github.com/Ingaleee/itmo-mlops/actions/runs/50913233497) · [Сравнение контекста и числа вызовов](docs/verification/lab3-failover.json) |
| Все подтверждённые результаты | [Проверки проекта](docs/validation.md) · [Машинный статус](docs/verification/current-delivery.json) |

Принятые Iris и оба Search остановлены для освобождения квоты ЛР3: replicas равны нулю, Pod templates, Helm-релизы и хранилища сохранены. [Отчёт остановки](docs/verification/accepted-labs-parked.json) относится к текущему профилю; снимки и отчёты поставки сохраняют результаты предыдущих запусков. Доступ к закрытому порталу ЛР3 — через localhost port-forward.

## Запустить и разобраться

1. **Подготовить окружение:** [Python, Docker и инструменты](docs/development.md). Каждая лабораторная использует отдельное Python-окружение.
2. **Запустить проект:** команды находятся в README выбранной лабораторной; у [Knowledge Portal есть отдельный runbook](lab3/RUNBOOK.md).
3. **Повторить поставку:** [образы, registry, Kubernetes и rollback](docs/delivery.md), [ресурсы и профили учебного кластера](docs/teaching-cluster.md).

## Устройство репозитория

```text
lab1/                   Iris: модель, API, тесты, Docker и Kubernetes
lab2/                   Search: индекс, API, quality gate и Helm
lab3/                   Knowledge Portal: MCP, RAG, Ollama, UI и Kubernetes
.github/workflows/      Сборка, проверки и доставка
scripts/                Общие инструменты CI/CD
docs/
  development.md        Подготовка окружения
  delivery.md           Поставка и восстановление
  validation.md         Подтверждённые результаты
  verification/         Краткие машинные отчёты
  media/                Снимки, видео и их источники
  lab-template.md       Шаблон следующей лабораторной
```

Каждый `labN/` — самостоятельный проект: **README** описывает реализацию, **ASSIGNMENT** сохраняет условия, **DEMO** показывает результаты. Новая работа добавляется по [единому шаблону](docs/lab-template.md); общая навигация остаётся компактной.

## Инженерные решения

- Модели, индексы и образы идентифицируются по версии и SHA-256; между staging и production продвигается одна сборка.
- Контракт API, качество модели и работоспособность установленного релиза проверяются отдельно.
- Production имеет подтверждение; отказ качества вызывает проверенный rollback.
- Контейнеры работают без root, с лимитами ресурсов и read-only filesystem.
- Закрытый корпус, крупные веса и credentials доставляются отдельно от публичного кода и образов.
- Версии зависимостей, базовых образов и GitHub Actions закреплены; результаты связаны с конкретными pipeline.
