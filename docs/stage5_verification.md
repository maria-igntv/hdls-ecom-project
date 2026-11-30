# Этап 5: наблюдаемость и восстановление

Этап добавляет эксплуатационный профиль поверх завершённого этапа 4. Исходные результаты предыдущих этапов сохраняются. [SLI/SLO, консистентность и RTO/RPO](reliability.md), [runbook](runbooks.md), [конфигурации](../infra/stage5/compose.yaml) и сырые JSON ниже позволяют проверить границы выводов.

## Запуск и доступ

Нужны Docker Compose, Python 3 и свободные loopback-порты. Команды выполняются из корня репозитория. Одновременно запускать старые стенды с теми же портами нельзя. Остановка через `down` сохраняет тома.

```bash
export STAGE5_PROJECT=hdls-stage5-verify
C=(docker compose -p "$STAGE5_PROJECT" -f infra/stage4/compose.yaml -f infra/stage5/compose.yaml)
"${C[@]}" build commerce-1 search provider
python3 scripts/init_stage5.py
"${C[@]}" ps
curl http://localhost:18080/readyz
```

Учебные стенды после проверок останавливаются с сохранением томов, чтобы не оставлять фоновый рост WAL и нагрузку на хост. Для повторного запуска достаточно `STAGE5_PROJECT=hdls-stage5-verify python3 scripts/init_stage5.py`, без пересборки существующих локальных образов.

Новый собственный стенд можно создать под другим STAGE5_PROJECT после освобождения портов. Имя `hdls-stage5-verify` обозначает сохранённый проверочный стенд. Первоначальные `hdls-stage4` и `hdls-stage5`, а также recovery volumes сохранены отдельно; команды не удаляют их данные. `migrate` является one-shot job: штатный код выхода 0 означает завершение, не аварию. Миграции и demo-seed исполняются до запуска API с SQL timeout 60 с; рабочий SQL остаётся ограничен 2 с.

