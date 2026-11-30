#!/usr/bin/env python3
"""Reproduce the planning bill and growth sensitivity using standard Python only."""
import argparse
import copy
import json
from pathlib import Path

from calculate_capacity import DAY, calculate, number, storage, table

ROOT = Path(__file__).resolve().parents[1]
START = '<!-- deployment-cost:start -->'
END = '<!-- deployment-cost:end -->'


def estimate(model, cost, managed_media=False):
    p, a = cost['pricing'], cost['assumptions']
    days, hours, gib = p['days'], p['days'] * 24, p['billable_gb_bytes']
    r = calculate(model)
    data, backup_bytes = storage(model, r, a['capacity_year'])
    groups = [g for g in cost['vm_groups'] if not (managed_media and g['role'] == 'Garage')]
    vm_rows = []
    for g in groups:
        cpu = g['count'] * g['vcpu'] * hours * p['vcpu_hour']
        ram = g['count'] * g['ram_gib'] * hours * p['ram_gib_hour']
        disk = g['count'] * g['ssd_gib'] * hours * p['ssd_gib_hour']
        vm_rows.append(dict(**g, cpu_rub=cpu, ram_rub=ram, disk_rub=disk, total_rub=cpu+ram+disk))
    media_bytes = sum(x['logical'] for x in data if x['family'] == 'media')
    telemetry_bytes = sum(x['physical'] for x in data if x['family'] in ('logs', 'traces'))
    origin_gets = r['image_requests'] * days * (1-model['media']['cdn_hit']) if managed_media else 0
    puts = a['telemetry_puts_per_day'] * days
    if managed_media:
        puts += model['commerce']['image_uploads_day'] * days * a['media_puts_per_upload']
    object_gib = (telemetry_bytes + (media_bytes if managed_media else 0)) / gib
    object_storage = max(0, object_gib-p['object_free_gib']) * hours * p['object_gib_hour']
    object_requests = max(0, origin_gets-p['object_free_gets']) / 10000 * p['object_get_10000']
    object_requests += max(0, puts-p['object_free_puts']) / 1000 * p['object_put_1000']
    cdn_gib, cdn_requests = r['image_bytes'] * days / gib, r['image_requests'] * days
    cdn = (p['cdn_month'] + max(0, cdn_gib-p['cdn_included_gib']) * p['cdn_extra_gib']
           + max(0, cdn_requests-p['cdn_included_requests']) / 100000 * p['cdn_extra_100000_requests'])
    ingress_gib, egress_gib = r['ingress'] * days / gib, r['egress'] * days / gib
    backup_gib = backup_bytes / gib
    backup_export_gib = backup_gib * a['external_backup_exports_per_month']
    nlb = a['nlb_count'] * hours * p['nlb_hour'] + ingress_gib * p['nlb_ingress_gib'] + egress_gib * p['nlb_egress_gib']
    # Origin -> same-provider CDN is internal; it is not billed again as Internet egress.
    internet = max(0, egress_gib+backup_export_gib-p['internet_free_gib']) * p['internet_egress_gib']
    lines = {
        'VM CPU': sum(g['cpu_rub'] for g in vm_rows),
        'VM RAM': sum(g['ram_rub'] for g in vm_rows),
        'SSD with replicas and boot disks': sum(g['disk_rub'] for g in vm_rows),
        'Object storage for telemetry and optional media': object_storage,
        'Object GET/PUT': object_requests,
        'CDN delivery and requests': cdn,
        'NLB and processed API traffic': nlb,
        'Public IP and NAT fixed charge': hours*(a['public_ip_count']*p['public_ip_hour']+a['nat_count']*p['nat_hour']),
        'Internet API and backup export': internet,
        'Independent backup storage and request reserve (assumed)': backup_gib*a['external_backup_rub_gib_month']+a['external_backup_request_reserve_rub_month']
    }
    subtotal = sum(lines.values())
    return dict(managed_media=managed_media, days=days, hours=hours, vm_groups=vm_rows,
                vm_count=sum(g['count'] for g in groups), lines_rub=lines,
                subtotal_rub=subtotal, contingency_rub=subtotal*a['contingency_fraction'],
                budget_rub=subtotal*(1+a['contingency_fraction']),
                monthly_api_egress_gib=egress_gib, monthly_cdn_gib=cdn_gib,
                monthly_cdn_requests=cdn_requests, monthly_origin_gets=origin_gets,
                backup_gib=backup_gib, backup_export_gib=backup_export_gib,
                media_gib=media_bytes/gib, telemetry_gib=telemetry_bytes/gib)


