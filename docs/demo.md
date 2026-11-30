# Демонстрация покупки и подтверждений корректности

Команда `STAGE5_PROJECT=hdls-stage5-vm python3 scripts/demo_stage5.py` проходит один покупательский сценарий через настоящий Java API, PostgreSQL, OpenSearch, RabbitMQ и учебный платёжный провайдер. Она не запускает k6, часовой тест, fault injection или новое восстановление.

Скрипт требует уже инициализированный стек с профилем `demo`. Он использует синтетического buyer-997 и SKU 99989, очищает только корзину этого покупателя через API, создаёт один заказ и продаёт одну единицу товара. При повторном запуске появится новый демонстрационный заказ. Остальные данные и тома сохраняются.

## Запуск

На Mac после сборки образов:

```bash
export STAGE5_PROJECT=hdls-stage5-verify
python3 scripts/init_stage5.py
python3 scripts/demo_stage5.py
```

На подготовленной офлайн-ВМ из `/root/hlds`:

```bash
export STAGE5_PROJECT=hdls-stage5-vm
python3 scripts/init_stage5.py
python3 scripts/demo_stage5.py
```

Повторная сборка и интернет на ВМ не требуются: AMD64-образы уже загружены. На новом Mac/clone образы нужно сначала собрать командой из [инструкции запуска](stage5_verification.md). Для Python-скрипта достаточно стандартной библиотеки Python 3.9+.

Чтобы открыть UI ВМ на своём Mac, в отдельном терминале оставить SSH-туннель:

```bash
ssh -p 4422 -A \
  -L 18080:127.0.0.1:18080 \
  -L 13000:127.0.0.1:13000 \
  -L 19090:127.0.0.1:19090 \
  -L 13200:127.0.0.1:13200 \
  root@1.vm-ai.maria-ignatova.pc.idzn.ru -N
```

Локальные порты должны быть свободны. На Mac с уже работающим собственным стеком выбрать другие локальные номера. Grafana: [Ecom dashboard](http://localhost:13000/d/ecom-stage5), demo-доступ `admin / local-grafana-password`; Prometheus — [targets](http://localhost:19090/targets). Эти UI остаются на loopback ВМ.

## Что проверяется

| Шаг | Ожидаемое подтверждение |
| --- | --- |
| Readiness / метрики | 4 HTTP readiness и все 17 scrape targets доступны |
| Поиск → карточка | SKU находится через Search API с `inStock=true`, карточка активна и содержит цену |
| Корзина | Добавление одной позиции не меняет SQL reserved |
| Checkout → повтор | HTTP 201 и то же тело/тот же orderId по исходному Idempotency-Key; в SQL создан ровно один заказ, зарезервирована одна единица |
| Инициация оплаты → повтор | Один paymentId и одна запись в provider ledger |
| Успешная оплата → webhook replay | PAID:SUCCEEDED; on_hand уменьшился один раз, reserved вернулся к исходному значению; один eventId обрабатывается дважды без повторного эффекта |
| История / права | PAID виден владельцу, чужой пользователь получает 404 |
| Trace | В Tempo найден исходный sampled trace с `consume.notifications` после HTTP → outbox → RabbitMQ |
| ECS logs | Сохраняется пример структурированного лога процесса; это не отдельный аудит каждого успешного HTTP-запроса |
| Очереди / инварианты | Outbox, рабочие очереди и DLQ разгружены; нарушений данных 0 |
| Ранее выполненный PITR | Проверяется сохранённый JSON: восстановленный PAID, совпавшие fingerprints и SHA-256 двух изображений, исключённое изменение после точки |

Успех завершается строкой `Demo PASSED`. [Проверенный результат](stage5_demo_results.json) содержит orderId, paymentId, trace ID, проверки и фактическую длительность. Raw trace и пример ECS доступны на хосте выполнения в `artifacts/stage5/demo/trace.json` и `ecs-sample.json`; каталог artifacts исключён из Git. При сбое сохраняются пройденные шаги и ошибка с `passed=false`.

В Grafana Explore выбрать Tempo и открыть trace ID из результата; напрямую JSON доступен по `http://localhost:13200/api/traces/<trace_id>`. Tempo хранит traces 24 часа: сохранённый raw JSON остаётся доказательством после истечения retention, для живой демонстрации команда создаёт новый trace.

PITR здесь **не повторяется**. Демонстрация показывает [сохранённый отчёт восстановления](stage5_restore_results.json): base backup/verify 3,981 с, recovery → API 17,560 с, два изображения / 240606 байт с совпавшим SHA-256. Реальное повторение восстановления запускается отдельно по [runbook](runbooks.md) и приостанавливает writers.

## Завершение

После просмотра UI остановить только свой стек, сохранив тома:

```bash
docker compose -p "$STAGE5_PROJECT" \
  -f infra/stage4/compose.yaml -f infra/stage5/compose.yaml stop
```

Демонстрация не меняет `load_acceptance_complete`: полный час и финальный нагрузочный smoke отложены пользователем. Она показывает функциональную корректность одного сценария и диагностические сигналы, а не длительную нагрузочную устойчивость.
