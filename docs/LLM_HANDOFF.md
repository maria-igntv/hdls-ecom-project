# Передача проекта следующей LLM

Проект курсовой по распределённым высоконагруженным системам: учебный магазин одного продавца с общим запасом, backend на Java. Главный результат курса — расчётно-пояснительная записка README публичного репозитория; рабочий прототип даёт проверяемые доказательства принятых решений.

## Текущий статус и действующее ограничение

Этапы 0–4 и код этапа 5 реализованы. Итоговые расчёты роста/стоимости и демонстрация покупки подготовлены. **Длительная нагрузочная приёмка не завершена: пользователь отложил полный час и финальный нагрузочный smoke. Не запускать их без нового указания.** Старое разрешение на полный цикл было отозвано; наличие команд в документации не является новым разрешением.

Последний успешный VM candidate: 576 023 primary операции за заданные 900 с / фактические 900,078 с; 640,03 RPS по arrival window / 639,97 по wall-clock; p95/p99 41,53/103,86 мс; 12 технических ошибок (0,00208%), dropped/support/media errors/deadlocks/OOM/инварианты — 0. Все минутные пороги пройдены, 28 клиентских observations без ошибок и shortfall. Это 15 минут, а не полный час. Причина 12 технических ошибок отдельно не локализована.

Следующий часовой цикл остановлен на 126,176 с **прогрева**: измеряемый час и финальный smoke не начинались. Функциональная демонстрация после этого проверена отдельно, без k6. Стенды после работы останавливаются, тома сохраняются. Канонические источники текущего состояния: [stage5_status.json](stage5_status.json), [stage5_generator_config.json](stage5_generator_config.json), [отчёт](stage5_verification.md), [демонстрация](stage5_demo_results.json).

## Репозиторий и окружения

| Ресурс | Адрес / назначение |
| --- | --- |
| GitHub | https://github.com/maria-igntv/hdls-ecom-project |
| Ветка | main; актуальный commit проверить через git log |
| Локальный репозиторий | /Users/maria.ignatova/mipt-hw/hlds |
| Главная записка | README.md |
| План по материалам курса | project_plan.md |
| Mac | M4 Pro / ARM64, 24 ГиБ RAM; историческая Docker VM 12 CPU / около 7,75 ГиБ RAM |
| Офлайн-ВМ | Ubuntu 20.04 / Python 3.9.5, KVM x86_64, 8 vCPU Xeon Gold 6338 / около 54 ГиБ RAM, swap 0 |
| Исходники ВМ | /root/hlds |
| Offline bundle | /root/stage5-offline; загружены 19 AMD64-образов |
| Compose-проект ВМ | hdls-stage5-vm |
| Исторический Compose-проект Mac | hdls-stage5-verify |

Написание различается: репозиторий **hdls-ecom-project**, локальная папка **hlds**. Начальный cwd Codex может быть соседним lm-hw; не изменять другой проект. ВМ не имеет доступа в интернет; запуск готовых образов этого не требует. Временный runtime vm.max_map_count=262144 нужен OpenSearch.

SSH пользователя: `ssh root@1.vm-ai.maria-ignatova.pc.idzn.ru -p 4422 -A`. Если окружение инструмента не наследует macOS SSH-agent, в этой сессии работал параметр `-o IdentityAgent=/Users/maria.ignatova/.vkey/socks/vkey-openssh.sock -o BatchMode=yes`. Это путь к сокету агента, не к приватному ключу. Не запрашивать содержимое ключа и не копировать его на ВМ. Для scp порт задаётся как `-P 4422`.

Материалы курса лежат в lectures/lectures_description.docx, lectures/assignment_checkpoints.docx и PDF рядом. Каталог lectures исключён из Git. Потребительское Облако Mail 100 ГБ не является S3 API/CDN и не покрывает полный бэкап целевой модели.

## Правила работы

Сначала прочитать [AGENTS.md](../AGENTS.md). Backend — Java; сохранять Commerce/Search/workers границы. Не добавлять даты создания Markdown; осмысленный тарифный срез и периоды источников допустимы. Основные результаты чекпоинтов помещать в README, детали связывать ссылками. Отделять модель, измерение и гипотезу.

Сохранять пользовательские правки. Не удалять Docker volumes ради «чистоты», не выполнять широкий docker system prune, не останавливать чужие botify/redis-container или приложения пользователя. Не ослаблять пороги и не снижать RPS для зелёного результата. Не объявлять implementation_ready эквивалентом load_acceptance_complete.