def growth_scenarios(model):
    rows = []
    for scale in (1, 5, 10):
        m = copy.deepcopy(model)
        for key in ('mau', 'dau', 'registered_users'):
            m['audience'][key] *= scale
        m['catalog']['sku'] *= scale
        for key in ('catalog_updates_day', 'stock_updates_day', 'image_uploads_day'):
            m['commerce'][key] *= scale
        r = calculate(m)
        data, backups = storage(m, r, 3)
        rows.append(dict(scale=scale, mau=m['audience']['mau'], sku=m['catalog']['sku'],
                         peak_api_rps=r['requests']/DAY*m['peak']['factor'],
                         peak_origin_rps=r['image_requests']/DAY*m['peak']['factor']*(1-m['media']['cdn_hit']),
                         sql_primary_gb=sum(x['physical'] for x in data if x['family']=='sql')/m['storage']['sql_copies']/10**9,
                         media_gb=sum(x['logical'] for x in data if x['family']=='media')/10**9,
                         backups_gb=backups/10**9))
    return rows


def sensitivity_scenarios(model):
    rows = []
    for name in ('base', 'orders_x2', 'redis_hit_0', 'cdn_hit_80', 'cdn_hit_0'):
        m = copy.deepcopy(model)
        if name == 'orders_x2':
            for op in m['operations']:
                if op['id'] in ('OP06', 'OP09', 'OP10'):
                    op['actions'] *= 2
        if name == 'redis_hit_0':m['media']['api_card_hit'] = 0
        if name.startswith('cdn_hit_'):m['media']['cdn_hit'] = int(name.rsplit('_', 1)[1])/100
        r = calculate(m)
        factor = m['peak']['factor']/DAY
        rows.append(dict(scenario=name, peak_api_rps=r['requests']*factor,
                         peak_sql_calls=r['sql']*factor, peak_events=r['events']*factor,
                         peak_search_updates=r['search_events']*factor,
                         peak_origin_rps=r['image_requests']*factor*(1-m['media']['cdn_hit']),
                         peak_origin_mbps=r['image_bytes']*factor*(1-m['media']['cdn_hit'])*8/10**6))
    return rows


