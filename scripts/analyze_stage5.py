#!/usr/bin/env python3
"""Render retained evidence, including failed load; acceptance is a separate gate."""
import argparse
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
START='<!-- stage5-results:start -->';END='<!-- stage5-results:end -->'


def acceptance_checks(report, config, minimum_seconds):
    run=report['soak'];duration=run['duration'];samples=report['monitor_samples']
    return {
        'duration':duration>=minimum_seconds and duration<=run.get('actual_test_seconds',0)<=duration+60,
        'k6_thresholds':run['k6_exit']==0 and not run['failed_thresholds'],
        'all_arrivals':run['dropped']==0 and run['operations']/duration>=config['configured_primary_rps']*.98,
        'data_and_runtime':run['invariant_violations']==0 and run['deadlocks']==0 and not run['oom_killed'],
        'minute_coverage':not run.get('empty_minute_windows',[]) and len(run.get('minute_windows',{}))==math.ceil(duration/60) and all(w.get('operations',{}).get('count',0)>0 for w in run.get('minute_windows',{}).values()),
        'client_observation':report.get('client_metrics_mode') in ('bounded','full') and report.get('client_samples',0)>=max(1,duration//60) and report.get('client_sample_errors',0)==0 and not any(s.get('client_load_shortfall') or s.get('error') for s in samples),
        'healthy_targets':report['all_17_targets_healthy_at_end'] and not any(s.get('targets_down') for s in samples),
        'resource_observation':run.get('resource_sample_errors',0)==0,
        'same_configuration':run.get('preallocatedVUs')==config['preallocated_vus'] and run.get('maximumVUs')==config['max_vus'] and abs(run['configuredRate']-config['configured_primary_rps'])<.0001,
    }


def render(detailed=False):
    get=lambda name:json.loads((ROOT/'docs'/name).read_text())
    status=get('stage5_status.json');report=get('stage5_load_results.json')
    initial=get('stage5_first_hour_results.json')
    soak=initial['soak'];warm=initial['warmup'];latest=report['soak'];probe=get('stage5_generator_results.json')['soak']
    candidate_path=ROOT/'docs/stage5_generator_candidate_results.json';candidate=get(candidate_path.name) if candidate_path.exists() else None
    timeout_candidate_path=ROOT/'docs/stage5_generator_timeout_vus_results.json';timeout_candidate=get(timeout_candidate_path.name) if timeout_candidate_path.exists() else None
    failed_timeout_path=ROOT/'docs/stage5_generator_timeout_vus_failed_results.json';failed_timeout=get(failed_timeout_path.name) if failed_timeout_path.exists() else None
    restart_failed_path=ROOT/'docs/stage5_generator_restart_failed_results.json';restart_failed=get(restart_failed_path.name) if restart_failed_path.exists() else None
    prealloc500_path=ROOT/'docs/stage5_generator_prealloc500_results.json';prealloc500=get(prealloc500_path.name) if prealloc500_path.exists() else None
    rerun_path=ROOT/'docs/stage5_generator_rerun_results.json';rerun=get(rerun_path.name) if rerun_path.exists() else None
    vm_candidate_path=ROOT/'docs/stage5_vm_generator_results.json';vm_candidate=get(vm_candidate_path.name) if vm_candidate_path.exists() else None
    vm_gomax8_path=ROOT/'docs/stage5_vm_generator_gomaxprocs8_results.json';vm_gomax8=get(vm_gomax8_path.name) if vm_gomax8_path.exists() else None
    vm_gomax2_path=ROOT/'docs/stage5_vm_generator_gomaxprocs2_prealloc200_results.json';vm_gomax2=get(vm_gomax2_path.name) if vm_gomax2_path.exists() else None
    vm_extended_path=ROOT/'docs/stage5_vm_extended_results.json';vm_extended=get(vm_extended_path.name) if vm_extended_path.exists() else None
    reserved_path=ROOT/'docs/stage5_vm_reserved_vus_results.json';reserved=get(reserved_path.name) if reserved_path.exists() else None
    reserved_extended_path=ROOT/'docs/stage5_vm_reserved_extended_results.json';reserved_extended=get(reserved_extended_path.name) if reserved_extended_path.exists() else None
    bounded_path=ROOT/'docs/stage5_vm_bounded_observer_results.json';bounded=get(bounded_path.name) if bounded_path.exists() else None
    no_rest_path=ROOT/'docs/stage5_vm_no_rest_observer_results.json';no_rest=get(no_rest_path.name) if no_rest_path.exists() else None
    suspended_path=ROOT/'docs/stage5_suspended_hour_results.json';suspended=get(suspended_path.name) if suspended_path.exists() else None
    smoke_report=get('stage5_smoke_results.json');smoke=smoke_report['soak']
    follow=get('stage5_followup_results.json');restore=get('stage5_restore_results.json')
    resources=get('stage5_resource_results.json');initial_resources=get('stage5_first_hour_resource_results.json');config=get('stage5_generator_config.json')
    demo_path=ROOT/'docs/stage5_demo_results.json';demo=get(demo_path.name) if demo_path.exists() else None
    assert follow['passed'] and follow['invariant_violations']==0
    assert restore['fingerprints_match'] and restore['post_target_change_excluded'] and restore['objects_sha256_match']
    assert soak['duration']==3600 and soak['actual_test_seconds']>=3600
    rows=[]
    profiles=[('Прогрев перед первым часом',warm),('Первый полный час',soak),('Проба с предвыделением 50 мс',probe)]
    if candidate:profiles.append(('Проверка генератора 200 мс',candidate['soak']))
    if failed_timeout and (not timeout_candidate or failed_timeout['soak']['run']!=timeout_candidate['soak']['run']):profiles.append(('Candidate после длительного uptime',failed_timeout['soak']))
    if restart_failed and (not timeout_candidate or restart_failed['soak']['run']!=timeout_candidate['soak']['run']):profiles.append(('Candidate после перезапуска стенда',restart_failed['soak']))
    if timeout_candidate:profiles.append(('Candidate с timeout-based maxVUs',timeout_candidate['soak']))
    if prealloc500:profiles.append(('Candidate с предвыделением 500 мс',prealloc500['soak']))
    if rerun:profiles.append(('Повторный candidate без сна хоста',rerun['soak']))
    if vm_gomax8:profiles.append(('VM candidate, Go 8 P / 200 мс',vm_gomax8['soak']))
    if vm_gomax2:profiles.append(('VM candidate, Go 2 P / 200 мс',vm_gomax2['soak']))
    if vm_candidate:profiles.append(('VM candidate, Go 2 P / 500 мс',vm_candidate['soak']))
    if vm_extended:profiles.append(('VM candidate 15 минут',vm_extended['soak']))
    if bounded:profiles.append(('VM bounded observer / 219 VU',bounded['soak']))
    if no_rest:profiles.append(('VM без REST observer / 219 VU',no_rest['soak']))
    if reserved:profiles.append(('VM готовый запас 859 VU / 3 мин',reserved['soak']))
    if reserved_extended:profiles.append(('VM готовый запас 859 VU / 15 мин',reserved_extended['soak']))
    if suspended:profiles.append(('Часовой опыт со sleep хоста',suspended['soak']))
    if latest['run']!=soak['run'] and (not suspended or latest['run']!=suspended['soak']['run']):profiles.append(('Последний полный час',latest))
    profiles.append(('Финальный smoke' if status['load_acceptance_complete'] else 'Сохранённый smoke',smoke))
    if not detailed:
        profiles=[('Первый полный час, Mac',soak)]
        if suspended:profiles.append(('Час с паузами сна, Mac',suspended['soak']))
        if reserved:profiles.append(('Текущая конфигурация, VM / 3 мин',reserved['soak']))
        if reserved_extended:profiles.append(('Текущая конфигурация, VM / 15 мин',reserved_extended['soak']))
        if status['load_acceptance_complete']:profiles.extend([('Принятый час',latest),('Финальный smoke',smoke)])
    for name,run in profiles:
        assert run['operations']==run['technical_errors']['passes']+run['technical_errors']['fails']
        verdict='пройдены' if not run['failed_thresholds'] and not run['oom_killed'] else 'не пройдены'
        rows.append(f"| {name} | {run['duration']} | {run['operations']/run.get('actual_test_seconds',run['duration']):.2f} | {run['latency_ms']['p(95)']:.2f} / {run['latency_ms']['p(99)']:.2f} | {int(run['technical_errors']['passes'])} | {run['dropped']} | {verdict} |")
    def passed(run):
        return not run['failed_thresholds'] and not run['oom_killed'] and run['k6_exit']==0 and run['dropped']==0 and run['invariant_violations']==0 and run['deadlocks']==0
    gates={'hour':acceptance_checks(report,config,3600),'smoke':acceptance_checks(smoke_report,config,180)}
    accepted=(status['implementation_ready'] and status['load_acceptance_complete'] and not status['load_rerun_deferred_by_user'] and status['current_generator']['tested_under_load'] and latest['run']!=soak['run'] and (not suspended or latest['run']!=suspended['soak']['run']) and all(all(checks.values()) for checks in gates.values()))
    if accepted:headline='Нагрузочная приёмка завершена.'
    elif status['load_rerun_deferred_by_user']:headline='**Нагрузочная приёмка не завершена. Полный час и финальный smoke отложены пользователем; успешные короткие candidate не заменяют длительную проверку.**'
    else:headline='**Нагрузочная приёмка не завершена. Итог определяется фактическими порогами и полнотой новых доказательств, а не configuredRate или готовностью сервисов.**'
    def resource_text(values):
        memory=values['sampled_max_stack_memory_bytes_including_generator']
        return f'выборочный максимум Docker working set с генератором — {memory/2**30:.2f} ГиБ' if memory else 'общий Docker working set с генератором не измерен; ресурсы приведены раздельно'
    first_resource_text=resource_text(initial_resources);latest_resource_text=resource_text(resources)
    if accepted:next_step='Последний час и финальный smoke прошли пороги.'
    elif status['load_rerun_deferred_by_user']:next_step='Часовой цикл остановлен пользователем на 126,176 с прогрева, до измеряемого часа и финального smoke. Возобновление требует нового указания; пороги сохранены.'
    else:next_step='Для завершения обязательны успешные полный час и финальный smoke; промежуточный результат кандидата сам по себе приёмку не завершает.'
    latest_details=''
    if suspended:
        suspended_run=suspended['soak']
        suspended_details=f'Повторный часовой опыт {suspended_run["run"]} искажён подтверждёнными паузами сна macOS: фактическая wall-clock длительность {suspended_run["actual_test_seconds"]:.3f} с вместо 3600 с, максимальная пауза между живыми наблюдениями {suspended["max_client_wall_clock_gap_seconds"]:.3f} с, пустые минуты {", ".join(suspended_run["empty_minute_windows"])}. До и во время пауз k6 записал {suspended_run["dropped"]} dropped; пороги не пройдены. Отчёт восстановлен из raw artifacts после ошибки обработки пустой минутной метрики.'
    else:suspended_details=''
    if latest['run']!=soak['run'] and (not suspended or latest['run']!=suspended['soak']['run']):
        generator_memory=resources.get('generator_cgroup_memory_sampled_max_bytes')
        memory_text=f'; максимум cgroup memory.current k6 — {generator_memory/2**20:.2f} МиБ' if generator_memory else ''
        latest_details=f'В последнем полном часу получено {report.get("client_samples",0)} живых клиентских наблюдений; {latest_resource_text}{memory_text}. Пороги этого часа {"пройдены" if passed(latest) else "не пройдены"}.'
    candidate_details=''
    if reserved_extended:
        current=reserved_extended['soak']
        candidate_details=f"Последний VM candidate: {current['operations']:,} primary операций за {current['actual_test_seconds']:.3f} с; {current['operations']/current['duration']:.2f} RPS по заданному arrival window, {current['operations']/current['actual_test_seconds']:.2f} RPS по wall-clock. Все пороги, включая минутные, пройдены; technical errors {int(current['technical_errors']['passes'])} ({current['technical_errors']['rate']*100:.5f}%), dropped / deadlocks / OOM / нарушения инвариантов — 0. Это 15 минут, а не доказательство часовой устойчивости или месячного SLO."
    details='\n\n'.join(text for text in (candidate_details,suspended_details,latest_details) if text)
    demo_details=''
    if demo:
        assert demo['passed'] and demo['checks']['invariants_and_queues']['invariant_violations']==0
        demo_details=f"Функциональная [демонстрация покупки](docs/demo.md) прошла за {demo['elapsed_seconds']:.3f} с: поиск, корзина, единственный заказ/платёж, checkout/webhook replay, проверка владельца, свежий trace до consumer, ECS и пустые очереди. [Результат](docs/stage5_demo_results.json) отделён от нагрузки и ранее выполненного PITR."
    block=f"""{START}
{headline}

Реализованы Prometheus/Alertmanager, 22 панели Grafana, 17 scrape targets, Tempo с W3C-контекстом через outbox/RabbitMQ и ECS JSON logs. Admission/retention и 34 модульных теста Commerce проверены; после SIGKILL PostgreSQL подтверждённый PAID и replay сохранены.

| Измерение | Задано секунд | Primary RPS¹ | HTTP p95 / p99, мс | Технические ошибки | Dropped всех сценариев | Пороги |
| --- | --- | --- | --- | --- | --- | --- |
{chr(10).join(rows)}

¹ RPS рассчитан по фактической длительности k6, если она сохранена, иначе по заданному arrival window. Для опыта со сном фактические 11 525 с нельзя подменять заданными 3600 с. Support-запросы и media 161 GET/с учитываются отдельно.

В первом полном часу выполнено {soak['operations']:,} primary запросов при заданных 640 RPS. Инварианты / deadlocks / OOM — 0, но latency и пропуски нагрузки не прошли пороги. Зелёные up/readiness не подтверждают выполнение клиентского SLO. В том опыте {first_resource_text}; CPU k6 во второй части упирался в выделенные 2 CPU. Связь с ограничением Go memory — рабочая гипотеза, а не доказанный профиль GC.

{details}

Исправленная конфигурация: {config['preallocated_vus']} предвыделенных VU, максимум {config['max_vus']} рассчитан по HTTP timeout и длительности support-цепочек после подтверждённых Insufficient VUs, задано {config['configured_primary_rps']:.2f} primary RPS. Готовый запас API и media рассчитан на 1 секунду через VU_PREALLOC_SECONDS / MEDIA_PREALLOC_SECONDS; большой maxVUs сам по себе готовых VU не предоставляет. Лимиты k6 — 4 ГиБ / Go 3 ГиБ, GOMAXPROCS=2. Bounded observer контролирует клиентские RPS, dropped, p95 завершённой минуты и cgroup CPU/memory без полного сканирования REST metrics. Диагностика без REST polling также имела dropped, поэтому polling не объявляется единственной причиной. Лимиты Tempo/Grafana/blackbox увеличены по измеренным пикам. {next_step}

Локальный PITR восстановил оплаченный заказ и 2 изображения с совпадающим SHA-256; изменение после точки исключено. Base backup/verify {restore['base_backup_seconds']:.3f} с, recovery → API {restore['restore_to_api_seconds']:.3f} с. Это локальный drill; многозонные RPO/RTO остаются целями архитектуры.

{demo_details}

Сохранены первый прерванный опыт с OOM Tempo, неуспешный полный час и короткие пробы. Ошибочные 401 при отказе SQL исправлены и отдельно перепроверены как 503. [Все результаты и ограничения](docs/stage5_verification.md), [SLO](docs/reliability.md), [runbook](docs/runbooks.md).
{END}"""
    return block,accepted,gates


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--write',action='store_true');parser.add_argument('--check',action='store_true');parser.add_argument('--require-passed',action='store_true');args=parser.parse_args()
    block,accepted,gates=render()
    detailed_block,_,_=render(detailed=True)
    for file in (ROOT/'README.md',ROOT/'docs/stage5_verification.md'):
        text=file.read_text();desired=block if file.name=='README.md' else detailed_block.replace('(docs/stage5_verification.md)','(stage5_verification.md)').replace('(docs/reliability.md)','(reliability.md)').replace('(docs/runbooks.md)','(runbooks.md)').replace('(docs/demo.md)','(demo.md)').replace('(docs/stage5_demo_results.json)','(stage5_demo_results.json)')
        assert START in text and END in text
        old=text[text.index(START):text.index(END)+len(END)]
        if args.check:assert old==desired,f'Stale results in {file}'
        if args.write:file.write_text(text.replace(old,desired))
    print('Evidence summaries match JSON; load acceptance: '+('PASSED' if accepted else 'PENDING'))
    if args.require_passed and not accepted:
        print(json.dumps(gates,ensure_ascii=False,indent=2))
        raise SystemExit('Stage 5 load acceptance is not complete')