Git push пользователем разрешён для завершения этой работы; перед новым изменением проверять status/diff. Клонирование восстанавливает исходники и tracked JSON, но не Docker volumes, raw artifacts, WAL, backup и байты объектов. Отдельная рубрика ЛМС не получена; нельзя обещать оценку курса.

## Что реализовано

| Этап | Результат | Подтверждение |
| --- | --- | --- |
| 0 | MVP, аналоги/источники, география, допущения и модель аудитории/нагрузки | README, product_scope.md, assumptions.md, market_research.md, sources.md, capacity.md |
| 1 | Сетевой путь, балансировка, health/readiness/draining | balancing.md, stage1_verification.md, scripts/check_balancing.py |
| 2 | Каталог, корзина, заказ/резерв, авторизация, индексы/планы, cache-aside, expiry и логический restore | storage.md, backend_api.md, stage2_verification.md, stage2_query_plans.json |
| 3 | JVM/ресурсы, k6/JFR/SQL-профилирование, единый runtime, cold start/slowstart/rolling | runtime_resources.md, stage3_verification.md, stage3_followup.md |
| 4 | Платежи и компенсации, outbox/Rabbit/inbox/retry/DLQ, Search/rebuild, S3/media | interactions.md, stage4_verification.md, stage4_checks.json, stage4_load_results.json |
| 5 | Prometheus/Grafana/Tempo/ECS, admission/retention, fault tests, crash/PITR/S3, диагностика измерителя | reliability.md, runbooks.md, stage5_verification.md и связанные JSON |
| Итоговая проверка | Рост ×5/×10, деградация кэшей, потеря AZ, стоимость и демонстрация | architecture_evolution.md, deployment_cost.md, demo.md, defense.md |

Java 25 / Spring Boot 3.5.16, Spring MVC/virtual threads, JDBC/HikariCP, Flyway. Три Maven-проекта: backend/commerce (тот же JAR в роли worker), backend/search и backend/provider. Базовый полный Compose — infra/stage4/compose.yaml; наблюдаемость и эксплуатационные настройки — overlay infra/stage5/compose.yaml. Всегда использовать оба файла с явным именем проекта.

Инфраструктура: PostgreSQL 17, Redis 7.4, RabbitMQ 4.2, OpenSearch 3.3.2, Garage 2.1, Nginx media cache, HAProxy и k6 1.4.2. Рабочие образы stage5 уже собраны; Java-код не менялся после проверки 34 модульных тестов Commerce (JUnit Jupiter / AssertJ / Mockito). Последующие правки относятся к Python/JS, Compose и документации.

Карта Commerce: CommerceService/Controller — каталог/корзина/заказ; ProductCache — cache-aside/single-flight/bounded fallback; ReservationService — settle/expiry; PaymentService/ProviderClient — reconciliation/refund; DomainEvents/BrokerGateway/Workers — outbox/AMQP/inbox; SearchProjection — versioned индекс/rebuild; MediaService — upload intent/READY/cleanup; BusinessMetrics/EventTracing/FreshnessCanary/Maintenance/OutboxAdmission — эксплуатационный контур. Контракты: docs/openapi.json и docs/events.schema.json.

## Инварианты и модель нагрузки

Один продавец, общий логический склад, Россия. Пять функций: каталог/изображения, поиск/фильтры, корзина, резерв/оплата, история/статус собственных заказов. Обычные возвраты, marketplace, несколько складов и доставка вне MVP; компенсация поздней оплаты входит в корректность.

Модель: 1 млн MAU / 200 тыс. DAU / 2 млн зарегистрированных, 100 тыс. SKU. API 64,01 среднего / 640,11 пикового RPS; медиа CDN 3226,85 GET/с в пик, origin 161,34 при hit 95%. Это допущения, не доказанная ёмкость. Источник: model/capacity.json и scripts/calculate_capacity.py.