def render(model, cost):
    garage, managed = (estimate(model, cost, mode) for mode in (False, True))
    p, a = cost['pricing'], cost['assumptions']
    r = calculate(model)
    groups = garage['vm_groups']
    stateless = groups[0]
    assert a['stateless_logical_vcpu'] <= a['stateless_surviving_nodes']*stateless['vcpu']*a['usable_fraction_after_reserve']
    assert a['stateless_logical_ram_gib'] <= a['stateless_surviving_nodes']*stateless['ram_gib']*a['usable_fraction_after_reserve']
    assert a['stateless_logical_disk_gb']*10**9 <= a['stateless_surviving_nodes']*(stateless['ssd_gib']-a['stateless_boot_gib_per_node'])*p['billable_gb_bytes']*a['usable_fraction_after_reserve']
    data, _ = storage(model, r, a['capacity_year'])
    sql_bytes=sum(x['physical'] for x in data if x['family']=='sql')/model['storage']['sql_copies']
    sql_disk=next(g for g in groups if g['role']=='PostgreSQL')['ssd_gib']-16
    assert sql_bytes <= sql_disk*p['billable_gb_bytes']*a['usable_fraction_after_reserve']
    assert garage['media_gib'] <= (next(g for g in groups if g['role']=='Garage')['ssd_gib']-16)*a['usable_fraction_after_reserve']
    lines = ['# Стоимость целевого размещения', '',
        'Оценка связывает [нагрузку](capacity.md) с [бюджетами компонентов](runtime_resources.md). Это планируемое развёртывание по трём AZ, а не расходы учебного стенда. На имеющихся Mac и ВМ новые облачные ресурсы не создаются.', '',
        f"Тарифный срез: {p['tariff_checked_on']}, {p['provider']}, регион Россия, {p['platform']}, рубли с НДС. Расчётный месяц — {p['days']} суток / {garage['hours']} часов. Данные capacity.json заданы в десятичных байтах, тарификация переведена в ГиБ (2³⁰ байт). Цены и допущения: [deployment_cost.json](../model/deployment_cost.json).", '',
        'Воспроизведение: `python3 scripts/calculate_deployment_cost.py --write`; проверка без Docker и сети: `python3 scripts/calculate_deployment_cost.py --check`.', '',
        '## Тарифы и формулы', '',
        table(['Ресурс', 'Цена, ₽', 'Единица'], [
            ['Compute CPU / RAM', f"{p['vcpu_hour']} / {p['ram_gib_hour']}", 'vCPU·ч / ГиБ·ч'],
            ['Сетевой SSD', p['ssd_gib_hour'], 'ГиБ·ч'],
            ['Object Storage Standard', p['object_gib_hour'], 'ГиБ·ч; первый ГиБ бесплатно'],
            ['GET / PUT', f"{p['object_get_10000']} / {p['object_put_1000']}", '10 000 / 1000 операций'],
            ['CDN пакет / дополнительная выдача', f"{p['cdn_month']} / {p['cdn_extra_gib']}", 'месяц / ГиБ сверх 150'],
            ['NLB / ingress / egress', f"{p['nlb_hour']} / {p['nlb_ingress_gib']} / {p['nlb_egress_gib']}", 'час / ГиБ / ГиБ'],
            ['Публичный IP / NAT', f"{p['public_ip_hour']} / {p['nat_hour']}", 'час'],
            ['Интернет egress', p['internet_egress_gib'], 'ГиБ сверх первых 100']]), '',
        'Источники: '+', '.join(f'[{name}]({url})' for name,url in p['sources'].items())+'.', '',
        f"VM = число × {garage['hours']} × (vCPU × тариф CPU + RAM × тариф RAM + диск × тариф SSD). Все реплики и загрузочные диски входят в таблицу. Для CPU выбран гарантированный уровень 100%, без spot и скидок резервирования.", '',
        '## Физические машины', '',
        table(['Группа', 'Число × vCPU / ГиБ RAM', 'SSD ГиБ/VM', '₽/месяц CPU+RAM+диск'], [
            [g['role'], f"{g['count']} × {g['vcpu']} / {g['ram_gib']}", g['ssd_gib'], number(g['total_rub'])] for g in groups]), '',
        'Три stateless-узла размещают API, workers, два HAProxy, PgBouncer, Sentinel, quorum agents и наблюдаемость. Логический бюджет — 21,3 vCPU / 25,94 ГиБ. Два surviving узла дают 32 vCPU / 64 ГиБ; после резерва 30% доступно 22,4 vCPU / 44,8 ГиБ. Диски — по 160 ГиБ, из них 16 ГиБ boot: два узла после резерва дают 216,47 десятичных ГБ под логические 190 ГБ приложений, метрик и буферов из runtime_resources.md. Это резерв ёмкости; сохранность локальных буферов при потере узла проверяется отдельно. Нужны anti-affinity ролей, закреплённые лимиты и проверка фактической упаковки. Бюджет не доказывает производительность межзонного стенда.', '',
        'Диски PostgreSQL и Garage: 512 ГиБ данных + 16 ГиБ boot; OpenSearch: 50+16; RabbitMQ: 20+16. Здесь оценён сетевой SSD. Он не эквивалентен NVMe из исходного ресурсного ориентира: fsync latency, IOPS и throughput нужно проверить и при необходимости пересчитать более дорогой класс.', '',
        '## Месячный счёт', '',
        table(['Статья, ₽/месяц', 'Garage 3 узла', 'Управляемый S3 вместо Garage'], [
            [key, number(value), number(managed['lines_rub'][key])] for key,value in garage['lines_rub'].items()]+[
            ['Итого', number(garage['subtotal_rub']), number(managed['subtotal_rub'])],
            ['Резерв неопределённости 20%', number(garage['contingency_rub']), number(managed['contingency_rub'])],
            ['Бюджет с резервом', number(garage['budget_rub']), number(managed['budget_rub'])]]), '',
        f"Вычислительные ресурсы и диски выделены сразу под год 3; оплата трафика считается по текущему среднему спросу года 1: API {garage['monthly_api_egress_gib']:,.2f} ГиБ/месяц, CDN {garage['monthly_cdn_gib']:,.2f} ГиБ и {garage['monthly_cdn_requests']:,.0f} GET/месяц. Умножать пиковые 640 RPS на весь месяц нельзя. Один CDN-ресурс включает 150 ГиБ и 100 млн запросов; превышения считаются отдельно.", '',
        f"Управляемый вариант хранит {managed['media_gib']:.2f} ГиБ медиа и {managed['telemetry_gib']:.2f} ГиБ логов/спанов. При hit 95% origin получает {managed['monthly_origin_gets']:,.0f} GET/месяц. Первые 100 тыс. GET и 10 тыс. PUT применены один раз; PUT наблюдаемости — допущение 10 тыс./сутки. Внутренние копии managed S3 не умножаются на RF=3. Самостоятельный Garage оплачивается тремя VM и дисками; двойной оплаты медиа в S3 нет.", '',
        'Трафик origin → Yandex CDN считается внутренним и не оплачивается второй раз как интернет. Выдача API проходит NLB: обработка байтов и внешний egress оплачиваются отдельно. Все переводы внутри региона используют внутренние адреса. Health-check и служебный NAT-трафик малы и входят в резерв неопределённости, а не в точный замер.', '',
        f"Независимая копия вне региона: {garage['backup_gib']:.2f} ГиБ, принято **6 ₽/ГиБ·месяц + 500 ₽ за операции**. Это бюджетное допущение, не тариф Yandex или другого поставщика. Экспорт четырёх объёмов копии за месяц ({garage['backup_export_gib']:.2f} ГиБ) включён в egress; фактические changed bytes/WAL могут отличаться. Ротация, шифрование и успешное восстановление обязательны независимо от цены хранения.", '',
        'Включены compute/RAM/SSD всех перечисленных реплик, локальная и объектная наблюдаемость, бэкап, NLB, CDN и egress. Эквайринг, SMS/email, домен, сопровождение, WAF/DDoS, договорной SLA и постоянно работающий DR-кластер считаются отдельно. Одна NAT-запись в смете не подтверждает отказоустойчивость исходящих платежей: нужен отдельный HA egress design. Резерв 20% не заменяет расчёт этих услуг.', '',
        '## Чувствительность', '',
        table(['CDN hit', 'Origin пик GET/с', 'Managed GET, ₽/месяц', 'CDN выдача, ₽/месяц'], [
            [f'{hit:.0%}', number(r['image_requests']/DAY*model['peak']['factor']*(1-hit)),
             number(max(0,r['image_requests']*p['days']*(1-hit)-p['object_free_gets'])/10000*p['object_get_10000']),
             number(garage['lines_rub']['CDN delivery and requests'])] for hit in (.99,.95,.80,0)]), '',
        'Падение CDN hit не увеличивает пользовательскую выдачу CDN при прежнем спросе, но повышает цену GET и нагрузку origin. Увеличение объёма изображения на 50% увеличит платную выдачу почти пропорционально. Для роста ×5/×10 нельзя просто умножить весь счёт: CDN/трафик растут с действиями, накопленная SQL-история — с retention, compute — ступенями и после проверки узких мест.', '']
    growth = growth_scenarios(model)
    summary = '\n'.join([START,
        f"Расчёт целевого размещения по трём AZ: **{garage['subtotal_rub']:,.0f} ₽/месяц** с Garage или **{managed['subtotal_rub']:,.0f} ₽/месяц** с managed S3; с резервом 20% — **{garage['budget_rub']:,.0f} / {managed['budget_rub']:,.0f} ₽**. Тарифный срез {p['tariff_checked_on']}, Россия, рубли с НДС, 720 часов. Это оценка инфраструктуры с репликами, наблюдаемостью, CDN и независимым бэкапом; внешние бизнес-услуги и эксплуатационный труд считаются отдельно.", '',
        table(['Сценарий', 'MAU / SKU', 'API пик, RPS', 'Origin пик, GET/с', 'SQL год 3, ГБ/копию', 'Медиа год 3, ГБ'], [
            [f"×{x['scale']}", f"{x['mau']:,} / {x['sku']:,}", number(x['peak_api_rps']), number(x['peak_origin_rps']), number(x['sql_primary_gb']), number(x['media_gb'])] for x in growth]), '',
        'Множители одновременно применены к аудитории, каталогу и административным изменениям при прежнем поведении и CDN hit 95%. Это модель роста, не измеренная ёмкость. [Формулы, цены и допущения](docs/deployment_cost.md), [пороговые условия масштабирования и миграции](docs/architecture_evolution.md), [сценарий защиты](docs/defense.md).',END])
    return '\n'.join(lines), summary, dict(garage=garage, managed_s3=managed, growth=growth,
                                         sensitivity=sensitivity_scenarios(model))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--check', action='store_true')
    args=parser.parse_args()
    model=json.loads((ROOT/'model/capacity.json').read_text())
    cost=json.loads((ROOT/'model/deployment_cost.json').read_text())
    document, summary, results=render(model,cost)
    result_text=json.dumps(results,ensure_ascii=False,indent=2)+'\n'
    for path, desired in ((ROOT/'docs/deployment_cost.md',document),(ROOT/'docs/deployment_cost_results.json',result_text)):
        if args.write:path.write_text(desired)
        if args.check:assert path.read_text()==desired, f'Stale {path}'
    readme=ROOT/'README.md';text=readme.read_text()
    if START in text:
        old=text[text.index(START):text.index(END)+len(END)]
        if args.check:assert old==summary, 'Stale README cost summary'
        if args.write:readme.write_text(text.replace(old,summary))
    elif args.write:
        readme.write_text(text+'\n## Стоимость и развитие\n\n'+summary+'\n')
    elif args.check:raise AssertionError('Missing README cost summary')
    evolution=ROOT/'docs/architecture_evolution.md'
    text=evolution.read_text()
    growth_table=table(['Сценарий','MAU / SKU','API пик, RPS','Origin при hit 95%, GET/с','SQL год 3, ГБ/копию','Медиа год 3, ГБ'],[
        [f"×{x['scale']}",f"{number(x['mau'],0)} / {number(x['sku'],0)}",number(x['peak_api_rps']),number(x['peak_origin_rps']),number(x['sql_primary_gb']),number(x['media_gb'])] for x in results['growth']])
    labels={'base':'База','orders_x2':'Заказы, история и детали ×2','redis_hit_0':'Redis card hit 90% → 0%','cdn_hit_80':'CDN hit 95% → 80%','cdn_hit_0':'CDN hit 0%'}
    sensitivity_table=table(['Сценарий при той же аудитории','API пик, RPS','Модельные SQL вызовы/с','События/с','Обновления поиска/с','Origin GET/с'],[
        [labels[x['scenario']],*(number(x[k]) for k in ('peak_api_rps','peak_sql_calls','peak_events','peak_search_updates','peak_origin_rps'))] for x in results['sensitivity']])
    for marker,content in (('growth',growth_table),('sensitivity',sensitivity_table)):
        start,end=f'<!-- {marker}:start -->',f'<!-- {marker}:end -->'
        old=text[text.index(start):text.index(end)+len(end)]
        desired=start+'\n'+content+'\n'+end
        if args.check:assert old==desired,f'Stale {marker} table in {evolution}'
        if args.write:text=text.replace(old,desired)
    if args.write:evolution.write_text(text)
    print('Cost and growth model: OK; Garage / managed S3 budgets with reserve: '
          f"{results['garage']['budget_rub']:.2f} / {results['managed_s3']['budget_rub']:.2f} RUB/month")


if __name__=='__main__':main()