| Интерфейс | Адрес / доступ |
| --- | --- |
| Commerce gateway | http://localhost:18080; Basic buyer-N/demo-buyer-N, admin/demo-admin |
| Прямые API | localhost:18081 / 18082 |
| Search / media / provider | localhost:18085 / 18086 / 18087 |
| Grafana dashboard | [Ecom reliability](http://localhost:13000/d/ecom-stage5), admin/local-grafana-password |
| Prometheus / Alertmanager | http://localhost:19090 / http://localhost:19093 |
| Tempo API | http://localhost:13200; Explore datasource в Grafana |
| RabbitMQ UI | http://localhost:15672, commerce/local-rabbit-password |

Management 9091 не опубликован на хост. UI и demo API привязаны к loopback. У Alertmanager только локальный receiver, внешние сообщения не отправляются. [Dashboard](../infra/stage5/grafana/dashboards/ecom.json) содержит 22 панели. Собираются 17 targets: 6 Java-процессов, PostgreSQL, Redis, RabbitMQ, HAProxy, Garage, Tempo, OpenSearch exporter и 4 HTTP probes. ECS JSON logs читаются через Compose logs; Loki не развёрнут.

## Функциональные проверки

```bash
STAGE5_PROJECT=hdls-stage5-verify python3 scripts/check_stage5.py
STAGE5_PROJECT=hdls-stage5-verify python3 scripts/check_stage5_followup.py
docker run --rm --entrypoint=promtool -v "$PWD/infra/stage5:/etc/prometheus:ro" \
  prom/prometheus:v3.5.0 test rules /etc/prometheus/alerts_test.yaml
```

Эти команды намеренно останавливают зависимости выбранного проекта, поэтому запускаются отдельно от штатной нагрузки. Основной отчёт — [stage5_checks.json](stage5_checks.json), исходное измерение сохранено в [stage5_initial_checks.json](stage5_initial_checks.json), уточнения после исправлений — [stage5_followup_results.json](stage5_followup_results.json).

Maven verify прошёл: 34 модульных теста Commerce, 0 failures/errors/skipped (JUnit Jupiter, AssertJ, Mockito). Проверены приватность management, provisioned dashboard, наличие инфраструктурных метрик, настоящий trace HTTP → SQL outbox → RabbitMQ → consume.notifications в Tempo, admission и durable replay, продолжение платежа при блокировке новых checkout, retention published/inbox при сохранении старого unpublished события. Для trace использован явный sampled W3C traceparent; обычная выборка составляет 10%.

Admission локального профиля: 50 000 pending событий или oldest age 600 с. Снимок обновляется до раза в 5 с. Publisher idle interval 200 мс → 2 с, rebuild probe — 5 с. [Idle-измерение](stage5_idle_results.json): 633 SQL-вызова за 30,243 с, то есть 20,93 SQL/с без пользовательского трафика, включая health/exporters/canary/schedulers. Исходная теоретическая оценка publisher + rebuild polling — 50 SQL/с; фактический замер «до» не проводился, поэтому точный коэффициент ускорения не заявляется.

## Отказы и границы восстановления

Во время последовательных отказов шёл отдельный paced поток: 100 catalog + 20 search RPS. Это проверка деградации на чтении, не полный mixed 640 RPS. Создание заказа/платёж/media и корректность проверялись целевыми операциями. Исходный генератор пропустил 207 arrivals при намеренных отказах; статусы/количества доступны в JSON.

| Остановленный компонент | Алерт | От начала stop до алерта, с | От start до готовности/разгрузки, с | Наблюдаемое поведение |
| --- | --- | --- | --- | --- |
| commerce-1 | TargetDown | 33,088 | 21,865 | Второй API работает; 97 catalog 503 в окне обнаружения |
| Redis | RedisUnavailable | 38,150 | 0,704 | Все 3885 catalog и 777 search запросов успешны, bounded SQL fallback |
| RabbitMQ | OutboxLag | 109,151 | 4,640 | Заказ принят, outbox сохранён и разгружен после возврата брокера |
| OpenSearch | EndpointUnavailable | 35,546 | 16,743 | Catalog доступен, Search возвращает ограниченный 503, очередь догоняет |
| PostgreSQL, graceful stop | DatabaseUnavailable | 23,178 | 13,390 | SQL-зависимые операции недоступны, после старта состояние сохранено |
| Garage | TargetDown | 46,244 | 7,791 | Media HIT доступен, MISS 502/504, upload 503 MEDIA_UNAVAILABLE |
| Provider | TargetDown | 42,298 | 22,507 | Инициация сохраняет PENDING, после восстановления сверка возобновляется |

Время start → recovery не включает предшествующий outage и обнаружение. Rabbit alert зависит от создания события и возраста outbox. Выключение одного API даёт окно 503 до health exclusion; непрерывная безошибочность при этом отказе не заявляется.

Отдельный PostgreSQL SIGKILL сохранил подтверждённый PAID-заказ и идемпотентный replay, restart → ready 4,882 с. Проверены fsync=on и synchronous_commit=on. Это crash recovery на сохранённом томе, не потеря диска и не автоматический promotion standby. Нарушений inventory/order/reservation инвариантов после сценариев не обнаружено.

В исходном SQL-fault опыте 24 публичных catalog запроса получили 401: необработанная ошибка соединения попадала в защищённый ERROR dispatch. Это ошибка классификации, которая могла скрыть технический отказ из SLI. Исправлены error dispatch и mapping ошибки SQL, отдельно SQL failure при Basic auth. Начальный JSON сохранён; отдельный followup проверяет 503 на публичных и приватных запросах, 401 для неверного пароля при здоровой БД и сохранность заказа.

В ходе первого прерванного опыта старое правило expiry считало любое пересечение expires_at; при постоянном потоке краткие штатные expiry создавали предупреждение. После опыта gauge уточнён: только просрочка более 10 с. Promtool проверяет pending/firing/resolved, отдельный живой опыт останавливает workers и подтверждает срабатывание/разрешение алерта. Это сигнал backlog; распределение latency всех release не измерено.

## Backup / PITR / S3

```bash
STAGE5_PROJECT=hdls-stage5-verify python3 scripts/restore_stage5.py
```

Скрипт кратко приостанавливает writers для согласования SQL/S3 manifest и создаёт отдельное recovery-окружение. Исходная БД не подменяется. [Результат drill](stage5_restore_results.json):

- pg_basebackup + pg_verifybackup — 3,981 с;
- новый оплаченный заказ создан после base backup и восстановлен из archived WAL;
- именованная точка `ecom_b3278c82c0`, LSN `0/29051C20`; изменение после точки исключено;
- recovery → доступный API — 17,560 с; fingerprints заказа/запаса/платежа совпали;
- 2 объекта Garage, 240606 байт, HTTP GET и SHA-256 совпали;
- восстановление выполнено в отдельном `hdls-recovery-b3278c82c0`, backup и volumes сохранены.

WAL публикуется через temporary file + sync + atomic rename + sync directory. Archive timeout 60 с; volume находится на том же Mac. Полноценная независимая DR-копия, fencing, межзонный failover и внешняя платёжная сверка этим опытом не проверены. Производные Search/Redis восстанавливаются отдельно; полный rebuild из SQL проверен в этапе 4. Restore time относится к малому локальному набору, не к целевому многолетнему объёму.

## Текущий результат нагрузки

**Короткий и 15-минутный VM candidate прошли все пороги; длительная нагрузочная приёмка остаётся незавершённой.** Пользователь остановил следующий цикл на 126,176 с прогрева. Измеряемый час и финальный нагрузочный smoke на этой конфигурации не начались. [Статус](stage5_status.json) и [запись отмены](stage5_cancelled_cycle.json) сохраняют это различие. Функциональная [демонстрация](demo.md) проверяет покупку, но не заменяет soak.

Текущий профиль: 640,0167 primary RPS после округления сценариев, 161 media GET/с отдельно, 859 готовых VU (718 API + 161 media), maxVUs 17 190. k6: 2 CPU / 4 ГиБ, GOMEMLIMIT=3GiB, GOMAXPROCS=2. Java и инфраструктурные лимиты не увеличивались. [Inspect конфигурации](stage5_generator_config.json) исполняет только разбор k6, без HTTP-нагрузки.

Последний [900-секундный candidate](stage5_vm_reserved_extended_results.json): 576 023 операции, фактические 900,078 с, dropped=0, technical errors 12 (0,00208%), p95/p99 41,53/103,86 мс. Все минутные пороги пройдены; support/media errors, OOM/deadlocks/инварианты — 0. 28 живых клиентских observations без ошибок сбора и shortfall. Причина 12 технических ошибок отдельно не локализована; они учитываются в общем и поминутном error rate, а не исключаются из измерения.

### Почему изменён генератор

Большой maxVUs разрешает динамическое расширение, но не предоставляет заранее готовые VU. В предыдущем 15-минутном опыте фактически выделенные VU росли с 219 до 308 после пропусков. При этом media имел только 20 готовых VU на 161 GET/с — около 124 мс запаса, независимо от API-параметра. Теперь API и media получают отдельное настраиваемое предвыделение на секунду, а память генератора увеличена для этого запаса. Это исправление измерительного стенда; веса, частота запросов и пороги сохранены.

Режим `--client-metrics bounded` по умолчанию читает выбранные счётчики, VU и завершённую минуту, без полного обхода REST `/v1/metrics`. `full` воспроизводит прежнее подробное наблюдение. `off` предназначен только для диагностики и не может пройти приёмку. [Bounded](stage5_vm_bounded_observer_results.json) и [off](stage5_vm_no_rest_observer_results.json) с 219 VU оба дали 11 dropped: полный REST polling не доказан как единственная причина. У bounded-опыта отдельный холодный прогрев имел 16 057 dropped и 2402 технические ошибки; он сохранён и не скрыт успешностью последующих интервалов.

VM host CPU steal около 20% наблюдался и в успешном candidate. Его единственная причинная роль также не доказана. Варианты 403 VU ранее не устраняли dropped; успешный результат 859 VU относится к конкретной проверенной конфигурации с достаточной памятью и обоими контурами предвыделения, а не к универсальному правилу «больше VU всегда лучше».

### Клиентские и ресурсные наблюдения

Каждые 30 с runner сохраняет interval RPS по monotonic и wall time, dropped, технические ошибки, p95 завершённой минуты, cgroup CPU/throttling/memory, host load/RAM/swap/steal/iowait/pressure. Docker sampler делает паузу 5 с между сборами snapshots, фактический интервал включает стоимость сбора; one-off k6 включён. Поддержаны cgroup v1/v2. `GODEBUG=gctrace=1` сохраняет GC-строки в run log. Измеритель учитывает время своих запросов в `client_observation_seconds`.

Пустые минуты, чрезмерная фактическая длительность, shortfall после стартового окна и недостаток наблюдений блокируют приёмку. Исправлено распределение graceful completions по последней фактической минуте короткого теста при `METRIC_WINDOWS=60`; лишние 60 метрик не должны создавать ложную минуту за пределами длительности.

Ресурсы последнего candidate: [сводка](stage5_vm_reserved_resource_results.json). Working set Docker и cgroup memory.current отличаются; их раздельные максимумы нельзя складывать. Данные хоста относятся к конкретной ВМ, не к целевому облачному узлу.

### Воспроизведение конфигурации без нагрузки

```bash
export STAGE5_PROJECT=hdls-stage5-vm
C=(docker compose -p "$STAGE5_PROJECT" -f infra/stage4/compose.yaml -f infra/stage5/compose.yaml)
"${C[@]}" config --quiet
"${C[@]}" run --rm --no-deps -T -e SECONDS=3600 -e METRIC_WINDOWS=60 k6 \
  inspect --include-system-env-vars --execution-requirements /scripts/load.js
python3 scripts/analyze_stage5.py --check
```

Inspect должен показать 859 preallocated / 17 190 max VU и duration 1h у каждого сценария. `--include-system-env-vars` нужен, чтобы inspect учитывал container env так же, как реальный run. JS defaults и Compose согласованы на одну секунду предвыделения; API и media можно настраивать независимо. Root UID k6 нужен для записи в root-owned bind mount офлайн-ВМ.

Новые нагрузочные запуски отложены пользователем. `load_stage5.py` без аргументов запускает час; не использовать его как health-check. При новом разрешении сначала проверить ресурсы/состояние клиента, затем согласованный цикл candidate → час → smoke. На Mac нужен `caffeinate -is`; на Linux он не применяется. Внутри измерительного цикла конфигурации не меняют, сборки/fault/restore параллельно не выполняют, старые отчёты архивируют до перезаписи.

Сводку ресурсов можно воспроизвести при наличии локальных raw artifacts:

```bash
python3 scripts/analyze_stage5_resources.py \
  --report docs/stage5_vm_reserved_extended_results.json \
  --output docs/stage5_vm_reserved_resource_results.json
```

`analyze_stage5.py --check` проверяет соответствие документации JSON. `--require-passed` дополнительно требует полного принятого часа и финального smoke и сейчас ожидаемо возвращает ненулевой код. Функциональная демонстрация не меняет этот статус.

### Окружение ВМ

Ubuntu 20.04 / Python 3.9.5, KVM, x86_64, 8 vCPU Xeon Gold 6338, около 54 ГиБ RAM, swap 0. В `/root/hlds` загружены 19 AMD64-образов; интернет для запуска не нужен. `vm.max_map_count=262144` задан для OpenSearch. Linux bind-mount permissions и cgroup v1 учтены в runner. Mac Docker Desktop для этой проверки не используется. На чистом clone нужны сборка соответствующих архитектуре образов либо заранее сохранённый offline bundle.

### Сохранённая история

- [Прерванные 32 минуты](stage5_interrupted_run.json): OOM Tempo, 4213 dropped; configured duration 3600 не означает выполненный час. Tempo ограничен Go memory 384 МиБ при cgroup 768 МиБ; Grafana/blackbox также получили запас по измеренным пикам.
- [Первый полный час на Mac](stage5_first_hour_results.json): 2 120 936 primary операций, 262 320 dropped, 972 технические ошибки; пороги не пройдены. [Ресурсы](stage5_first_hour_resource_results.json) показывают насыщение k6 CPU. GC pressure — гипотеза, точного профиля этого опыта нет.
- [Короткий Mac candidate 219/1445 VU](stage5_generator_candidate_results.json) прошёл, но [следующий час со сном](stage5_suspended_hour_results.json) имел 17 484 dropped, 489 технических ошибок и фактические 11 525,193 с вместо 3600 с. Есть пропуски и до сна; сон не объясняет их все. Ошибка runner на пустой минуте исправлена, исторический отчёт восстановлен из raw, недоступные visibility queries оставлены null. [Ресурсы](stage5_suspended_hour_resource_results.json) отделены от нормальных интервалов.
- Варианты [timeout-based maxVUs](stage5_generator_timeout_vus_failed_results.json), [после рестарта](stage5_generator_restart_failed_results.json), [500 мс](stage5_generator_prealloc500_results.json), [повтор без сна](stage5_generator_rerun_results.json) также имели dropped. У раннего успешного Mac candidate отрицательные minima HTTP timing сохранены как артефакт summary k6; причина отдельно не локализована.
- [Прежний VM candidate 15 минут](stage5_vm_extended_results.json): 963 dropped, 639,22 RPS по arrival window, p95/p99 30,42/75,88 мс, HTTP errors=0. Короткие варианты [8 Go threads](stage5_vm_generator_gomaxprocs8_results.json), [2 threads / 219 VU](stage5_vm_generator_gomaxprocs2_prealloc200_results.json), [403 VU](stage5_vm_generator_results.json) не прошли. Эти неудачи не подменены результатами новой конфигурации.

### Границы вывода

Нагрузка использует синтетические компактные данные и разделённые группы checkout/cart/history пользователей. Support/provider/callback/canary запросы идут сверх primary RPS. Media повторяет один объект через Nginx cache: это не проверка географического CDN, холодного S3 и большого working set. k6 response.timings.duration исключает blocked/DNS/connect/TLS и WAN. Полный end-to-end SLO проверяется отдельно на выбранной сетевой точке.

Успешные 15 минут не доказывают отсутствие долгой утечки, работу после потери AZ или месячный SLO. Восстановление локального малого набора не подтверждает региональную цель RTO ≤1 ч; расчёт по целевому объёму и варианты развития приведены в [архитектурной проверке](architecture_evolution.md).

<!-- stage5-results:start -->
**Нагрузочная приёмка не завершена. Полный час и финальный smoke отложены пользователем; успешные короткие candidate не заменяют длительную проверку.**

Реализованы Prometheus/Alertmanager, 22 панели Grafana, 17 scrape targets, Tempo с W3C-контекстом через outbox/RabbitMQ и ECS JSON logs. Admission/retention и 34 модульных теста Commerce проверены; после SIGKILL PostgreSQL подтверждённый PAID и replay сохранены.

| Измерение | Задано секунд | Primary RPS¹ | HTTP p95 / p99, мс | Технические ошибки | Dropped всех сценариев | Пороги |
| --- | --- | --- | --- | --- | --- | --- |
| Прогрев перед первым часом | 180 | 640.04 | 2.20 / 5.66 | 0 | 0 | пройдены |
| Первый полный час | 3600 | 589.06 | 210.51 / 1021.41 | 972 | 262320 | не пройдены |
| Проба с предвыделением 50 мс | 180 | 635.20 | 2.77 / 30.28 | 0 | 977 | не пройдены |
| Проверка генератора 200 мс | 180 | 639.96 | 3.49 / 16.31 | 0 | 0 | пройдены |
| Candidate после длительного uptime | 180 | 634.54 | 13.32 / 185.87 | 0 | 1179 | не пройдены |
| Candidate с timeout-based maxVUs | 180 | 637.96 | 3.19 / 87.06 | 0 | 411 | не пройдены |
| Candidate с предвыделением 500 мс | 180 | 639.33 | 4.60 / 88.82 | 0 | 217 | не пройдены |
| Повторный candidate без сна хоста | 180 | 638.57 | 5.55 / 69.30 | 0 | 298 | не пройдены |
| VM candidate, Go 8 P / 200 мс | 180 | 639.76 | 30.82 / 69.49 | 0 | 8 | не пройдены |
| VM candidate, Go 2 P / 200 мс | 180 | 639.65 | 29.96 / 68.17 | 0 | 13 | не пройдены |
| VM candidate, Go 2 P / 500 мс | 180 | 638.76 | 30.91 / 85.05 | 0 | 175 | не пройдены |
| VM candidate 15 минут | 900 | 639.15 | 30.42 / 75.88 | 0 | 963 | не пройдены |
| VM bounded observer / 219 VU | 180 | 639.68 | 44.40 / 111.44 | 0 | 11 | не пройдены |
| VM без REST observer / 219 VU | 180 | 639.66 | 39.20 / 100.04 | 0 | 11 | не пройдены |
| VM готовый запас 859 VU / 3 мин | 180 | 639.59 | 37.81 / 92.61 | 0 | 0 | пройдены |
| VM готовый запас 859 VU / 15 мин | 900 | 639.97 | 41.53 / 103.86 | 12 | 0 | пройдены |
| Часовой опыт со sleep хоста | 3600 | 198.63 | 4.49 / 68.75 | 489 | 17484 | не пройдены |
| Сохранённый smoke | 120 | 639.96 | 3.08 / 22.95 | 0 | 0 | не пройдены |

¹ RPS рассчитан по фактической длительности k6, если она сохранена, иначе по заданному arrival window. Для опыта со сном фактические 11 525 с нельзя подменять заданными 3600 с. Support-запросы и media 161 GET/с учитываются отдельно.

В первом полном часу выполнено 2,120,936 primary запросов при заданных 640 RPS. Инварианты / deadlocks / OOM — 0, но latency и пропуски нагрузки не прошли пороги. Зелёные up/readiness не подтверждают выполнение клиентского SLO. В том опыте выборочный максимум Docker working set с генератором — 5.60 ГиБ; CPU k6 во второй части упирался в выделенные 2 CPU. Связь с ограничением Go memory — рабочая гипотеза, а не доказанный профиль GC.

Последний VM candidate: 576,023 primary операций за 900.078 с; 640.03 RPS по заданному arrival window, 639.97 RPS по wall-clock. Все пороги, включая минутные, пройдены; technical errors 12 (0.00208%), dropped / deadlocks / OOM / нарушения инвариантов — 0. Это 15 минут, а не доказательство часовой устойчивости или месячного SLO.

Повторный часовой опыт stage5-soak-640-9da7e87f искажён подтверждёнными паузами сна macOS: фактическая wall-clock длительность 11525.193 с вместо 3600 с, максимальная пауза между живыми наблюдениями 4939.716 с, пустые минуты 49, 50, 51, 52, 53, 54, 55, 56, 57, 58. До и во время пауз k6 записал 17484 dropped; пороги не пройдены. Отчёт восстановлен из raw artifacts после ошибки обработки пустой минутной метрики.

Исправленная конфигурация: 859 предвыделенных VU, максимум 17190 рассчитан по HTTP timeout и длительности support-цепочек после подтверждённых Insufficient VUs, задано 640.02 primary RPS. Готовый запас API и media рассчитан на 1 секунду через VU_PREALLOC_SECONDS / MEDIA_PREALLOC_SECONDS; большой maxVUs сам по себе готовых VU не предоставляет. Лимиты k6 — 4 ГиБ / Go 3 ГиБ, GOMAXPROCS=2. Bounded observer контролирует клиентские RPS, dropped, p95 завершённой минуты и cgroup CPU/memory без полного сканирования REST metrics. Диагностика без REST polling также имела dropped, поэтому polling не объявляется единственной причиной. Лимиты Tempo/Grafana/blackbox увеличены по измеренным пикам. Часовой цикл остановлен пользователем на 126,176 с прогрева, до измеряемого часа и финального smoke. Возобновление требует нового указания; пороги сохранены.

Локальный PITR восстановил оплаченный заказ и 2 изображения с совпадающим SHA-256; изменение после точки исключено. Base backup/verify 3.981 с, recovery → API 17.560 с. Это локальный drill; многозонные RPO/RTO остаются целями архитектуры.

Функциональная [демонстрация покупки](demo.md) прошла за 4.816 с: поиск, корзина, единственный заказ/платёж, checkout/webhook replay, проверка владельца, свежий trace до consumer, ECS и пустые очереди. [Результат](stage5_demo_results.json) отделён от нагрузки и ранее выполненного PITR.

Сохранены первый прерванный опыт с OOM Tempo, неуспешный полный час и короткие пробы. Ошибочные 401 при отказе SQL исправлены и отдельно перепроверены как 503. [Все результаты и ограничения](stage5_verification.md), [SLO](reliability.md), [runbook](runbooks.md).
<!-- stage5-results:end -->