1. 0 ≤ reserved ≤ on_hand; reserved равен сумме ACTIVE reservation_items.
2. Все позиции заказа резервируются атомарно, корзина не резервирует и не фиксирует цену.
3. Checkout проверяет актуальные цену/запас в PostgreSQL, сохраняет снимок позиций.
4. UNIQUE(user,key) и исходный response переживают cleanup быстрого idempotency cache; другое тело с тем же ключом конфликтует.
5. PAID соответствует CONFIRMED; expiry и оплата не расходуют один запас дважды.
6. Неоднозначный ответ провайдера требует reconciliation. Поздний успех после expiry компенсируется refund.
7. SQL — источник истины; Redis/OpenSearch производны.
8. Outbox записан в бизнес-транзакции, published ставится после broker confirm. Транспорт at-least-once; эффект идемпотентен в оговорённом dedup horizon.

## Наблюдаемость и эксплуатация

17 scrape targets, 22 панели Grafana, Tempo и ECS JSON stdout; Loki локально не развёрнут. Management 9091 только внутри Docker. В Alertmanager нет внешних сообщений. Общие SQL gauges четырёх процессов агрегировать MAX, не SUM. Не добавлять user/order/product IDs в metric labels.

Canary worker-1 раз в 30 с меняет выделенный SKU 100000 и ищет новую версию. Histogram bucket ≤10 с оценивает freshness; success=true сам по себе недостаточен. Это выборка, не все изменения. W3C контекст сохранён в outbox и AMQP headers, consumer trace связан с HTTP. Sampling локально 10%, в целевой модели 1%.

Admission: pending outbox ≥50 000 или oldest ≥600 с блокирует новый checkout 503 OUTBOX_CAPACITY, snapshot до 5 с. Durable replay проверяется до guard, платежи/refund/release продолжаются. Это не общая физическая квота; admin traffic требует отдельной защиты.

Idle publisher 200 мс → максимум 2 с, активная пачка возвращает 200 мс; rebuild probe 5 с, topology cache 30 с. Idle-замер 633 SQL calls / 30,243 с = 20,93 calls/с, включая health/exporters/canary; идентичного замера «до» нет.

Retention: published outbox/inbox 7 суток, webhook dedup 30, быстрые idempotency keys 7; batch 1000/SKIP LOCKED. Unpublished события не удаляются по возрасту. Retired indexes — сутки grace, последние два сохраняются, alias проверяется. Media CLEANUP tombstones защищают от позднего PUT.

Flyway/demo-seed выполняет one-shot migrate до API/workers, timeout 60 с; рабочий SQL 2 с. Exited 0 у migrate штатен. V5 добавила trace_context/эксплуатационные индексы/retired_at, V6 — grace legacy indexes. Существующие миграции не переписывать.

## Результаты отказов и восстановления

Fault-поток — 100 catalog + 20 search RPS, не mixed 640; 207 dropped этого генератора сохранены. API stop дал 97 catalog 503 в окне исключения. Redis fallback сохранил чтение; Search outage не остановил checkout; Rabbit сохранил outbox; Garage HIT работал, MISS давал 502/504; provider outage оставлял PENDING с дальнейшей сверкой. Время обнаружения и start→recovery описаны в stage5_verification.md; последнее не включает предыдущий outage.

Исправлен SQL outage → ошибочный 401 через ERROR dispatch. Followup подтвердил 32 публичных и 32 приватных 503, восстановление auth и инварианты 0. Expiry gauge считает просрочку >10 с; остановка workers вызвала alert через 85,203 с, после возврата alert разрешился.

SIGKILL PostgreSQL: PAID и replay сохранились, fsync/synchronous_commit включены, restart→ready 4,882 с. Это crash recovery того же тома. PITR: pg_basebackup/pg_verifybackup 3,981 с, archived named point, recovery→API 17,560 с; подтверждённый PAID, fingerprints и SHA-256 двух объектов / 240606 байт совпали, post-target mutation исключена. Recovery project hdls-recovery-b3278c82c0, point ecom_b3278c82c0, LSN 0/29051C20.

WAL archive timeout 60 с, temporary copy/sync/rename/sync directory; около 1 ГиБ несжатого WAL/час при активности. Archive на том же хосте не независимый DR. Для согласованности SQL/S3 drill кратко останавливает writers и копирует immutable referenced objects. Provider stub использует ту же PostgreSQL: настоящий внешний ledger после PITR требует отдельной сверки.

## История нагрузки и текущий генератор

| Опыт | Результат | JSON |
| --- | --- | --- |
| Прерванные 32 минуты | OOM Tempo, 4213 dropped; не полный час | stage5_interrupted_run.json |
| Первый полный час Mac | 589,15 RPS по заданному окну, 262 320 dropped, 972 primary errors | stage5_first_hour_results.json |
| Mac candidate 219/1445 | Короткие пороги пройдены; не заменяет час | stage5_generator_candidate_results.json |
| Следующий час Mac со сном | Фактически 11 525,193 с, 17 484 dropped, 489 ошибок, пустые минуты 49–58 | stage5_suspended_hour_results.json |
| Mac timeout/restart/500 мс/без сна | Dropped сохранены, пороги не пройдены | stage5_generator_*results.json |
| VM 15 минут / 219 VU | 963 dropped, нулевые HTTP errors | stage5_vm_extended_results.json |
| VM bounded / off observer, 219 VU | По 11 dropped; polling не доказан единственной причиной | stage5_vm_bounded_observer_results.json / stage5_vm_no_rest_observer_results.json |
| VM / 859 VU / 3 мин | Dropped/errors 0, все пороги пройдены | stage5_vm_reserved_vus_results.json |
| VM / 859 VU / 15 мин | Dropped 0, 12 errors в пределах порога, все пороги пройдены | stage5_vm_reserved_extended_results.json |
| Следующий цикл | Отменён пользователем на прогреве, час не начался | stage5_cancelled_cycle.json |

Ранний холодный прогрев bounded-опыта: 16 057 dropped и 2402 ошибки; сохранён отдельно от измеряемого интервала. В историческом Mac summary есть отрицательные minima HTTP timing — физически некорректный артефакт, не удалять. Наличие занятого swap не доказывает активную подкачку, а корреляция CPU/RAM не является GC-профилем.

Текущий k6: 2 CPU / 4 ГиБ, Go 3 ГиБ / GOMAXPROCS=2, gctrace включён, 859 готовых VU (718 API + 161 media), max 17 190 по timeout/support chains. Большой maxVUs не даёт готовых VU. Раньше media всегда получал 20; теперь MEDIA_PREALLOC_SECONDS=1 согласован с VU_PREALLOC_SECONDS=1. JS и Compose defaults совпадают. Частоты/веса/пороги сохранены.

Bounded observer каждые 30 с читает выбранные client metrics и cgroup; full воспроизводит all-metrics scan, off только для диагностики и не проходит приёмку. Docker sampler делает паузу 5 с между сбором snapshots, фактический интервал включает стоимость сбора. cgroup v1/v2 и host Linux/macOS поддержаны. Wall-clock/monotonic gap, пустые минуты и чрезмерная actual duration блокируют зачёт.

Последний candidate: около 5,07 ГиБ выборочного максимума Docker working set вместе с k6; cgroup memory.current k6 около 1,08 ГиБ. Отдельные максимумы не складывать. 100% CPU Docker/usage — один vCPU, лимит k6 2 CPU соответствует 200%; interval CPU и docker stats имеют разные окна. Host steal до 21,528%, swap 0. Ресурсы: stage5_vm_reserved_resource_results.json.

## Доказательства и локальные данные

| Файл | Смысл |
| --- | --- |
| stage5_status.json | Текущий статус и явное отложенное состояние часа |
| stage5_generator_config.json | Inspect эффективного профиля, не результат HTTP-нагрузки |
| stage5_load_results.json / stage5_resource_results.json | Исторический последний часовой опыт Mac со сном; не текущий успешный кандидат |
| stage5_first_hour* / stage5_suspended_hour* | Неизменяемая история неуспешных часов |
| stage5_vm_reserved_extended_results.json / stage5_vm_reserved_resource_results.json | Последние успешные 15 минут и их ресурсы |
| stage5_checks.json / stage5_followup_results.json | Отказы и исправления классификации/алертов |
| stage5_restore_results.json | Выполненный ранее PITR/S3 drill |
| stage5_demo_results.json | Последний функциональный demo, не нагрузочная приёмка |

Raw k6/logs/resources лежат в artifacts/stage5/load; историческая VM-копия также в artifacts/stage5/vm/evidence/artifacts/stage5/load. Backup/manifest/объекты — artifacts/stage5/backups. Свежий trace и ECS sample — artifacts/stage5/demo. Каталог artifacts исключён из Git; tracked JSON достаточно для чтения/статических --check, но для повторного анализа ресурсов нужны raw files.

Volumes Mac hdls-stage5-verify: postgres-data, redis-data, rabbit-data, search-data, garage-meta, garage-data, wal-archive, prometheus-data, grafana-data, tempo-data, alerts-data с соответствующим префиксом проекта. Recovery: hdls-recovery-b3278c82c0_recovered и garage-meta/garage-data. Старые stage4/stage5 volumes сохранены. На ВМ аналогичные owned volumes с префиксом hdls-stage5-vm. Не считать их мусором.

## Статические проверки и демонстрация

Из корня репозитория:

```bash
python3 scripts/calculate_capacity.py --check
python3 scripts/calculate_deployment_cost.py --check
python3 scripts/analyze_stage3_followup.py --check
python3 scripts/analyze_stage4.py --check
python3 scripts/analyze_stage5.py --check
python3 -m compileall -q scripts infra/stage5/os_exporter.py
git diff --check
```

`analyze_stage5.py --require-passed` сейчас ожидаемо возвращает ненулевой код: это защита от ложной приёмки, не ошибка форматирования. Не «чинить» его изменением статуса или порогов.

Согласованный запуск без нагрузки:

```bash
export STAGE5_PROJECT=hdls-stage5-vm
C=(docker compose -p "$STAGE5_PROJECT" -f infra/stage4/compose.yaml -f infra/stage5/compose.yaml)
"${C[@]}" config --quiet
python3 scripts/init_stage5.py
python3 scripts/demo_stage5.py
"${C[@]}" stop
```

На Mac использовать hdls-stage5-verify, при наличии готовых образов пересборка не нужна. Demo меняет только seeded buyer-997/SKU99989, создаёт один оплаченный заказ, проверяет checkout/payment/webhook replay, ownership, живой trace, ECS, инварианты и пустые очереди. PITR не повторяет — показывает сохранённое подтверждение. Подробности/SSH-туннель: [demo.md](demo.md).

k6 inspect с `--include-system-env-vars --execution-requirements` не исполняет HTTP-функции; ожидаются 859/17190 VU и час duration при SECONDS=3600. Команда `load_stage5.py` без аргументов запускает час, её не использовать для проверки здоровья. При новом разрешении порядок candidate→час→финальный smoke; между ними состав не менять, не запускать сборки/restore/fault параллельно. На Mac предотвращать сон через caffeinate -is.

## Адреса и demo-доступ

Все порты loopback: gateway 18080; Commerce 18081/18082; Search/media/provider 18085/18086/18087; OpenSearch 19200; Garage S3 13900; Grafana 13000; Prometheus 19090; Tempo 13200; Alertmanager 19093; Rabbit UI 15672. У остановленного стенда порты не обязаны отвечать.

Только тестовые credentials: buyer-N/demo-buyer-N (1..1000), admin/demo-admin; Grafana admin/local-grafana-password; Rabbit commerce/local-rabbit-password; provider/S3/HMAC demo tokens заданы Compose. Не публиковать их как production credentials и не открывать стенд в интернет. Для UI ВМ использовать SSH-туннель.

## Архитектурная проверка и дальнейшее развитие

[Смета](deployment_cost.md) воспроизводится из model/deployment_cost.json и scripts/calculate_deployment_cost.py. Россия, PAYG Linux Intel Ice Lake, рубли с НДС, тарифный срез 2026-11-30, 720 часов. Независимый backup storage 6 ₽/ГиБ·месяц и reserve операций — отдельное допущение, не vendor quote. Диски stateless по 160 ГиБ проверяют бюджет после потери AZ; сетевой SSD в смете не доказывает IOPS/fsync NVMe. Облачные ресурсы не покупались.

[Эволюция](architecture_evolution.md) покрывает ×5/×10 аудитории и каталога, удвоение заказов, Redis/CDN degradation, потерю AZ и триггеры миграции. При ×5 SQL год 3 около 1,28 ТБ/копию, при ×10 — 2,56 ТБ. Один канал 1 Гбит/с не подтверждает региональный RTO ≤1 ч для последовательного переноса SQL+медиа; нужны parallel restore, заранее реплицированные данные или более высокая полоса.

Для production остаются отдельные проверки synchronous standby/promotion/fencing, majority кластеров по AZ, HA egress, WAN/TLS/CDN, секреты и настоящий эквайринг. Один хост, 15 минут, локальный crash/PITR и provider stub не доказывают эти свойства. Сценарий защиты до 10 минут: [defense.md](defense.md). Сверка балльной рубрики ЛМС остаётся внешним шагом автора.
